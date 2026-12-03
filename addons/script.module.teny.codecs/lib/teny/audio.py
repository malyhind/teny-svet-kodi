from __future__ import absolute_import, division, unicode_literals
import array,os
import math
import random
import struct
import sys
import threading
import wave
from .compat import monotonic
from .errors import require,TenyError

RATE=48000

def wave_header():
    return struct.pack('<4sI4s4sIHHIIHH4sI',b'RIFF',0xffffffff,b'WAVE',b'fmt ',16,1,2,RATE,RATE*4,4,16,b'data',0xffffffff)

def milliseconds(value):return int(math.floor(float(value)*RATE/1000.0+0.5))

class Pcm(object):
    def __init__(self,samples):
        self.samples=samples;require(len(samples)%2==0,'audio.channels')
        self.frames=len(samples)//2
    def at(self,frame,channel,loop=False):
        if loop and self.frames:frame%=self.frames
        if frame<0 or frame>=self.frames:return 0.0
        return self.samples[frame*2+channel]

    @classmethod
    def wav(cls,path):
        stream=wave.open(path,'rb')
        try:
            channels,width,rate=stream.getnchannels(),stream.getsampwidth(),stream.getframerate()
            require(channels in (1,2) and width in (1,2,3,4),'audio.wave_layout')
            raw=bytearray(stream.readframes(stream.getnframes()));values=[]
            for offset in range(0,len(raw),width):
                if width==1:value=(raw[offset]-128)/128.0
                else:
                    number=sum(raw[offset+i]<<(8*i) for i in range(width))
                    if number&(1<<(width*8-1)):number-=1<<(width*8)
                    value=number/float(1<<(width*8-1))
                values.append(value)
            frames=len(values)//channels;out=[]
            count=int(frames*RATE/rate)
            for frame in range(count):
                position=frame*rate/RATE;first=int(position);part=position-first
                for channel in range(2):
                    index=first*channels+min(channel,channels-1)
                    following=min(first+1,frames-1)*channels+min(channel,channels-1)
                    out.append(values[index]*(1-part)+values[following]*part)
            return cls(out)
        finally:stream.close()

class Segment(object):
    def __init__(self,pcm,start=0,end=None,source_offset=0,gain=1.0,loop=False,fade_in=0,fade_out=0,bus='voice'):
        self.pcm,self.start,self.end,self.source_offset=pcm,int(start),end,int(source_offset)
        self.gain,self.loop,self.fade_in,self.fade_out,self.bus=gain,loop,int(fade_in),int(fade_out),bus
    def active(self,sample):
        length=self.pcm.frames-self.source_offset
        return sample>=self.start and (self.end is None or sample<self.end) and (self.loop or sample-self.start<length)
    def value(self,sample,channel):
        if not self.active(sample):return 0.0
        offset=sample-self.start;gain=self.gain
        if self.fade_in:gain*=min(1,offset/self.fade_in)
        ending=self.end if self.end is not None else self.start+self.pcm.frames-self.source_offset
        if self.fade_out:gain*=min(1,max(0,(ending-sample)/self.fade_out))
        return self.pcm.at(offset+self.source_offset,channel,self.loop)*gain

class Mixer(object):
    def __init__(self,segments=None,gains=None,duck_gain=0.25,attack_ms=20,release_ms=250):
        self.segments=list(segments or []);self.gains=dict(gains or {})
        self.duck_gain=duck_gain;self.attack=max(1,milliseconds(attack_ms));self.release=max(1,milliseconds(release_ms))
        self.duck=1.0;self.cursor=0;self.lock=threading.RLock()
    def set_gain(self,bus,gain):
        require(0<=gain<=4,'audio.invalid_gain')
        with self.lock:self.gains[bus]=float(gain)
    def read(self,frames):
        with self.lock:
            result=array.array('h')
            for sample in range(self.cursor,self.cursor+frames):
                voice=any(s.bus=='voice' and s.active(sample) for s in self.segments)
                target=self.duck_gain if voice else 1.0
                step=(1-self.duck_gain)/(self.attack if target<self.duck else self.release)
                self.duck=max(target,self.duck-step) if target<self.duck else min(target,self.duck+step)
                for channel in range(2):
                    mixed=0.0
                    for segment in self.segments:
                        gain=self.gains.get(segment.bus,1.0)*(self.duck if segment.bus=='music' else 1.0)
                        mixed+=segment.value(sample,channel)*gain
                    quantized=int(math.floor(mixed*32768+0.5)) if mixed>=0 else int(math.ceil(mixed*32768-0.5))
                    result.append(max(-32768,min(32767,quantized)))
            self.cursor+=frames
            if sys.byteorder!='little':result.byteswap()
            return result.tobytes() if hasattr(result,'tobytes') else result.tostring()

