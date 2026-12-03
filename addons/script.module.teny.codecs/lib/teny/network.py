from __future__ import absolute_import, division, unicode_literals
import base64
import json
import os
import re
import socket
import ssl
import struct
import threading
from .compat import http_client, urlsplit, urljoin, utf8, text, json_bytes, atomic_write
from .errors import TenyError, require

def origin(url):
    parsed=urlsplit(url)
    return (parsed.scheme.lower(),(parsed.hostname or '').lower(),parsed.port or (443 if parsed.scheme=='https' else 80))

def basic(username,password):
    return 'Basic '+base64.b64encode(utf8(username+':'+password)).decode('ascii')

def redacted_url(url):
    p=urlsplit(url);host=p.hostname or ''
    if p.port:host+=':'+str(p.port)
    return p.scheme+'://'+host+p.path

def receive_exact(sock,count):
    values=[];received=0
    while received<count:
        part=sock.recv(count-received)
        if not part:raise TenyError('transport.proxy_closed')
        received+=len(part);values.append(part)
    return b''.join(values)

class StatusLine(object):
    """Normalize the SHOUTcast HTTP200 alias, then use the stdlib parser."""
    def __init__(self,stream):self.stream=stream;self.first=True
    def readline(self,*args):
        line=self.stream.readline(*args)
        if self.first:
            self.first=False
            if line.startswith(b'ICY '):line=b'HTTP/1.0 '+line[4:]
        return line
    def __getattr__(self,name):return getattr(self.stream,name)

class IcyResponse(http_client.HTTPResponse):
    def __init__(self,*args,**kwargs):
        http_client.HTTPResponse.__init__(self,*args,**kwargs);self.fp=StatusLine(self.fp)

class Response(object):
    def __init__(self,status,headers,body,connection,url,socket_handle=None,cleanup=None):
        self.status,self.headers,self.body,self.connection,self.url=status,dict((k.lower(),v) for k,v in headers),body,connection,url
        self.socket=socket_handle
        self.received=0
        self.cleanup=cleanup;self.closed=False
    def read(self,size=None):
        value=self.body.read() if size is None else self.body.read(size)
        self.received+=len(value)
        return value
    def close(self):
        if self.closed:return
        self.closed=True
        try:self.body.close()
        finally:
            try:self.connection.close()
            finally:
                if self.cleanup:self.cleanup()
    def interrupt(self):
        # HTTP/1.0 may detach connection.sock while its response body is still open.
        sock=self.socket or getattr(self.connection,'sock',None)
        if sock is not None:
            try:sock.shutdown(2)
            except (IOError,OSError):pass
            try:sock.close()
            except (IOError,OSError):pass
        # The reader owns HTTPResponse.close(). Closing fp concurrently with
        # HTTPResponse.read() races its internal EOF/_close_conn transition.
    def chunks(self,cancel=None):
        try:
            while True:
                if cancel and cancel():raise TenyError('job.cancelled')
                part=self.read(128*1024)
                if not part:break
                yield part
            expected=self.headers.get('content-length')
            if expected is not None:require(self.received==int(expected),'transport.truncated')
        except http_client.IncompleteRead:
            raise TenyError('transport.truncated')
        finally:self.close()

class IcyReader(object):
    """Strip bounded ICY metadata without confusing a short read with EOF."""
    def __init__(self,response):
        self.response=response;self.interval=int(response.headers.get('icy-metaint','0'));self.remaining=self.interval;self.title=''
        require(self.interval>=0,'audio.icy_metadata')
    def _exact(self,count):
        chunks=[]
        while count:
            data=self.response.read(count);require(data,'transport.truncated');chunks.append(data);count-=len(data)
        return b''.join(chunks)
    def read(self,count):
        if not self.interval:return self.response.read(min(count,4096))
        if self.remaining==0:
            header=self.response.read(1)
            if not header:return b''
            length=bytearray(header)[0]*16
            if length:
                metadata=self._exact(length).rstrip(b'\0').decode('utf8','replace')
                title=re.search(r"(?:^|;)StreamTitle='(.*?)';",metadata)
                if title:self.title=title.group(1)
            self.remaining=self.interval
        data=self.response.read(min(count,self.remaining,4096));self.remaining-=len(data);return data

