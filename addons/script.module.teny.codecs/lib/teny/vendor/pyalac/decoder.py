"""Bounded ALAC integer port, based on Apple ALAC (2011), Apache-2.0.

Copyright (c) 2011 Apple Inc. All rights reserved.
Adapted to Python for this addon. See source-lock.json and APPLE_LICENSE.txt.
No executable or JavaScript runtime. The caller owns packets and storage.
"""
from __future__ import absolute_import,division,unicode_literals
import struct
try:iter_range=xrange
except NameError:iter_range=range

class Invalid(ValueError):pass
class Cancelled(Exception):pass

def require(value,message):
    if not value:raise Invalid(message)

def signed(value,bits):
    value&=(1<<bits)-1
    return value-(1<<bits) if value&(1<<(bits-1)) else value

def sign(value):return (value>0)-(value<0)

class Bits(object):
    def __init__(self,data,cancel=None,position=0):self.data=bytearray(data);self.position=position;self.cancel=cancel
    def read(self,n):
        require(n>=0 and self.position+n<=len(self.data)*8,'truncated ALAC packet')
        value=0
        while n:
            count=min(n,8-self.position%8);offset=self.position//8
            value=(value<<count)|((self.data[offset]>>(8-self.position%8-count))&((1<<count)-1))
            self.position+=count;n-=count
        return value
    def peek(self,n):
        old=self.position;value=self.read(n);self.position=old;return value
    def sint(self,n):return signed(self.read(n),n)
    def advance(self,n):
        require(n>=0 and self.position+n<=len(self.data)*8,'truncated ALAC payload');self.position+=n
    def align(self):self.advance((-self.position)%8)
    def copy(self):return Bits(self.data,self.cancel,self.position)
    def check_cancel(self,index=0):
        if index%1024==0 and self.cancel and self.cancel():raise Cancelled()

def config(cookie):
    if len(cookie)>=12 and cookie[4:8]==b'frma':cookie=cookie[12:]
    if len(cookie)>=12 and cookie[4:8]==b'alac':cookie=cookie[12:]
    if len(cookie)==28 and cookie[:4]==b'\0\0\0\0':cookie=cookie[4:]
    require(len(cookie)>=24,'ALACSpecificConfig missing')
    values=struct.unpack('>IBBBBBBHIII',cookie[:24])
    fields=('frame_length','version','depth','pb','mb','kb','channels','max_run','max_frame_bytes','average_bitrate','rate')
    result=dict(zip(fields,values))
    require(result['frame_length']>0 and result['version']==0 and result['depth'] in (16,20,24,32)
            and 1<=result['channels']<=8 and result['kb']<=31 and result['rate']>0,'invalid ALAC configuration')
    return result

def rice(bits,k,m,width):
    prefix=0
    while prefix<9 and bits.read(1):prefix+=1
    if prefix==9:return bits.read(width)
    if k==1:return prefix*m
    require(k>0,'invalid ALAC Rice width')
    value=bits.peek(k);bits.advance(k-1)
    if value>=2:bits.advance(1);return prefix*m+value-1
    return prefix*m

def residuals(bits,count,width,initial,pb,kb,stats):
    require(1<=width<=33,'invalid ALAC residual width')
    output=[];history=initial;zero=0;mask=(1<<kb)-1
    while len(output)<count:
        bits.check_cancel(len(output));k=min(((history>>9)+3).bit_length()-1,kb)
        value=rice(bits,k,(1<<k)-1,width);fold=value+zero
        output.append((fold>>1)^-(fold&1))
        history=pb*(value+zero)+history-((pb*history)>>9)
        if value>65535:history=65535
        zero=0
        if history<128 and len(output)<count:
            zero=1;k=32-history.bit_length()-24+((history+16)>>6)
            run=rice(bits,k,((1<<k)-1)&mask,16)
            require(len(output)+run<=count,'ALAC zero run exceeds frame')
            output.extend([0]*run);history=0;stats['zero_runs']+=1
            if run>=65535:zero=0
    return output

def predict(values,coefficients,width,shift,bits):
    count=len(values);order=len(coefficients)
    if not count or order==0:return values
    if order==31:
        for i in iter_range(1,count):bits.check_cancel(i);values[i]=signed(values[i]+values[i-1],width)
        return values
    for i in iter_range(1,min(order+1,count)):values[i]=signed(values[i]+values[i-1],width)
    rounding=(1<<shift)>>1
    for i in iter_range(order+1,count):
        bits.check_cancel(i);top=values[i-order-1]
        differences=[signed(values[i-1-k]-top,32) for k in iter_range(order)]
        total=signed(sum(c*d for c,d in zip(coefficients,differences))+rounding,32)
        error=values[i];direction=sign(error)
        values[i]=signed(error+top+(total>>shift),width)
        if direction:
            for k in iter_range(order-1,-1,-1):
                delta=signed(-differences[k],32);step=sign(delta)*direction
                coefficients[k]=signed(coefficients[k]-step,16)
                error-= (order-k)*((step*delta)>>shift)
                if error*direction<=0:break
    return values