class MusicBus(object):
    """0.2.0 section 8: scoped clocks keep running under a narrower assignment."""
    bus='music'
    def __init__(self,assignments,resources,unit,load_pcm,scope_times=None):
        self.entries=[];times=scope_times or {};position=milliseconds(times.get('episode_ms',0))
        self.origins={'episode':0,'action':0,'scene':milliseconds(times.get('scene_ms',0))-position,
                      'package':milliseconds(times.get('package_ms',0))-position}
        ranks={'package':0,'scene':1,'episode':2,'action':2}
        for assignment in assignments:
            scope=assignment.get('scope','package');scope_id=assignment.get('scope_id')
            require(scope in ranks,'audio.scope')
            if scope!='package' and not (scope=='scene' and scope_id==unit.get('scene_id') or scope in ('episode','action') and scope_id==unit['id']):continue
            start=milliseconds(assignment.get('at_ms',0));until=milliseconds(assignment['until_ms']) if assignment.get('until_ms') is not None else None
            require(start>=0 and (until is None or until>start),'audio.assignment_interval')
            entry={'scope':scope,'rank':ranks[scope],'start':start,'until':until,'mode':assignment.get('mode','resource'),
                   'gain':assignment.get('gain',1),'fade_in':milliseconds(assignment.get('fade_in_ms',0)),
                   'fade_out':milliseconds(assignment.get('fade_out_ms',0))}
            require(entry['mode'] in ('resource','silence') and 0<=entry['gain']<=1 and entry['fade_in']>=0 and entry['fade_out']>=0,'audio.assignment')
            if entry['mode']=='resource':
                resource=resources[assignment['resource_id']];pcm=load_pcm(resource)
                begin=milliseconds(assignment.get('start_ms',0));end=milliseconds(assignment.get('end_ms',resource.get('duration_ms',pcm.frames*1000/RATE)))
                loop_start=milliseconds(assignment.get('loop_start_ms',begin*1000/RATE));loop_end=milliseconds(assignment.get('loop_end_ms',end*1000/RATE))
                require(0<=begin<end and begin<=loop_start<loop_end<=end,'audio.resource_interval')
                repeat=assignment.get('repeat','once');require(repeat in ('once','loop'),'audio.repeat')
                entry.update(pcm=pcm,begin=begin,end=end,loop_start=loop_start,loop_end=loop_end,repeat=repeat)
            for previous in self.entries:
                if previous['scope']==scope:
                    require((previous['until'] is not None and previous['until']<=start) or (until is not None and until<=previous['start']),'audio.overlapping_assignments')
            self.entries.append(entry)
    def selected(self,sample):
        selected=None;elapsed=0
        for entry in self.entries:
            t=sample+self.origins[entry['scope']]
            if t<entry['start'] or entry['until'] is not None and t>=entry['until']:continue
            if selected is None or entry['rank']>selected['rank']:selected=entry;elapsed=t-entry['start']
        return selected,elapsed
    def source_position(self,entry,elapsed):
        if entry['repeat']=='loop' and elapsed>=entry['loop_start']-entry['begin']:
            return entry['loop_start']+(elapsed-(entry['loop_start']-entry['begin']))%(entry['loop_end']-entry['loop_start'])
        return entry['begin']+elapsed
    def active(self,sample):
        entry,elapsed=self.selected(sample)
        return bool(entry and entry['mode']=='resource' and self.source_position(entry,elapsed)<entry['end'])
    def value(self,sample,channel):
        entry,elapsed=self.selected(sample)
        if entry is None or entry['mode']=='silence':return 0.
        position=self.source_position(entry,elapsed)
        if position>=entry['end']:return 0.
        gain=entry['gain']
        if entry['fade_in']:gain*=min(1.,elapsed/entry['fade_in'])
        if entry['fade_out'] and entry['until'] is not None:gain*=min(1.,(entry['until']-entry['start']-elapsed)/entry['fade_out'])
        return entry['pcm'].at(position,channel)*gain

