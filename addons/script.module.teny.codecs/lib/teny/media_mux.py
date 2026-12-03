"""Matroska stream copy plus one mixed PCM track (RFC 8794 / RFC 9559).

Video stays compressed and is decoded by Kodi. Audio is 48 kHz stereo S16LE,
so mixing does not require a private AAC encoder. Timestamps share one origin.
"""
from __future__ import absolute_import,division,unicode_literals
import math,struct
from .audio import RATE
from .errors import require,TenyError

def unsigned(value,width=None):
    require(value>=0,'media.negative_integer')
    width=width or max(1,(int(value).bit_length()+7)//8)
    return bytes(bytearray((int(value)>>(8*i))&255 for i in range(width-1,-1,-1)))
def vint(value):
    for width in range(1,9):
        if value<(1<<(7*width))-1:return unsigned((1<<(7*width))|value,width)
    raise TenyError('media.ebml_size')
def element(ident,data):return unsigned(ident)+vint(len(data))+data
def integer(ident,value):return element(ident,unsigned(value))
def floating(ident,value):return element(ident,struct.pack('>d',value))
def text_element(ident,value):return element(ident,value.encode('ascii'))
def ticks(milliseconds):return int(math.floor(float(milliseconds)+.5))

CODECS={'h264':'V_MPEG4/ISO/AVC','hevc':'V_MPEGH/ISO/HEVC','vp8':'V_VP8','vp9':'V_VP9','mpeg4':'V_MPEG4/ISO/ASP','mpeg1video':'V_MPEG1','mpeg2video':'V_MPEG2','av1':'V_AV1','theora':'V_THEORA','mjpeg':'V_MJPEG'}

class Matroska(object):
    def __init__(self,video=None,duration_ms=None):
        self.video,self.duration=video,duration_ms;self.cluster_time=0;self.position=0;self.cues=[]
    def header(self):
        ebml=element(0x1a45dfa3,integer(0x4286,1)+integer(0x42f7,1)+integer(0x42f2,4)+integer(0x42f3,8)+text_element(0x4282,'matroska')+integer(0x4287,4)+integer(0x4285,2))
        info=integer(0x2ad7b1,1000000)+text_element(0x4d80,'TenySvet Python')+text_element(0x5741,'TenySvet Python')
        if self.duration is not None:info+=floating(0x4489,self.duration)
        tracks=[]
        if self.video:
            video=self.video;codec=CODECS.get(video['codec']);require(codec,'media.video_codec_mapping',codec=video['codec'])
            entry=integer(0xd7,1)+integer(0x73c5,1)+integer(0x83,1)+integer(0x9c,0)+text_element(0x86,codec)
            private=video.get('private',b'')
            if private:entry+=element(0x63a2,private)
            dimensions=integer(0xb0,video['width'])+integer(0xba,video['height'])
            sar=video.get('sample_aspect_ratio')
            if sar and sar[0]>0 and sar[1]>0:dimensions+=integer(0x54b0,int(video['width']*sar[0]/sar[1]+.5))+integer(0x54ba,video['height'])
            if video.get('default_duration_ns'):entry+=integer(0x23e383,video['default_duration_ns'])
            tracks.append(element(0xae,entry+element(0xe0,dimensions)))
        audio=integer(0xd7,2)+integer(0x73c5,2)+integer(0x83,2)+integer(0x9c,0)+text_element(0x86,'A_PCM/INT/LIT')+element(0xe1,floating(0xb5,RATE)+integer(0x9f,2)+integer(0x6264,16))
        tracks.append(element(0xae,audio));metadata=element(0x1549a966,info)+element(0x1654ae6b,b''.join(tracks))
        self.position=len(metadata)
        return ebml+unsigned(0x18538067)+b'\x01'+b'\xff'*7+metadata
    def packet(self,track,payload,pts_ms,dts_ms=None,keyframe=True,duration_ms=None):
        pts=ticks(pts_ms);dts=pts if dts_ms is None else ticks(dts_ms);base=max(0,dts)
        # A cluster is independently sized. Decode order follows packet order;
        # the signed relative timestamp preserves B-frame presentation order.
        relative=pts-base
        require(-32768<=relative<=32767,'media.timestamp_span')
        flags=0x80 if keyframe else 0;block=vint(track)+struct.pack('>hB',relative,flags)+payload
        content=integer(0xe7,base)+element(0xa3,block)
        result=element(0x1f43b675,content)
        if track==1 and keyframe:self.cues.append((max(0,pts),self.position))
        self.position+=len(result);return result
    def index(self):
        points=[]
        for timestamp,position in sorted(self.cues):points.append(element(0xbb,integer(0xb3,timestamp)+element(0xb7,integer(0xf7,1)+integer(0xf1,position))))
        return element(0x1c53bb6b,b''.join(points)) if points else b''

def mixed_chunks(video,packets,mixer,frames,cancel=None,origin_ms=0,chunk_frames=1024,with_index=True):
    """Interleave unchanged packets with the mixer by DTS, not frame arrival.

    packets contain presentation/decode times on the source's common clock.
    mixer.cursor and frames are sample counts on that same clock. Origin is
    subtracted from both tracks, including a restarted/seek generation.
    """
    writer=Matroska(video,max(0,frames*1000/RATE-origin_ms));yield writer.header()
    packets=iter(packets);packet=next(packets,None);cursor=mixer.cursor
    while packet is not None or cursor<frames:
        if cancel and cancel():raise TenyError('job.cancelled')
        audio_time=cursor*1000/RATE
        if packet is not None and (cursor>=frames or packet.get('dts_ms',packet['pts_ms'])<=audio_time):
            yield writer.packet(1,packet['data'],packet['pts_ms']-origin_ms,packet.get('dts_ms',packet['pts_ms'])-origin_ms,packet.get('keyframe',False),packet.get('duration_ms'))
            packet=next(packets,None)
        else:
            count=min(chunk_frames,frames-cursor);data=mixer.read(count)
            require(len(data)==count*4,'media.pcm_block')
            yield writer.packet(2,data,audio_time-origin_ms,keyframe=True);cursor+=count
    if with_index:yield writer.index()
