"""NAL/container data conversion only. Video decoding remains in Kodi."""
from __future__ import absolute_import,division,unicode_literals
import re,struct
from .errors import require

def units(data):
    starts=list(re.finditer(b'\x00\x00(?:\x00)?\x01',data))
    if not starts:return None
    require(not data[:starts[0].start()].strip(b'\0'),'media.invalid_codec_data')
    return [data[m.end():starts[i+1].start() if i+1<len(starts) else len(data)] for i,m in enumerate(starts)]

class Bits(object):
    def __init__(self,data):self.data=bytearray(re.sub(b'\x00\x00\x03',b'\x00\x00',data));self.position=0
    def get(self,n):
        require(n>=0 and self.position+n<=8*len(self.data),'media.invalid_codec_data');value=0
        for unused in range(n):
            value=(value<<1)|((self.data[self.position//8]>>(7-self.position%8))&1);self.position+=1
        return value
    def ue(self):
        count=0
        while not self.get(1):
            count+=1;require(count<=31,'media.invalid_codec_data')
        return (1<<count)-1+self.get(count)

def avcc(header):
    nal=units(header)
    if nal is None:
        require(header[:1]==b'\x01' and len(header)>=7,'media.invalid_codec_data');return header
    sps=[p for p in nal if p and bytearray(p)[0]&31==7];pps=[p for p in nal if p and bytearray(p)[0]&31==8]
    require(sps and pps and len(sps)<=31 and len(pps)<=255 and len(sps[0])>=4,'media.invalid_codec_data')
    out=b'\x01'+sps[0][1:4]+b'\xff'+struct.pack('B',0xe0|len(sps))
    for p in sps:out+=struct.pack('>H',len(p))+p
    out+=struct.pack('B',len(pps))
    for p in pps:out+=struct.pack('>H',len(p))+p
    if bytearray(sps[0])[1] in (100,110,122,144):
        bits=Bits(sps[0][1:]);bits.get(24);bits.ue();chroma=bits.ue()
        if chroma==3:bits.get(1)
        luma,colour=bits.ue(),bits.ue();require(chroma<=3 and luma<=7 and colour<=7,'media.invalid_codec_data')
        extra=[p for p in nal if p and bytearray(p)[0]&31==13]
        out+=struct.pack('4B',0xfc|chroma,0xf8|luma,0xf8|colour,len(extra))
        for p in extra:out+=struct.pack('>H',len(p))+p
    return out

def hvcc(header):
    nal=units(header)
    if nal is None:
        require(header[:1]==b'\x01' and len(header)>=23,'media.invalid_codec_data');return header
    groups={kind:[p for p in nal if len(p)>=2 and (bytearray(p)[0]>>1)&63==kind] for kind in (32,33,34)}
    require(all(groups.values()),'media.invalid_codec_data');bits=Bits(groups[33][0][2:]);bits.get(4);layers=bits.get(3);nested=bits.get(1)
    profile=bits.get(8);compat=bits.get(32);constraints=bits.get(48);level=bits.get(8)
    sub=[(bits.get(1),bits.get(1)) for unused in range(layers)]
    if layers:
        for unused in range(layers,8):bits.get(2)
    for has_profile,has_level in sub:
        if has_profile:bits.get(88)
        if has_level:bits.get(8)
    bits.ue();chroma=bits.ue()
    if chroma==3:bits.get(1)
    bits.ue();bits.ue()
    if bits.get(1):
        for unused in range(4):bits.ue()
    luma,colour=bits.ue(),bits.ue();require(chroma<=3 and luma<=7 and colour<=7,'media.invalid_codec_data')
    out=struct.pack('>BBI',1,profile,compat)+struct.pack('>Q',constraints)[2:]+struct.pack('>BHBBBBHB',level,0xf000,0xfc,0xfc|chroma,0xf8|luma,0xf8|colour,0,((layers+1)<<3)|(nested<<2)|3)+b'\x03'
    for kind in (32,33,34):
        out+=struct.pack('>BH',0x80|kind,len(groups[kind]))
        for p in groups[kind]:out+=struct.pack('>H',len(p))+p
    return out

def length_prefixed(data,length_size=4,annexb=None):
    nal=units(data) if annexb is not False else None
    if nal is not None:
        require(all(nal),'media.invalid_codec_data')
        return b''.join(struct.pack('>I',len(p))+p for p in nal)
    offset=0;result=[]
    while offset<len(data):
        require(offset+length_size<=len(data),'media.invalid_codec_data');length=0
        for value in bytearray(data[offset:offset+length_size]):length=(length<<8)|value
        offset+=length_size;require(length>0 and offset+length<=len(data),'media.invalid_codec_data')
        result.append(struct.pack('>I',length)+data[offset:offset+length]);offset+=length
    return b''.join(result)

def configured_units(private,codec):
    """Parameter NAL arrays in AVCDecoderConfigurationRecord/HEVC record."""
    data=bytearray(private);result=[]
    def array(position,count):
        for unused in range(count):
            require(position+2<=len(data),'media.invalid_codec_data');length=(data[position]<<8)|data[position+1];position+=2
            require(length>0 and position+length<=len(data),'media.invalid_codec_data');result.append(private[position:position+length]);position+=length
        return position
    if codec=='V_MPEG4/ISO/AVC':
        require(len(data)>=7 and data[0]==1,'media.invalid_codec_data');position=array(6,data[5]&31);require(position<len(data),'media.invalid_codec_data');position=array(position+1,data[position])
        if position<len(data) and data[1] in (100,110,122,144):
            require(position+4<=len(data),'media.invalid_codec_data');array(position+4,data[position+3])
    else:
        require(codec=='V_MPEGH/ISO/HEVC' and len(data)>=23 and data[0]==1,'media.invalid_codec_data');position=23
        for unused in range(data[22]):
            require(position+3<=len(data),'media.invalid_codec_data');count=(data[position+1]<<8)|data[position+2];position=array(position+3,count)
    return result

def parameter_key(nal,codec):
    data=bytearray(nal);require(data,'media.invalid_codec_data')
    if codec=='V_MPEG4/ISO/AVC':
        kind=data[0]&31
        if kind not in (7,8,13):return None
        bits=Bits(nal[1:])
        if kind==7:bits.get(24)
        ident=bits.ue();require(ident<=(255 if kind==8 else 31),'media.invalid_codec_data');return kind,ident
    require(len(data)>=2,'media.invalid_codec_data');kind=(data[0]>>1)&63
    if kind not in (32,33,34):return None
    bits=Bits(nal[2:])
    if kind==32:ident=bits.get(4)
    elif kind==34:ident=bits.ue()
    else:
        bits.get(4);layers=bits.get(3);bits.get(1);bits.get(96)
        sub=[(bits.get(1),bits.get(1)) for unused in range(layers)]
        if layers:
            for unused in range(layers,8):bits.get(2)
        for profile,level in sub:
            if profile:bits.get(88)
            if level:bits.get(8)
        ident=bits.ue()
    require(ident<=(63 if kind==34 else 15),'media.invalid_codec_data');return kind,ident

class ParameterState(object):
    """Keep changed parameter sets in-band, including at a later seek keyframe."""
    def __init__(self,spec):
        self.initial=spec;self.current=spec;self.changed=self.dirty=False;self.private=spec.get('private',b'');self.headers={}
        self.load_headers()
    def load_headers(self):
        self.headers={}
        if self.current['packet_format']!='nal':return
        for index,nal in enumerate(configured_units(self.private,self.current['codec_id'])):
            key=parameter_key(nal,self.current['codec_id']);self.headers[key if key is not None else (256,index)]=nal
    def configure(self,spec,reset=False):
        require(spec['codec_id']==self.initial['codec_id'] and spec['packet_format']==self.initial['packet_format'],'media.codec_changed')
        if spec['packet_format']!='nal':require(spec==self.initial,'media.codec_changed')
        self.current=spec
        if spec.get('private',b'')!=self.private or reset and self.changed:
            self.private=spec.get('private',b'');self.load_headers();self.changed=self.dirty=True
    def packet(self,data,keyframe=False):
        if self.current['packet_format']!='nal':return data
        # Input is already normalized to 4-byte lengths. Inspect only headers;
        # coded picture payloads and their order remain unchanged.
        position=0
        while position<len(data):
            require(position+4<=len(data),'media.invalid_codec_data');length=struct.unpack_from('>I',data,position)[0];position+=4;require(length>0 and position+length<=len(data),'media.invalid_codec_data');nal=data[position:position+length];position+=length
            key=parameter_key(nal,self.current['codec_id'])
            if key is not None and self.headers.get(key)!=nal:self.headers[key]=nal;self.changed=self.dirty=True
        if self.dirty or self.changed and keyframe:
            data=b''.join(struct.pack('>I',len(nal))+nal for key,nal in sorted(self.headers.items()))+data
        self.dirty=False;return data

def specification(fourcc,width,height,header=b'',aspect=(1,1),frame_rate=None):
    require(width>0 and height>0 and aspect[0]>0 and aspect[1]>0,'media.invalid_codec_data')
    result={'width':width,'height':height,'aspect':aspect,'frame_rate':frame_rate,'packet_format':'copy'}
    if fourcc.upper() in (b'H264',b'AVC1',b'X264'):
        private=avcc(header);length_size=(bytearray(private)[4]&3)+1;private=private[:4]+struct.pack('B',bytearray(private)[4]|3)+private[5:]
        result.update(codec_id='V_MPEG4/ISO/AVC',private=private,packet_format='nal',length_size=length_size)
    elif fourcc.upper() in (b'HEVC',b'H265',b'HVC1',b'HEV1'):
        private=hvcc(header);length_size=(bytearray(private)[21]&3)+1;private=private[:21]+struct.pack('B',bytearray(private)[21]|3)+private[22:]
        result.update(codec_id='V_MPEGH/ISO/HEVC',private=private,packet_format='nal',length_size=length_size)
    elif fourcc in (b'VP80',b'VP90'):result.update(codec_id='V_VP8' if fourcc==b'VP80' else 'V_VP9',private=b'')
    elif fourcc in (b'MPG1',b'MPG2'):result.update(codec_id='V_MPEG1' if fourcc==b'MPG1' else 'V_MPEG2',private=header)
    else:
        require(len(fourcc)==4 and all(32<=v<127 for v in bytearray(fourcc)),'media.codec_passthrough_unavailable')
        result.update(codec_id='V_MS/VFW/FOURCC',private=struct.pack('<IiiHH4sIiiII',40,width,height,1,24,fourcc,0,0,0,0,0)+header,use_dts=True)
    return result
