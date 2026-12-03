"""System Media Foundation, public SDK ABI. No shipped Windows library.

The source reader supplies data only; the common PCMStore and Kodi still own
storage, clocks and playback. File readers never open a network URL.
"""
from __future__ import absolute_import,division,unicode_literals
import array,ctypes as C,os,struct,threading,uuid
from .compat import text
from .errors import TenyError,require
from .pcm_store import floats

P=C.c_void_p;U=C.c_uint32;H=C.c_int32;Q=C.c_uint64;L=C.c_int64
CALL=getattr(C,'WINFUNCTYPE',C.CFUNCTYPE)
FIRST_AUDIO=0xfffffffd;ALL_STREAMS=0xfffffffe
END_OF_STREAM=2;CURRENT_TYPE_CHANGED=0x20

class GUID(C.Structure):
    _fields_=[('a',U),('b',C.c_uint16),('c',C.c_uint16),('d',C.c_ubyte*8)]
    @classmethod
    def make(cls,value):return cls.from_buffer_copy(uuid.UUID(value).bytes_le)

MAJOR=GUID.make('48eba18e-f8c9-4687-bf11-0a74c9f96a8f')
SUBTYPE=GUID.make('f7e34c9a-42e8-4714-b74b-cb29d72c35e5')
CHANNELS=GUID.make('37e48bf5-645e-4c5b-89de-ada9e29b696a')
RATE_KEY=GUID.make('5faeeae7-0290-4c31-9e8a-c534f68d9dba')
BITS=GUID.make('f2deb57f-40fa-4764-aa33-ed4f2d1ff669')
AUDIO=GUID.make('73647561-0000-0010-8000-00aa00389b71')
FLOAT=GUID.make('00000003-0000-0010-8000-00aa00389b71')
PCM=GUID.make('00000001-0000-0010-8000-00aa00389b71')

def checked(result,operation='decode'):
    value=int(result)&0xffffffff
    if value&0x80000000:raise TenyError('audio.system_decoder',detail={'operation':operation,'hresult':'0x%08x'%value})
    return value

class Com(object):
    def __init__(self,pointer):self.pointer=P(pointer.value if isinstance(pointer,P) else pointer)
    def call(self,index,result,args,*values):
        require(self.pointer.value,'audio.system_decoder')
        table=C.cast(self.pointer,C.POINTER(C.POINTER(P))).contents
        return CALL(result,P,*args)(table[index])(self.pointer,*values)
    def close(self):
        if self.pointer.value:
            try:self.call(2,U,[])
            finally:self.pointer=P()
    def uint(self,key):
        value=U();checked(self.call(7,H,[P,C.POINTER(U)],C.byref(key),C.byref(value)),'GetUINT32');return value.value
    def guid(self,key,value):checked(self.call(24,H,[P,P],C.byref(key),C.byref(value)),'SetGUID')
    def set_uint(self,key,value):checked(self.call(21,H,[P,U],C.byref(key),value),'SetUINT32')
    def blob(self,key,data):
        raw=C.create_string_buffer(data)
        checked(self.call(26,H,[P,P,U],C.byref(key),C.cast(raw,P),len(data)),'SetBlob')

def audio_format(value):
    rate=value.uint(RATE_KEY);channels=value.uint(CHANNELS);bits=value.uint(BITS)
    subtype=GUID();checked(value.call(10,H,[P,P],C.byref(SUBTYPE),C.byref(subtype)),'GetGUID')
    raw=C.string_at(C.byref(subtype),16);floating=raw==C.string_at(C.byref(FLOAT),16)
    require(rate>0 and channels in (1,2) and ((floating and bits==32) or (raw==C.string_at(C.byref(PCM),16) and bits==16)),'audio.system_decoder_layout')
    return rate,channels,bits,floating

def sample_records(api,sample,layout,stamp,cancel=None):
    rate,channels,bits,floating=layout
    buffer_pointer=P();checked(sample.call(41,H,[C.POINTER(P)],C.byref(buffer_pointer)),'ConvertToContiguousBuffer')
    buffer=api.wrap(buffer_pointer);locked=False
    try:
        data=P();maximum=U();length=U()
        checked(buffer.call(3,H,[C.POINTER(P),C.POINTER(U),C.POINTER(U)],C.byref(data),C.byref(maximum),C.byref(length)),'Lock');locked=True
        width=bits//8;frame_bytes=width*channels
        require(length.value%frame_bytes==0 and length.value<=maximum.value and (not length.value or data.value),'audio.system_decoder_layout')
        for offset in range(0,length.value,4096*frame_bytes):
            if cancel and cancel():raise TenyError('job.cancelled')
            raw=C.string_at(data.value+offset,min(4096*frame_bytes,length.value-offset))
            if floating:values=floats(raw)
            else:values=array.array('f',(struct.unpack_from('<h',raw,i)[0]/32768. for i in range(0,len(raw),2)))
            if channels==1:values=array.array('f',(v for value in values for v in (value,value)))
            yield stamp+offset*1000./(frame_bytes*rate),rate,values
    finally:
        try:
            if locked:checked(buffer.call(4,H,[]),'Unlock')
        finally:buffer.close()