class NetworkPort(object):
    """The sole external byte transport. Instantiated by gateway, never Player."""
    def __init__(self,settings=None,ca_files=None):
        self.settings=dict(settings or {})
        self.ca_files=list(ca_files or [])
        self.lock=threading.RLock()
        self.generation=0

    def configure(self,settings):
        with self.lock:self.settings=dict(settings);self.generation+=1

    def map_home(self,url,settings):
        base=settings.get('home_base','').rstrip('/')
        require(base and urlsplit(base).scheme in ('http','https'),'transport.home_missing')
        if origin(url)==origin(base) and urlsplit(url).path.startswith(urlsplit(base).path.rstrip('/')+'/api/v1/'):
            return url
        parsed=urlsplit(url);public=settings.get('public_base','https://tenireel.ru')
        allowed=('/catalog/','/covers/','/films/','/theatre/','/film-voices/','/downloads/','/updates/')
        if origin(url)==origin(public) and parsed.path.startswith(allowed):
            return base+'/api/v1'+parsed.path+('?' + parsed.query if parsed.query else '')
        encoded=base64.urlsafe_b64encode(utf8(url)).decode('ascii').rstrip('=')
        return base+'/api/v1/upstream/'+encoded

    def request(self,url,method='GET',headers=None,byte_range=None,cancel=None):
        with self.lock:settings=dict(self.settings);generation=self.generation
        require(settings.get('online',True),'transport.offline')
        require(method in ('GET','HEAD'),'transport.method')
        require(urlsplit(url).scheme in ('http','https'),'transport.scheme')
        require(not urlsplit(url).username and not urlsplit(url).password,'transport.url_credentials')
        input_origin=origin(url)
        url=self.map_home(url,settings) if settings.get('network_mode')=='home' else url
        private_headers=dict(headers or {})
        # Caller origin credentials never cross a mirror/home boundary.
        if origin(url)!=input_origin:private_headers={k:v for k,v in private_headers.items() if k.lower() not in ('authorization','cookie','proxy-authorization')}
        if settings.get('home_bearer') and settings.get('network_mode')=='home' and origin(url)==origin(settings['home_base']):
            private_headers['Authorization']='Bearer '+settings['home_bearer']
        if byte_range:
            start,end=byte_range;require(start>=0 and (end is None or end>=start),'transport.invalid_range')
            private_headers['Range']='bytes=%d-%s' % (start,'' if end is None else end)
        private_headers.setdefault('User-Agent','TenySvetKodi/0.1')
        private_headers.setdefault('Accept-Encoding','identity')
        for redirect in range(11):
            if cancel and cancel():raise TenyError('job.cancelled')
            require(generation==self.generation,'transport.scope_changed')
            response=self._once(url,method,private_headers,settings,cancel)
            if response.status in (301,302,303,307,308):
                location=response.headers.get('location');response.close()
                require(location and redirect<10,'transport.redirect_loop')
                new=urljoin(url,location);require(urlsplit(new).scheme in ('http','https'),'transport.redirect_scheme')
                if origin(new)!=origin(url):private_headers={k:v for k,v in private_headers.items() if k.lower() not in ('authorization','cookie','proxy-authorization')}
                # Home data cannot redirect to an origin outside its scope.
                if settings.get('network_mode')=='home':require(origin(new)==origin(settings['home_base']),'transport.home_redirect')
                url=new;continue
            if response.status==206:
                content_range=re.match(r'^bytes (\d+)-(\d+)/(\d+|\*)$',response.headers.get('content-range',''))
                try:
                    require(content_range is not None,'transport.invalid_content_range')
                    start,end=int(content_range.group(1)),int(content_range.group(2))
                    require(end>=start and (not byte_range or start==byte_range[0]),'transport.invalid_content_range')
                    if byte_range and byte_range[1] is not None:require(end<=byte_range[1],'transport.invalid_content_range')
                except BaseException:response.close();raise
            return response
        raise TenyError('transport.redirect_loop')

    def _context(self):
        context=ssl.create_default_context()
        for path in self.ca_files:
            if os.path.isfile(path):context.load_verify_locations(cafile=path)
        context.verify_mode=ssl.CERT_REQUIRED
        context.check_hostname=True
        return context

    def _socket(self,host,port,settings):
        mode=settings.get('network_mode','direct')
        timeout=float(settings.get('connect_timeout',15))
        if mode not in ('http-proxy','socks5'):return socket.create_connection((host,port),timeout)
        proxy=settings.get('proxy',{})
        require(proxy.get('host') and proxy.get('port'),'transport.proxy_missing')
        sock=socket.create_connection((proxy['host'],int(proxy['port'])),timeout)
        try:
            if mode=='socks5':
                user,password=proxy.get('username',''),proxy.get('password','')
                sock.sendall(b'\x05\x02\x00\x02' if user else b'\x05\x01\x00')
                response=bytearray(receive_exact(sock,2));require(response[0]==5 and response[1] in (0,2),'transport.proxy_auth')
                if response[1]==2:
                    u,p=utf8(user),utf8(password);require(len(u)<=255 and len(p)<=255,'transport.proxy_auth')
                    sock.sendall(b'\x01'+struct.pack('B',len(u))+u+struct.pack('B',len(p))+p)
                    require(receive_exact(sock,2)==b'\x01\x00','transport.proxy_auth')
                domain=host.encode('idna');require(len(domain)<=255,'transport.invalid_host')
                sock.sendall(b'\x05\x01\x00\x03'+struct.pack('B',len(domain))+domain+struct.pack('>H',port))
                reply=bytearray(receive_exact(sock,4));require(reply[0]==5 and reply[1]==0,'transport.proxy_connect')
                address_size=4 if reply[3]==1 else 16 if reply[3]==4 else bytearray(receive_exact(sock,1))[0] if reply[3]==3 else 0
                require(address_size>0,'transport.proxy_response');receive_exact(sock,address_size+2)
            return sock
        except BaseException:sock.close();raise

    def _once(self,url,method,headers,settings,cancel=None):
        p=urlsplit(url);host=p.hostname;port=p.port or (443 if p.scheme=='https' else 80)
        require(host,'transport.invalid_host')
        sock=None;connection=None;cleanup=None
        try:
            sock=self._socket(host,port,settings)
            proxy=settings.get('proxy',{})
            if p.scheme=='https' and settings.get('network_mode')=='http-proxy':
                authority=host+':'+str(port)
                connect='CONNECT '+authority+' HTTP/1.1\r\nHost: '+authority+'\r\n'
                if proxy.get('username'):connect+='Proxy-Authorization: '+basic(proxy['username'],proxy.get('password',''))+'\r\n'
                sock.sendall(utf8(connect+'\r\n'))
                response=http_client.HTTPResponse(sock,method='CONNECT');response.begin()
                require(response.status==200,'transport.proxy_connect',status=response.status)
                response.close()
            if p.scheme=='https':sock=self._context().wrap_socket(sock,server_hostname=host.encode('idna').decode('ascii'))
            sock.settimeout(float(settings.get('idle_timeout',25)))
            connection=http_client.HTTPConnection(host,port,timeout=float(settings.get('idle_timeout',25)))
            connection.response_class=IcyResponse
            connection.sock=sock
            target=p.path or '/'
            if p.query:target+='?'+p.query
            request_headers=dict(headers)
            if p.scheme=='http' and settings.get('network_mode')=='http-proxy':
                target=url
                if proxy.get('username'):request_headers['Proxy-Authorization']=basic(proxy['username'],proxy.get('password',''))
            if cancel and hasattr(cancel,'bind'):
                def interrupt():
                    try:sock.shutdown(2)
                    except (IOError,OSError):pass
                    sock.close()
                cancel.bind(interrupt)
                if hasattr(cancel,'unbind'):cleanup=lambda:cancel.unbind(interrupt)
            if cancel and cancel():raise TenyError('job.cancelled')
            connection.request(method,target,headers=request_headers)
            result=connection.getresponse()
            return Response(result.status,result.getheaders(),result,connection,url,sock,cleanup)
        except (socket.error,ssl.SSLError,http_client.HTTPException) as error:
            if cleanup:cleanup()
            if connection:connection.close()
            elif sock:sock.close()
            raise TenyError('transport.tls' if isinstance(error,ssl.SSLError) else 'transport.network',text(error))
        except BaseException:
            if cleanup:cleanup()
            if connection:connection.close()
            elif sock:sock.close()
            raise

    def json(self,url,headers=None):
        result=self.request(url,headers=headers)
        try:
            require(result.status in (200,304),'transport.http',status=result.status)
            return result.status,result.headers,json.loads(result.read().decode('utf-8')) if result.status==200 else None
        finally:result.close()

    def download(self,url,destination,cancel=None,progress=None):
        from .compat import replace, makedirs
        partial=destination+'.partial';offset=os.path.getsize(partial) if os.path.isfile(partial) else 0
        response=self.request(url,byte_range=(offset,None) if offset else None,cancel=cancel)
        if response.status==416:
            size=re.match(r'^bytes \*/(\d+)$',response.headers.get('content-range',''))
            response.close()
            if size and int(size.group(1))==offset:
                replace(partial,destination);return destination
            require(offset>0,'transport.invalid_content_range')
            if os.path.exists(partial):os.unlink(partial)
            return self.download(url,destination,cancel,progress)
        if response.status not in (200,206):
            status=response.status;response.close();raise TenyError('transport.http',detail={'status':status})
        if response.status==200:offset=0
        makedirs(os.path.dirname(os.path.abspath(destination)))
        length=response.headers.get('content-length');total=offset+int(length) if length else None
        with open(partial,'ab' if offset else 'wb') as out:
            for part in response.chunks(cancel):
                out.write(part);offset+=len(part)
                if progress:progress(offset,total)
            out.flush();os.fsync(out.fileno())
        replace(partial,destination)
        return destination
