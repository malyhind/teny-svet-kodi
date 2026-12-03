# -*- coding: utf-8 -*-
# Intentionally independent of xbmc.python version magic dependency.
from __future__ import absolute_import, division, unicode_literals
import json
import os
import sys
import threading
import uuid
import hashlib
import importlib
import types
import xbmc
import xbmcaddon
import xbmcvfs
try:
    from http.server import BaseHTTPRequestHandler,HTTPServer
    from socketserver import ThreadingMixIn
except ImportError:
    from BaseHTTPServer import BaseHTTPRequestHandler,HTTPServer
    from SocketServer import ThreadingMixIn

def translate(value):
    result=(getattr(xbmcvfs,'translatePath',None) or xbmc.translatePath)(value)
    return result.decode('utf8') if isinstance(result,bytes) else result

def load(path):
    try:
        with open(path,'rb') as stream:return json.loads(stream.read().decode('utf8'))
    except (IOError,ValueError):return None

def write(path,data):
    temporary=path+'.'+uuid.uuid4().hex+'.pending'
    with open(temporary,'wb') as stream:stream.write(json.dumps(data).encode('utf8'));stream.flush();os.fsync(stream.fileno())
    if hasattr(os,'replace'):os.replace(temporary,path)
    elif os.name=='nt':
        import ctypes
        if not ctypes.windll.kernel32.MoveFileExW(temporary,path,0x1|0x8):raise OSError('MoveFileExW')
    else:os.rename(temporary,path)
    try:os.chmod(path,0o600)
    except OSError:pass

def runtime(profile,token,root,previous=None):
    """Load only a copied manager-installed module, under a version-specific name."""
    name='teny_runtime_'+hashlib.sha256(root.encode('utf8')).hexdigest()[:24]
    if name not in sys.modules:
        package=types.ModuleType(name);package.__path__=[os.path.join(root,'lib','teny')];package.__package__=name
        sys.modules[name]=package
    implementation=importlib.import_module(name+'.gateway')
    candidate=implementation.GatewayRuntime(profile,token,root)
    if previous:
        with previous.lock:candidate.media=dict(previous.media)
    return candidate

def main():
    profile=translate('special://profile/addon_data/script.teny.svet')
    if not os.path.isdir(profile):os.makedirs(profile)
    filename=os.path.join(profile,'gateway.json')
    state=load(filename) or {'schema':1,'token':uuid.uuid4().hex+uuid.uuid4().hex,'port':0}
    monitor=xbmc.Monitor()
    class Server(ThreadingMixIn,HTTPServer):
        daemon_threads=True
        allow_reuse_address=True
    class Handler(BaseHTTPRequestHandler):
        runtime=None
        retired=[]
        def log_message(self,*args):pass
        def result(self,status,data):
            body=json.dumps(data).encode('utf8');self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers()
            if self.command!='HEAD':self.wfile.write(body)
        def do_HEAD(self):self.do_GET()
        def do_GET(self):
            if self.path=='/health':return self.result(200,{'protocol':1,'warm':self.runtime is not None})
            if self.runtime is not None:return self.runtime.handle(self)
            return self.result(503,{'error':{'code':'service.bootstrap_cold'}})
        def do_POST(self):
            if self.path=='/adopt/'+state['token']:
                try:
                    length=int(self.headers.get('Content-Length','0'))
                    if not 0<length<65536:raise ValueError('Invalid length')
                    data=json.loads(self.rfile.read(length).decode('utf8'))
                    root=os.path.realpath(data['snapshot_root']);allowed=os.path.realpath(os.path.join(profile,'code-libraries'))+os.sep
                    if not root.startswith(allowed) or not load(os.path.join(root,'snapshot.json')):raise ValueError('Invalid installed snapshot')
                    candidate=runtime(profile,state['token'],root,self.runtime)
                    if self.runtime is not None:Handler.retired.append(self.runtime)
                    Handler.runtime=candidate
                    write(os.path.join(profile,'gateway-snapshot.json'),{'snapshot_root':root})
                    return self.result(200,{'result':{'warm':True,'protocol':1}})
                except Exception:return self.result(503,{'error':{'code':'service.adoption_failed'}})
            if self.runtime is not None:return self.runtime.handle(self)
            return self.result(503,{'error':{'code':'service.bootstrap_cold'}})
    saved=load(os.path.join(profile,'gateway-snapshot.json'))
    if saved and os.path.isfile(os.path.join(saved['snapshot_root'],'snapshot.json')):
        Handler.runtime=runtime(profile,state['token'],saved['snapshot_root'])
    try:server=Server(('127.0.0.1',state['port']),Handler)
    except OSError:
        xbmc.log('Teny gateway: saved loopback port is busy; keeping repository paused',xbmc.LOGERROR);return
    state['port']=server.server_address[1];write(filename,state)
    worker=threading.Thread(target=server.serve_forever);worker.daemon=True;worker.start()
    try:
        while not monitor.waitForAbort(0.5):pass
    finally:
        server.shutdown();server.server_close();worker.join(2)
        for owner in Handler.retired+[Handler.runtime]:
            pool=getattr(owner,'transfers',None)
            if pool:pool.close()

if __name__=='__main__':main()
