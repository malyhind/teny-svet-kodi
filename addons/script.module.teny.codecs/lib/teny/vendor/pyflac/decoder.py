"""Bounded source-only FLAC decoder. RFC9639; Project Nayuki's MIT reference.

Copyright (c) 2020 Project Nayuki. (MIT License)
https://www.nayuki.io/page/simple-flac-implementation
Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies
of the Software, and to permit persons to whom the Software is furnished to
do so, subject to the following conditions: the above copyright notice and
this permission notice shall be included in all copies or substantial portions
of the Software. THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY
KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO
EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES
OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE,
ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER
DEALINGS IN THE SOFTWARE.

The host adapter owns transport, storage and resampling. Integer frames are
retained only until CRC checking; output memory never grows with duration.
"""
from __future__ import absolute_import,division,unicode_literals
import hashlib,struct
try:iter_range=xrange
except NameError:iter_range=range

class Invalid(ValueError):pass
class Truncated(Invalid):pass
class Cancelled(Exception):pass

def crc_table(bits,polynomial):
    result=[];mask=(1<<bits)-1
    for value in iter_range(256):
        value<<=bits-8
        for unused in iter_range(8):value=((value<<1)^polynomial if value&(1<<(bits-1)) else value<<1)&mask
        result.append(value)
    return tuple(result)

CRC8=crc_table(8,7);CRC16=crc_table(16,0x8005)
FIXED=((),(1,),(2,-1),(3,-3,1),(4,-6,4,-1))
RATES=(0,88200,176400,192000,8000,16000,22050,24000,32000,44100,48000,96000)
DEPTHS=(0,8,12,0,16,20,24,32)

def check(condition,message):
    if not condition:raise Invalid(message)

class Reader(object):
    def __init__(self,source,cancel=None):
        self.source,self.cancel=source,cancel;self.buffer=bytearray();self.index=0
        self.value=0;self.bits=0;self.position=0;self.active=False;self.crc8=self.crc16=0;self.maximum=0
    def byte(self,optional=False):
        if self.index==len(self.buffer):
            if self.cancel and self.cancel():raise Cancelled()
            raw=self.source.read(4096)
            if not raw:
                if optional:return None
                raise Truncated('FLAC data truncated')
            check(len(raw)<=4096,'reader exceeded requested length');self.buffer=bytearray(raw);self.index=0;self.maximum=max(self.maximum,len(raw))
        value=self.buffer[self.index];self.index+=1;self.position+=1
        if self.active:
            self.crc8=CRC8[self.crc8^value];self.crc16=((self.crc16<<8)&65535)^CRC16[(self.crc16>>8)^value]
        return value
    def uint(self,n):
        check(n>=0,'negative bit count')
        while self.bits<n:self.value=(self.value<<8)|self.byte();self.bits+=8
        self.bits-=n;value=(self.value>>self.bits)&((1<<n)-1);self.value&=(1<<self.bits)-1;return value
    def signed(self,n):
        value=self.uint(n)
        return value-(1<<n) if n and value&(1<<(n-1)) else value
    def align(self):
        if self.bits:check(self.uint(self.bits)==0,'nonzero frame padding')
    def skip(self,length):
        check(not self.bits,'unaligned metadata')
        while length:
            if self.cancel and self.cancel():raise Cancelled()
            available=len(self.buffer)-self.index
            if available:
                count=min(length,available);self.index+=count;self.position+=count;length-=count
            else:self.byte();length-=1
    def raw(self,length):return bytes(bytearray(self.byte() for unused in iter_range(length)))
    def rice(self,k):
        count=0;limit=0xfffffffe>>k
        while self.uint(1)==0:
            count+=1
            check(count<=limit,'residual outside signed32 range')
        value=(count<<k)|self.uint(k);check(value<=0xfffffffe,'residual outside signed32 range')
        return (value>>1)^-(value&1)

def residuals(reader,size,result,statistics):
    method=reader.uint(2);check(method<2,'reserved residual coding');bits=4+method;escape=(1<<bits)-1
    order=reader.uint(4);partitions=1<<order;check(size%partitions==0,'Rice partition size')
    statistics['rice_methods'].add(method);statistics['partition_orders'].add(order)
    warmup=len(result);width=size//partitions;check(width>=warmup,'Rice partition smaller than predictor')
    for partition in iter_range(partitions):
        count=width-(warmup if partition==0 else 0);parameter=reader.uint(bits)
        if parameter==escape:
            width_bits=reader.uint(5);statistics['escape_widths'].add(width_bits)
            result.extend(reader.signed(width_bits) for unused in iter_range(count))
        else:result.extend(reader.rice(parameter) for unused in iter_range(count))

