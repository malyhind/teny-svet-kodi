"""Compressed video stream copy using the public system SourceReader API."""
from __future__ import absolute_import,division,unicode_literals
import array,ctypes as C,struct
from .windows_media import API,P,U,H,Q,L,GUID,Reader,SUBTYPE,END_OF_STREAM,CURRENT_TYPE_CHANGED,ALL_STREAMS,checked
from .errors import TenyError,require
from .video_packets import specification,length_prefixed,ParameterState

FIRST_VIDEO=0xfffffffc;MISSING=0xc00d36e6;INVALID_STREAM=0xc00d36b3
FRAME_SIZE=GUID.make('1652c33d-d6b2-4012-b834-72030849a37d')
FRAME_RATE=GUID.make('c459a2e8-3d2c-4e44-b132-fee5156c7bb0')
ASPECT=GUID.make('c6376a1e-8d0a-4027-be45-6d9a0ad39bb6')
SEQUENCE=GUID.make('3c036de7-3ad0-4c9e-9216-ee6d6ac21cb3')
CLEAN=GUID.make('9cdf01d8-a0f0-43ba-b077-eaa06cbd728a')
DECODE_TIME=GUID.make('73a954d4-09e2-4861-befc-94bd97c08e6e')
DURATION=GUID.make('6c990d33-bb8e-477a-8598-0d5d96fcd88a')

class Variant(C.Structure):
    _fields_=[('vt',C.c_uint16),('reserved',C.c_uint16*3),('storage',Q*(2 if C.sizeof(P)==8 else 1))]

def attribute(value,index,ctype,key,default=None):
    result=ctype();status=int(value.call(index,H,[P,C.POINTER(ctype)],C.byref(key),C.byref(result)))&0xffffffff
    if status==MISSING:return default
    checked(status,'GetAttribute');return result.value
def pair(value,key,default=None):
    number=attribute(value,8,Q,key)
    return (number>>32,number&0xffffffff) if number is not None else default
def blob(value,key):
    length=U();status=int(value.call(14,H,[P,C.POINTER(U)],C.byref(key),C.byref(length)))&0xffffffff
    if status==MISSING:return b''
    checked(status,'GetBlobSize');data=C.create_string_buffer(length.value);actual=U()
    checked(value.call(15,H,[P,P,U,C.POINTER(U)],C.byref(key),C.cast(data,P),length.value,C.byref(actual)),'GetBlob')
    require(actual.value<=length.value,'media.invalid_codec_data');return data.raw[:actual.value]
def video_type(media):
    subtype=GUID();checked(media.call(10,H,[P,P],C.byref(SUBTYPE),C.byref(subtype)),'GetGUID')
    raw=C.string_at(C.byref(subtype),16);template=GUID.make('00000000-0000-0010-8000-00aa00389b71')
    require(raw[4:]==C.string_at(C.byref(template),16)[4:],'media.codec_passthrough_unavailable')
    dimensions=pair(media,FRAME_SIZE);require(dimensions,'media.invalid_codec_data')
    return specification(raw[:4],dimensions[0],dimensions[1],blob(media,SEQUENCE),pair(media,ASPECT,(1,1)),pair(media,FRAME_RATE))

def packet_bytes(api,sample):
    pointer=P();checked(sample.call(41,H,[C.POINTER(P)],C.byref(pointer)),'ConvertToContiguousBuffer');buffer=api.wrap(pointer);locked=False
    try:
        data=P();maximum=U();length=U();checked(buffer.call(3,H,[P,P,P],C.byref(data),C.byref(maximum),C.byref(length)),'Lock');locked=True
        require(length.value<=maximum.value and (not length.value or data.value),'media.invalid_codec_data')
        return C.string_at(data,length.value) if length.value else b''
    finally:
        try:
            if locked:checked(buffer.call(4,H,[]),'Unlock')
        finally:buffer.close()

