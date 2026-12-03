from __future__ import absolute_import,division,unicode_literals
import threading
from .compat import Queue,Empty
from .gateway import local_rpc,load_json
from .errors import TenyError

class Client(object):
    """UI callbacks enqueue only. Network I/O lives on this dedicated worker."""
    def __init__(self,profile):
        self.profile,self.queue,self.results=profile,Queue(),Queue();self.running=True
        self.pending=0;self.pending_lock=threading.Lock()
        self.thread=threading.Thread(target=self.run,name='TenyUIRequests');self.thread.daemon=True;self.thread.start()
    def endpoint(self):
        import os
        endpoint=load_json(os.path.join(self.profile,'domain.json'))
        if not endpoint:raise TenyError('service.unavailable')
        return endpoint
    def submit(self,method,params=None,callback=None):
        with self.pending_lock:self.pending+=1
        self.queue.put((method,params or {},callback,None))
    def idle(self):
        with self.pending_lock:return self.pending==0
    def completed(self):
        with self.pending_lock:self.pending-=1
    def sync(self,method,params=None,timeout=5):
        done={'event':threading.Event()};self.queue.put((method,params or {},None,done))
        if not done['event'].wait(timeout):raise TenyError('service.request_timeout')
        if done.get('error'):raise done['error']
        return done.get('value')
    def run(self):
        while self.running:
            task=self.queue.get()
            if task is None:return
            method,params,callback,done=task
            try:
                value=local_rpc(self.endpoint(),method,params,timeout=15)
                if done:done['value']=value
                elif callback:self.results.put((callback,value,None))
            except Exception as error:
                if done:done['error']=error
                elif callback:self.results.put((callback,None,error))
            finally:
                if done:done['event'].set()
                elif not callback:self.completed()
    def pump(self):
        while True:
            try:callback,value,error=self.results.get_nowait()
            except Empty:return
            try:callback(value,error)
            finally:self.completed()
    def close(self):self.running=False;self.queue.put(None);self.thread.join(1)