def predict(result,coefficients,shift,cancel=None):
    for i in iter_range(len(coefficients),len(result)):
        if i%1024==0 and cancel and cancel():raise Cancelled()
        value=sum(result[i-1-j]*c for j,c in enumerate(coefficients))
        result[i]+=value>>shift if shift>=0 else value<<(-shift)

def subframe(reader,size,depth,statistics):
    check(reader.uint(1)==0,'reserved subframe bit');kind=reader.uint(6);wasted=reader.uint(1)
    if wasted:
        while reader.uint(1)==0:
            wasted+=1;check(wasted<depth,'wasted bits exceed depth')
    check(wasted<depth,'wasted bits exceed depth');depth-=wasted
    statistics['subframes'].add(kind);statistics['wasted_bits'].add(wasted)
    if kind==0:result=[reader.signed(depth)]*size
    elif kind==1:result=[reader.signed(depth) for unused in iter_range(size)]
    elif 8<=kind<=12:
        order=kind-8;check(order<=size,'predictor larger than block');result=[reader.signed(depth) for unused in iter_range(order)]
        residuals(reader,size,result,statistics);predict(result,FIXED[order],0,reader.cancel)
    elif 32<=kind<=63:
        order=kind-31;check(order<=size,'predictor larger than block');result=[reader.signed(depth) for unused in iter_range(order)]
        precision=reader.uint(4)+1;check(precision<=15,'reserved LPC precision');shift=reader.signed(5)
        coefficients=[reader.signed(precision) for unused in iter_range(order)]
        residuals(reader,size,result,statistics);predict(result,coefficients,shift,reader.cancel)
    else:raise Invalid('reserved subframe coding')
    if wasted:result=[value<<wasted for value in result]
    return result

