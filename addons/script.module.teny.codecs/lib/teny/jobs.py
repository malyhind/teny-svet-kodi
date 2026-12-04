from __future__ import absolute_import,division,unicode_literals
import threading
import time
import uuid
import json
from .compat import PriorityQueue,text,json_bytes
from .database import utc_now
from .errors import TenyError

PRIORITY={'render':0,'unit':0,'open':1,'text':2,'text.document':2,'download':2,'import':2,'news.refresh':4,'updates.check':4,'updates.prepare':3,'thumbnails.step':9}
TRANSIENT=('render','unit','open','text','text.document')

class Journal(object):
    """Only called by the actor; recovery never silently commits unfinished work."""
    def __init__(self,db):self.db=db
    def recover(self):
        with self.db.transaction() as con:
            con.execute("UPDATE jobs SET state='interrupted',updated_utc=? WHERE state IN('queued','running','cancelling')",(utc_now(),))
        result={}
        for row in self.db.query('SELECT * FROM jobs ORDER BY updated_utc DESC LIMIT 100'):
            result[row['job_id']]={'id':row['job_id'],'kind':row['kind'],'state':row['state'],'generation':row['epoch'],
                                   'done':row['received_bytes'],'total':row['expected_bytes'],'plan':json.loads(row['plan_json']),
                                   'error':json.loads(row['error_json']) if row['error_json'] else None}
        return result
    def save(self,job):
        if job['kind'] in TRANSIENT:return
        with self.db.transaction() as con:
            con.execute('INSERT OR REPLACE INTO jobs VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                        (job['id'],job['kind'],job.get('content_key'),job.get('root_id'),job['state'],job.get('generation') or 0,
                         job.get('done',0),job.get('total'),json_bytes(job.get('plan',{})).decode('utf8'),
                         json_bytes({'done':job.get('done',0),'total':job.get('total')}).decode('utf8'),
                         json_bytes(job['error']).decode('utf8') if job.get('error') else None,utc_now()))

def dispose(value):
    if hasattr(value,'close'):value.close()
    elif isinstance(value,dict):
        for child in value.values():dispose(child)

class Cancelled(object):
    def __init__(self):self.event=threading.Event()
    def __call__(self):return self.event.is_set()
    def cancel(self):self.event.set()

class Workers(object):
    """Workers return immutable messages; none receives a Database handle."""
    def __init__(self,output,count=2):
        self.output,self.queue,self.jobs=output,PriorityQueue(),{}
        self.serial=0
        self.background=PriorityQueue() if count>1 else self.queue
        self.threads=[]
        for i in range(count):
            queue=self.queue if i==0 else self.background
            thread=threading.Thread(target=self._run,args=(queue,),name='TenyWorker%d'%i);thread.daemon=True;thread.start();self.threads.append(thread)
    def submit(self,kind,operation,generation=None):
        ident=uuid.uuid4().hex;cancel=Cancelled();self.jobs[ident]=cancel
        self.serial+=1
        priority=PRIORITY.get(kind,3);queue=self.queue if priority<=1 else self.background
        queue.put((priority,self.serial,(ident,kind,operation,generation,cancel)));return ident
    def _run(self,queue):
        while True:
            _,_,task=queue.get()
            if task is None:return
            ident,kind,operation,generation,cancel=task
            last_progress=[0]
            def progress(done,total=None,**details):
                now=time.time()
                if not details and now-last_progress[0]<0.1 and done!=total:return
                last_progress[0]=now
                self.output.put(dict({'type':'job_progress','job_id':ident,'done':done,'total':total,'generation':generation},**details))
            try:
                if cancel():raise TenyError('job.cancelled')
                value=operation(cancel,progress)
                if cancel():dispose(value);raise TenyError('job.cancelled')
                self.output.put({'type':'job_result','kind':kind,'job_id':ident,'generation':generation,'value':value})
            except TenyError as error:self.output.put({'type':'job_error','kind':kind,'job_id':ident,'generation':generation,'error':error.as_dict()})
            except Exception as error:self.output.put({'type':'job_error','kind':kind,'job_id':ident,'generation':generation,'error':{'code':'runtime.worker','message':text(error)}})
    def cancel(self,ident):
        if ident in self.jobs:self.jobs[ident].cancel()
    def retire(self,ident):self.jobs.pop(ident,None)
    def close(self):
        for token in list(self.jobs.values()):token.cancel()
        for i,_ in enumerate(self.threads):
            self.serial+=1;(self.queue if i==0 else self.background).put((-1,self.serial,None))
        for thread in self.threads:thread.join(2)
