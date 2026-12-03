"""Prepare one seekable video + mixed PCM file, without a video encoder."""
from __future__ import absolute_import,division,unicode_literals
import hashlib,json,os,shutil,uuid
from .audio import RATE,Mixer,Segment,milliseconds
from .compat import atomic_write,json_bytes,makedirs,replace
from .errors import TenyError,require
from .storage import file_digest
PROFILE='teny-video-pcm-mix-3'
def pcm_fingerprint(pcm):
    if getattr(pcm,'fingerprint',None):return pcm.fingerprint
    samples=pcm.samples;digest=hashlib.sha256()
    for offset in range(0,len(samples),65536):
        part=samples[offset:offset+65536]
        if not hasattr(part,'tobytes') and not hasattr(part,'tostring'):
            import array;part=array.array('f',part)
        digest.update(part.tobytes() if hasattr(part,'tobytes') else part.tostring())
    return digest.hexdigest()
def plan_fingerprint(plan):
    def data(value):
        if isinstance(value,dict):return {k:data(v) for k,v in value.items()}
        if isinstance(value,(list,tuple)):return [data(v) for v in value]
        if hasattr(value,'samples') and hasattr(value,'frames'):return {'pcm':pcm_fingerprint(value),'frames':value.frames}
        if hasattr(value,'__dict__'):return data(value.__dict__)
        return value
    return data(plan.segments)
def ready(folder,key):
    try:
        with open(os.path.join(folder,'ready.json'),'rb') as f:value=json.loads(f.read().decode('utf8'))
        path=os.path.join(folder,'video.mkv')
        require(value['key']==key and value['profile']==PROFILE and value['bytes']==os.path.getsize(path) and value['sha256']==file_digest(path),'storage.corrupt_asset')
        return path
    except (IOError,OSError,ValueError,KeyError):return None

def prepare(source,plan,cache,identity,gains=None,duck_gain=.25,cancel=None,progress=None,demux_factory=None,writer_factory=None):
    from .host_ffmpeg import video_demux,video_output
    demux_factory=demux_factory or video_demux;writer_factory=writer_factory or video_output
    descriptor={'profile':PROFILE,'identity':identity,'segments':plan_fingerprint(plan),'gains':gains or {},'duck_gain':duck_gain};key=hashlib.sha256(json_bytes(descriptor)).hexdigest();folder=os.path.join(cache,key)
    cached=ready(folder,key)
    if cached:return cached
    makedirs(cache);staging=folder+'.'+uuid.uuid4().hex+'.pending';makedirs(staging);demux=None;writer=None;original=None
    def cancelled():
        if cancel and cancel():raise TenyError('job.cancelled')
    try:
        cancelled();demux=demux_factory(source,cancel)
        if (gains or {}).get('original_video',1)!=0:original=demux.original_pcm(progress,cache=os.path.join(cache,'original-audio'))
        segments=list(plan.segments)
        if original is not None and original.frames:segments.insert(0,Segment(original,bus='original_video'))
        mixer=Mixer(segments,gains,duck_gain);tail=max(original.frames if original is not None else 0,milliseconds(plan.required_end),milliseconds(getattr(demux,'duration_ms',0)));packet_end=0
        with open(os.path.join(staging,'video.mkv'),'wb') as output:
            writer=writer_factory(demux,output)
            def audio_until(limit):
                while mixer.cursor<limit:
                    cancelled();count=min(2048,limit-mixer.cursor);start=mixer.cursor;payload=mixer.read(count)
                    writer.packet_ms(False,payload,start*1000/RATE,duration_ms=count*1000/RATE)
                    if progress:progress(mixer.cursor,None)
            for packet in demux.packets():
                cancelled();interleave=packet.get('dts_ms');audio_until(max(0,milliseconds(packet['pts_ms'] if interleave is None else interleave)))
                writer.packet_ms(True,packet['data'],packet['pts_ms'],packet.get('dts_ms'),packet.get('keyframe',False),packet.get('duration_ms',0))
                packet_end=max(packet_end,milliseconds(packet['pts_ms']+packet.get('duration_ms',0)))
            audio_until(max(tail,packet_end));cancelled();writer.finish();writer.close();writer=None
            output.flush();os.fsync(output.fileno())
        path=os.path.join(staging,'video.mkv');atomic_write(os.path.join(staging,'ready.json'),json_bytes({'profile':PROFILE,'key':key,'bytes':os.path.getsize(path),'sha256':file_digest(path),'descriptor':descriptor}))
        cancelled()
        if os.path.isdir(folder):
            existing=ready(folder,key)
            require(existing,'storage.corrupt_asset');return existing
        replace(staging,folder)
        return os.path.join(folder,'video.mkv')
    finally:
        if writer:writer.close()
        if demux:demux.close()
        if original is not None and hasattr(original,'close'):original.close()
        if os.path.isdir(staging):shutil.rmtree(staging)