class Decoder(object):
    def __init__(self,source,cancel=None):
        self.reader=Reader(source,cancel);self.cancel=cancel;self.count=0;self.digest=hashlib.md5();self.info=None;self.channel_mask=None
        self.statistics={'frames':0,'subframes':set(),'rice_methods':set(),'partition_orders':set(),'escape_widths':set(),'wasted_bits':set(),'channels':set(),'depths':set(),'rates':set(),'maximum_block_samples':0,'maximum_integer_samples':0,'property_changes':0}
        self.metadata()
    def metadata(self):
        r=self.reader;check(r.uint(32)==0x664c6143,'FLAC signature missing');first=True
        while True:
            last=r.uint(1);kind=r.uint(7);length=r.uint(24);check(kind!=127,'invalid metadata type')
            if first:check(kind==0 and length==34,'STREAMINFO must be first and34 bytes')
            if kind==0:
                check(first and length==34,'duplicate STREAMINFO');minimum=r.uint(16);maximum=r.uint(16);min_frame=r.uint(24);max_frame=r.uint(24)
                rate=r.uint(20);channels=r.uint(3)+1;depth=r.uint(5)+1;total=r.uint(36);digest=r.raw(16)
                check(16<=minimum<=maximum<=65535 and rate>0 and depth>=4,'invalid STREAMINFO')
                self.info={'rate':rate,'channels':channels,'depth':depth,'total':total,'md5':digest,'min_block':minimum,'max_block':maximum,'min_frame':min_frame,'max_frame':max_frame}
            elif kind==4:self.comment(length)
            else:r.skip(length)
            first=False
            if last:break
    def comment(self,length):
        r=self.reader;end=r.position+length
        def integer():
            check(r.position+4<=end,'Vorbis comment length');return struct.unpack('<I',r.raw(4))[0]
        size=integer();check(r.position+size<=end,'vendor exceeds metadata');r.skip(size);count=integer()
        check(count<=(end-r.position)//4,'comment count exceeds metadata')
        for unused in iter_range(count):
            size=integer();check(r.position+size<=end,'comment exceeds metadata');head=r.raw(min(96,size));r.skip(max(0,size-96))
            if head.upper().startswith(b'WAVEFORMATEXTENSIBLE_CHANNEL_MASK='):
                try:self.channel_mask=int(head.split(b'=',1)[1],16)
                except ValueError:raise Invalid('invalid channel mask')
        check(r.position==end,'unconsumed comment metadata')
    def number(self):
        r=self.reader;first=r.uint(8)
        if first<128:return first
        count=0;mask=128
        while first&mask:count+=1;mask>>=1
        check(2<=count<=7,'invalid coded frame number');value=first&((1<<(7-count))-1)
        for unused in iter_range(count-1):
            byte=r.uint(8);check(byte&192==128,'invalid coded frame continuation');value=(value<<6)|(byte&63)
        minimum=(0,0,128,2048,65536,2097152,67108864,2147483648)[count]
        check(value>=minimum,'overlong coded frame number');return value
    def frame(self):
        r=self.reader;r.active=True;r.crc8=r.crc16=0;start=r.position;first=r.byte(True)
        if first is None:r.active=False;return None
        second=r.uint(8);check(first==255 and second&254==248,'invalid frame sync');strategy=second&1
        block=r.uint(4);rate_code=r.uint(4);assignment=r.uint(4);depth_code=r.uint(3);check(r.uint(1)==0,'reserved frame bit')
        check(block and rate_code!=15 and assignment<=10 and depth_code!=3,'reserved frame field');number=self.number()
        check(number<(1<<(36 if strategy else 31)),'frame number exceeds field')
        size=192 if block==1 else 576<<(block-2) if block<=5 else r.uint(8)+1 if block==6 else r.uint(16)+1 if block==7 else 1<<block
        check(0<size<=65535,'invalid block size')
        rate=RATES[rate_code] if rate_code<12 else r.uint(8)*1000 if rate_code==12 else r.uint(16)*(10 if rate_code==14 else 1)
        if not rate_code:rate=self.info['rate']
        depth=DEPTHS[depth_code] or self.info['depth'];channels=assignment+1 if assignment<8 else 2
        check(rate>0 and 4<=depth<=32,'invalid frame properties');r.uint(8);check(r.crc8==0,'frame header CRC mismatch')
        stats=self.statistics;stats['frames']+=1;stats['channels'].add(channels);stats['depths'].add(depth);
        if len(stats['rates'])<64:stats['rates'].add(rate)
        stats['maximum_block_samples']=max(stats['maximum_block_samples'],size);stats['maximum_integer_samples']=max(stats['maximum_integer_samples'],size*channels)
        changed=rate!=self.info['rate'] or depth!=self.info['depth'] or channels!=self.info['channels']
        if changed:stats['property_changes']+=1
        if assignment<8:result=[subframe(r,size,depth,stats) for unused in iter_range(channels)]
        else:
            left=subframe(r,size,depth+int(assignment==9),stats);right=subframe(r,size,depth+int(assignment!=9),stats)
            if assignment==8:
                for i in iter_range(size):right[i]=left[i]-right[i]
            elif assignment==9:
                for i in iter_range(size):left[i]+=right[i]
            else:
                for i in iter_range(size):side=right[i];right[i]=left[i]-(side>>1);left[i]=right[i]+side
            result=[left,right]
        r.align();r.uint(16);check(r.crc16==0,'frame CRC mismatch');r.active=False
        limit=1<<(depth-1)
        check(all(-limit<=v<limit for channel in result for v in channel),'reconstructed sample outside bit depth')
        # MD5 always uses signed little-endian whole bytes, including8-bit
        # samples (unlike unsigned8-bit WAVE). Non-byte depths sign-extend.
        width=(depth+7)//8;raw=bytearray()
        for i in iter_range(size):
            if i%1024==0 and self.cancel and self.cancel():raise Cancelled()
            for channel in result:raw.extend(struct.pack('<i',channel[i])[:width])
        self.digest.update(raw);self.count+=size
        return {'rate':rate,'channels':channels,'depth':depth,'samples':result,'number':number,'variable':bool(strategy),'bytes':r.position-start,'channel_mask':self.channel_mask}
    def records(self):
        while True:
            if self.cancel and self.cancel():raise Cancelled()
            frame=self.frame()
            if frame is None:break
            yield frame
        check(not self.info['total'] or self.count==self.info['total'],'total sample count mismatch')
        expected=self.info['md5']
        if any(bytearray(expected)):check(self.digest.digest()==expected,'PCM MD5 mismatch')
        self.statistics['md5_verified']=bool(any(bytearray(expected)));self.statistics['samples']=self.count;self.statistics['maximum_input_buffer']=self.reader.maximum