class AudioPlan(object):
    def close(self):
        context=getattr(self,'prepared_context',None)
        if context:context.close();self.prepared_context=None
    def __init__(self,unit_id,segments,voice_windows,required_end,voice_language=None):
        self.unit_id,self.segments,self.voice_windows,self.required_end=unit_id,segments,voice_windows,required_end
        self.voice_language=voice_language
        self.unrecorded_voice=False

    @classmethod
    def native_voice(cls,audio,unit,resolve,voice_id=None,voice_language=None,skip_voice=False,duration=None):
        """Use Kodi directly for an ordinary single file; no PCM tap is needed."""
        if skip_voice:return None
        for assignment in audio.get('music',[]):
            scope=assignment.get('scope','package')
            applies=scope=='package' or scope=='scene' and assignment.get('scope_id')==unit.get('scene_id') or scope in ('episode','action') and assignment.get('scope_id')==unit['id']
            if applies and assignment.get('mode','resource')=='resource' and assignment.get('gain',1)>0:return None
        voices=audio.get('voices',[]);voice=next((v for v in voices if v['id']==voice_id),None) if voice_id else next((v for v in voices if not voice_language or v.get('language')==voice_language),None)
        cues=[c for c in (voice or {}).get('cues',[]) if c.get('episode_id')==unit['id']]
        if len(cues)!=1 or cues[0].get('at_ms',0)!=0:return None
        cue=cues[0]
        if cue.get('kind')=='tts' or cue.get('gain',1)!=1:return None
        resources={r['id']:r for r in audio.get('resources',[])};resource=resources[cue['resource_id']]
        if resource.get('kind','file')!='file' or os.path.splitext(resource.get('path',''))[1].lower() in ('.mid','.midi'):return None
        start=cue.get('start_ms',cue.get('from_ms',0));end=cue.get('end_ms',cue.get('until_ms',resource.get('duration_ms')))
        path=resolve(resource)
        if end is None and duration:end=duration(path)
        if end is None or not 0<=start<end:return None
        result=cls(unit['id'],[],[{'id':cue['id'],'block_ids':cue.get('block_ids',[]),'start_ms':0,'end_ms':end-start}],end-start if cue.get('required',True) else 0,voice.get('language'))
        result.native_clip={'path':path,'from_ms':start,'until_ms':end,'duration_ms':end-start}
        return result

    @classmethod
    def native_music(cls,audio,unit,resolve,duration=None,scope_times=None,voice_id=None,voice_language=None,skip_voice=False):
        """One ordinary music file at unity gain uses the existing Kodi Player.

        Layering, fades, loops and non-unity gains keep their authored bus plan.
        Package/scene clock offsets are applied before play, like speech cuts.
        """
        voices=audio.get('voices',[])
        voice=next((v for v in voices if v['id']==voice_id),None) if voice_id else next((v for v in voices if not voice_language or v.get('language')==voice_language),None)
        if not skip_voice and any(c.get('episode_id')==unit['id'] for c in (voice or {}).get('cues',[])):return None
        applicable=[]
        for assignment in audio.get('music',[]):
            scope=assignment.get('scope','package')
            if scope=='package' or scope=='scene' and assignment.get('scope_id')==unit.get('scene_id') or scope in ('episode','action') and assignment.get('scope_id')==unit['id']:applicable.append(assignment)
        if len(applicable)!=1:return None
        choice=applicable[0]
        if choice.get('mode','resource')!='resource' or choice.get('gain',1)!=1 or choice.get('at_ms',0)!=0 or choice.get('repeat','once')!='once' or choice.get('fade_in_ms',0) or choice.get('fade_out_ms',0):return None
        resource=next(r for r in audio.get('resources',[]) if r['id']==choice['resource_id'])
        if resource.get('kind','file')!='file' or os.path.splitext(resource.get('path',''))[1].lower() not in ('.mp3','.wav','.m4a','.aac','.flac'):return None
        path=resolve(resource);end=choice.get('end_ms',resource.get('duration_ms'))
        if end is None and duration:end=duration(path)
        if end is None:return None
        begin=choice.get('start_ms',0)
        if not 0<=begin<end:return None
        if choice.get('until_ms') is not None:end=min(end,begin+choice['until_ms'])
        times=scope_times or {};scope=choice.get('scope','package')
        origin=times.get(scope+'_ms',0)-times.get('episode_ms',0) if scope in ('package','scene') else 0
        if origin<0:return None
        start=begin+origin;result=cls(unit['id'],[],[],0)
        if start<end:result.native_clip={'path':path,'from_ms':start,'until_ms':end,'duration_ms':end-start}
        return result

    @classmethod
    def for_unit(cls,audio,unit,load_pcm,voice_id=None,voice_language=None,voice_enabled=True,skip_voice=False,scope_times=None):
        segments=[];windows=[];required_end=0;unrecorded=False
        resources={r['id']:r for r in audio.get('resources',[])}
        voices=audio.get('voices',[])
        voice=next((v for v in voices if v['id']==voice_id),None) if voice_id else next((v for v in voices if not voice_language or v.get('language')==voice_language),None)
        previous_end=0
        if voice and voice_enabled and not skip_voice:
            for cue in voice.get('cues',[]):
                if cue.get('episode_id')!=unit['id']:continue
                if cue.get('kind')=='tts':unrecorded=True;continue
                resource=resources[cue['resource_id']];pcm=load_pcm(resource)
                start=max(previous_end,milliseconds(cue.get('at_ms',0)))
                source_offset=milliseconds(cue.get('start_ms',cue.get('from_ms',0)));end=start+pcm.frames-source_offset
                until=cue.get('end_ms',cue.get('until_ms'))
                if until is not None:end=min(end,start+milliseconds(until)-source_offset)
                require(0<=source_offset<pcm.frames and end>start,'audio.resource_interval')
                segments.append(Segment(pcm,start,end,source_offset,gain=cue.get('gain',1.0),bus='voice'))
                windows.append({'id':cue['id'],'block_ids':cue.get('block_ids',[]),'start_ms':start*1000/RATE,'end_ms':end*1000/RATE,'required':cue.get('required',True)})
                previous_end=end
                if cue.get('required',True):required_end=max(required_end,end)
        music=MusicBus(audio.get('music',[]),resources,unit,load_pcm,scope_times)
        if music.entries:segments.append(music)
        result=cls(unit['id'],segments,windows,required_end*1000/RATE,voice.get('language') if voice else None);result.unrecorded_voice=unrecorded;return result

