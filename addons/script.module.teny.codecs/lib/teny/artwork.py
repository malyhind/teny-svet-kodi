# -*- coding: utf-8 -*-
"""Owned artwork bytes; Kodi owns visibility, decoding and texture rendering."""
from __future__ import absolute_import,division,unicode_literals
import hashlib
import json
import os
import re
import struct
import threading
import uuid
import zipfile
from .compat import atomic_write,json_bytes,makedirs,open_vfs,replace,text,text_type,urljoin,urlsplit,unquote
from .errors import TenyError,require
from .gateway import load_json
from .identity import key as identity_key
from .storage import Root,safe_relative,file_digest
from .bundles import read_index

IMAGE_EXTENSIONS=('.png','.jpg','.jpeg','.webp','.gif','.bmp')
MIMES={'png':'image/png','jpg':'image/jpeg','webp':'image/webp','gif':'image/gif','bmp':'image/bmp'}

def load_object(path):
    value=load_json(path)
    return value if isinstance(value,dict) else {}

def image_type(path):
    """Check container signatures/terminators; the host decodes the image."""
    size=os.path.getsize(path)
    with open(path,'rb') as stream:
        head=stream.read(32);stream.seek(max(0,size-1024));tail=stream.read()
    if head.startswith(b'\x89PNG\r\n\x1a\n') and size>=45 and tail.endswith(b'\x00\x00\x00\x00IEND\xaeB`\x82'):return 'png'
    if head.startswith(b'\xff\xd8\xff') and b'\xff\xd9' in tail:return 'jpg'
    if head[:4]==b'RIFF' and head[8:12]==b'WEBP' and len(head)>=16 and struct.unpack('<I',head[4:8])[0]+8==size:return 'webp'
    if head[:6] in (b'GIF87a',b'GIF89a') and tail.endswith(b';'):return 'gif'
    if head[:2]==b'BM' and size>=54 and struct.unpack('<I',head[2:6])[0]<=size:return 'bmp'
    raise TenyError('artwork.invalid_image')

