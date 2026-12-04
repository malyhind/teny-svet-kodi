from __future__ import absolute_import, division, unicode_literals
import hashlib
import hmac
import json
import os
import re
import shutil
import threading
import uuid
import base64
from .compat import http_client, urlsplit, json_bytes, atomic_write, text, makedirs
from .network import NetworkPort
from .errors import TenyError, require

def load_json(path,default=None):
    try:
        with open(path,'rb') as stream:return json.loads(stream.read().decode('utf8'))
    except (IOError,ValueError):return default

def save_private(path,data):
    atomic_write(path,json_bytes(data))
    try:os.chmod(path,0o600)
    except OSError:pass

def local_rpc(endpoint,method,params=None,timeout=15):
    con=http_client.HTTPConnection('127.0.0.1',endpoint['port'],timeout=timeout)
    body=json_bytes({'method':method,'params':params or {}})
    try:
        con.request('POST','/rpc/'+endpoint['token'],body,{'Content-Type':'application/json'})
        response=con.getresponse();data=json.loads(response.read().decode('utf8'))
        if data.get('error'):raise TenyError(data['error']['code'],data['error'].get('message',''),data['error'].get('detail'))
        return data.get('result')
    finally:con.close()

class GatewayRuntime(object):
    def __init__(self,profile,token,snapshot_root):
        self.profile,self.token,self.snapshot_root=profile,token,snapshot_root
        self.config=load_json(os.path.join(profile,'network.json'),{})
        ca_root=os.path.join(snapshot_root,'resources/network')
        self.network=NetworkPort(self.config,[os.path.join(ca_root,n) for n in ('mozilla-cacert.pem','russian-trusted-root.pem')])
        self.media,self.artifacts={},{}
        self.lock=threading.RLock()
        self.plan=load_json(os.path.join(profile,'repository-plan.json'),{'artifacts':{},'indexes':{}})
        self.artifacts=dict(self.plan.get('artifacts',{}))
        self.artifact_locks={}
        from .transfers import TransferPool
        self.transfers=TransferPool(self.network,os.path.join(profile,'incoming','transfers'))

    def obtain(self,url,destination,repository=False):
        if urlsplit(url).scheme=='file':
            from .compat import unquote,replace
            require(repository and any(item.get('url')==url for item in self.artifacts.values()),'repository.not_owned')
            path=unquote(urlsplit(url).path);require(path.endswith(('.zip','.zip.sha256')),'repository.invalid_source')
            makedirs(os.path.dirname(destination))
            with open(path,'rb') as source:
                with open(destination+'.partial','wb') as target:shutil.copyfileobj(source,target)
            replace(destination+'.partial',destination)
        else:self.network.download(url,destination)
        return destination

    def _token(self,value):return hmac.compare_digest(value.encode('utf8'),self.token.encode('utf8'))

    def dispatch(self,method,params):
        if method=='health':
            from .identity import key
            home=self.config.get('home_base','') if self.config.get('network_mode')=='home' else ''
            return {'protocol':1,'warm':True,'snapshot_root':self.snapshot_root,'live_audio':True,'scope_id':key('scope1','catalog','home',home) if home else 'public'}
        if method=='configure':
            self.transfers.cancel_all()
            with self.lock:live=[item.get('_cancel') for item in self.media.values() if item.get('_cancel')]
            for token in live:token.cancel()
            with self.lock:self.config=dict(params);save_private(os.path.join(self.profile,'network.json'),self.config);self.network.configure(self.config)
            return True
        if method=='transfer.start':
            from .identity import key
            home=self.config.get('home_base','') if self.config.get('network_mode')=='home' else ''
            scope=key('scope1','catalog','home',home) if home else 'public'
            with self.lock:
                require(params.get('scope_id')==scope,'transport.scope_changed')
                return self.transfers.start(params)
        if method=='transfer.status':return self.transfers.status(params['job_id'])
        if method=='transfer.cancel':return self.transfers.cancel(params['job_id'])
        if method=='transfer.discard':return self.transfers.discard(params['job_id'])
        if method=='register_media':
            opaque=uuid.uuid4().hex
            item=dict(params)
            if item.get('live'):
                from .transfers import Token
                from .live_transport import LiveRelay
                require(urlsplit(item.get('url','')).scheme in ('http','https'),'transport.scheme');item['_cancel']=Token()
                item['_relay']=LiveRelay(self.network,item,'/media/'+self.token+'/'+str(params.get('epoch',0))+'/'+opaque+'/hls/')
            with self.lock:self.media[opaque]=item
            return {'id':opaque,'path':'/media/'+self.token+'/'+str(params.get('epoch',0))+'/'+opaque+'/'+params.get('filename','stream.bin')}
        if method=='release_media':
            with self.lock:item=self.media.pop(params['id'],None)
            if item and item.get('_cancel'):item['_cancel'].cancel()
            return True
        if method=='media_state':
            with self.lock:item=self.media.get(params['id'])
            require(item is not None,'playback.asset_missing')
            return {'title':getattr(item.get('_reader'),'title','')}
        if method=='cancel_epoch':
            with self.lock:
                removed=[v for v in self.media.values() if v.get('epoch')==params['epoch']]
                self.media={k:v for k,v in self.media.items() if v.get('epoch')!=params['epoch']}
            for item in removed:
                if item.get('_cancel'):item['_cancel'].cancel()
            return True
        if method=='fetch_json':
            status,headers,value=self.network.json(params['url'],params.get('headers'))
            return {'status':status,'headers':headers,'value':value}
        if method=='fetch_bytes':
            url=params['url']
            if url.startswith('file:'):
                from .compat import unquote
                require(params.get('purpose')=='repository-index','transport.scheme')
                path=unquote(urlsplit(url).path);require(os.path.basename(path)=='addons.xml','repository.invalid_source')
                with open(path,'rb') as stream:data=stream.read()
                return {'status':200,'headers':{},'data':base64.b64encode(data).decode('ascii')}
            response=self.network.request(url,headers=params.get('headers'),byte_range=params.get('range'))
            try:return {'status':response.status,'headers':response.headers,'data':base64.b64encode(response.read()).decode('ascii')}
            finally:response.close()
        if method=='download':
            # Destination must be the managed profile; the caller chooses only an opaque job ID.
            job_id=params.get('job_id',uuid.uuid4().hex)
            require(re.match(r'^[a-zA-Z0-9_-]+$',job_id),'job.invalid_id')
            destination=os.path.join(self.profile,'incoming',job_id)
            self.obtain(params['url'],destination,params.get('purpose')=='repository')
            return {'path':destination,'size':os.path.getsize(destination)}
        if method=='repository_plan':
            plan=dict(params)
            for artifact in plan.get('artifacts',{}).values():
                if artifact.get('path'):require(os.path.realpath(artifact['path']).startswith(os.path.realpath(self.profile)+os.sep),'repository.not_owned')
            save_private(os.path.join(self.profile,'repository-plan.json'),plan)
            with self.lock:self.plan=plan;self.artifacts=dict(plan.get('artifacts',{}))
            return True
        if method=='repository_plan_line':
            line=params['line'];require(line in ('legacy','modern'),'repository.invalid_line')
            with self.lock:
                require(all(k.startswith(line+'/') for k in params['artifacts']),'repository.invalid_line')
                for artifact in params['artifacts'].values():
                    if artifact.get('path'):require(os.path.realpath(artifact['path']).startswith(os.path.realpath(self.profile)+os.sep),'repository.not_owned')
                artifacts={k:v for k,v in self.artifacts.items() if not k.startswith(line+'/')}
                artifacts.update(params['artifacts'])
                self.plan={'artifacts':artifacts};self.artifacts=artifacts
                save_private(os.path.join(self.profile,'repository-plan.json'),self.plan)
            return True
        endpoint=load_json(os.path.join(self.profile,'domain.json'))
        require(endpoint,'service.unavailable')
        return local_rpc(endpoint,method,params)

    def handle(self,handler):
        try:
            host=handler.headers.get('Host','').split(':')[0]
            require(host in ('127.0.0.1','localhost'),'transport.invalid_local_host')
            path=handler.path.split('?',1)[0]
            if handler.command=='POST':
                require(path.startswith('/rpc/') and self._token(path[len('/rpc/'):]),'transport.local_auth')
                count=int(handler.headers.get('Content-Length','0'));require(0<count<=1024*1024,'transport.invalid_rpc')
                payload=json.loads(handler.rfile.read(count).decode('utf8'))
                result=self.dispatch(payload['method'],payload.get('params',{}))
                return self._json(handler,200,{'result':result})
            if path=='/health':return self._json(handler,200,{'protocol':1,'warm':True})
            if path.startswith('/repository/'):
                relative=path[len('/repository/'):]
                with self.lock:artifact=self.artifacts.get(relative)
                require(artifact is not None,'repository.artifact_missing')
                if artifact.get('path') and os.path.isfile(artifact['path']):return self._file(handler,artifact['path'])
                if 'data' in artifact:return self._bytes(handler,artifact['data'].encode('utf8'),artifact.get('mime','application/xml'))
                require(artifact.get('url'),'repository.artifact_missing')
                target=os.path.join(self.profile,'updates','gateway',hashlib.sha256(artifact['url'].encode('utf8')).hexdigest()+'.zip')
                with self.lock:lock=self.artifact_locks.setdefault(artifact['url'],threading.Lock())
                with lock:
                    if not os.path.isfile(target):self.obtain(artifact['url'],target,True)
                    with self.lock:
                        artifact['path']=target;save_private(os.path.join(self.profile,'repository-plan.json'),self.plan)
                return self._file(handler,target,artifact.get('mime'))
            match=re.match(r'^/media/([^/]+)/(\d+)/([^/]+)/',path)
            require(match and self._token(match.group(1)),'transport.local_auth')
            with self.lock:item=self.media.get(match.group(3))
            require(item and int(item.get('epoch',0))==int(match.group(2)),'playback.stale_epoch')
            if item.get('files'):
                from .compat import unquote
                name=unquote(path[match.end():]);source=item['files'].get(name)
                require(source is not None,'playback.asset_missing')
                mime='application/vnd.apple.mpegurl' if name.endswith('.m3u8') else None
                return self._file(handler,source,mime)
            if item.get('path'):return self._file(handler,item['path'],item.get('mime'))
            if item.get('domain_path'):
                endpoint=load_json(os.path.join(self.profile,'domain.json'));require(endpoint,'service.unavailable')
                con=http_client.HTTPConnection('127.0.0.1',endpoint['port'],timeout=30)
                con.request(handler.command,'/stream/'+endpoint['token']+'/'+item['domain_path'])
                response=con.getresponse()
                return self._relay(handler,response,con)
            if item.get('live'):
                suffix=path[match.end():];key=suffix.split('/')[1] if suffix.startswith('hls/') else 'root'
                return item['_relay'].serve(handler,key)
            request_headers={}
            if handler.headers.get('Range'):request_headers['Range']=handler.headers['Range']
            response=self.network.request(item['url'],method=handler.command,headers=request_headers)
            return self._relay(handler,response.body,response.connection)
        except TenyError as error:
            return self._json(handler,404 if error.code.endswith(('missing','stale_epoch')) else 503,{'error':error.as_dict()})
        except (IOError,OSError,ValueError) as error:
            return self._json(handler,503,{'error':{'code':'transport.gateway','message':text(error)}})

    def _json(self,handler,status,data):
        return self._bytes(handler,json_bytes(data),'application/json',status)

    def _bytes(self,handler,data,mime,status=200):
        handler.send_response(status);handler.send_header('Content-Type',mime);handler.send_header('Content-Length',str(len(data)));handler.end_headers()
        if handler.command!='HEAD':handler.wfile.write(data)

    def _file(self,handler,path,mime=None):
        return serve_file(handler,path,mime)

    def _relay(self,handler,response,connection):
        try:
            handler.send_response(response.status)
            for name,value in response.getheaders():
                if name.lower() in ('content-type','content-length','content-range','accept-ranges','etag','last-modified'):
                    handler.send_header(name,value)
            handler.end_headers()
            if handler.command!='HEAD':
                while True:
                    block=response.read(128*1024)
                    if not block:break
                    handler.wfile.write(block)
        finally:response.close();connection.close()

