"""Read picture size/SAR/timing from AVC/HEVC parameter data, without decoding."""
from __future__ import absolute_import,division,unicode_literals
from .video_packets import Bits,units,specification
from .errors import require

SAR={1:(1,1),2:(12,11),3:(10,11),4:(16,11),5:(40,33),6:(24,11),7:(20,11),8:(32,11),9:(80,33),10:(18,11),11:(15,11),12:(64,33),13:(160,99),14:(4,3),15:(3,2),16:(2,1)}
def signed(bits):
    value=bits.ue();return (value+1)//2 if value&1 else -value//2
def aspect(bits):
    if not bits.get(1):return (1,1)
    ident=bits.get(8);return (bits.get(16),bits.get(16)) if ident==255 else SAR.get(ident,(1,1))
def avc(data):
    nal=next((p for p in units(data) or [] if p and bytearray(p)[0]&31==7),None);require(nal,'media.invalid_codec_data');bits=Bits(nal[1:]);profile=bits.get(8);bits.get(16);bits.ue();chroma=1;separate=False
    if profile in (100,110,122,244,44,83,86,118,128,138,139,134,135,144):
        chroma=bits.ue();require(chroma<=3,'media.invalid_codec_data')
        if chroma==3:separate=bits.get(1)
        bits.ue();bits.ue();bits.get(1)
        if bits.get(1):
            for index in range(12 if chroma==3 else 8):
                if not bits.get(1):continue
                last=next_scale=8
                for unused in range(16 if index<6 else 64):
                    if next_scale:next_scale=(last+signed(bits)+256)%256
                    last=next_scale or last
    bits.ue();poc=bits.ue()
    if poc==0:bits.ue()
    elif poc==1:
        bits.get(1);signed(bits);signed(bits)
        for unused in range(bits.ue()):signed(bits)
    else:require(poc==2,'media.invalid_codec_data')
    bits.ue();bits.get(1);width=(bits.ue()+1)*16;height=(bits.ue()+1)*16;frame=bits.get(1);height*=2-frame
    if not frame:bits.get(1)
    bits.get(1)
    if bits.get(1):
        left,right,top,bottom=[bits.ue() for unused in range(4)];array=0 if separate else chroma
        width-=(left+right)*(2 if array in (1,2) else 1);height-=(top+bottom)*(2-frame)*(2 if array==1 else 1)
    sar=(1,1);rate=None
    if bits.get(1):
        sar=aspect(bits)
        if bits.get(1):bits.get(1)
        if bits.get(1):
            bits.get(4)
            if bits.get(1):bits.get(24)
        if bits.get(1):bits.ue();bits.ue()
        if bits.get(1):
            tick=bits.get(32);scale=bits.get(32);bits.get(1)
            if tick and scale:rate=(scale,2*tick)
    return specification(b'H264',width,height,data,sar,rate)

def hevc_scaling(bits):
    for size in range(4):
        for matrix in range(0,6,3 if size==3 else 1):
            if not bits.get(1):bits.ue();continue
            if size>1:signed(bits)
            for unused in range(min(64,1<<(4+2*size))):signed(bits)
def hevc(data):
    nal=next((p for p in units(data) or [] if len(p)>=2 and (bytearray(p)[0]>>1)&63==33),None);require(nal,'media.invalid_codec_data');bits=Bits(nal[2:]);bits.get(4);layers=bits.get(3);bits.get(1);bits.get(96)
    sub=[(bits.get(1),bits.get(1)) for unused in range(layers)]
    if layers:
        for unused in range(layers,8):bits.get(2)
    for profile,level in sub:
        if profile:bits.get(88)
        if level:bits.get(8)
    bits.ue();chroma=bits.ue();require(chroma<=3,'media.invalid_codec_data');separate=bits.get(1) if chroma==3 else False
    width,height=bits.ue(),bits.ue()
    if bits.get(1):
        left,right,top,bottom=[bits.ue() for unused in range(4)];array=0 if separate else chroma
        width-=(left+right)*(2 if array in (1,2) else 1);height-=(top+bottom)*(2 if array==1 else 1)
    bits.ue();bits.ue();poc_bits=bits.ue()+4;all_layers=bits.get(1)
    for unused in range(0 if all_layers else layers,layers+1):bits.ue();bits.ue();bits.ue()
    for unused in range(6):bits.ue()
    if bits.get(1) and bits.get(1):hevc_scaling(bits)
    bits.get(1);bits.get(1)
    if bits.get(1):bits.get(8);bits.ue();bits.ue();bits.get(1)
    sets=[]
    for index in range(bits.ue()):
        if index and bits.get(1):
            bits.get(1);bits.ue();count=0
            for unused in range(sets[-1]+1):
                used=bits.get(1)
                if used or bits.get(1):count+=1
            sets.append(count)
        else:
            negative,positive=bits.ue(),bits.ue();sets.append(negative+positive)
            for unused in range(negative+positive):bits.ue();bits.get(1)
    if bits.get(1):
        for unused in range(bits.ue()):bits.get(poc_bits);bits.get(1)
    bits.get(2);sar=(1,1);rate=None
    if bits.get(1):
        sar=aspect(bits)
        if bits.get(1):bits.get(1)
        if bits.get(1):
            bits.get(4)
            if bits.get(1):bits.get(24)
        if bits.get(1):bits.ue();bits.ue()
        bits.get(3)
        if bits.get(1):
            for unused in range(4):bits.ue()
        if bits.get(1):
            tick,scale=bits.get(32),bits.get(32)
            if tick and scale:rate=(scale,tick)
    return specification(b'HEVC',width,height,data,sar,rate)

def video_spec(codec,data):
    require(codec in ('h264','hevc'),'media.codec_passthrough_unavailable');return avc(data) if codec=='h264' else hevc(data)