# ALACAudioTypes.h: bitstream channel order for each default layout.
LAYOUTS=((2,),(0,1),(2,0,1),(2,0,1,8),(2,0,1,4,5),
         (2,0,1,4,5,3),(2,0,1,4,5,8,3),(2,6,7,0,1,4,5,3))

class Decoder(object):
    def __init__(self,cookie,cancel=None):
        self.config=config(cookie);self.cancel=cancel
        self.statistics={'frames':0,'raw_elements':0,'predicted_elements':0,'zero_runs':0,
                         'orders':set(),'modes':set(),'shifts':set(),'maximum_samples':0,'maximum_packet':0}
    def frame(self,packet):
        bits=Bits(packet,self.cancel);cfg=self.config;output=[];count=cfg['frame_length'];stats=self.statistics
        stats['maximum_packet']=max(stats['maximum_packet'],len(packet))
        while True:
            bits.check_cancel();tag=bits.read(3)
            if tag==7:bits.align();break
            if tag==4:
                bits.read(4);align=bits.read(1);length=bits.read(8)
                if length==255:length+=bits.read(8)
                if align:bits.align()
                bits.advance(length*8);continue
            if tag==6:
                length=bits.read(4)
                if length==15:length+=bits.read(8)-1
                require(length>=0,'invalid ALAC fill');bits.advance(length*8);continue
            require(tag in (0,1,3),'unsupported ALAC element')
            channels=2 if tag==1 else 1
            require(len(output)+channels<=cfg['channels'],'ALAC channel overflow')
            bits.read(4);require(bits.read(12)==0,'reserved ALAC header bits')
            partial=bits.read(1);shift_bytes=bits.read(2);raw=bits.read(1)
            require(shift_bytes!=3,'reserved ALAC shift')
            length=bits.read(32) if partial else cfg['frame_length']
            require(0<length<=cfg['frame_length'] and (not output or length==count),'invalid ALAC frame length');count=length
            mix_bits=mix_res=0;low=None
            if raw:
                buffers=[[0]*count for ch in iter_range(channels)]
                for i in iter_range(count):
                    bits.check_cancel(i)
                    for ch in iter_range(channels):buffers[ch][i]=bits.sint(cfg['depth'])
                shift_bytes=0;stats['raw_elements']+=1
            else:
                width=cfg['depth']-shift_bytes*8+channels-1;mix_bits=bits.read(8);mix_res=bits.read(8)
                parameters=[]
                for ch in iter_range(channels):
                    mode=bits.read(4);den=bits.read(4);factor=bits.read(3);order=bits.read(5)
                    coefficients=[bits.sint(16) for unused in iter_range(order)]
                    parameters.append((mode,den,factor,coefficients));stats['orders'].add(order);stats['modes'].add(mode)
                if shift_bytes:low=bits.copy();bits.advance(shift_bytes*8*count*channels)
                buffers=[]
                for mode,den,factor,coefficients in parameters:
                    values=residuals(bits,count,width,cfg['mb'],cfg['pb']*factor//4,cfg['kb'],stats)
                    if mode:values=predict(values,[0]*31,width,0,bits)
                    buffers.append(predict(values,coefficients,width,den,bits))
                stats['predicted_elements']+=1
            if channels==2 and mix_res:
                left,right=buffers
                for i in iter_range(count):
                    bits.check_cancel(i);l=left[i]+right[i]-((mix_res*right[i])>>mix_bits)
                    left[i],right[i]=signed(l,32),signed(l-right[i],32)
            if shift_bytes:
                shift=shift_bytes*8
                for i in iter_range(count):
                    bits.check_cancel(i)
                    for ch in iter_range(channels):buffers[ch][i]=signed((buffers[ch][i]<<shift)|low.read(shift),cfg['depth'])
            else:
                for buffer in buffers:
                    for i in iter_range(count):buffer[i]=signed(buffer[i],cfg['depth'])
            stats['shifts'].add(shift_bytes);output.extend(buffers)
        require(len(output)==cfg['channels'],'ALAC frame missing channels')
        stats['frames']+=1;stats['maximum_samples']=max(stats['maximum_samples'],count*cfg['channels'])
        return {'rate':cfg['rate'],'depth':cfg['depth'],'channels':cfg['channels'],
                'samples':output,'positions':LAYOUTS[cfg['channels']-1]}
