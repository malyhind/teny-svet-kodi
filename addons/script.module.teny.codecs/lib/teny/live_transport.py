"""Gateway-only live HTTP/ICY and HLS URI mediation (RFC8216)."""
from __future__ import absolute_import, division, unicode_literals
import hashlib, re, threading
from .compat import urljoin, urlsplit, http_client
from .errors import require, TenyError
from .network import IcyReader

class Prefix(object):
    def __init__(self,response,data):self.response,self.data,self.headers=response,data,response.headers
    def read(self,count):
        if self.data:
            result=self.data[:count];self.data=self.data[count:];return result
        return self.response.read(count)

class LiveRelay(object):
    def __init__(self,network,item,base):
        self.network,self.item,self.base=network,item,base;self.lock=threading.RLock()
        self.routes={'root':item['url']};self.references={}
    def route(self,url):
        require(urlsplit(url).scheme in ('http','https') and not urlsplit(url).username and not urlsplit(url).password,'transport.scheme')
        key=hashlib.sha256(url.encode('utf8')).hexdigest();self.routes[key]=url
        suffix=urlsplit(url).path.rsplit('/',1)[-1].rsplit('.',1)[-1].lower()
        suffix=suffix if re.match(r'^[a-z0-9]{1,8}$',suffix) else 'bin'
        return key,self.base+key+'/asset.'+suffix
    def rewrite(self,key,url,data):
        text=data.decode('utf-8-sig');refs=set();output=[]
        with self.lock:
            def mapped(value):
                child,path=self.route(urljoin(url,value));refs.add(child);return path
            for line in text.splitlines():
                if line and not line.startswith('#'):line=mapped(line.strip())
                elif line.startswith('#'):line=re.sub(r'URI="([^"\r\n]+)"',lambda m:'URI="'+mapped(m.group(1))+'"',line)
                output.append(line)
            previous=self.references.get(key,(set(),set()))[0];self.references[key]=(refs,previous)
            # Keep the current and previous sliding windows, not the whole broadcast.
            needed=set(['root']);todo=['root']
            while todo:
                parent=todo.pop()
                for child in set().union(*self.references.get(parent,(set(),set()))):
                    if child not in needed:needed.add(child);todo.append(child)
            self.routes={k:v for k,v in self.routes.items() if k in needed}
            self.references={k:v for k,v in self.references.items() if k in needed}
        return ('\n'.join(output)+'\n').encode('utf8')
    def serve(self,handler,key='root'):
        token=self.item['_cancel'];response=None;sent=False
        with self.lock:url=self.routes.get(key)
        require(url is not None,'playback.asset_missing')
        try:
            for redirect in range(11):
                headers=dict(self.item.get('headers') or {})
                if not self.item.get('video'):headers['Icy-MetaData']='1'
                if handler.headers.get('Range'):headers['Range']=handler.headers['Range']
                response=self.network.request(url,headers=headers,cancel=token)
                if response.status==416 and self.item.get('video'):
                    handler.send_response(416)
                    if response.headers.get('content-range'):handler.send_header('Content-Range',response.headers['content-range'])
                    handler.send_header('Content-Length','0');handler.end_headers();sent=True;return
                require(response.status in (200,206),'transport.http',status=response.status)
                if getattr(self.network,'settings',{}).get('network_mode')!='home':url=response.url
                with self.lock:self.routes[key]=url
                closer=response.interrupt;token.bind(closer)
                prefix=response.read(4096);stripped=prefix.lstrip(b'\xef\xbb\xbf \r\n')
                is_m3u=stripped.startswith(b'#EXTM3U');is_pls=stripped.lower().startswith(b'[playlist]')
                if is_m3u or is_pls:
                    data=prefix+response.read();token.unbind(closer);response.close();response=None
                    if b'#EXT-X-' in data:
                        payload=self.rewrite(key,url,data);handler.send_response(200);handler.send_header('Content-Type','application/vnd.apple.mpegurl');handler.send_header('Content-Length',str(len(payload)));handler.end_headers();sent=True
                        if handler.command!='HEAD':handler.wfile.write(payload)
                        return
                    text=data.decode('utf-8-sig');candidates=[]
                    for line in text.splitlines():
                        if is_pls:
                            match=re.match(r'(?i)^File\d+=(.+)$',line.strip())
                            if match:candidates.append(match.group(1))
                        elif line.strip() and not line.startswith('#'):candidates.append(line.strip())
                    require(candidates and redirect<10,'audio.radio_playlist')
                    url=urljoin(url,candidates[0]);require(urlsplit(url).scheme in ('http','https'),'transport.scheme')
                    with self.lock:self.routes[key]=url
                    continue
                reader=IcyReader(Prefix(response,prefix));self.item['_reader']=reader
                handler.send_response(response.status)
                for name in ('content-type','content-range','accept-ranges'):
                    if name in response.headers:handler.send_header(name,response.headers[name])
                if response.headers.get('content-length') and not reader.interval:handler.send_header('Content-Length',response.headers['content-length'])
                handler.send_header('Connection','close');handler.end_headers();sent=True
                if handler.command!='HEAD':
                    while not token():
                        block=reader.read(4096)
                        if not block:break
                        handler.wfile.write(block)
                return
        except (TenyError,IOError,OSError,http_client.HTTPException) as error:
            if token():return
            if not sent:raise
            self.item['_error']=error.as_dict() if isinstance(error,TenyError) else {'code':'transport.network'}
        finally:
            if response:
                token.unbind(response.interrupt);response.close()
