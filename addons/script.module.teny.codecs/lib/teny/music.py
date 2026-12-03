"""One selected background source, bounded PCM and short native Kodi sounds."""
from __future__ import absolute_import, division, unicode_literals
import array, bisect, collections, hashlib, json, math, os, re, shutil, threading, uuid
from .audio import RATE, Playlist, milliseconds
from .compat import http_client, json_bytes, makedirs, monotonic, open_vfs, replace, text, urlsplit
from .errors import TenyError, require
from .transfers import Token, Fetcher
from .pcm_store import little_bytes
from .sfx import FloatWaveOutput, LAYER_PERIOD_MS, LAYER_OVERLAP_MS

PERIOD = milliseconds(LAYER_PERIOD_MS)
OVERLAP = milliseconds(LAYER_OVERLAP_MS)
CAPACITY = RATE * 12
EXTENSIONS = ('.mp3','.wav','.m4a','.aac','.flac')

def transient(error):
    if isinstance(error,TenyError):
        if error.code in ('transport.http','audio.stream_http'):
            status=(error.detail or {}).get('status')
            return status in (408,425,429,500,502,503,504)
        return error.code in ('transport.network','transport.offline','transport.timeout','transport.disconnected','transport.truncated','transport.proxy_closed','audio.live_disconnected','audio.compressed_truncated')
    return isinstance(error,(IOError,OSError,http_client.IncompleteRead))

def selection(value):
    value = dict(value or {'mode':'package'})
    require(value.get('mode') in ('package','off','radio','stream','file','folder','rain'), 'audio.music_source')
    if value['mode'] in ('radio','stream'):
        parsed = urlsplit(value.get('url',''))
        require(parsed.scheme in ('http','https') and parsed.hostname and not parsed.username and not parsed.password, 'audio.stream_url')
    if value['mode'] in ('file','folder'):require(value.get('path'), 'audio.music_path')
    return value