def snapshot_runtime(module_root,profile,version):
    destination=os.path.join(profile,'code-libraries',version)
    marker=os.path.join(destination,'snapshot.json')
    if os.path.isfile(marker):return destination
    staging=destination+'.'+uuid.uuid4().hex+'.pending';makedirs(staging)
    try:
        for name in ('lib',):
            source=os.path.join(module_root,name)
            if os.path.isdir(source):shutil.copytree(source,os.path.join(staging,name),ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        source=os.path.join(module_root,'resources/network')
        if os.path.isdir(source):shutil.copytree(source,os.path.join(staging,'resources/network'))
        atomic_write(os.path.join(staging,'snapshot.json'),json_bytes({'schema':1,'version':version,'source':'installed-kodi-module'}))
        makedirs(os.path.dirname(destination));os.rename(staging,destination)
    finally:
        if os.path.isdir(staging):shutil.rmtree(staging)
    return destination

def serve_file(handler,path,mime=None):
    remote='://' in path
    if remote:
        import xbmcvfs
        size=xbmcvfs.Stat(path).st_size()
    else:size=os.path.getsize(path)
    start,end=0,size-1
    request=handler.headers.get('Range');status=200
    if request:
        match=re.match(r'^bytes=(\d*)-(\d*)$',request)
        valid=match and (match.group(1) or match.group(2)) and size>0
        if valid:
            if not match.group(1):
                suffix=int(match.group(2));valid=suffix>0;start=max(0,size-suffix)
            else:
                start=int(match.group(1));end=min(end,int(match.group(2))) if match.group(2) else end
                valid=start<size and end>=start
        if not valid:
            handler.send_response(416);handler.send_header('Content-Range','bytes */'+str(size));handler.send_header('Content-Length','0');handler.end_headers();return
        status=206
    handler.send_response(status);handler.send_header('Content-Type',mime or 'application/octet-stream')
    handler.send_header('Content-Length',str(max(0,end-start+1)));handler.send_header('Accept-Ranges','bytes')
    if status==206:handler.send_header('Content-Range','bytes %d-%d/%d'%(start,end,size))
    handler.end_headers()
    if handler.command=='HEAD':return
    if remote:
        from .compat import open_vfs
        stream=open_vfs(path)
    else:stream=open(path,'rb')
    try:
        stream.seek(start);remaining=end-start+1
        while remaining>0:
            data=stream.read(min(128*1024,remaining))
            if not data:break
            try:handler.wfile.write(data)
            except (IOError,OSError):return
            remaining-=len(data)
    finally:stream.close()