class Artwork(object):
    def __init__(self,profile,fetcher,scope='public',base='https://tenireel.ru',context=None,rpc=None):
        self.profile=profile;self.folder=os.path.join(profile,'covers');makedirs(self.folder)
        self.lock=threading.RLock();self.tasks={};self.generation=0;self.closed=False
        self.fetcher,self.scope,self.base=fetcher,scope,base
        self.context=context or (lambda:(None,None));self.rpc=rpc
        marker=os.path.join(profile,'cover-namespace.json');value=load_object(marker)
        if value.get('schema')!=1 or not isinstance(value.get('namespace'),text_type) or not re.match(r'^[a-f0-9]{32}$',value['namespace']):
            value={'schema':1,'namespace':uuid.uuid4().hex};atomic_write(marker,json_bytes(value))
        self.namespace=value['namespace'];self.library=None
    def configure(self,fetcher,scope,base):
        with self.lock:self.generation+=1;self.fetcher,self.scope,self.base=fetcher,scope,base
    def _path(self,ident,suffix):
        require(re.match(r'^[a-f0-9]{64}$',ident or ''),'artwork.invalid_key')
        return os.path.join(self.folder,ident+suffix)
    def _recipe(self,item):
        value={k:item[k] for k in ('cover','cover_stamp','thumb','path','managed_uri','bundle','revision_key') if item.get(k) is not None}
        for field in ('cover','thumb','path','managed_uri','revision_key'):
            if field in value and not isinstance(value[field],text_type):value.pop(field)
        if not isinstance(value.get('bundle'),dict):value.pop('bundle',None)
        poses=item.get('poses')
        if not value.get('cover') and isinstance(poses,list) and poses and isinstance(poses[0],dict) and isinstance(poses[0].get('shadow'),text_type):value['cover']=poses[0]['shadow']
        value.update(schema=1,scope=self.scope,base=self.base,content_key=item.get('content_key'))
        path=value.get('path') or value.get('managed_uri','')
        if path and '://' not in path:
            try:
                stat=os.stat(path);value['local_stamp']=[stat.st_size,stat.st_mtime]
            except OSError:pass
        # A package release is the cover version if it has no separate stamp.
        stamp=value.get('cover_stamp') or value.get('revision_key') or ''
        ident=identity_key('cover',self.scope,self.base,item.get('content_key',''),stamp,value.get('cover',''),value.get('thumb',''),path,json_bytes(value.get('bundle') or {}).decode('utf8'),json_bytes(value.get('local_stamp') or []).decode('utf8')).split(':')[-1]
        value['key']=ident;return value
    def decorate(self,items):
        endpoint=load_object(os.path.join(self.profile,'domain.json'))
        out=[]
        for item in items:
            current=dict(item)
            current.pop('artwork',None)
            try:
                recipe=self._recipe(item);ident=recipe['key'];path=self._path(ident,'.plan.json')
                with self.lock:
                    require(not self.closed,'artwork.closed')
                    makedirs(self.folder)
                    if load_json(path)!=recipe:atomic_write(path,json_bytes(recipe))
                art={'key':ident}
                if endpoint.get('port') and endpoint.get('token'):
                    art['url']='http://127.0.0.1:'+str(endpoint['port'])+'/teny-svet-covers/'+self.namespace+'/'+endpoint['token']+'/'+ident
                # Stable local names let Kodi reuse its own texture cache after
                # a service restart. Never start a transfer while listing items.
                ready=self.library.lookup(recipe,local_only=True) if self.library else None
                ready=ready or self._cached(ident)
                if ready:art['local_path']=ready[0]
                if len(art)>1:current['artwork']=art
            except (TenyError,IOError,OSError,ValueError,TypeError):pass
            out.append(current)
        return out
    def _cached(self,ident):
        saved=load_object(self._path(ident,'.json'))
        if not saved or saved.get('schema')!=1 or saved.get('key')!=ident:return None
        filename=saved.get('file','')
        if not isinstance(filename,text_type) or not filename.startswith(ident+'.') or not re.match(r'^[a-f0-9]{64}\.[a-f0-9]{64}\.(png|jpg|webp|gif|bmp)$',filename) or saved.get('mime') not in MIMES.values():return None
        path=os.path.join(self.folder,filename)
        try:
            if os.path.getsize(path)==saved['bytes'] and file_digest(path)==saved['sha256']:return path,saved['mime']
        except (IOError,OSError,KeyError):pass
        return None
    def _cancelled(self,task):
        if self.closed or task['generation']!=self.generation:return True
        _,active=self.context()
        if active is not None and task['key'] not in active:return True
        with self.lock:waiters=list(task['waiters'])
        return bool(waiters) and all(cancel() for cancel in waiters)
    def obtain(self,ident,disconnected=None):
        disconnected=disconnected or (lambda:False)
        with self.lock:
            recipe=load_object(self._path(ident,'.plan.json'))
            require(recipe and recipe.get('scope')==self.scope and recipe.get('base')==self.base,'artwork.stale')
            task=self.tasks.get(ident)
            if task and self._cancelled(task):task=None
            owner=task is None
            if owner:
                task={'key':ident,'generation':self.generation,'event':threading.Event(),'waiters':[],'result':None,'error':None};self.tasks[ident]=task
            task['waiters'].append(disconnected)
        try:
            if owner:
                try:task['result']=self._obtain(recipe,lambda:self._cancelled(task))
                except Exception as error:task['error']=error
                finally:task['event'].set()
            else:
                while not task['event'].wait(.1):
                    if disconnected() or self._cancelled(task):raise TenyError('job.cancelled')
            if task['error']:raise task['error']
            require(task['result'],'artwork.unavailable');return task['result']
        finally:
            with self.lock:
                task['waiters'].remove(disconnected)
                if task['event'].is_set() and self.tasks.get(ident) is task:self.tasks.pop(ident,None)
    def _obtain(self,recipe,cancel):
        require(not cancel(),'job.cancelled')
        if self.library:
            saved=self.library.lookup(recipe)
            if saved:return saved
        cached=self._cached(recipe['key'])
        if cached:return cached
        for source in self._sources(recipe):
            require(not cancel(),'job.cancelled');temporary=None;transfer=None
            try:
                if source[0]=='remote':
                    focused,_=self.context()
                    priority=1 if focused==recipe['key'] else 10
                    transfer=self.fetcher.download(source[1],cancel=cancel,priority=priority)
                    require(transfer.get('http_status',200) in (200,206),'artwork.unavailable')
                    mime=transfer.get('headers',{}).get('content-type','').split(';',1)[0].lower()
                    if mime in ('application/hal+json','application/json'):
                        # DSpace item/thumbnail is a bitstream resource; content
                        # is the file. Follow one declared link, never a loop.
                        metadata=load_object(transfer['path']);links=metadata.get('_links',{})
                        link=links.get('content',{}) if isinstance(links,dict) else {}
                        href=link.get('href') if isinstance(link,dict) else None
                        require(metadata.get('type')=='bitstream' and isinstance(href,text_type),'artwork.invalid_reference')
                        href=urljoin(source[1],href);parsed=urlsplit(href)
                        require(parsed.scheme in ('http','https') and parsed.hostname and not parsed.username and not parsed.password and href!=source[1],'artwork.invalid_reference')
                        self.fetcher.discard(transfer);transfer=None
                        require(not cancel(),'job.cancelled')
                        transfer=self.fetcher.download(href,cancel=cancel,priority=priority)
                        require(transfer.get('http_status',200) in (200,206),'artwork.unavailable')
                    source_path=transfer['path']
                else:
                    temporary=os.path.join(self.folder,uuid.uuid4().hex+'.partial');makedirs(self.folder)
                    self._local(source,temporary,cancel);source_path=temporary
                return self._publish(recipe,source_path,cancel)
            except (TenyError,IOError,OSError,ValueError,KeyError,zipfile.BadZipfile):
                if cancel():raise TenyError('job.cancelled')
            finally:
                if transfer:self.fetcher.discard(transfer)
                if temporary and os.path.isfile(temporary):os.unlink(temporary)
        raise TenyError('artwork.unavailable')
    def _sources(self,recipe):
        cover=recipe.get('cover') or '';local=recipe.get('path') or recipe.get('managed_uri')
        if recipe.get('bundle'):yield ('bundle',recipe['bundle'],cover)
        elif local and urlsplit(local).scheme not in ('http','https'):
            yield ('file' if os.path.splitext(local)[1].lower() in IMAGE_EXTENSIONS else 'zip',local,cover)
        seen=set()
        for value in (cover,recipe.get('thumb')):
            if not value or not isinstance(value,type(text(''))):continue
            if not value.startswith(('http://','https://','/covers/')):continue
            url=urljoin(recipe['base'],value);parsed=urlsplit(url)
            if parsed.scheme not in ('http','https') or not parsed.hostname or parsed.username or parsed.password:continue
            if value==cover and recipe.get('cover_stamp'):
                from .compat import quote
                url+=('&' if '?' in url else '?')+'v='+quote(text(recipe['cover_stamp']),safe='')
            if url not in seen:seen.add(url);yield ('remote',url)
    def _copy(self,stream,target,cancel):
        with open(target,'wb') as output:
            while True:
                require(not cancel(),'job.cancelled');data=stream.read(64*1024)
                if not data:break
                output.write(data)
            output.flush();os.fsync(output.fileno())
    def _local(self,source,target,cancel):
        kind,path,cover=source
        if kind=='bundle':
            receipt=path
            require(all(isinstance(receipt.get(k),text_type) and receipt[k] for k in ('uri','root_id','relative')),'artwork.unavailable')
            root=Root(receipt['uri'],receipt['root_id']);relative=safe_relative(receipt['relative']);index=read_index(root,relative)
            if index.get('source_name'):
                return self._local(('zip',root.path(relative+'/'+safe_relative(index['source_name'])),cover),target,cancel)
            asset='frames/000000';expected=index.get('assets',{}).get(asset)
            require(expected,'artwork.unavailable');root.copy_out(relative+'/'+asset,target,cancel,expected);return
        stream=open_vfs(path)
        try:
            if kind=='file':self._copy(stream,target,cancel);return
            archive=zipfile.ZipFile(stream)
            try:
                names=archive.namelist();chosen=None
                if cover and not cover.startswith(('/','http://','https://')):
                    candidate=safe_relative(cover)
                    if candidate in names:chosen=candidate
                if chosen is None:
                    chosen=next((name for name in names if os.path.basename(name).lower().startswith(('cover.','folder.')) and name.lower().endswith(IMAGE_EXTENSIONS)),None)
                if chosen is None and path.lower().endswith(('.cbz','.zip')):
                    chosen=next(iter(sorted(n for n in names if n.lower().endswith(IMAGE_EXTENSIONS))),None)
                require(chosen,'artwork.unavailable');safe_relative(chosen)
                image=archive.open(chosen)
                try:self._copy(image,target,cancel)
                finally:image.close()
            finally:archive.close()
        finally:stream.close()
    def _publish(self,recipe,source,cancel):
        extension=image_type(source);digest=file_digest(source);ident=recipe['key'];filename=ident+'.'+digest+'.'+extension
        target=os.path.join(self.folder,filename);temporary=target+'.'+uuid.uuid4().hex+'.partial'
        try:
            makedirs(self.folder)
            with open(source,'rb') as stream:self._copy(stream,temporary,cancel)
            require(file_digest(temporary)==digest,'artwork.invalid_image')
            with self.lock:
                require(not cancel(),'job.cancelled');replace(temporary,target)
                atomic_write(self._path(ident,'.json'),json_bytes({'schema':1,'key':ident,'file':filename,'bytes':os.path.getsize(target),'sha256':digest,'mime':MIMES[extension]}))
            return target,MIMES[extension]
        finally:
            if os.path.isfile(temporary):os.unlink(temporary)
    def clear(self):
        with self.lock:
            self.generation+=1
            if self.rpc:
                values=set((self.namespace,self.folder,self.folder.replace('\\','/'),self.folder.replace('/','\\')))
                result=self.rpc('Textures.GetTextures',{'properties':['url'],'filter':{'or':[{'field':'url','operator':'contains','value':value} for value in sorted(values)]}})
                for item in (result or {}).get('textures',[]):
                    if self.owns_texture(item.get('url','')):self.rpc('Textures.RemoveTexture',{'textureid':item['textureid']})
            count=0
            for name in (os.listdir(self.folder) if os.path.isdir(self.folder) else []):
                # Recipes let an existing native card restore its cleared bytes.
                if name.endswith('.plan.json'):continue
                path=os.path.join(self.folder,name)
                if os.path.isfile(path) and not os.path.islink(path):os.unlink(path);count+=1
            return {'cover_files_removed':count}
    def owns_texture(self,url):
        value=url
        if value.startswith('image://'):value=unquote(value[len('image://'):].split('?',1)[0].rstrip('/'))
        if '/teny-svet-covers/'+self.namespace+'/' in value:return True
        value=value.replace('\\','/');folder=self.folder.replace('\\','/').rstrip('/')
        return os.path.normcase(os.path.dirname(value))==os.path.normcase(folder) and bool(re.match(r'^[a-f0-9]{64}\.[a-f0-9]{64}\.(png|jpg|webp|gif|bmp)$',os.path.basename(value)))
    def close(self):
        with self.lock:self.closed=True;self.generation+=1