def system_com():
    # UWP publishes these functions in API sets. Old desktop releases may
    # provide only ole32. Resolve the same public functions on both hosts.
    names=('api-ms-win-core-com-l1-1-0.dll','api-ms-win-core-com-l1-1-1.dll','ole32.dll');error=None
    for name in names:
        try:
            library=C.WinDLL(name)
            if all(hasattr(library,f) for f in ('CoInitializeEx','CoUninitialize','CoTaskMemFree','PropVariantClear')):return library
        except (OSError,AttributeError) as caught:error=caught
    raise TenyError('audio.system_decoder_unavailable',detail={'module':'COM','cause':str(error) if error else 'required exports absent'})

class API(object):
    @staticmethod
    def wrap(pointer):return Com(pointer)
    def __init__(self):
        require(os.name=='nt','audio.system_decoder_platform')
        self.owner=threading.current_thread().ident;self.com_started=self.mf_started=False
        try:
            self.ole=system_com();self.mf=C.WinDLL('mfplat.dll');self.rw=C.WinDLL('mfreadwrite.dll')
            self.bind(self.ole,'CoInitializeEx',H,[P,U]);self.bind(self.ole,'CoUninitialize',None,[])
            self.bind(self.mf,'MFStartup',H,[U,U]);self.bind(self.mf,'MFShutdown',H,[])
            self.bind(self.mf,'MFCreateMediaType',H,[C.POINTER(P)])
            self.bind(self.mf,'MFCreateSample',H,[C.POINTER(P)])
            self.bind(self.mf,'MFCreateMemoryBuffer',H,[U,C.POINTER(P)])
            self.bind(self.mf,'MFCreateAlignedMemoryBuffer',H,[U,U,C.POINTER(P)])
            self.bind(self.ole,'CoTaskMemFree',None,[P])
            self.bind(self.ole,'PropVariantClear',H,[P])
            self.bind(self.rw,'MFCreateSourceReaderFromURL',H,[C.c_wchar_p,P,C.POINTER(P)])
            status=self.CoInitializeEx(None,0)
            if (int(status)&0xffffffff)!=0x80010106:checked(status,'CoInitializeEx');self.com_started=True
            # NOSOCKET: no remote source may bypass the common NetworkPort.
            checked(self.MFStartup(0x00020070,1),'MFStartup');self.mf_started=True
        except (OSError,AttributeError) as error:
            self.close();raise TenyError('audio.system_decoder_unavailable',text(error))
        except BaseException:self.close();raise
    def bind(self,library,name,result,args):
        function=getattr(library,name);function.restype=result;function.argtypes=args;setattr(self,name,function)
    def media_type(self):
        pointer=P();checked(self.MFCreateMediaType(C.byref(pointer)),'MFCreateMediaType');return self.wrap(pointer)
    def transform(self,subtype):
        from .windows_transform import activate
        return activate(self,subtype)
    def sample(self,data=None,size=0,alignment=0,stamp=None,duration=None):
        pointer=P();checked(self.MFCreateSample(C.byref(pointer)),'MFCreateSample');sample=self.wrap(pointer);buffer=None;locked=False
        try:
            capacity=max(int(size),len(data) if data is not None else 0)
            if alignment>1:checked(self.MFCreateAlignedMemoryBuffer(capacity,alignment-1,C.byref(pointer)),'MFCreateAlignedMemoryBuffer')
            else:checked(self.MFCreateMemoryBuffer(capacity,C.byref(pointer)),'MFCreateMemoryBuffer')
            buffer=self.wrap(pointer)
            if data is not None:
                target=P();checked(buffer.call(3,H,[C.POINTER(P),P,P],C.byref(target),None,None),'Lock');locked=True
                if data:C.memmove(target,data,len(data))
                checked(buffer.call(4,H,[]),'Unlock');locked=False
                checked(buffer.call(6,H,[U],len(data)),'SetCurrentLength')
            checked(sample.call(42,H,[P],buffer.pointer),'AddBuffer')
            if stamp is not None:checked(sample.call(36,H,[L],int(round(stamp*10000))),'SetSampleTime')
            if duration is not None:checked(sample.call(38,H,[L],int(round(duration*10000))),'SetSampleDuration')
            return sample
        except BaseException:sample.close();raise
        finally:
            if buffer:
                try:
                    if locked:buffer.call(4,H,[])
                finally:buffer.close()
    def file_reader(self,path):
        require('://' not in path and os.path.isfile(path),'audio.local_source_required')
        pointer=P();checked(self.MFCreateSourceReaderFromURL(text(os.path.abspath(path)),None,C.byref(pointer)),'MFCreateSourceReaderFromURL');return self.wrap(pointer)
    def close(self):
        require(threading.current_thread().ident==self.owner,'state.wrong_writer')
        if self.mf_started:self.MFShutdown();self.mf_started=False
        if self.com_started:self.CoUninitialize();self.com_started=False

