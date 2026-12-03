"""MPEG Layer3 and ADTS framing; decoding belongs to an installed codec.

Header arithmetic follows MPEG audio syntax, not the size of a network read.
ID3 metadata is discarded incrementally, including large attached pictures.
"""
from __future__ import absolute_import,division,unicode_literals
import struct
from .compat import binary_type
from .errors import TenyError,require

AAC_RATES=(96000,88200,64000,48000,44100,32000,24000,22050,16000,12000,11025,8000,7350)
MP3_RATES=(44100,48000,32000)
MP3_BITRATES=((0,32,40,48,56,64,80,96,112,128,160,192,224,256,320,0),
              (0,8,16,24,32,40,48,56,64,80,96,112,128,144,160,0))

def header(raw):
    value=bytearray(raw)
    if len(value)<4 or value[0]!=255:return None
    # ADTS layer bits are zero; Layer3 bits are01. Check the reserved fields.
    if value[1]&0xf6==0xf0 and len(value)>=7:
        index=(value[2]>>2)&15;channels=((value[2]&1)<<2)|(value[3]>>6)
        if index>=len(AAC_RATES):return None
        size=((value[3]&3)<<11)|(value[4]<<3)|(value[5]>>5)
        prefix=7 if value[1]&1 else 9
        if size<prefix:return None
        profile=(value[2]>>6)+1;config=(profile<<11)|(index<<7)|(channels<<3)
        return {'codec':'aac','rate':AAC_RATES[index],'channels':channels,'bytes':size,'samples':1024*((value[6]&3)+1),
                'config':struct.pack('>H',config),'header_bytes':prefix}
    if value[1]&0xe0!=0xe0:return None
    version=(value[1]>>3)&3;layer=(value[1]>>1)&3;index=(value[2]>>2)&3;bitrate=value[2]>>4
    if version==1 or layer!=1 or index==3 or bitrate==15:return None
    low=version!=3;rate=MP3_RATES[index]//(4 if version==0 else 2 if low else 1)
    bit_rate=MP3_BITRATES[int(low)][bitrate]*1000;padding=(value[2]>>1)&1
    size=(72 if low else 144)*bit_rate//rate+padding if bit_rate else 0
    return {'codec':'mp3','rate':rate,'channels':1 if value[3]>>6==3 else 2,'bytes':size,'samples':576 if low else 1152,
            'bit_rate':bit_rate,'padding':padding,'version':version,'crc':not bool(value[1]&1),'header_bytes':4}

class _RestartFrame(Exception):pass

class Framer(object):
    def __init__(self,chunks,cancel=None,discontinuities=None):
        self.chunks=iter(chunks);self.cancel=cancel;self.buffer=bytearray();self.eof=False;self.skip=0;self.stamp=0
        self.free_size=None
        self.free_key=None;self.first_frame=True
        self.offset=0
        self.discontinuities=discontinuities;self.discontinuous=False
    def boundary(self,size):
        points=self.discontinuities
        if not points:return False
        while points and points[0]<=self.offset:
            points.pop(0);self.first_frame=True;self.free_size=self.free_key=None;self.discontinuous=True
        if points and self.offset<points[0]<self.offset+size:
            count=points[0]-self.offset;del self.buffer[:count];self.offset+=count
            self.boundary(0);return True
        return False
    def fill(self,count):
        while len(self.buffer)<count and not self.eof:
            if self.cancel and self.cancel():raise TenyError('job.cancelled')
            try:raw=next(self.chunks)
            except StopIteration:self.eof=True;break
            require(isinstance(raw,(binary_type,bytearray)),'audio.compressed_header')
            if self.skip:
                amount=min(self.skip,len(raw));self.skip-=amount;raw=raw[amount:];self.offset+=amount
            self.buffer.extend(raw)
        return len(self.buffer)>=count
    def metadata(self):
        if self.buffer[:3]==b'ID3':
            require(self.fill(10),'audio.compressed_truncated')
            require(all(v<128 for v in self.buffer[6:10]),'audio.compressed_header')
            size=10+sum(self.buffer[6+i]<<(21-7*i) for i in range(4))
            if self.buffer[3]==4 and self.buffer[5]&16:size+=10
            self.first_frame=True
        elif self.buffer[:3]==b'TAG':size=128
        else:return False
        count=min(size,len(self.buffer));del self.buffer[:count];self.skip=size-count;self.offset+=count
        if self.skip:
            self.fill(1);require(not self.skip,'audio.compressed_truncated')
        return True
    def free_format(self,info):
        key=(info['version'],info['rate'])
        if self.free_key!=key:self.free_size=None;self.free_key=key
        if self.free_size is not None:return self.free_size+info['padding']
        # The same bounded probe budget used for resident live decoding. This
        # applies only to locating unknown free-format frame boundaries.
        for offset in range(4,65536):
            if self.cancel and self.cancel():raise TenyError('job.cancelled')
            filled=self.fill(offset+7)
            if self.boundary(offset+7):raise _RestartFrame()
            if not filled:break
            other=header(self.buffer[offset:offset+7])
            if not other or other['codec']!='mp3' or other['bytes'] or other['version']!=info['version'] or other['rate']!=info['rate']:continue
            base=offset-info['padding'];third=offset+base+other['padding']
            if not self.fill(third+7):continue
            last=header(self.buffer[third:third+7])
            if last and last['codec']=='mp3' and not last['bytes'] and last['version']==info['version'] and last['rate']==info['rate']:
                self.free_size=base;return offset
        raise TenyError('audio.compressed_header')
    def frames(self):
        try:
            while self.fill(3):
                if self.cancel and self.cancel():raise TenyError('job.cancelled')
                if self.metadata():continue
                if not self.fill(7):raise TenyError('audio.compressed_truncated')
                if self.boundary(7):continue
                info=header(self.buffer[:7])
                if info is None:
                    # Permit frame synchronization after a discontinuity;
                    # never retain the already discarded encoded bytes.
                    del self.buffer[0];self.offset+=1;continue
                try:size=info['bytes'] or self.free_format(info)
                except _RestartFrame:continue
                require(size>=info['header_bytes'],'audio.compressed_truncated')
                filled=self.fill(size)
                if self.boundary(size):continue
                require(filled,'audio.compressed_truncated')
                info=dict(info,data=bytes(self.buffer[:size]),pts_ms=self.stamp,byte_offset=self.offset);del self.buffer[:size];self.offset+=size
                if self.first_frame and info['codec']=='mp3':
                    side=(17 if info['channels']==1 else 32) if info['version']==3 else (9 if info['channels']==1 else 17)
                    offset=4+(2 if info['crc'] else 0)+side
                    if info['data'][offset:offset+4] in (b'Xing',b'Info') or info['data'][36:40]==b'VBRI':continue
                self.first_frame=False
                if self.discontinuous:info['discontinuity']=True;self.discontinuous=False
                self.stamp+=info['samples']*1000./info['rate'];yield info
            require(not self.buffer and not self.skip,'audio.compressed_truncated')
        finally:
            if hasattr(self.chunks,'close'):self.chunks.close()

def frames(chunks,cancel=None):return Framer(chunks,cancel).frames()
