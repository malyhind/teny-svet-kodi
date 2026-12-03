"""ISO BMFF fragment metadata and encoded audio samples; no video/audio codec."""
from __future__ import absolute_import,division,unicode_literals
import struct
from .errors import TenyError,require
from .compressed_audio import AAC_RATES,frames

def uint(raw,offset,size=4):
    require(offset>=0 and offset+size<=len(raw),'source.invalid_hls')
    return struct.unpack_from({2:'>H',4:'>I',8:'>Q'}[size],raw,offset)[0]

def boxes(raw):
    position=0
    while position<len(raw):
        require(position+8<=len(raw),'source.invalid_hls')
        size=uint(raw,position);kind=raw[position+4:position+8];header=8
        if size==1:size=uint(raw,position+8,8);header=16
        elif size==0:size=len(raw)-position
        require(size>=header and position+size<=len(raw),'source.invalid_hls')
        yield kind,raw[position+header:position+size]
        position+=size

def child(raw,kind,required=True):
    value=next((body for name,body in boxes(raw) if name==kind),None)
    require(value is not None or not required,'source.invalid_hls');return value

def descriptors(raw):
    position=0
    while position<len(raw):
        tag=bytearray(raw[position:position+1])[0];position+=1;size=0
        for count in range(4):
            require(position<len(raw),'source.invalid_hls');value=bytearray(raw[position:position+1])[0];position+=1
            size=(size<<7)|(value&127)
            if not value&128:break
        else:raise TenyError('source.invalid_hls')
        require(position+size<=len(raw),'source.invalid_hls');body=raw[position:position+size];position+=size
        if tag==5:return body
        if tag==3:
            require(len(body)>=3,'source.invalid_hls');flags=bytearray(body)[2];skip=3
            if flags&128:skip+=2
            if flags&64:
                require(skip<len(body),'source.invalid_hls');skip+=1+bytearray(body)[skip]
            if flags&32:skip+=2
            value=descriptors(body[skip:])
            if value is not None:return value
        elif tag==4:
            require(len(body)>=13,'source.invalid_hls');value=descriptors(body[13:])
            if value is not None:return value
    return None