class Demux(object):
    def __init__(self,path,cancel=None,api=None):
        self.api=api;self.own_api=api is None;self.reader=None;self.path,self.cancel=path,cancel;self.origin_ms=0;self.duration_ms=0;self.closed=False;self.video_spec=None
        try:
            if self.api is None:self.api=API()
            self.reader=self.api.file_reader(path);checked(self.reader.call(4,H,[U,H],ALL_STREAMS,0),'SetStreamSelection')
            pointer=P();checked(self.reader.call(5,H,[U,U,P],FIRST_VIDEO,0,C.byref(pointer)),'GetNativeMediaType');media=self.api.wrap(pointer)
            try:
                self.video_spec=video_type(media)
                checked(self.reader.call(7,H,[U,P,P],FIRST_VIDEO,None,media.pointer),'SetCurrentMediaType')
            finally:media.close()
            checked(self.reader.call(4,H,[U,H],FIRST_VIDEO,1),'SetStreamSelection');self.read_duration()
        except BaseException:self.close();raise
    def read_duration(self):
        value=Variant()
        try:
            status=int(self.reader.call(12,H,[U,P,P],0xffffffff,C.byref(DURATION),C.byref(value)))&0xffffffff
            if status==MISSING:return
            checked(status,'GetPresentationAttribute')
            if value.vt==21:self.duration_ms=value.storage[0]/10000.
        finally:
            if hasattr(self.api,'PropVariantClear'):self.api.PropVariantClear(C.byref(value))
    def original_pcm(self,progress=None,cache=None):
        from .pcm_store import prepare
        from .pcm_resample import convert
        from .host_ffmpeg import timed_blocks
        from .audio import Pcm
        from .storage import file_digest
        def produce():
            reader=Reader(self.path,self.cancel,self.api);iterator=timed_blocks(convert(reader.records(),self.cancel),self.origin_ms,1)
            try:
                for block in iterator:yield block
            finally:iterator.close();reader.close()
        try:
            if cache is not None:return prepare(cache,{'source':file_digest(self.path),'decoder':'windows-mf-video-audio-1','origin_ms':self.origin_ms},produce,self.cancel,progress)
            values=array.array('f');iterator=produce()
            try:
                for block in iterator:values.extend(block)
            finally:iterator.close()
            return Pcm(values)
        except TenyError as error:
            if error.detail and error.detail.get('hresult')=='0x%08x'%INVALID_STREAM:return Pcm(array.array('f'))
            raise
    def packets(self):
        parameters=ParameterState(self.video_spec)
        while True:
            if self.cancel and self.cancel():raise TenyError('job.cancelled')
            actual=U();flags=U();stamp=L();pointer=P()
            status=self.reader.call(9,H,[U,U,P,P,P,P],FIRST_VIDEO,0,C.byref(actual),C.byref(flags),C.byref(stamp),C.byref(pointer));sample=self.api.wrap(pointer)
            try:
                checked(status,'ReadSample');require(not flags.value&1,'audio.system_decoder')
                if flags.value&CURRENT_TYPE_CHANGED:
                    media_pointer=P();checked(self.reader.call(6,H,[U,P],FIRST_VIDEO,C.byref(media_pointer)),'GetCurrentMediaType');media=self.api.wrap(media_pointer)
                    try:parameters.configure(video_type(media))
                    finally:media.close()
                packet=None
                if sample.pointer.value:
                    duration=L();result=sample.call(37,H,[P],C.byref(duration))
                    length=duration.value/10000. if not int(result)&0x80000000 else 0
                    dts=attribute(sample,8,Q,DECODE_TIME)
                    if dts is not None and dts>=1<<63:dts-=1<<64
                    data=packet_bytes(self.api,sample);spec=parameters.current
                    if spec['packet_format']=='nal':data=length_prefixed(data,spec.get('length_size',4))
                    require(data,'media.invalid_codec_data');key=bool(attribute(sample,7,U,CLEAN,0));data=parameters.packet(data,key)
                    packet={'data':data,'pts_ms':stamp.value/10000.-self.origin_ms,'dts_ms':None if dts is None else dts/10000.-self.origin_ms,'keyframe':key,'duration_ms':length}
            finally:sample.close()
            if packet is not None:yield packet
            if flags.value&END_OF_STREAM:return
    def close(self):
        if self.closed:return
        self.closed=True
        try:
            if self.reader:self.reader.close();self.reader=None
        finally:
            if self.own_api and self.api:self.api.close();self.api=None
