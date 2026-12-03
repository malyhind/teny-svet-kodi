"""Seekable Matroska stream copy + signed PCM. RFC9559; no media encoder."""
from __future__ import absolute_import,division,unicode_literals
import os,struct,tempfile
from .errors import require

def unsigned(value,width=None):
    require(value>=0,'media.container_value');width=width or max(1,(value.bit_length()+7)//8)
    return bytes(bytearray((value>>(8*i))&255 for i in reversed(range(width))))
def size(value,width=None):
    width=width or next(n for n in range(1,9) if value<(1<<(7*n))-1)
    require(0<=value<(1<<(7*width))-1,'media.container_value');return unsigned((1<<(7*width))|value,width)
def element(ident,data):return unsigned(ident)+size(len(data))+data
def integer(ident,value,width=None):return element(ident,unsigned(value,width))
def string(ident,value):return element(ident,value.encode('utf8'))

class Output(object):
    def __init__(self,demux,output):
        self.output=output;self.spec=demux.video_spec;self.cluster=None;self.duration=0;self.positions={};self.closed=False;self.finished=False
        self.cues=tempfile.TemporaryFile(dir=os.path.dirname(getattr(output,'name','')) or None)
        try:
            header=integer(0x4286,1)+integer(0x42f7,1)+integer(0x42f2,4)+integer(0x42f3,8)+string(0x4282,'matroska')+integer(0x4287,4)+integer(0x4285,2)
            output.write(element(0x1a45dfa3,header));output.write(unsigned(0x18538067));self.segment_size=output.tell();output.write(b'\x01'+b'\xff'*7);self.base=output.tell()
            self.seek=output.tell();output.write(self.seek_head())
            self.positions[0x1549a966]=output.tell()-self.base
            data=element(0x1549a966,integer(0x2ad7b1,1000000)+element(0x4489,struct.pack('>d',0))+string(0x4d80,'teny-python-data')+string(0x5741,'teny'))
            self.duration_position=output.tell()+data.index(b'\x44\x89\x88')+3;output.write(data)
            self.positions[0x1654ae6b]=output.tell()-self.base;output.write(self.tracks())
        except BaseException:self.close();raise
    def seek_head(self):
        return element(0x114d9b74,b''.join(element(0x4dbb,element(0x53ab,unsigned(i))+integer(0x53ac,self.positions.get(i,0),8)) for i in (0x1549a966,0x1654ae6b,0x1c53bb6b)))
    def tracks(self):
        spec=self.spec
        def core(n,kind,codec):return integer(0xd7,n)+integer(0x73c5,n)+integer(0x83,kind)+integer(0x9c,0)+string(0x86,codec)
        video=integer(0xb0,spec['width'])+integer(0xba,spec['height']);n,d=spec.get('aspect',(1,1))
        if n!=d:video+=integer(0x54b2,3)+integer(0x54b0,spec['width']*n)+integer(0x54ba,spec['height']*d)
        body=core(1,1,spec['codec_id'])+element(0xe0,video)
        if spec.get('private'):body+=element(0x63a2,spec['private'])
        rate=spec.get('frame_rate')
        if rate and rate[0] and rate[1]:body+=integer(0x23e383,int(round(1000000000.*rate[1]/rate[0])))
        audio=element(0xe1,element(0xb5,struct.pack('>d',48000))+integer(0x9f,2)+integer(0x6264,16))
        return element(0x1654ae6b,element(0xae,body)+element(0xae,core(2,2,'A_PCM/INT/LIT')+audio))
    def patch(self,position,data):
        current=self.output.tell();self.output.seek(position);self.output.write(data);self.output.seek(current)
    def end_cluster(self):
        if self.cluster is not None:
            self.patch(self.cluster+4,size(self.output.tell()-self.cluster-12,8));self.cluster=None
    def start_cluster(self,stamp):
        self.end_cluster();self.cluster=self.output.tell();self.cluster_stamp=max(0,stamp)
        self.output.write(unsigned(0x1f43b675)+b'\x01'+b'\xff'*7+integer(0xe7,self.cluster_stamp))
    def packet_ms(self,video,data,pts_ms,dts_ms=None,keyframe=True,duration_ms=0):
        require(not self.finished and not self.closed,'media.container_state');stamp=int(round(pts_ms))
        if video and self.spec.get('use_dts'):
            require(dts_ms is not None or keyframe,'media.decode_timestamp_required')
            stamp=int(round(pts_ms if dts_ms is None else dts_ms))
        if self.cluster is None or video and keyframe or abs(stamp-self.cluster_stamp)>30000 or stamp-self.cluster_stamp>5000:self.start_cluster(stamp)
        block=struct.pack('>BhB',0x81 if video else 0x82,stamp-self.cluster_stamp,0)+data
        if video:
            body=element(0xa1,block)
            if duration_ms>0:body+=integer(0x9b,max(1,int(round(duration_ms))))
            if not keyframe:body+=element(0xfb,b'\0') # RFC9559: unknown references, not an independently decodable frame.
            self.output.write(element(0xa0,body))
            if keyframe and stamp>=0:
                cue=integer(0xb3,stamp)+element(0xb7,integer(0xf7,1)+integer(0xf1,self.cluster-self.base))
                self.cues.write(element(0xbb,cue))
        else:self.output.write(element(0xa3,block[:3]+b'\x80'+block[4:]))
        self.duration=max(self.duration,pts_ms+duration_ms)
    def finish(self):
        require(not self.finished and not self.closed,'media.container_state');self.end_cluster();self.positions[0x1c53bb6b]=self.output.tell()-self.base
        length=self.cues.tell();self.cues.seek(0);self.output.write(unsigned(0x1c53bb6b)+size(length,8))
        while True:
            data=self.cues.read(65536)
            if not data:break
            self.output.write(data)
        self.patch(self.seek,self.seek_head());self.patch(self.duration_position,struct.pack('>d',self.duration));self.patch(self.segment_size,size(self.output.tell()-self.base,8));self.finished=True
    def close(self):
        if not self.closed:self.closed=True;self.cues.close()
