"""Cancellable gateway I/O. Only the gateway owns external connections."""
from __future__ import absolute_import,division,unicode_literals
import base64,hashlib,os,re,threading,time,uuid
from .compat import PriorityQueue,json_bytes,makedirs,text
from .errors import TenyError,require

class Token(object):
    def __init__(self):self.event=threading.Event();self.lock=threading.RLock();self.closers=[]
    def __call__(self):return self.event.is_set()
    def bind(self,closer):
        with self.lock:
            if self.event.is_set():closer()
            else:self.closers.append(closer)
    def unbind(self,closer):
        with self.lock:self.closers=[value for value in self.closers if value!=closer]
    def cancel(self):
        self.event.set()
        with self.lock:closers,self.closers=self.closers,[]
        for closer in closers:
            try:closer()
            except (IOError,OSError,ValueError):pass

class TransferPool(object):
    """One foreground and one background slot; no profile database here."""
    def __init__(self,network,directory):
        self.network,self.directory=network,directory;makedirs(directory)
        self.lock=threading.RLock();self.jobs={};self.queues=[PriorityQueue(),PriorityQueue()];self.serial=0;self.closed=False
        self.threads=[]
    def _start_threads(self):
        if self.threads:return
        for index in range(2):
            thread=threading.Thread(target=self._run,args=(index,),name='TenyTransfer%d'%index);thread.daemon=True;thread.start();self.threads.append(thread)
    def start(self,params):
        ident=params.get('job_id') or uuid.uuid4().hex
        require(re.match(r'^[a-zA-Z0-9_-]+$',ident),'job.invalid_id')
        with self.lock:
            require(not self.closed,'transport.closed')
            self._start_threads()
            old=self.jobs.get(ident)
            require(not old or old['request']==params,'transport.job_conflict')
            if old:return self.status(ident)
            token=Token();job={'id':ident,'request':dict(params),'state':'queued','done':0,'total':None,'token':token,'generation':self.network.generation}
            self.jobs[ident]=job;self.serial+=1
            self.queues[0 if params.get('priority',0)<=1 else 1].put((params.get('priority',0),self.serial,ident))
            return self.status(ident)
    def status(self,ident):
        with self.lock:
            job=self.jobs.get(ident);require(job,'job.missing')
            return {k:v for k,v in job.items() if k in ('id','state','done','total','path','size','error','headers','http_status')}
    def cancel(self,ident):
        with self.lock:job=self.jobs.get(ident)
        if job:job['token'].cancel()
        return True
    def cancel_all(self):
        with self.lock:jobs=list(self.jobs.values())
        for job in jobs:
            if job['state'] in ('queued','running'):job['token'].cancel()
    def _run(self,index):
        while True:
            _,_,ident=self.queues[index].get()
            if ident is None:return
            with self.lock:job=self.jobs[ident];job['state']='running'
            params=job['request'];token=job['token'];destination=os.path.join(self.directory,ident)
            def cancelled():return token() or job['generation']!=self.network.generation
            cancelled.bind=token.bind
            cancelled.unbind=token.unbind
            def progress(done,total=None):
                with self.lock:job.update(done=done,total=total)
            try:
                require(not cancelled(),'job.cancelled')
                response=self.network.request(params['url'],headers=params.get('headers'),byte_range=params.get('range'),cancel=cancelled)
                token.bind(response.interrupt)
                try:
                    require(response.status in (200,206,304),'transport.http',status=response.status)
                    job.update(http_status=response.status,headers=dict(response.headers))
                    length=response.headers.get('content-length');total=int(length) if length is not None else None;done=0
                    with open(destination+'.partial','wb') as output:
                        limit=params.get('read_limit')
                        if limit is not None:
                            require(isinstance(limit,int) and limit>0,'transport.invalid_range')
                            while done<limit and response.status!=304:
                                require(not cancelled(),'job.cancelled')
                                block=response.read(min(4096,limit-done))
                                if not block:break
                                output.write(block);done+=len(block);progress(done,min(total,limit) if total is not None else limit)
                        else:
                            for block in (() if response.status==304 else response.chunks(cancelled)):
                                output.write(block);done+=len(block);progress(done,total)
                        output.flush();os.fsync(output.fileno())
                    require(not cancelled(),'job.cancelled')
                    expected=params.get('expected_size')
                    if expected is not None and not (params.get('range') and response.status==200):require(done==expected,'transport.size_mismatch',expected=expected,actual=done)
                    from .compat import replace
                    replace(destination+'.partial',destination)
                    with self.lock:job.update(state='ready',path=destination,size=done,done=done,total=done)
                finally:response.close()
            except Exception as error:
                for path in (destination+'.partial',destination):
                    if os.path.isfile(path):
                        try:os.unlink(path)
                        except OSError:pass
                if cancelled():error=TenyError('job.cancelled')
                elif not isinstance(error,TenyError):error=TenyError('transport.transfer',text(error))
                with self.lock:job.update(state='cancelled' if error.code=='job.cancelled' else 'failed',error=error.as_dict())
            finally:
                if job.get('discard_when_done'):self.discard(ident)
    def discard(self,ident):
        with self.lock:
            job=self.jobs.get(ident)
            if not job:return True
            if job['state'] in ('queued','running'):
                job['discard_when_done']=True;job['token'].cancel();return True
            path=job.get('path');self.jobs.pop(ident,None)
        if path and os.path.isfile(path):os.unlink(path)
        return True
    def close(self):
        self.cancel_all()
        with self.lock:
            self.closed=True
            for queue in self.queues:self.serial+=1;queue.put((-1,self.serial,None))
        for thread in self.threads:thread.join(2)

