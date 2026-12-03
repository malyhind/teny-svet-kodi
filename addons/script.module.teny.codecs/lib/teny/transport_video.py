"""MPEG-TS tables/PES data, timestamps and compressed payloads; no decoder."""
from __future__ import absolute_import,division,unicode_literals
from .errors import require,TenyError
from .hls_audio import TransportStream

WRAP=1<<33
VIDEO={0x1b:'h264',0x24:'hevc',2:'mpeg2',1:'mpeg1',0x10:'mpeg4'}
AUDIO={15:'aac',3:'mp3',4:'mp3'}

class Program(TransportStream):
    def __init__(self):
        TransportStream.__init__(self);self.streams={};self.video=None
    def parse_sections(self,pid):
        # Retain only complete PMT rows while the existing parser validates
        # CRC, current_next, pointers, lengths and program membership.
        raw=bytes(self.sections[pid]);rows=[];position=0
        while position+3<=len(raw):
            data=bytearray(raw[position:]);size=3+((data[1]&15)<<8)+data[2]
            if size>len(data) or data[0]==255:break
            if pid==self.pmt and data[0]==2 and size>=16 and data[5]&1:
                offset=12+((data[10]&15)<<8)+data[11];streams={}
                while offset<size-4:
                    require(offset+5<=size-4,'source.invalid_hls');kind=data[offset];stream=((data[offset+1]&31)<<8)|data[offset+2]
                    streams[stream]=VIDEO.get(kind) or AUDIO.get(kind);offset+=5+((data[offset+3]&15)<<8)+data[offset+4]
                require(offset==size-4,'source.invalid_hls');rows.append(streams)
            position+=size
        TransportStream.parse_sections(self,pid)
        for streams in rows:
            self.streams=streams;self.video=next((pid for pid,kind in sorted(streams.items()) if kind in VIDEO.values()),None)

def timestamp(data):
    data=bytearray(data);require(len(data)==5 and data[0]&1 and data[2]&1 and data[4]&1,'media.timestamp_missing')
    return ((data[0]>>1)&7)<<30 | data[1]<<22 | (data[2]>>1)<<15 | data[3]<<7 | data[4]>>1

def unwrap(value,previous):
    if previous is None:return value
    return previous+((value-previous+WRAP//2)%WRAP-WRAP//2)

class Pes(object):
    def __init__(self):self.program=Program();self.buffer=bytearray();self.pending={};self.counters={};self.times={};self.reference=None
    def sample(self,pid):
        raw=self.pending.pop(pid,None)
        if raw is None:return None
        require(len(raw)>=9 and raw[:3]==b'\0\0\x01' and raw[6]&0xc0==0x80,'source.invalid_hls')
        length=(raw[4]<<8)|raw[5];skip=9+raw[8]
        require(skip<=len(raw) and (not length or length+6<=len(raw)),'audio.compressed_truncated')
        end=length+6 if length else len(raw);require(skip<=end,'source.invalid_hls');flags=(raw[7]>>6)&3
        require(flags in (2,3) and skip>=(19 if flags==3 else 14),'media.timestamp_missing')
        require(raw[9]>>4==flags and (flags!=3 or raw[14]>>4==1),'media.timestamp_missing')
        pts=timestamp(raw[9:14]);dts=timestamp(raw[14:19]) if flags==3 else None
        anchor=unwrap(dts if dts is not None else pts,self.times.get(pid,self.reference));self.times[pid]=anchor;self.reference=anchor;pts=unwrap(pts,anchor)
        return {'pid':pid,'codec':self.program.streams[pid],'data':bytes(raw[skip:end]),'pts_ms':pts/90.,'dts_ms':anchor/90. if dts is not None else None}
    def packets(self,chunks,cancel=None):
        try:
            for raw in chunks:
                self.buffer.extend(raw);position=0
                while position+188<=len(self.buffer):
                    if cancel and cancel():raise TenyError('job.cancelled')
                    packet=self.buffer[position:position+188];position+=188
                    require(packet[0]==0x47 and not packet[1]&128,'source.invalid_hls');pid=((packet[1]&31)<<8)|packet[2]
                    mode=(packet[3]>>4)&3;require(mode,'source.invalid_hls');start=bool(packet[1]&64);offset=4
                    if mode&2:
                        offset+=packet[4]+1;require(offset<=188,'source.invalid_hls')
                        if packet[4] and packet[5]&128:self.counters.pop(pid,None)
                    if not mode&1 or pid not in (0,self.program.pmt,self.program.video,self.program.audio):continue
                    require(not packet[3]&0xc0,'source.restricted');data=packet[offset:]
                    if pid in (0,self.program.pmt):self.program.section(pid,data,start);continue
                    counter=packet[3]&15;previous=self.counters.get(pid)
                    if previous is not None:
                        if counter==previous[0] and bytes(packet)==previous[1]:continue
                        require(counter==(previous[0]+1)%16,'audio.live_disconnected')
                    self.counters[pid]=(counter,bytes(packet))
                    if start:
                        sample=self.sample(pid)
                        if sample is not None:yield sample
                        self.pending[pid]=bytearray()
                    if pid in self.pending:self.pending[pid].extend(data)
                if position:del self.buffer[:position]
            require(not self.buffer,'audio.compressed_truncated')
            for pid in sorted(list(self.pending)):
                sample=self.sample(pid)
                if sample is not None:yield sample
        finally:
            if hasattr(chunks,'close'):chunks.close()

def file_packets(path,cancel=None):
    def chunks():
        with open(path,'rb') as source:
            while True:
                raw=source.read(188*64)
                if not raw:return
                yield raw
    return Pes().packets(chunks(),cancel)
