# -*- coding: utf-8 -*-
"""An opt-in permanent film-cover library; separate from disposable cover cache."""
from __future__ import absolute_import,division,unicode_literals
import hashlib
import json
import os
import sqlite3
import threading
import uuid
from .compat import atomic_write,json_bytes,makedirs,text,urlsplit
from .errors import TenyError,require
from .gateway import load_json
from .identity import key as identity_key
from .storage import Root,file_digest,safe_relative
from .artwork import image_type,MIMES

PUBLIC_HOSTS=('tenireel.ru','teny.oopssre.ru')

class PendingCover(object):
    def __init__(self,root,entry,created=False):self.root,self.entry,self.created=root,entry,created
    def close(self):
        if self.created:
            try:
                if self.root.exists(self.entry['relative']):self.root.remove_file(self.entry['relative'])
            except (IOError,OSError,TenyError):pass
            self.created=False
    def keep(self):self.created=False

class ThumbnailLibrary(object):
    def __init__(self,profile,fetcher,artwork,scope='public',base='https://tenireel.ru'):
        self.profile,self.fetcher,self.artwork,self.scope,self.base=profile,fetcher,artwork,scope,base
        self.lock=threading.RLock();self.generation=0;self.queue=[];self.position=0;self.active=None
        self.filename=os.path.join(profile,'film-thumbnails.json');self.index=os.path.join(profile,'film-thumbnails.sqlite')
        makedirs(profile)
        self.state=dict({'enabled':False,'collection':'all','folder':'','paused':False,'phase':'idle'},**(load_json(self.filename,{}) or {}))
        if self.state.get('phase') in ('running','planning'):self.state['phase']='interrupted'
        con=sqlite3.connect(self.index)
        try:
            require(con.execute('PRAGMA user_version').fetchone()[0]<=1,'storage.newer_schema')
            con.execute('CREATE TABLE IF NOT EXISTS covers(root_id TEXT NOT NULL,scope TEXT NOT NULL,image_key TEXT NOT NULL,entry_json TEXT NOT NULL,PRIMARY KEY(root_id,scope,image_key))')
            con.execute('PRAGMA user_version=1');con.commit()
        finally:con.close()
        self.root=None
        if self.state['enabled']:
            try:self.root=self.make_root(self.state['folder'],False,self.state.get('root_id'))
            except (TenyError,IOError,OSError):pass

    def save(self):atomic_write(self.filename,json_bytes(self.state))
    def make_root(self,folder,create=True,expected=None):
        uri=(folder.rstrip('/')+'/teny-film-thumbnails') if folder else os.path.join(self.profile,'catalog-thumbnails')
        return Root(uri,root_id=expected,create=create and not expected)
    def configure(self,folder=None,collection=None):
        require(not self.active,'job.busy')
        if collection is not None:require(collection in ('all','kids'),'catalog.invalid_setting')
        new_folder=self.state['folder'] if folder is None else folder
        root=self.make_root(new_folder,expected=self.state.get('root_id') if new_folder==self.state['folder'] else None);root.probe()
        with self.lock:
            self.root=root;self.generation+=1
            self.state.update(folder=new_folder,root_id=root.id,collection=collection or self.state['collection'],signature=None,phase='idle',error=None)
            self.save()
    def bind(self,fetcher,artwork,scope,base):
        with self.lock:
            self.generation+=1;self.fetcher,self.artwork,self.scope,self.base=fetcher,artwork,scope,base
            self.active=None;self.queue=[]
    def identity(self,recipe):
        for source in self.artwork._sources(recipe):
            if source[0]!='remote':continue
            url=source[1];parsed=urlsplit(url);base=urlsplit(self.base)
            allowed=(parsed.hostname==base.hostname or base.hostname in PUBLIC_HOSTS and parsed.hostname in PUBLIC_HOSTS)
            if not allowed:continue
            host='public' if parsed.hostname in PUBLIC_HOSTS else parsed.netloc
            ident=identity_key('saved-cover',self.scope,host,parsed.path,parsed.query,recipe.get('cover_stamp') or '').split(':')[-1]
            return ident,url,bool(recipe.get('cover_stamp'))
        return None
    def entry(self,ident,root=None,scope=None):
        root=root or self.root
        if not root:return None
        con=sqlite3.connect(self.index)
        try:
            row=con.execute('SELECT entry_json FROM covers WHERE root_id=? AND scope=? AND image_key=?',(root.id,scope or self.scope,ident)).fetchone()
            return json.loads(row[0]) if row else None
        finally:con.close()
    def available(self,entry,root=None,verify=True):
        if not entry:return False
        root=root or self.root
        try:
            if verify:root.verify()
            relative=safe_relative(entry['relative'])
            if not root.exists(relative):return False
            if root.remote:
                import xbmcvfs
                return xbmcvfs.Stat(root.path(relative)).st_size()==entry['bytes']
            return os.path.getsize(root.path(relative))==entry['bytes']
        except (TenyError,IOError,OSError,KeyError,ValueError):return False
    def lookup(self,recipe,local_only=False):
        with self.lock:
            folder=self.state.get('folder','')
            if local_only and ('://' in folder or folder.startswith(('//','\\\\')) or self.root and self.root.remote):return None
            # Disabling background downloads keeps already saved covers usable.
            if not self.root and not self.state.get('root_id'):return None
            if not self.root:
                try:self.root=self.make_root(self.state['folder'],False,self.state.get('root_id'))
                except (TenyError,IOError,OSError):return None
            identity=self.identity(recipe)
            if not identity:return None
            try:entry=self.entry(identity[0])
            except sqlite3.Error:return None
            if self.available(entry):return self.root.path(entry['relative']),entry['mime']
            if entry and self.state.get('phase')=='ready':
                self.state['phase']='incomplete';self.save()
        return None
    def snapshot(self):
        with self.lock:
            con=sqlite3.connect(self.index)
            try:
                row=con.execute('SELECT entry_json FROM covers WHERE root_id=? AND scope=?',(self.root.id if self.root else self.state.get('root_id',''),self.scope))
                entries=[json.loads(r[0]) for r in row]
            finally:con.close()
            return dict(self.state,stored=len(entries),stored_bytes=sum(v.get('bytes',0) for v in entries),path=self.root.uri if self.root else (self.state['folder'].rstrip('/')+'/teny-film-thumbnails' if self.state['folder'] else os.path.join(self.profile,'catalog-thumbnails')),busy=bool(self.active))
    def wants_sync(self,signature,manual=False):
        return self.state['enabled'] and not self.state['paused'] and not self.active and (manual or self.state.get('phase')!='ready' or self.state.get('signature')!=signature)
    def start(self,items,signature,job_id):
        if not self.root:self.root=self.make_root(self.state['folder'],expected=self.state.get('root_id'))
        self.root.verify();seen=set();queue=[];ready=0;unavailable=0
        con=sqlite3.connect(self.index)
        try:entries={row[0]:json.loads(row[1]) for row in con.execute('SELECT image_key,entry_json FROM covers WHERE root_id=? AND scope=?',(self.root.id,self.scope))}
        finally:con.close()
        for item in items:
            recipe=self.artwork._recipe(item);ident=self.identity(recipe)
            if not ident:unavailable+=1;continue
            key,url,stamped=ident
            if key in seen:continue
            seen.add(key);entry=entries.get(key)
            if self.available(entry,verify=False) and (stamped or entry.get('signature')==signature):ready+=1;continue
            queue.append({'key':key,'url':url,'recipe':recipe,'previous':entry,'stamped':stamped})
        self.queue=queue;self.position=0;self.active=job_id
        self.state.update(enabled=True,root_id=self.root.id,paused=False,phase='running',done=ready,total=len(seen),failed=0,unavailable=unavailable,signature=signature,error=None)
        self.save();return len(queue)
    def next_task(self):
        if not self.active or self.position>=len(self.queue):return None
        task=dict(self.queue[self.position]);self.position+=1
        task.update(root=self.root,scope=self.scope,generation=self.generation,signature=self.state['signature'],fetcher=self.fetcher)
        return task
    def obtain(self,task,cancel):
        root=task['root'];transfer=None;created=False;target=None
        try:
            require(not cancel(),'job.cancelled');previous=task.get('previous')
            source=None
            try:
                cached=self.artwork._cached(task['recipe']['key']) if task['stamped'] or previous is None else None
                if cached:source=cached[0]
            except (IOError,OSError,TenyError):pass
            headers={}
            if previous and self.available(previous,root) and not task['stamped']:
                if previous.get('etag'):headers['If-None-Match']=previous['etag']
                if previous.get('last_modified'):headers['If-Modified-Since']=previous['last_modified']
            if not source:
                transfer=task['fetcher'].download(task['url'],cancel=cancel,headers=headers,priority=20)
                if transfer.get('http_status')==304:
                    require(previous and self.available(previous,root),'artwork.unavailable')
                    return PendingCover(root,dict(previous,signature=task['signature']))
                require(transfer.get('http_status',200) in (200,206),'artwork.unavailable');source=transfer['path']
            extension=image_type(source);digest=file_digest(source);size=os.path.getsize(source)
            # A cancelled generation cannot delete a later accepted result of the same cover.
            relative='covers-'+identity_key('scope',task['scope']).split(':')[-1]+'/'+task['key']+'.'+digest+'.'+uuid.uuid4().hex+'.'+extension
            target=root.path(relative);created=not root.exists(relative)
            if created:root.copy_in(source,relative,cancel)
            expected={'bytes':size,'sha256':digest}
            if root.remote:
                verify=os.path.join(self.profile,'thumbnail-verify-'+uuid.uuid4().hex)
                try:root.copy_out(relative,verify,cancel,expected)
                finally:
                    if os.path.isfile(verify):os.unlink(verify)
            else:require(os.path.getsize(target)==size and file_digest(target)==digest,'storage.corrupt_asset')
            require(not cancel(),'job.cancelled')
            response=(transfer or {}).get('headers',{})
            entry=dict(expected,key=task['key'],relative=relative,mime=MIMES[extension],signature=task['signature'],etag=response.get('etag'),last_modified=response.get('last-modified'))
            return PendingCover(root,entry,created)
        except BaseException:
            if created and target:
                try:root.remove_file(relative)
                except (TenyError,IOError,OSError):pass
            raise
        finally:
            if transfer:task['fetcher'].discard(transfer)
    def accept(self,task,pending=None,error=None):
        with self.lock:
            if task['generation']!=self.generation or not self.active or self.state['paused']:
                if pending:pending.close()
                return False
            if pending:
                con=sqlite3.connect(self.index)
                try:
                    con.execute('INSERT OR REPLACE INTO covers VALUES(?,?,?,?)',(task['root'].id,task['scope'],task['key'],json_bytes(pending.entry).decode('utf8')));con.commit()
                except sqlite3.Error:
                    pending.close();raise TenyError('storage.write_failed')
                finally:con.close()
                pending.keep();self.state['done']+=1
            elif error:
                self.state['failed']+=1;self.state['error']=error
                code=error.get('code','');status=(error.get('detail') or {}).get('status',0)
                if code in ('storage.disconnected','storage.wrong_volume','storage.no_space','storage.permission','storage.write_failed','transport.offline','transport.network','transport.tls','transport.scope_changed') or code.startswith('transport.proxy') or code=='transport.http' and (status==429 or status>=500):
                    self.position=len(self.queue)
            self.save();return True
    def finish(self):
        with self.lock:
            self.active=None;self.queue=[]
            self.state['phase']='partial' if self.state.get('failed') else 'ready';self.save()
    def pause(self):
        with self.lock:
            self.generation+=1;self.active=None;self.queue=[];self.state.update(paused=True,phase='paused');self.save()
    def clear(self):
        require(not self.active,'job.busy')
        with self.lock:
            self.generation+=1
            if self.root:
                relative='covers-'+identity_key('scope',self.scope).split(':')[-1]
                self.root.verify()
                if self.root.exists(relative):self.root.remove_tree(relative)
                con=sqlite3.connect(self.index)
                try:con.execute('DELETE FROM covers WHERE root_id=? AND scope=?',(self.root.id,self.scope));con.commit()
                finally:con.close()
            self.state.update(enabled=False,paused=False,phase='idle',done=0,total=0,failed=0,signature=None);self.save()
        return True
