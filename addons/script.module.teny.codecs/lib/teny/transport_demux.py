"""Finite local transport-stream port; compressed pictures, system-decoded PCM."""
from __future__ import absolute_import,division,unicode_literals
import collections,itertools
from .transport_video import file_packets
from .video_headers import video_spec
from .video_packets import length_prefixed,units,ParameterState
from .errors import TenyError,require

class Demux(object):
    def __init__(self,path,cancel=None,packet_factory=None,decoder=None):
        self.path,self.cancel=path,cancel;self.local=None
        if packet_factory is None and path.lower().endswith('.m3u8'):
            from .local_hls_video import Local
            self.local=Local(path,cancel);packet_factory=lambda path,cancel:self.local.records()
        self.packet_factory=packet_factory or file_packets;self.decoder=decoder;self.closed=False;self.video_spec=None;self.origin_ms=None;self.duration_ms=0;self.audio=False;last_video=0
        iterator=self.records()
        try:
            for packet in iterator:
                self.origin_ms=packet['pts_ms'] if self.origin_ms is None else min(self.origin_ms,packet['pts_ms']);self.duration_ms=max(self.duration_ms,packet['pts_ms']+packet.get('duration_ms',0))
                if packet['codec'] in ('aac','mp3'):self.audio=True
                else:
                    last_video=max(last_video,packet['pts_ms'])
                    if self.video_spec is None:self.video_spec=packet.get('video_spec') or video_spec(packet['codec'],packet['data'])
                    elif packet.get('video_spec'):require(packet['video_spec']['codec_id']==self.video_spec['codec_id'],'media.codec_changed')
        finally:iterator.close()
        require(self.video_spec is not None,'source.video_unavailable');self.origin_ms=self.origin_ms or 0
        rate=self.video_spec.get('frame_rate');self.frame_ms=1000.*rate[1]/rate[0] if rate else 0;self.duration_ms=max(self.duration_ms,last_video+self.frame_ms)-self.origin_ms
    def records(self):return self.packet_factory(self.path,self.cancel)
    def packets(self):
        iterator=self.records();previous=None;last_duration=self.frame_ms;parameters=ParameterState(self.video_spec)
        try:
            for packet in iterator:
                if packet['codec'] in ('aac','mp3'):continue
                if previous is not None:
                    if packet['dts_ms'] is not None and previous['dts_ms'] is not None:last_duration=max(0,packet['dts_ms']-previous['dts_ms'])
                    previous.setdefault('duration_ms',last_duration);yield self.convert(previous,parameters)
                previous=packet
            if previous is not None:previous.setdefault('duration_ms',last_duration);yield self.convert(previous,parameters)
        finally:iterator.close()
    def convert(self,packet,parameters):
        if packet.get('video_spec'):
            parameters.configure(packet['video_spec'],packet.get('configuration_reset',False));data=length_prefixed(packet['data'],packet['video_spec'].get('length_size',4),annexb=False);key=packet['keyframe']
        else:
            parts=units(packet['data']);require(parts,'media.invalid_codec_data')
            key=any((bytearray(p)[0]&31)==5 for p in parts if p) if packet['codec']=='h264' else any(16<=((bytearray(p)[0]>>1)&63)<=21 for p in parts if p);data=length_prefixed(packet['data'])
        data=parameters.packet(data,key)
        return dict(data=data,pts_ms=packet['pts_ms']-self.origin_ms,dts_ms=packet['dts_ms']-self.origin_ms if packet['dts_ms'] is not None else None,keyframe=key,duration_ms=packet['duration_ms'])
    def audio_frames(self):
        from .compressed_audio import frames
        iterator=self.records()
        def audio():
            try:
                for packet in iterator:
                    if packet['codec'] in ('aac','mp3'):yield packet
            finally:iterator.close()
        source=audio()
        try:
            for raw,packets in itertools.groupby(source,lambda p:p.get('payload')=='raw'):
                if raw:
                    for packet in packets:yield packet
                    continue
                anchors=collections.deque();offset=[0];stamp=None
                def encoded():
                    for packet in packets:anchors.append((offset[0],packet['pts_ms']));offset[0]+=len(packet['data']);yield packet['data']
                framed=frames(encoded(),self.cancel)
                try:
                    for frame in framed:
                        while anchors and anchors[0][0]<=frame['byte_offset']:stamp=anchors.popleft()[1]
                        require(stamp is not None,'media.timestamp_missing');duration=frame['samples']*1000./frame['rate'];frame.update(pts_ms=stamp,duration_ms=duration);stamp+=duration;yield frame
                finally:framed.close()
        finally:source.close()
    def original_pcm(self,progress=None,cache=None):
        import array
        from .audio import Pcm
        if not self.audio:return Pcm(array.array('f'))
        from .windows_transform import records
        from .pcm_resample import convert
        from .host_ffmpeg import timed_blocks
        from .pcm_store import prepare
        from .storage import file_digest
        def produce():
            iterator=timed_blocks(convert((self.decoder or records)(self.audio_frames(),self.cancel),self.cancel),self.origin_ms,1)
            try:
                for block in iterator:yield block
            finally:iterator.close()
        if cache is not None:return prepare(cache,{'source':self.local.fingerprint() if self.local else file_digest(self.path),'decoder':'windows-mft-local-container-1','origin_ms':self.origin_ms},produce,self.cancel,progress)
        values=array.array('f');iterator=produce()
        try:
            for block in iterator:values.extend(block)
        finally:iterator.close()
        return Pcm(values)
    def close(self):self.closed=True
