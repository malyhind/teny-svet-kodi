"""Ready WAV layers played by Kodi AudioEngine; no addon audio device or codec."""
from __future__ import absolute_import, division, unicode_literals
import array, hashlib, json, math, os, shutil, struct, sys, uuid, wave
from .compat import atomic_write, json_bytes, makedirs, monotonic, replace, iter_range
from .errors import TenyError, require
from .audio import RATE, milliseconds
LAYER_PERIOD_MS=4000
LAYER_OVERLAP_MS=500

def projector_applicable(kind):
    return kind in ('film','slides','gallery','video')

def _bytes(values):
    if sys.byteorder!='little':values.byteswap()
    return values.tobytes() if hasattr(values,'tobytes') else values.tostring()

def _s16(value):
    number=int(math.floor(value+.5)) if value>=0 else int(math.ceil(value-.5))
    return max(-32768,min(32767,number))

class FloatWave(object):
    """The small uncompressed IEEE-float WAV profile emitted by this module.

    Python2.7/3.11 wave only reads integer PCM. Kodi's WAV decoder also reads
    IEEE float (RIFF tag3), including values above unity before GUI gain.
    """
    def __init__(self,path):
        self.stream=open(path,'rb')
        try:
            require(self.stream.read(4)==b'RIFF','audio.wave_layout');self.stream.read(4)
            require(self.stream.read(4)==b'WAVE','audio.wave_layout');fmt=None;data=None
            while True:
                header=self.stream.read(8)
                if len(header)!=8:break
                tag,size=struct.unpack('<4sI',header);offset=self.stream.tell()
                if tag==b'fmt ':fmt=self.stream.read(min(size,18))
                elif tag==b'data':data=(offset,size)
                self.stream.seek(offset+size+(size&1))
            require(fmt is not None and len(fmt)>=16 and data is not None,'audio.wave_layout')
            code,self.channels,self.rate,byte_rate,align,bits=struct.unpack('<HHIIHH',fmt[:16])
            require(code==3 and bits==32 and self.channels in (1,2) and align==self.channels*4 and byte_rate==self.rate*align,'audio.wave_layout')
            self.offset,self.length=data;self.frames=self.length//align;self.position=0
            require(self.length%align==0 and self.offset+self.length<=os.path.getsize(path),'audio.wave_layout')
            self.stream.seek(self.offset)
        except Exception:self.stream.close();raise
    def getnchannels(self):return self.channels
    def getsampwidth(self):return 4
    def getframerate(self):return self.rate
    def getnframes(self):return self.frames
    def getcomptype(self):return 'NONE'
    def setpos(self,position):self.position=position;self.stream.seek(self.offset+position*self.channels*4)
    def readframes(self,count):
        count=min(count,self.frames-self.position);self.position+=count;return self.stream.read(count*self.channels*4)
    def close(self):self.stream.close()
    def __enter__(self):return self
    def __exit__(self,*args):self.close()

def open_wave(path):
    try:return wave.open(path,'rb')
    except wave.Error:return FloatWave(path)

class FloatWaveOutput(object):
    def __init__(self,path,channels,rate,frames):
        length=frames*channels*4;require(length+50<=0xffffffff,'audio.wave_size')
        self.stream=open(path,'wb')
        self.stream.write(b'RIFF'+struct.pack('<I',length+50)+b'WAVEfmt '+struct.pack('<IHHIIHHH',18,3,channels,rate,rate*channels*4,channels*4,32,0)+b'fact'+struct.pack('<II',4,frames)+b'data'+struct.pack('<I',length))
    def writeframesraw(self,data):self.stream.write(data)
    def close(self):self.stream.close()