class Playlist(object):
    def __init__(self,paths,shuffle=False,repeat=True,seed=0,saved=None):
        self.paths=sorted(paths);self.shuffle,self.repeat=shuffle,repeat
        self.order=list(range(len(paths)));self.position,self.time_ms=0,0
        if shuffle:random.Random(seed).shuffle(self.order)
        if saved and saved.get('paths')==self.paths:
            old=saved.get('order',self.order);position=saved.get('position',0)
            require(sorted(old)==list(range(len(self.paths))) and 0<=position<len(old),'audio.playlist_state')
            if saved.get('shuffle',shuffle)==shuffle:self.order=old;self.position=position
            else:self.position=self.order.index(old[position])
            self.time_ms=saved.get('time_ms',0)
    def current(self):return self.paths[self.order[self.position]] if self.order else None
    def next(self):
        if not self.order:return None
        if self.position+1==len(self.order):
            if not self.repeat:return None
            self.position=0
        else:self.position+=1
        self.time_ms=0;return self.current()
    def snapshot(self):return {'paths':self.paths,'order':self.order,'position':self.position,'time_ms':self.time_ms,'shuffle':self.shuffle}

class MixStream(object):
    def __init__(self,mixer):
        self.mixer=mixer;self.paused=False;self.closed=False;self.condition=threading.Condition()
        self.started=None;self.pause_started=None;self.paused_seconds=0;self.first_sample=mixer.cursor
    def set_pause(self,value):
        with self.condition:
            if value and not self.paused:self.pause_started=monotonic()
            elif not value and self.paused and self.pause_started is not None:self.paused_seconds+=monotonic()-self.pause_started;self.pause_started=None
            self.paused=value;(getattr(self.condition,'notify_all',None) or self.condition.notifyAll)()
    def close(self):
        with self.condition:self.closed=True;(getattr(self.condition,'notify_all',None) or self.condition.notifyAll)()
    def chunks(self):
        self.started=monotonic()
        yield wave_header()
        while True:
            with self.condition:
                while self.paused and not self.closed:self.condition.wait(0.2)
                if self.closed:return
                allowed=(monotonic()-self.started-self.paused_seconds)*RATE+RATE//4
                if self.mixer.cursor-self.first_sample>allowed:
                    self.condition.wait(0.02);continue
            yield self.mixer.read(2048)