class Fetcher(object):
    """Worker-side client; cancellation/progress never wait for a full download."""
    def __init__(self,rpc,scope='public'):self.rpc,self.scope=rpc,scope
    def json(self,url,cancel=None,headers=None):
        data,info=self.bytes(url,cancel,headers=headers)
        import json
        if info['status']==304:return {'status':304,'headers':info['headers'],'value':None}
        try:value=json.loads(data.decode('utf-8-sig'))
        except (ValueError,UnicodeError) as error:raise TenyError('transport.invalid_json',text(error))
        return {'status':info['status'],'headers':info['headers'],'value':value}
    def bytes(self,url,cancel=None,progress=None,headers=None,byte_range=None,priority=0,expected_size=None):
        # Small metadata/HTML and individual clips. Archives stay on disk.
        result=self.download(url,cancel,progress,headers,byte_range,priority,expected_size)
        try:
            with open(result['path'],'rb') as source:data=source.read()
            return data,{'status':result['http_status'],'headers':result.get('headers',{})}
        finally:self.rpc('transfer.discard',{'job_id':result['id']})
    def prefix(self,url,count,cancel=None,headers=None):
        result=self.download(url,cancel,headers=headers,byte_range=(0,count-1),read_limit=count)
        try:
            with open(result['path'],'rb') as source:return source.read(count)
        finally:self.discard(result)
    def download(self,url,cancel=None,progress=None,headers=None,byte_range=None,priority=0,expected_size=None,read_limit=None):
        ident=uuid.uuid4().hex
        params={'job_id':ident,'scope_id':self.scope,'url':url,'headers':headers or {},'priority':priority}
        if byte_range is not None:params['range']=list(byte_range)
        if expected_size is not None:params['expected_size']=expected_size
        if read_limit is not None:params['read_limit']=read_limit
        self.rpc('transfer.start',params)
        try:
            while True:
                if cancel and cancel():raise TenyError('job.cancelled')
                state=self.rpc('transfer.status',{'job_id':ident})
                if progress:progress(state.get('done',0),state.get('total'))
                if state['state']=='ready':return state
                if state['state'] in ('failed','cancelled'):
                    error=state.get('error') or {};raise TenyError(error.get('code','transport.transfer'),error.get('message',''),error.get('detail'))
                # This is local transfer progress, not a remote readiness poll.
                if cancel and hasattr(cancel,'event'):cancel.event.wait(.1)
                else:time.sleep(.1)
        except BaseException:
            try:
                self.rpc('transfer.cancel',{'job_id':ident});self.rpc('transfer.discard',{'job_id':ident})
            except (TenyError,IOError,OSError):pass
            raise
    def discard(self,result):return self.rpc('transfer.discard',{'job_id':result['id']})