def copy_wave(source,target,gain=1,offset_ms=0,loop_periods=1,overlap_ms=0,cancel=None,output_scale=1,length_ms=None,fade_in_ms=0,fade_out_ms=0):
    """Bake a launch level/trim; optional tiled ambience with fixed edge fades."""
    require(0<=gain<=4 and offset_ms>=0 and loop_periods>=1,'audio.invalid_gain')
    makedirs(os.path.dirname(target));temporary=target+'.'+uuid.uuid4().hex+'.pending'
    inp=out=None
    try:
        inp=open_wave(source);channels,width,rate=inp.getnchannels(),inp.getsampwidth(),inp.getframerate()
        require(width in (2,4) and channels in (1,2) and inp.getcomptype()=='NONE','audio.wave_layout')
        start=min(inp.getnframes(),int(math.floor(offset_ms*rate/1000+.5)));available=inp.getnframes()-start
        if length_ms is not None:available=min(available,int(math.floor(length_ms*rate/1000+.5)))
        overlap=int(overlap_ms*rate/1000) if loop_periods>1 else 0
        count=available*loop_periods+overlap
        fade_in=int(fade_in_ms*rate/1000);fade_out=int(fade_out_ms*rate/1000)
        floating=width==4 or output_scale!=1 or gain>1
        if floating:out=FloatWaveOutput(temporary,channels,rate,count)
        else:out=wave.open(temporary,'wb');out.setparams((channels,2,rate,0,'NONE','not compressed'))
        cursor=0
        while cursor<count:
            if cancel and cancel():raise TenyError('job.cancelled')
            position=start+cursor%available if available else start
            length=min(4096,count-cursor,available-cursor%available) if available else 0
            if not length:break
            inp.setpos(position);raw=inp.readframes(length)
            if gain!=1 or overlap or fade_in or fade_out or output_scale!=1 or floating and width==2:
                values=array.array('f' if width==4 else 'h');values.frombytes(raw) if hasattr(values,'frombytes') else values.fromstring(raw)
                if sys.byteorder!='little':values.byteswap()
                converted=array.array('f') if floating else None
                for i,value in enumerate(values):
                    frame=cursor+i//channels;envelope=min(1.,frame/overlap,(count-frame)/overlap) if overlap else 1.
                    if fade_in:envelope*=min(1.,frame/fade_in)
                    if fade_out:envelope*=min(1.,(count-frame)/fade_out)
                    if floating:converted.append(value/(32768. if width==2 else 1)*gain*output_scale*envelope)
                    else:values[i]=_s16(value*gain*envelope)
                raw=_bytes(converted if floating else values)
            out.writeframesraw(raw);cursor+=length
        out.close();out=None;inp.close();inp=None;replace(temporary,target)
        return {'path':target,'duration_ms':count*1000./rate,'period_ms':available*loop_periods*1000./rate}
    except wave.Error as error:
        raise TenyError('audio.wave_layout',str(error))
    finally:
        if out:out.close()
        if inp:inp.close()
        if os.path.exists(temporary):os.unlink(temporary)