class FrameRing(object):
    """Producer backpressure retains at most12s plus one decoder block."""
    def __init__(self, capacity=CAPACITY):
        self.capacity=capacity;self.head=0;self.end=0;self.blocks=collections.deque();self.error=None;self.eof=False;self.closed=False
        self.condition=threading.Condition();self.markers=collections.deque()
    def notify(self):(getattr(self.condition,'notify_all',None) or self.condition.notifyAll)()
    def put(self, values, metadata=None):
        require(len(values)%2==0,'audio.channels')
        offset=0
        while offset<len(values):
            block=array.array('f',values[offset:offset+8192]);frames=len(block)//2
            with self.condition:
                while not self.closed and self.end+frames>self.head+self.capacity:self.condition.wait(.1)
                if self.closed:raise TenyError('job.cancelled')
                self.blocks.append((self.end,block))
                if metadata:self.markers.append((self.end,dict(metadata,offset_ms=metadata.get('offset_ms',0)+offset*500./RATE)))
                self.end+=frames;self.notify()
            offset+=len(block)
    def advance(self, position):
        with self.condition:
            self.head=max(0,min(int(position),self.end));keep=max(0,self.head-OVERLAP)
            while self.blocks and self.blocks[0][0]+len(self.blocks[0][1])//2<=keep:self.blocks.popleft()
            while len(self.markers)>1 and self.markers[1][0]<=keep:self.markers.popleft()
            self.notify()
    def wait(self, until, cancel=None):
        with self.condition:
            while self.end<until and not self.eof and not self.closed and self.error is None:
                if cancel and cancel():raise TenyError('job.cancelled')
                self.condition.wait(.1)
            if self.closed or cancel and cancel():raise TenyError('job.cancelled')
            if self.error is not None:raise self.error
            return min(until,self.end)
    def read(self, start, count, cancel=None):
        end=self.wait(start+count,cancel);out=array.array('f')
        with self.condition:
            require(not self.blocks or start>=self.blocks[0][0],'audio.music_position_expired')
            for position,block in self.blocks:
                a=max(start,position);b=min(end,position+len(block)//2)
                if b>a:out.extend(block[(a-position)*2:(b-position)*2])
            require(len(out)==max(0,end-start)*2,'audio.music_position_expired')
        return out
    def finish(self,error=None):
        with self.condition:self.error=error;self.eof=True;self.notify()
    def close(self):
        with self.condition:self.closed=True;self.blocks.clear();self.notify()
    def state(self,position):
        with self.condition:
            result={}
            for start,value in self.markers:
                if start>position:break
                result=dict(value,offset_ms=value.get('offset_ms',0)+(position-start)*1000./RATE)
            result['buffered_ms']=max(0,self.end-position)*1000./RATE
            return result

class LocalInput(object):
    """Only localhost I/O here; the gateway owns the external response."""
    def __init__(self,endpoint,registered,token,byte_range=None):
        self.connection=http_client.HTTPConnection('127.0.0.1',endpoint['port'],timeout=30);self.response=None;self.socket=None;self.token=token
        self.url='http://127.0.0.1:'+str(endpoint['port'])+registered['path']
        self.remaining=None
        token.bind(self.interrupt)
        try:
            headers={'Range':'bytes=%d-%d'%tuple(byte_range)} if byte_range else {}
            self.connection.request('GET',registered['path'],headers=headers);self.socket=self.connection.sock;self.response=self.connection.getresponse()
            if self.response.status not in (200,206) and 'application/json' in getattr(self.response,'getheader',lambda *args:'')('Content-Type',''):
                try:problem=json.loads(self.response.read(65536).decode('utf8')).get('error')
                except (ValueError,TypeError,AttributeError):problem=None
                if isinstance(problem,dict) and isinstance(problem.get('code'),type(text(''))):
                    raise TenyError(problem['code'],problem.get('message'),problem.get('detail'))
            require(self.response.status in ((200,206) if byte_range else (200,)),'audio.stream_http',status=self.response.status)
            if byte_range:
                start,end=byte_range;require(0<=start<=end,'transport.invalid_range');self.remaining=end-start+1
                if self.response.status==206:
                    match=re.match(r'^bytes (\d+)-(\d+)/(\d+|\*)$',self.response.getheader('Content-Range',''))
                    require(match and int(match.group(1))==start and int(match.group(2))==end,'transport.invalid_content_range')
                else:
                    while start:
                        if token():raise TenyError('job.cancelled')
                        raw=self.response.read(min(start,4096));require(raw,'transport.truncated');start-=len(raw)
        except Exception:self.close();raise
    def read(self,count):
        if self.token():raise TenyError('job.cancelled')
        count=min(count,4096)
        if self.remaining is not None:
            if self.remaining==0:return b''
            count=min(count,self.remaining)
        raw=self.response.read(count)
        if self.remaining is not None:
            require(raw or not count,'transport.truncated');self.remaining-=len(raw)
        return raw
    def interrupt(self):
        sock=self.socket or getattr(self.connection,'sock',None)
        if sock:
            try:sock.shutdown(2)
            except (IOError,OSError):pass
            try:sock.close()
            except (IOError,OSError):pass
    def close(self):
        self.token.unbind(self.interrupt)
        if self.response:self.response.close()
        self.connection.close()
    def open_child(self,url,byte_range=None):
        parsed=urlsplit(url);base=urlsplit(self.url)
        require(parsed.scheme=='http' and parsed.hostname=='127.0.0.1' and parsed.port==base.port and not parsed.username and not parsed.password and not parsed.query and not parsed.fragment and parsed.path.startswith(base.path.rsplit('/',1)[0]+'/hls/'),'transport.local_auth')
        return LocalInput({'port':base.port},{'path':parsed.path},self.token,byte_range)

class Sources(object):
    def __init__(self, profile, assets, gateway, endpoint, formats):
        self.profile,self.assets,self.gateway,self.endpoint,self.formats=profile,assets,gateway,endpoint,formats
        self.registration=None
    def close(self):
        registered=self.registration;self.registration=None
        if registered:
            try:self.gateway('release_media',{'id':registered['id']})
            except (TenyError,IOError,OSError):pass
    def live(self, config, token):
        from .audio_decode import stream_blocks,decoder_api
        api=decoder_api()
        require(self.gateway('health',{}).get('live_audio'),'audio.gateway_upgrade_pending')
        attempts=0
        while not token():
            frames=0;source=iterator=None;registered=release=None
            try:
                registered=self.gateway('register_media',{'epoch':0,'live':True,'url':config['url'],'filename':'radio.audio'})
                def release(registration=registered):
                    try:self.gateway('release_media',{'id':registration['id']})
                    except (TenyError,IOError,OSError,http_client.HTTPException):pass
                token.bind(release)
                if token():return
                self.registration=registered;source=LocalInput(self.endpoint,registered,token)
                iterator=stream_blocks(source,token,api=api,loopback_url='http://127.0.0.1:'+str(self.endpoint['port'])+registered['path'])
                title=config.get('title') or config['mode'];last_title=0
                for block in iterator:
                    frames+=len(block)//2
                    if frames>=PERIOD:attempts=0
                    if frames-last_title>=RATE:
                        title=self.gateway('media_state',{'id':registered['id']}).get('title') or title;last_title=frames
                    yield block,{'title':title,'live':True,'offset_ms':0}
                if token():return
                raise TenyError('audio.live_disconnected')
            except (TenyError,IOError,OSError,http_client.HTTPException) as error:
                if token():return
                if not transient(error):raise
                attempts+=1
                if attempts>2:raise error
                token.event.wait(1.5)
            finally:
                if release:token.unbind(release)
                if iterator:iterator.close()
                if source:source.close()
                self.close()
    def files(self,config,token,saved=None):
        mode=config['mode'];path=config.get('path')
        if mode=='rain':paths=[os.path.join(self.assets,'rain.mp3')]
        elif mode=='file':paths=[path]
        else:
            try:
                import xbmcvfs
                _,names=xbmcvfs.listdir(path)
            except ImportError:names=os.listdir(path)
            paths=[path.rstrip('/\\')+'/'+name for name in names if name.lower().endswith(EXTENSIONS)]
        require(paths,'audio.empty_playlist')
        saved=saved or {};playlist=Playlist(paths,config.get('shuffle',False),config.get('repeat',True),seed=int(uuid.uuid4().hex[:8],16),saved=saved.get('playlist'))
        while not token() and playlist.current():
            original=playlist.current();local=original;cache=os.path.join(self.profile,'cache','user-music')
            if '://' in original:
                remote=urlsplit(original).scheme in ('http','https')
                scope=self.gateway('health',{}).get('scope_id','public') if remote else 'vfs'
                ext=os.path.splitext(urlsplit(original).path)[1].lower();local=os.path.join(cache,'sources',hashlib.sha256(json_bytes([scope,original])).hexdigest()+ext)
                if not os.path.isfile(local):
                    makedirs(os.path.dirname(local));pending=local+'.'+uuid.uuid4().hex+'.pending';reader=None;result=None
                    fetch=Fetcher(self.gateway,scope) if remote else None
                    try:
                        if fetch:result=fetch.download(original,cancel=token);reader=open(result['path'],'rb')
                        else:reader=open_vfs(original)
                        with open(pending,'wb') as output:
                            while not token():
                                block=reader.read(65536)
                                if not block:break
                                output.write(block)
                        if token():raise TenyError('job.cancelled')
                        replace(pending,local)
                    finally:
                        if reader:reader.close()
                        if result:fetch.discard(result)
                        if os.path.isfile(pending):os.unlink(pending)
            pcm=self.formats.pcm(local,cancel=token,cache=os.path.join(cache,'audio-pcm'))
            require(pcm.frames>0,'audio.empty_source')
            position=min(pcm.frames,milliseconds(playlist.time_ms))
            try:
                while position<pcm.frames and not token():
                    count=min(4096,pcm.frames-position);out=array.array('f')
                    for delta in range(count):out.append(pcm.at(position+delta,0));out.append(pcm.at(position+delta,1))
                    metadata={'title':os.path.basename(original),'path':original,'playlist':playlist.snapshot(),'duration_ms':pcm.frames*1000./RATE,'offset_ms':position*1000./RATE}
                    yield out,metadata;position+=count
            finally:
                if hasattr(pcm,'close'):pcm.close()
            if not playlist.next():return
    def blocks(self,config,token,saved=None):
        iterator=self.live(config,token) if config['mode'] in ('radio','stream') else self.files(config,token,saved)
        try:
            for block in iterator:yield block
        finally:iterator.close();self.close()

class DuckCurve(object):
    def __init__(self,windows,gain):
        events=[]
        merged=[]
        for start,end in sorted(windows):
            if merged and start<=merged[-1][1]:merged[-1]=(merged[-1][0],max(end,merged[-1][1]))
            else:merged.append((start,end))
        for start,end in merged:events.extend(((start,gain),(end,1.)))
        self.parts=[];self.starts=[];value=1.;previous=0.;target=1.
        for moment,next_target in sorted(events)+[(float('inf'),1.)]:
            slope=(1-gain)/(20. if target<value else 250.)
            reach=previous+abs(target-value)/slope if slope else previous
            end=min(moment,reach)
            if end>previous:
                new_value=max(target,value-(end-previous)*slope) if target<value else min(target,value+(end-previous)*slope)
                self.starts.append(previous);self.parts.append((previous,end,value,new_value));value=new_value
            if moment>max(previous,end):
                begin=max(previous,end);self.starts.append(begin);self.parts.append((begin,moment,value,value))
            previous=moment;target=next_target
    def value(self,time_ms):
        if not self.parts:return 1.
        start,end,a,b=self.parts[max(0,bisect.bisect_right(self.starts,time_ms)-1)]
        return a if a==b else a+(b-a)*max(0,min(1,(time_ms-start)/(end-start)))

def duck_at(time_ms,windows,gain):return DuckCurve(windows,gain).value(time_ms)

class Music(object):
    def __init__(self,profile,assets,gateway,endpoint,formats,source_factory=None,clock=None):
        self.profile,self.assets,self.gateway,self.endpoint,self.formats=profile,assets,gateway,endpoint,formats
        self.source_factory=source_factory;self.clock=clock or monotonic;self.lock=threading.RLock();self.condition=threading.Condition(self.lock)
        self.config={'mode':'package'};self.token=None;self.ring=None;self.source=None;self.context=None;self.ready={};self.request=None
        self.active=False;self.current=None;self.next_index=0;self.error=None;self.closed=False;self.producer=self.renderer=None;self.serial=0
        self.root=os.path.join(profile,'cache','music-runtime')
        self.expected=None
    def notify(self):(getattr(self.condition,'notify_all',None) or self.condition.notifyAll)()
    def configure(self,config,saved=None,force=False):
        config=selection(config)
        if config==self.config and self.token is not None and not self.closed and not force and self.ring.error is None:return
        self.close()
        require(not any(t and t.is_alive() for t in (self.producer,self.renderer)),'audio.music_stopping')
        self.config=config;self.closed=False
        self.error=None
        if config['mode'] in ('package','off'):
            self.token=self.ring=self.source=self.producer=self.renderer=None;return
        self.token=Token();self.ring=FrameRing();self.error=None;self.ready={};self.request=None;self.context=None
        saved=saved if saved and saved.get('selection')==config else None
        self.source=self.source_factory(config,self.token,saved) if self.source_factory else Sources(self.profile,self.assets,self.gateway,self.endpoint,self.formats).blocks(config,self.token,saved)
        token,ring,source=self.token,self.ring,self.source
        def produce():
            try:
                for values,metadata in source:ring.put(values,metadata)
                ring.finish()
            except Exception as error:
                if not token():ring.finish(error if isinstance(error,TenyError) else TenyError('audio.music_failed',text(error)))
            finally:
                if hasattr(source,'close'):source.close()
        self.producer=threading.Thread(target=produce,name='TenyMusicSource');self.producer.daemon=True;self.producer.start()
        self.renderer=threading.Thread(target=self.render_loop,name='TenyMusicWindows');self.renderer.daemon=True;self.renderer.start()
    def reserve(self,request):
        with self.condition:self.expected=request;self.context=None;self.request=None;self.ready={};self.notify()
    def prepare(self,plan,gain,duck_gain,gui_level,position_ms,cancel=None,request=None):
        if self.config['mode'] in ('package','off'):return None
        with self.condition:
            require((request is None or request==self.expected) and not (cancel and cancel()),'job.cancelled')
            self.serial+=1;context={'serial':self.serial,'raw_start':self.ring.head,'position_ms':position_ms,'gain':gain,'duck_gain':duck_gain,'gui_level':gui_level,'windows':[(v['start_ms'],v['end_ms']) for v in plan.voice_windows]}
            context['prepared']=False;self.context=context;self.ready={};self.error=None;self.request=None;self.notify()
            context['duck_curve']=DuckCurve(context['windows'],duck_gain)
        result=self.render(context,0,cancel)
        with self.condition:
            require(context is self.context,'job.cancelled');self.ready[0]=result;context['prepared']=True
        return context['serial']
    def resume_needed(self,serial):
        with self.condition:return bool(serial is not None and self.context and self.context['serial']==serial and not self.active and 0 not in self.ready)
    def render(self,context,index,cancel=None):
        def cancelled():return self.closed or self.token() or context is not self.context or cancel and cancel()
        start=context['raw_start']+index*PERIOD;until=self.ring.wait(start+PERIOD+OVERLAP,cancelled)
        count=max(0,until-start)
        if not count:return None
        makedirs(self.root);path=os.path.join(self.root,'window'+str(index%2)+'.wav');temporary=path+'.'+uuid.uuid4().hex+'.pending';output=None
        try:
            output=FloatWaveOutput(temporary,2,RATE,count);scale=context['gain']*(100./context['gui_level'] if context['gui_level']>0 else 1.)
            for offset in range(0,count,4096):
                if cancelled():raise TenyError('job.cancelled')
                values=self.ring.read(start+offset,min(4096,count-offset),cancelled)
                for i in range(0,len(values),2):
                    frame=offset+i//2;t=context['position_ms']+(index*PERIOD+frame)*1000./RATE
                    envelope=min(1.,frame/float(min(OVERLAP,count))) if index else 1.
                    if count>PERIOD:envelope*=min(1.,(count-frame)/float(count-PERIOD))
                    factor=scale*envelope*context['duck_curve'].value(t+1000./RATE)
                    values[i]*=factor;values[i+1]*=factor
                output.writeframesraw(little_bytes(values))
            output.close();output=None
            with self.condition:
                require(not cancelled(),'job.cancelled');replace(temporary,path)
            return {'path':path,'start':start,'duration_frames':count,'index':index}
        finally:
            if output:output.close()
            if os.path.isfile(temporary):os.unlink(temporary)
    def render_loop(self):
        while True:
            with self.condition:
                while self.request is None and not self.closed:self.condition.wait(.1)
                if self.closed:return
                context,index=self.request;self.request=None
            try:
                result=self.render(context,index)
                with self.condition:
                    if context is self.context:self.ready[index]=result;self.notify()
            except TenyError as error:
                with self.condition:
                    if error.code!='job.cancelled' and context is self.context:self.error=error;self.notify()
            except Exception as error:
                with self.condition:
                    if context is self.context:self.error=TenyError('audio.music_failed',text(error));self.notify()
    def activate(self,deck,serial):
        if serial is None:return
        with self.condition:
            require(self.context and self.context['serial']==serial,'job.cancelled')
            if self.active:return
            self.current=self.ready.pop(0,None)
            if self.current is None:return
            deck._play('user-music0',self.current['path']);self.started=self.clock();self.active=True;self.next_index=1
            self.request=(self.context,1);self.notify()
    def tick(self,deck):
        with self.condition:
            if not self.active:return True
            if self.error:raise self.error
            position=self.context['raw_start']+milliseconds((self.clock()-self.started)*1000)
            self.ring.advance(position)
            if self.ring.eof and position>=self.ring.end:self.pause(deck);return True
            deadline=self.context['raw_start']+self.next_index*PERIOD
            if position<deadline:return True
            if self.next_index not in self.ready:return position-deadline<OVERLAP*3//4
            part=self.ready.pop(self.next_index)
            if part is None:self.pause(deck);return True
            offset=max(0,position-part['start'])*1000./RATE
            if offset>=LAYER_OVERLAP_MS:return False
            deck._play('user-music'+str(self.next_index%2),part['path'],offset_ms=offset)
            self.current=part;self.next_index+=1;self.request=(self.context,self.next_index);self.notify()
            return True
    def pause(self,deck=None):
        with self.condition:
            if self.active:
                position=self.context['raw_start']+milliseconds((self.clock()-self.started)*1000);self.ring.advance(position)
            self.active=False
            if deck:deck._stop('user-music0');deck._stop('user-music1')
    def snapshot(self):
        with self.condition:
            value=self.ring.state(self.ring.head) if self.ring else {}
            error=self.error or (self.ring.error if self.ring else None)
            value.update(mode=self.config['mode'],selection=dict(self.config),active=self.active,preparing=bool(self.context and not self.context.get('prepared') and error is None),error=error.as_dict() if error else None)
            playlist=value.get('playlist')
            if playlist:playlist['time_ms']=value.get('offset_ms',0)
            return value
    def close(self):
        with self.condition:
            self.closed=True;self.active=False;self.serial+=1;self.context=None;self.request=None;self.notify()
            if self.token:self.token.cancel()
            if self.ring:self.ring.close()
        for thread in (self.producer,self.renderer):
            if thread and thread is not threading.current_thread():thread.join(2)
        if os.path.isdir(self.root) and not any(t and t.is_alive() for t in (self.producer,self.renderer)):shutil.rmtree(self.root)