class Reader(object):
    def __init__(self,path,cancel=None,api=None):
        self.api=api;self.own_api=api is None;self.reader=None;self.cancel=cancel
        try:
            if self.api is None:self.api=API()
            self.reader=self.api.file_reader(path)
            checked(self.reader.call(4,H,[U,H],ALL_STREAMS,0),'SetStreamSelection')
            self.configure()
            checked(self.reader.call(4,H,[U,H],FIRST_AUDIO,1),'SetStreamSelection')
        except BaseException:self.close();raise
    def configure(self):
        error=None
        for subtype,channels in ((FLOAT,2),(FLOAT,None),(PCM,2),(PCM,None)):
            partial=self.api.media_type()
            try:
                partial.guid(MAJOR,AUDIO);partial.guid(SUBTYPE,subtype)
                if channels:checked(partial.call(21,H,[P,U],C.byref(CHANNELS),channels),'SetUINT32')
                checked(self.reader.call(7,H,[U,P,P],FIRST_AUDIO,None,partial.pointer),'SetCurrentMediaType')
                self.format();return
            except TenyError as current:error=current
            finally:partial.close()
        raise error
    def format(self):
        pointer=P();checked(self.reader.call(6,H,[U,C.POINTER(P)],FIRST_AUDIO,C.byref(pointer)),'GetCurrentMediaType')
        value=self.api.wrap(pointer)
        try:
            self.rate,self.channels,self.bits,self.floating=audio_format(value)
        finally:value.close()
    def records(self):
        while True:
            if self.cancel and self.cancel():raise TenyError('job.cancelled')
            actual=U();flags=U();stamp=L();pointer=P()
            result=self.reader.call(9,H,[U,U,C.POINTER(U),C.POINTER(U),C.POINTER(L),C.POINTER(P)],FIRST_AUDIO,0,C.byref(actual),C.byref(flags),C.byref(stamp),C.byref(pointer))
            sample=self.api.wrap(pointer)
            try:
                checked(result,'ReadSample')
                require(not flags.value&1,'audio.system_decoder')
                if flags.value&CURRENT_TYPE_CHANGED:self.format()
                if sample.pointer.value:
                    iterator=sample_records(self.api,sample,(self.rate,self.channels,self.bits,self.floating),stamp.value/10000.,self.cancel)
                    try:
                        for record in iterator:yield record
                    finally:iterator.close()
                if flags.value&END_OF_STREAM:return
            finally:sample.close()
    def close(self):
        try:
            if self.reader:self.reader.close();self.reader=None
        finally:
            if self.own_api and self.api:self.api.close();self.api=None

def blocks(path,cancel=None,progress=None,api=None):
    from .pcm_resample import convert
    reader=Reader(path,cancel,api);iterator=convert(reader.records(),cancel);count=0
    try:
        for stamp,block in iterator:
            count+=len(block)//2
            if progress:progress(count,None)
            yield block
    finally:iterator.close();reader.close()

def stream_blocks(source,cancel=None,loopback_url=None,api=None):
    """One system decoder for the lifetime of an authenticated live response."""
    from .compressed_audio import frames
    from .pcm_resample import convert
    from .windows_transform import records
    iterator=None;encoded=None
    try:
        prefix=b''
        while len(prefix)<8:
            if cancel and cancel():raise TenyError('job.cancelled')
            raw=source.read(4096)
            if not raw:break
            prefix+=raw
        stripped=prefix.lstrip(b'\xef\xbb\xbf \r\n')
        if stripped.startswith(b'#EXTM3U'):
            require(loopback_url==getattr(source,'url',None) and callable(getattr(source,'open_child',None)),'transport.local_auth')
            parts=[prefix]
            while True:
                if cancel and cancel():raise TenyError('job.cancelled')
                raw=source.read(4096)
                if not raw:break
                parts.append(raw)
            source.close()
            from .hls_audio import Source
            encoded=Source(loopback_url,b''.join(parts),source.open_child,cancel).frames()
        else:
            def chunks():
                if prefix:yield prefix
                while True:
                    if cancel and cancel():raise TenyError('job.cancelled')
                    raw=source.read(4096)
                    if not raw:return
                    yield raw
            encoded=frames(chunks(),cancel)
        iterator=convert(records(encoded,cancel,api),cancel)
        for stamp,block in iterator:yield block
    finally:
        try:
            if iterator:iterator.close()
        finally:
            try:
                if encoded:encoded.close()
            finally:source.close()