class SoundSettings(object):
    """Temporary common Kodi routing; never changes GUI or master volume."""
    ROUTING=[('lookandfeel.soundskin','resource.uisounds.kodi'),('videoplayer.useomxplayer',False),('audiooutput.passthrough',False),('audiooutput.guisoundmode',2)]
    OPTIONAL=('videoplayer.useomxplayer','audiooutput.passthrough')
    # Older releases forced Fixed/48k. Recover their outstanding lease while
    # Fixed still exposes the sample-rate control, then leave negotiation to AE.
    RESTORE_ORDER=('audiooutput.guisoundmode','audiooutput.samplerate','audiooutput.config','audiooutput.passthrough','videoplayer.useomxplayer','lookandfeel.soundskin')
    def __init__(self,rpc,path):self.rpc,self.path,self.changes=rpc,path,{};self.unavailable=[];self.active=False
    def get(self,key):return self.rpc('Settings.GetSettingValue',{'setting':key})['value']
    def recover(self):
        if not os.path.isfile(self.path):return
        with open(self.path,'rb') as stream:self.changes=json.loads(stream.read().decode('utf8'))
        self.release()
    def acquire(self):
        if self.active:return
        self.recover()
        require(not self.changes,'audio.kodi_sound_settings')
        try:
            for key,value in self.ROUTING:
                try:before=self.get(key)
                except TenyError as error:
                    # Settings API rejects hidden device controls. A PCM-only
                    # sink has no passthrough switch; do not invent an OS path.
                    if key in self.OPTIONAL and error.code=='runtime.kodi_rpc' and error.detail.get('code')==-32602:
                        self.unavailable.append(key);continue
                    raise
                if key=='lookandfeel.soundskin' and before:continue
                if before==value:continue
                self.changes[key]={'before':before,'applied':value}
                atomic_write(self.path,json_bytes(self.changes))
                require(self.rpc('Settings.SetSettingValue',{'setting':key,'value':value}) is True,'audio.kodi_sound_settings')
            self.active=True
        except Exception:
            self.release();raise
    def release(self,preserve=False):
        remaining=dict(self.changes)
        restored={}
        # Restore sample rate while Fixed is still active; only then restore
        # config and passthrough, whose visibility depends on the former.
        keys=[key for key in self.RESTORE_ORDER if key in self.changes]
        for key in keys:
            change=self.changes[key]
            try:
                if self.get(key)==change['applied']:
                    require(self.rpc('Settings.SetSettingValue',{'setting':key,'value':change['before']}) is True,'audio.kodi_sound_settings')
                    restored[key]=change
                remaining.pop(key,None)
            except Exception:remaining[key]=change
        self.changes=remaining;self.active=False
        pending=dict(restored) if preserve else {}
        pending.update(remaining)
        if pending:atomic_write(self.path,json_bytes(pending))
        elif os.path.exists(self.path):os.unlink(self.path)

