"""Seek-based M4A tables; metadata memory is independent of track duration.

QuickTime sample atoms / ISO BMFF stsc, stsz/stz2, stco/co64 and stts.
Only the selected local/VFS file is read; external references are forbidden.
"""
from __future__ import absolute_import,division,unicode_literals
import struct
from .errors import TenyError,require
try:iter_range=xrange
except NameError:iter_range=range

class Source(object):
    def __init__(self,source,cancel=None):
        self.source,self.cancel=source,cancel;source.seek(0,2);self.length=source.tell();self.maximum_read=0
        self.movie=self.child((0,self.length),b'moov');mvhd=self.child(self.movie,b'mvhd')
        self.movie_scale=self.integer(mvhd[0]+(20 if self.integer(mvhd[0],1)==1 else 12),4)
        require(self.movie_scale>0,'audio.compressed_header');self.track=self.tables=None
        for kind,body,end in self.atoms(self.movie):
            if kind!=b'trak':continue
            mdia=self.child((body,end),b'mdia');handler=self.child(mdia,b'hdlr')
            if self.read(handler[0]+8,4)!=b'soun':continue
            mdhd=self.child(mdia,b'mdhd');wide=self.integer(mdhd[0],1)==1
            scale=self.integer(mdhd[0]+(20 if wide else 12),4);require(scale>0,'audio.compressed_header')
            minimum=self.child(mdia,b'minf');tables=self.child(minimum,b'stbl');descriptions=self.child(tables,b'stsd')
            if any(k in (b'alac',b'mp4a') for k,b,e in self.atoms((descriptions[0]+8,descriptions[1]))):
                self.track=(body,end);self.minimum=minimum;self.tables=tables;self.scale=scale;break
        require(self.track,'audio.decoder_unavailable')
        self.sizes=self.child(self.tables,b'stsz',False);self.compact=self.sizes is None
        if self.compact:self.sizes=self.child(self.tables,b'stz2')
        p,end=self.sizes;self.fixed=0 if self.compact else self.integer(p+4,4)
        self.size_bits=self.integer(p+7,1) if self.compact else 32
        self.count=self.integer(p+8,4)
        require(self.count>0 and self.size_bits in (4,8,16,32),'audio.compressed_header')
        require(self.fixed or p+12+(self.count*self.size_bits+7)//8<=end,'audio.compressed_truncated')
        self.offsets=self.child(self.tables,b'stco',False);self.offset_width=4
        if self.offsets is None:self.offsets=self.child(self.tables,b'co64');self.offset_width=8
        self.chunks=self.table(self.offsets,self.offset_width)
        self.chunk_map=self.child(self.tables,b'stsc');self.chunk_rows=self.table(self.chunk_map,12)
        self.timing=self.child(self.tables,b'stts');self.time_rows=self.table(self.timing,8)
        require(self.chunks and self.chunk_rows and self.time_rows,'audio.compressed_header')
        self.last_description=None;self.description_cache=None
    def check(self):
        if self.cancel and self.cancel():raise TenyError('job.cancelled')
    def read(self,offset,count):
        self.check();require(offset>=0 and count>=0 and offset+count<=self.length,'audio.compressed_truncated')
        self.source.seek(offset);parts=[]
        while count:
            self.check();size=min(count,65536);raw=self.source.read(size)
            require(raw and len(raw)<=size,'audio.compressed_truncated');parts.append(raw);count-=len(raw);self.maximum_read=max(self.maximum_read,len(raw))
        return b''.join(parts)
    def integer(self,offset,width):
        raw=bytearray(self.read(offset,width));value=0
        for byte in raw:value=(value<<8)|byte
        return value
    def atoms(self,bounds):
        position,end=bounds
        while position<end:
            require(position+8<=end,'audio.compressed_truncated');size=self.integer(position,4);kind=self.read(position+4,4);header=8
            if size==1:size=self.integer(position+8,8);header=16
            elif size==0:size=end-position
            require(size>=header and position+size<=end,'audio.compressed_truncated')
            yield kind,position+header,position+size;position+=size
    def child(self,bounds,kind,required=True):
        for key,start,end in self.atoms(bounds):
            if key==kind:return start,end
        if required:raise TenyError('audio.compressed_header',detail={'atom':kind.decode('ascii','replace')})
        return None
    def table(self,bounds,width):
        start,end=bounds;require(start+8<=end,'audio.compressed_truncated');count=self.integer(start+4,4)
        require(start+8+count*width<=end,'audio.compressed_truncated');return count
    def sample_size(self,index):
        if self.fixed:return self.fixed
        position=self.sizes[0]+12+index*self.size_bits//8
        value=self.integer(position,1 if self.size_bits==4 else self.size_bits//8)
        return (value>>(0 if index&1 else 4))&15 if self.size_bits==4 else value
    def description(self,index):
        if index==self.last_description:return self.description_cache
        table=self.child(self.tables,b'stsd');entries=self.integer(table[0]+4,4)
        require(1<=index<=entries,'audio.compressed_header');selected=None
        for number,entry in enumerate(self.atoms((table[0]+8,table[1])),1):
            if number==index:selected=entry;break
        require(selected,'audio.compressed_header');kind,start,end=selected
        require(kind in (b'alac',b'mp4a'),'audio.decoder_unavailable');require(start+28<=end,'audio.compressed_truncated')
        reference=self.integer(start+6,2);version=self.integer(start+8,2)
        dinf=self.child(self.minimum,b'dinf',False)
        if dinf:
            dref=self.child(dinf,b'dref');found=False
            for number,(key,a,b) in enumerate(self.atoms((dref[0]+8,dref[1])),1):
                if number==reference:require(self.integer(a,4)&1,'source.restricted');found=True;break
            require(found,'source.restricted')
        else:require(reference==1,'source.restricted')
        offset=start+28+(16 if version==1 else 36 if version==2 else 0)
        require(version in (0,1,2) and offset<=end,'audio.compressed_header')
        if kind==b'alac':
            cookie=self.child((offset,end),b'alac');require(cookie[1]-cookie[0]>=28,'audio.compressed_header')
            spec={'codec':'alac','config':self.read(cookie[0],28)}
        else:
            from .mp4_audio import config,descriptors
            esds=self.child((offset,end),b'esds');value=descriptors(self.read(esds[0]+4,esds[1]-esds[0]-4));require(value,'audio.compressed_header');spec=config(value)
        self.last_description=index;self.description_cache=spec;return spec
    def edits(self):
        edts=self.child(self.track,b'edts',False)
        if edts is None:yield 0,None;return
        elst=self.child(edts,b'elst',False)
        if elst is None:yield 0,None;return
        wide=self.integer(elst[0],1)==1;count=self.table(elst,20 if wide else 12)
        for i in iter_range(count):
            position=elst[0]+8+i*(20 if wide else 12);width=8 if wide else 4
            duration=self.integer(position,width);media=struct.unpack('>q' if wide else '>i',self.read(position+width,width))[0]
            require(media>=-1 and self.integer(position+width*2,4)==0x10000,'media.edit_list_unsupported')
            if duration:yield media,duration
    def packets(self,start=0,end=None):
        sample=0;map_row=0;time_row=0;left=0;clock=0
        def chunk_row(index):
            p=self.chunk_map[0]+8+index*12;return tuple(self.integer(p+j*4,4) for j in (0,1,2))
        row=chunk_row(0);require(row[0]==1,'audio.compressed_header');following=chunk_row(1) if self.chunk_rows>1 else None
        for chunk in iter_range(1,self.chunks+1):
            self.check()
            if following and chunk>=following[0]:
                require(following[0]>row[0],'audio.compressed_header');row=following;map_row+=1;following=chunk_row(map_row+1) if map_row+1<self.chunk_rows else None
            require(row[1]>0,'audio.compressed_header');offset=self.integer(self.offsets[0]+8+(chunk-1)*self.offset_width,self.offset_width)
            spec=self.description(row[2])
            for unused in iter_range(row[1]):
                self.check();require(sample<self.count,'audio.compressed_header');size=self.sample_size(sample)
                if not left:
                    require(time_row<self.time_rows,'audio.compressed_header');p=self.timing[0]+8+time_row*8;left=self.integer(p,4);duration=self.integer(p+4,4);time_row+=1
                    require(left>0 and duration>0,'audio.compressed_header')
                require(size>0 and offset+size<=self.length,'audio.compressed_truncated')
                if end is not None and clock>=end:return
                if clock+duration>start:yield dict(spec,data=self.read(offset,size),start=clock,duration=duration,timescale=self.scale)
                sample+=1;offset+=size;clock+=duration;left-=1
        require(sample==self.count and not left and time_row==self.time_rows,'audio.compressed_header')