def config(raw):
    data=bytearray(raw);position=[0]
    def bits(count):
        value=0
        for unused in range(count):
            require(position[0]<len(data)*8,'source.invalid_hls');index=position[0];position[0]+=1
            value=(value<<1)|((data[index//8]>>(7-index%8))&1)
        return value
    def object_type():
        value=bits(5);return 32+bits(6) if value==31 else value
    def rate():
        index=bits(4)
        if index==15:return bits(24)
        require(index<len(AAC_RATES),'source.invalid_hls');return AAC_RATES[index]
    kind=object_type();frequency=rate();channels=bits(4)
    if kind in (5,29):rate();object_type()
    return {'codec':'aac','payload':'raw','config':raw,'rate':frequency,'channels':channels,'samples':1024}

class Input(object):
    def __init__(self,chunks,cancel=None,origin=0):self.chunks=iter(chunks);self.cancel=cancel;self.buffer=bytearray();self.position=origin;self.eof=False
    def read(self,count,optional=False):
        while len(self.buffer)<count and not self.eof:
            if self.cancel and self.cancel():raise TenyError('job.cancelled')
            try:self.buffer.extend(next(self.chunks))
            except StopIteration:self.eof=True
        if not self.buffer and optional:return None
        require(len(self.buffer)>=count,'audio.compressed_truncated')
        data=bytes(self.buffer[:count]);del self.buffer[:count];self.position+=count;return data
    def skip(self,count):
        require(count>=0,'source.invalid_hls')
        while count:
            size=min(65536,count);self.read(size);count-=size
    def close(self):
        if hasattr(self.chunks,'close'):self.chunks.close()
    def drain(self):
        self.position+=len(self.buffer);self.buffer=bytearray()
        for raw in self.chunks:
            if self.cancel and self.cancel():raise TenyError('job.cancelled')
            self.position+=len(raw)
        self.eof=True

class Movie(object):
    def __init__(self,initialization):
        self.tracks={};self.descriptions={};self.defaults={};self.time={};self.selected=None
        moov=child(initialization,b'moov')
        for kind,body in boxes(moov):
            if kind==b'mvex':
                for name,data in boxes(body):
                    if name==b'trex':self.defaults[uint(data,4)]={'description':uint(data,8),'duration':uint(data,12),'size':uint(data,16),'flags':uint(data,20)}
            if kind!=b'trak':continue
            tkhd=child(body,b'tkhd');track=uint(tkhd,20 if bytearray(tkhd)[0]==1 else 12)
            mdia=child(body,b'mdia');mdhd=child(mdia,b'mdhd');scale=uint(mdhd,20 if bytearray(mdhd)[0]==1 else 12)
            require(scale>0,'source.invalid_hls')
            handler=child(mdia,b'hdlr')[8:12]
            if handler!=b'soun':continue
            stsd=child(child(child(mdia,b'minf'),b'stbl'),b'stsd')
            require(uint(stsd,4)>0,'source.invalid_hls')
            entries=list(boxes(stsd[8:]));require(len(entries)==uint(stsd,4),'source.invalid_hls')
            descriptions={}
            for index,(entry_type,entry) in enumerate(entries,1):
                if entry_type!=b'mp4a':continue
                version=uint(entry,8,2);offset=28+(16 if version==1 else 36 if version==2 else 0)
                esds=child(entry[offset:],b'esds');asc=descriptors(esds[4:]);require(asc,'source.invalid_hls')
                descriptions[index]=dict(config(asc),timescale=scale)
            if descriptions:
                self.tracks[track]=descriptions[min(descriptions)];self.descriptions[track]=descriptions
                if self.selected is None:self.selected=track
        require(self.tracks,'audio.pcm_source_unavailable')
    def runs(self,moof,origin):
        packets=[];implicit=origin
        for kind,traf in boxes(moof):
            if kind!=b'traf':continue
            tfhd=child(traf,b'tfhd');flags=uint(tfhd,0)&0xffffff;track=uint(tfhd,4);position=8
            defaults=dict(self.defaults.get(track,{'description':1,'duration':0,'size':0,'flags':0}))
            base=origin if flags&0x20000 else implicit
            if flags&1:base=uint(tfhd,position,8);position+=8
            if flags&2:defaults['description']=uint(tfhd,position);position+=4
            for flag,key in ((8,'duration'),(16,'size'),(32,'flags')):
                if flags&flag:defaults[key]=uint(tfhd,position);position+=4
            tfdt=child(traf,b'tfdt',False)
            time=uint(tfdt,4,8 if bytearray(tfdt)[0]==1 else 4) if tfdt is not None else self.time.get(track,0)
            run_end=None
            for name,data in boxes(traf):
                if name!=b'trun':continue
                version=bytearray(data)[0];flags=uint(data,0)&0xffffff;count=uint(data,4);position=8
                offset=run_end if run_end is not None else base
                if flags&1:
                    offset=base+struct.unpack_from('>i',data,position)[0];position+=4
                first_flags=uint(data,position) if flags&4 else None
                if flags&4:position+=4
                for index in range(count):
                    duration=defaults['duration'];size=defaults['size'];composition=0;sample_flags=first_flags if index==0 and first_flags is not None else defaults['flags']
                    for flag,key in ((0x100,'duration'),(0x200,'size'),(0x400,'flags'),(0x800,'composition')):
                        if flags&flag:
                            value=uint(data,position);position+=4
                            if key=='duration':duration=value
                            elif key=='size':size=value
                            elif key=='flags':sample_flags=value
                            elif key=='composition':composition=value-(1<<32) if version==1 and value&(1<<31) else value
                    require(duration>0 and size>0 and offset>=0,'source.invalid_hls')
                    if track==self.selected:
                        spec=self.descriptions[track].get(defaults['description']);require(spec,'audio.pcm_source_unavailable')
                        packets.append(dict(spec,offset=offset,bytes=size,pts_ms=(time+composition)*1000./spec['timescale'],dts_ms=time*1000./spec['timescale'],keyframe=not bool(sample_flags&0x10000),duration_ms=duration*1000./spec['timescale']))
                    time+=duration;offset+=size
                run_end=offset
            if run_end is not None:implicit=run_end
            self.time[track]=time
        return sorted(packets,key=lambda p:p['offset'])
    def frames(self,chunks,cancel=None,origin=0):
        source=Input(chunks,cancel,origin);packets=[]
        try:
            while True:
                start=source.position;raw=source.read(8,True)
                if raw is None:break
                size=uint(raw,0);kind=raw[4:8];header=8
                if size==1:size=uint(source.read(8),0,8);header=16
                require(size==0 or size>=header,'source.invalid_hls')
                if kind==b'moof':
                    require(not packets and size>0,'source.invalid_hls');packets=self.runs(source.read(size-header),start)
                elif kind==b'mdat':
                    end=start+size if size else None;remaining=[]
                    for packet in packets:
                        if end is not None and packet['offset']>=end:remaining.append(packet);continue
                        require(packet['offset']>=source.position and (end is None or packet['offset']+packet['bytes']<=end),'source.invalid_hls')
                        source.skip(packet['offset']-source.position);data=source.read(packet['bytes'])
                        yield dict(packet,data=data)
                    packets=remaining
                    if end is not None:source.skip(end-source.position)
                    else:source.drain()
                else:
                    require(size>0,'source.invalid_hls');source.skip(size-header)
            require(not packets,'audio.compressed_truncated')
        finally:source.close()
