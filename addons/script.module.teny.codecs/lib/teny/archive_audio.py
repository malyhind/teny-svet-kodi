"""One cached network result per archive URL, with current-frame priority."""
from __future__ import absolute_import,division,unicode_literals
import hashlib,threading
from .bundles import check_cancel
from .errors import TenyError

class Attempt(object):
    def __init__(self,parent):self.parent=parent;self.event=threading.Event()
    def __call__(self):return self.event.is_set() or bool(self.parent and self.parent())
    def cancel(self):self.event.set()

class ArchiveAudio(object):
    def __init__(self,acquirer,bundle):
        self.acquirer,self.bundle=acquirer,bundle;self.lock=threading.RLock();self.active={};self.waiters={}
        self.groups=[];self.by_position={};known={}
        for position,url in enumerate((bundle.index.get('original') or {}).get('archive_audio',[])):
            if not url:continue
            if url not in known:
                known[url]=[];self.groups.append((url,known[url]))
            known[url].append(position);self.by_position[position]=(url,known[url])
    def name(self,position):return 'archive/%06d.mp3'%position
    def cached(self,positions):
        with self.bundle.lock:
            return next((self.name(i) for i in positions if self.name(i) in self.bundle.index['assets']),None)
    def snapshot(self):
        embedded=(self.bundle.index.get('metadata',{}).get('archive_audio') or []) if self.bundle.index.get('source_type')=='package' else []
        return {'done':sum(bool(self.cached(positions)) or any(i<len(embedded) and embedded[i] for i in positions) for url,positions in self.groups),'total':len(self.groups)}
    def foreground(self,url,enter):
        with self.lock:
            if enter:
                if url not in self.waiters:self.waiters[url]=[0,threading.Event()]
                self.waiters[url][0]+=1
                if url in self.active:self.active[url].cancel()
            else:
                value=self.waiters[url];value[0]-=1
                if not value[0]:value[1].set();self.waiters.pop(url,None)
    def wait_foreground(self,url,cancel):
        with self.lock:value=self.waiters.get(url)
        if value:
            while not value[1].wait(.05):check_cancel(cancel)
    def clip(self,position,cancel=None,progress=None,background=False):
        if position not in self.by_position:return None
        check_cancel(cancel);url,positions=self.by_position[position]
        lockname='archive-url:'+hashlib.sha256(url.encode('utf8')).hexdigest()
        if not background:self.foreground(url,True)
        try:
            while True:
                check_cancel(cancel)
                if background:self.wait_foreground(url,cancel)
                attempt=Attempt(cancel) if background else None
                yielded=False
                with self.bundle.asset_lock(lockname):
                    check_cancel(cancel)
                    cached=self.cached(positions);name=self.name(position)
                    if cached:
                        if name!=cached:self.bundle.put(name,self.bundle.local(cached,cancel),'archive-audio',cancel)
                        return self.bundle.local(name,cancel)
                    if background:
                        with self.lock:
                            # A foreground request may arrive between the wait
                            # and acquiring this URL lock. Yield before I/O.
                            if url in self.waiters:yielded=True
                            else:self.active[url]=attempt
                    if not yielded:
                        try:return self.acquirer._archive_clip(self.bundle,position,attempt or cancel,progress,complete=True,background=background)
                        except TenyError as error:
                            if not (background and error.code=='job.cancelled' and attempt.event.is_set() and not (cancel and cancel())):raise
                            yielded=True
                        finally:
                            if background:
                                with self.lock:
                                    if self.active.get(url) is attempt:self.active.pop(url,None)
                # Never reacquire ahead of the current frame after yielding.
                if yielded:self.wait_foreground(url,cancel)
        finally:
            if not background:self.foreground(url,False)
    def fill(self,cancel=None,progress=None):
        def report():
            if progress:
                state=self.snapshot();progress(state['done'],state['total'],stage='archive_audio')
        report()
        for url,positions in self.groups:
            for position in positions:
                check_cancel(cancel)
                self.clip(position,cancel,lambda *args,**kwargs:report(),background=True)
            report()
        return True