class SoundDeck(object):
    """A bounded set of own cached filenames, shared across scene generations."""
    def __init__(self,host,rpc,profile,assets,clock=None):
        self.host,self.assets,self.clock=host,assets,clock or monotonic
        self.root=os.path.join(profile,'cache','sfx');self.settings=SoundSettings(rpc,os.path.join(profile,'sfx-routing.json'))
        self.slots={};self.hum=None;self.hum_index=0;self.layers=[];self.layer_origin=0;self.frame_key=None;self.layer_states=[]
        self.recovered=False;self.closed=False
        factory=getattr(host,'Monitor',None);self.monitor=factory() if factory else None
    def recover(self):
        if self.recovered:return
        self.settings.recover()
        if os.path.isdir(self.root):
            for filename in os.listdir(self.root):
                if filename.endswith('.wav'):
                    name=filename[:-4];self.slots[name]={'active':True,'signature':None}
                    self._stop(name)
        self.slots={};self.recovered=True
    def acquire(self):
        self.recover();self.closed=False;self.settings.acquire()
    def gui_level(self):
        try:return float(self.settings.get('audiooutput.guisoundvolume'))
        except TenyError as error:
            if error.code=='runtime.kodi_rpc' and error.detail.get('code')==-32602:return 100.
            raise
    def _play(self,name,source,gain=1,offset_ms=0,loop_periods=1,overlap_ms=0):
        self.acquire();path=os.path.join(self.root,name+'.wav')
        signature=(source,os.path.getsize(source),os.path.getmtime(source),gain,offset_ms,loop_periods,overlap_ms)
        previous=self.slots.get(name);reuse=bool(previous and previous['signature']==signature and os.path.isfile(path))
        cached=bool(reuse and previous.get('loaded'))
        if reuse:info=previous
        else:
            info=copy_wave(source,path,gain,offset_ms,loop_periods,overlap_ms)
            info['signature']=signature
        self.host.playSFX(path,cached)
        info['expires']=self.clock()+info['duration_ms']/1000.;info['active']=True;info['loaded']=True;self.slots[name]=info
        return info
    def _stop(self,name):
        info=self.slots.get(name)
        if not info or not info.get('active'):return
        path=os.path.join(self.root,name+'.wav');makedirs(self.root)
        temporary=path+'.'+uuid.uuid4().hex+'.pending'
        try:
            output=wave.open(temporary,'wb');output.setparams((1,2,RATE,0,'NONE','not compressed'));output.writeframes(b'\0\0');output.close();replace(temporary,path)
            # useCached=False discards this filename's old AESound. DiscardSound
            # stops that sound in Kodi17..21; never call the manager-wide stopSFX.
            self.host.playSFX(path,False)
            info['active']=False;info['signature']=None
        finally:
            if os.path.exists(temporary):os.unlink(temporary)
    def effects(self,hum=None,click=None):
        self.click_source=click
        if hum:
            if self.hum is None:
                info=self._play('hum0',hum['path'])
                self.hum={'path':hum['path'],'period':hum['period_ms']/1000.,'next':self.clock()+hum['period_ms']/1000.}
                # Prepare the alternating slot now, not at the loop deadline.
                second=dict(info);second['path']=os.path.join(self.root,'hum1.wav');second['active']=False;second['loaded']=False
                shutil.copyfile(info['path'],second['path']);self.slots['hum1']=second
                self.hum_index=1
        elif self.hum is not None:
            self._stop('hum0');self._stop('hum1');self.hum=None
    def frame_changed(self,key):
        if key==self.frame_key:return
        self.frame_key=key
        if getattr(self,'click_source',None):self._play('click',self.click_source['path'])
    def start_layers(self,layers,position_ms):
        position_ms=max(0,position_ms) # Kodi can report a negative A/V preroll clock.
        self.stop_layers();self.layers=list(layers or []);self.layer_origin=position_ms;self.layer_started=self.clock()
        for layer in self.layers:
            if layer.get('parts'):
                next_part=0
                for index,part in enumerate(layer['parts']):
                    if part['from_ms']>position_ms:break
                    next_part=index+1
                    if position_ms<part['until_ms']:self._play('layer-'+layer['bus']+str(index%2),part['path'],offset_ms=position_ms-part['from_ms'])
                self.layer_states.append({'layer':layer,'next':next_part})
            elif position_ms<layer['duration_ms']:self._play('layer-'+layer['bus'],layer['path'],offset_ms=position_ms)
    def stop_layers(self):
        for name in list(self.slots):
            if name.startswith('layer-'):self._stop(name)
        self.layers=[]
        self.layer_states=[]
    def pause(self):
        self.stop_layers();self._stop('hum0');self._stop('hum1');self._stop('click');self.hum=None
    def tick(self):
        now=self.clock()
        position=self.layer_origin+(now-getattr(self,'layer_started',now))*1000.
        for state in self.layer_states:
            parts=state['layer']['parts'];index=state['next']
            while index<len(parts) and position>=parts[index]['from_ms']:
                part=parts[index]
                require(position-part['from_ms']<=LAYER_OVERLAP_MS,'audio.window_underrun')
                self._play('layer-'+state['layer']['bus']+str(index%2),part['path'],offset_ms=position-part['from_ms'])
                index+=1;state['next']=index
        if self.hum and now>=self.hum['next']:
            self._play('hum'+str(self.hum_index),self.hum['path'])
            self.hum_index=1-self.hum_index
            self.hum['next']+=self.hum['period']*max(1,int((now-self.hum['next'])/self.hum['period'])+1)
        for name,info in list(self.slots.items()):
            # AudioEngine retires completed sounds itself. Replaying a tiny
            # silent WAV here creates another GUI sound/opens an idle sink.
            if info.get('active') and now>=info['expires']:info['active']=False
    def close(self):
        if self.closed:return
        try:
            self.recover()
            self.pause()
        finally:
            self.settings.release(preserve=bool(self.monitor and self.monitor.abortRequested()));self.frame_key=None
            if os.path.isdir(self.root):shutil.rmtree(self.root)
            self.slots={};self.closed=True

def prepare_effects(assets,cache,hum=False,click=False,hum_gain=1,click_gain=1,cancel=None,gui_level=100):
    """Run on a preparation worker, including static gains and loop edges."""
    from .storage import file_digest
    result={};makedirs(cache)
    for name,enabled,gain,filename,periods,overlap in [('hum',hum,hum_gain,'projector.wav',2,300),('click',click,click_gain,'frame-click.wav',1,0)]:
        if not enabled or gain==0:continue
        source=os.path.join(assets,filename)
        key=hashlib.sha256(json_bytes({'profile':'projector-sfx-2','sha256':file_digest(source),'gain':gain,'periods':periods,'overlap':overlap,'gui_level':gui_level})).hexdigest()
        path=os.path.join(cache,key+'.wav');receipt=path+'.json';valid=False
        if os.path.isfile(receipt) and os.path.isfile(path):
            try:
                with open(receipt,'rb') as stream:info=json.loads(stream.read().decode('utf8'))
                valid=info['sha256']==file_digest(path)
            except (IOError,OSError,ValueError,KeyError):pass
        if not valid:
            info=copy_wave(source,path,gain,loop_periods=periods,overlap_ms=overlap,cancel=cancel,output_scale=100./gui_level if gui_level>0 else 1)
            info['sha256']=file_digest(path);atomic_write(receipt,json_bytes(info))
        result[name]=info
    return result

def _end(segment):
    if hasattr(segment,'entries'):
        result=0
        for entry in segment.entries:
            if entry['mode']!='resource':continue
            if entry['until'] is not None:end=entry['until']
            elif entry['repeat']=='loop':return None
            else:end=entry['start']+entry['end']-entry['begin']
            result=max(result,end-segment.origins[entry['scope']])
        return result
    if segment.end is not None:return segment.end
    return None if segment.loop else segment.start+segment.pcm.frames-segment.source_offset

def prepare_layers(plan,cache,gains,cancel=None,progress=None,duration_ms=None,duck_gain=.25,gui_level=100,primary_audio=False):
    """Prepare independent finite buses, never original-video PCM or a sum of buses.

    None means the existing full plan is still needed, e.g. indefinite live/loop.
    A known video duration bounds otherwise repeating authored music.
    """
    from .video_mix import plan_fingerprint
    groups={}
    for segment in plan.segments:
        require(segment.bus in ('voice','music','hum','click'),'audio.bus')
        if gains.get(segment.bus,1)==0:continue
        end=_end(segment)
        if end is None:
            if not duration_ms:return None
            end=milliseconds(duration_ms)
        if end>0:groups.setdefault(segment.bus,[]).append((segment,int(end)))
    if not groups:return []
    primary=max(sorted(groups),key=lambda bus:max(end for _,end in groups[bus])) if primary_audio else None
    key=hashlib.sha256(json_bytes({'profile':'kodi-ready-layers-3','plan':plan_fingerprint(plan),'levels':gains,'duration_ms':duration_ms,'duck_gain':duck_gain,'gui_level':gui_level,'primary':primary})).hexdigest()
    from .storage import file_digest
    folder=os.path.join(cache,key)
    def exported(entries):
        result=[]
        for entry in entries:
            value=dict(entry,path=os.path.join(folder,entry['bus']+'.wav'))
            if entry.get('parts'):value['parts']=[dict(p,path=os.path.join(folder,p['file'])) for p in entry['parts']]
            result.append(value)
        return result
    def ready():
        try:
            with open(os.path.join(folder,'ready.json'),'rb') as stream:entries=json.loads(stream.read().decode('utf8'))
            if len(entries)!=len(groups) or set(entry['bus'] for entry in entries)!=set(groups):return None
            for entry in entries:
                path=os.path.join(folder,entry['bus']+'.wav')
                count=max(end for _,end in groups[entry['bus']])
                if entry['duration_ms']!=count*1000./RATE:return None
                if entry['primary']!=(entry['bus']==primary):return None
                if entry.get('parts'):
                    parts=entry['parts'];expected=0
                    for index,part in enumerate(parts):
                        if part['file']!=entry['bus']+'-'+str(index)+'.wav':return None
                        if part['from_ms']!=expected or part['until_ms']!=min(entry['duration_ms'],expected+LAYER_PERIOD_MS+LAYER_OVERLAP_MS):return None
                        if part['sha256']!=file_digest(os.path.join(folder,part['file'])):return None
                        expected+=LAYER_PERIOD_MS
                    if expected<entry['duration_ms'] or expected-LAYER_PERIOD_MS>=entry['duration_ms']:return None
                else:
                    if entry['sha256']!=file_digest(path):return None
                    with open_wave(path) as stream:
                        if (stream.getnchannels(),stream.getsampwidth(),stream.getframerate(),stream.getnframes())!=(2,4,RATE,count):return None
            return exported(entries)
        except (IOError,OSError,ValueError,KeyError,TypeError,wave.Error):return None
    cached=ready()
    if cached is not None:return cached
    require(not os.path.isdir(folder),'storage.corrupt_asset')
    if any(max(end for _,end in segments)*8+50>0xffffffff for segments in groups.values()):return None
    makedirs(cache);staging=folder+'.'+uuid.uuid4().hex+'.pending';makedirs(staging);layers=[]
    try:
        for bus,segments in sorted(groups.items()):
            require(bus in ('voice','music','hum','click'),'audio.bus')
            count=max(end for _,end in segments);path=os.path.join(staging,bus+'.wav');output=None
            try:
                output=FloatWaveOutput(path,2,RATE,count)
                scale=100./gui_level if bus!=primary and gui_level>0 else 1.
                duck=1.
                for cursor in iter_range(0,count,2048):
                    if cancel and cancel():raise TenyError('job.cancelled')
                    values=array.array('f')
                    for frame in range(cursor,min(count,cursor+2048)):
                        if bus=='music':
                            target=duck_gain if any(s.bus=='voice' and s.active(frame) for s in plan.segments) else 1.
                            step=(1-duck_gain)/(milliseconds(20) if target<duck else milliseconds(250))
                            duck=max(target,duck-step) if target<duck else min(target,duck+step)
                        for channel in range(2):
                            value=sum(segment.value(frame,channel) for segment,end in segments if frame<end)*gains.get(bus,1)*(duck if bus=='music' else 1)
                            values.append(value*scale)
                    output.writeframesraw(_bytes(values))
                    if progress:progress(min(count,cursor+2048),count)
                output.close();output=None
            finally:
                if output:output.close()
            entry={'bus':bus,'duration_ms':count*1000./RATE,'sha256':file_digest(path),'primary':bus==primary}
            if bus!=primary and entry['duration_ms']>LAYER_PERIOD_MS:
                parts=[];position=0
                while position<entry['duration_ms']:
                    filename=bus+'-'+str(len(parts))+'.wav';end=min(entry['duration_ms'],position+LAYER_PERIOD_MS+LAYER_OVERLAP_MS)
                    target=os.path.join(staging,filename)
                    fade_in=min(LAYER_OVERLAP_MS,entry['duration_ms']-position) if position else 0
                    fade_out=max(0,end-position-LAYER_PERIOD_MS) if position+LAYER_PERIOD_MS<entry['duration_ms'] else 0
                    copy_wave(path,target,offset_ms=position,length_ms=end-position,fade_in_ms=fade_in,fade_out_ms=fade_out,cancel=cancel)
                    parts.append({'file':filename,'from_ms':position,'until_ms':end,'sha256':file_digest(target)})
                    position+=LAYER_PERIOD_MS
                entry['parts']=parts;os.unlink(path)
            layers.append(entry)
        if cancel and cancel():raise TenyError('job.cancelled')
        atomic_write(os.path.join(staging,'ready.json'),json_bytes(layers))
        if os.path.isdir(folder):
            cached=ready();require(cached is not None,'storage.corrupt_asset');return cached
        replace(staging,folder)
        return exported(layers)
    finally:
        if os.path.isdir(staging):shutil.rmtree(staging)
