"""Public FFmpeg C interfaces already supplied by the Kodi host.

No library is downloaded, built or bundled. This adapter rejects an unknown ABI
before dereferencing it. External bytes belong to NetworkPort; hydrated local
HLS may use only the file/crypto protocols.
"""
from __future__ import absolute_import,division,unicode_literals
import array,ctypes as C,errno,glob,os,re,io,struct
from .audio import RATE,Pcm
from .compat import text,open_vfs
from .errors import TenyError,require

P=C.c_void_p;I=C.c_int;U=C.c_uint;L=C.c_int64;UL=C.c_uint64;B=C.c_ubyte;BP=C.POINTER(B)
class Rational(C.Structure):_fields_=[('num',I),('den',I)]
class ChannelLayout(C.Structure):_fields_=[('order',I),('nb_channels',I),('mask_or_map',UL),('opaque',P)]
def structure(name,fields):
    # Python2 type() requires a byte class name. These identifiers are ASCII;
    # public field layouts and Unicode media metadata remain unchanged.
    return type(str(name),(C.Structure,),{'_fields_':fields})
class FramePrefix(C.Structure):_fields_=[('data',BP*8),('linesize',I*8),('extended_data',C.POINTER(BP)),('width',I),('height',I),('nb_samples',I),('format',I)]
def frame_type(util):
    fields=list(FramePrefix._fields_)
    if util<60:fields.append(('key_frame',I))
    fields += [('pict_type',I),('sample_aspect_ratio',Rational),('pts',L)]
    return structure('AVFrameTimestamp'+str(util),fields)

class FormatPrefix(C.Structure):_fields_=[('av_class',P),('iformat',P),('oformat',P),('priv_data',P),('pb',P),('ctx_flags',I),('nb_streams',U),('streams',C.POINTER(P))]
InterruptFunction=C.CFUNCTYPE(I,P)
class Interrupt(C.Structure):_fields_=[('callback',InterruptFunction),('opaque',P)]
def context_type(major):
    fields=list(FormatPrefix._fields_)
    if major>=61:fields += [('nb_stream_groups',U),('stream_groups',P),('nb_chapters',U),('chapters',P)]
    if major<59:fields.append(('filename',C.c_char*1024))
    if major>=58:fields.append(('url',P))
    fields += [('start_time',L),('duration',L),('bit_rate',L),('packet_size',U),('max_delay',I),('flags',I),('probesize',L),('max_analyze_duration',L),('key',P),('keylen',I),('nb_programs',U),('programs',P),('video_codec_id',I),('audio_codec_id',I),('subtitle_codec_id',I)]
    if major>=61:fields.append(('data_codec_id',I))
    else:fields += [('max_index_size',U),('max_picture_buffer',U),('nb_chapters',U),('chapters',P)]
    fields += [('metadata',P),('start_time_realtime',L),('fps_probe_size',I),('error_recognition',I),('interrupt_callback',Interrupt)]
    return structure('AVFormatContext'+str(major),fields)
class IoPrefix(C.Structure):_fields_=[('av_class',P),('buffer',P)]
PACKET_FIELDS=[('buf',P),('pts',L),('dts',L),('data',BP),('size',I),('stream_index',I),('flags',I),('side_data',P),('side_data_elems',I),('duration',L),('pos',L)]
class PacketPrefix(C.Structure):_fields_=PACKET_FIELDS
class PacketOld(C.Structure):_fields_=PACKET_FIELDS+[('convergence_duration',L)]
class PacketNew(C.Structure):_fields_=PACKET_FIELDS+[('opaque',P),('opaque_ref',P),('time_base',Rational)]
class Fraction(C.Structure):_fields_=[('val',L),('num',L),('den',L)]

def stream_type(major):
    if major>=60:
        fields=[('av_class',P),('index',I),('id',I),('codecpar',P),('priv_data',P),('time_base',Rational),('start_time',L),('duration',L),('nb_frames',L)]
    else:
        fields=[('index',I),('id',I)]
        if major<59:fields.append(('codec',P))
        fields.append(('priv_data',P))
        if major==57:fields.append(('pts',Fraction))
        fields += [('time_base',Rational),('start_time',L),('duration',L),('nb_frames',L)]
        # FFmpeg3.1 has a large internal region before codecpar. Its public
        # legacy codec pointer plus avcodec_copy_context avoids that region.
        if major==57:return structure('AVStream57',fields)
        fields += [('disposition',I),('discard',I),('sample_aspect_ratio',Rational),('metadata',P),('avg_frame_rate',Rational),('attached_pic',PacketOld if major<59 else PacketNew),('side_data',P),('nb_side_data',I),('event_flags',I)]
        if major>=58:fields.append(('r_frame_rate',Rational))
        if major==58:fields.append(('recommended_encoder_configuration',P))
        fields.append(('codecpar',P))
    return structure('AVStream'+str(major),fields)

class ParameterPrefix(C.Structure):_fields_=[('codec_type',I),('codec_id',I),('codec_tag',C.c_uint32),('extradata',BP),('extradata_size',I)]
def video_parameter_type(major):
    fields=list(ParameterPrefix._fields_)
    if major>=61:fields += [('coded_side_data',P),('nb_coded_side_data',I)]
    fields += [('format',I),('bit_rate',L),('bits_per_coded_sample',I),('bits_per_raw_sample',I),('profile',I),('level',I),('width',I),('height',I),('sample_aspect_ratio',Rational)]
    return structure('AVCodecParametersVideo'+str(major),fields)
class API(object):
    def __init__(self,libraries=None):
        if libraries is None:
            try:libraries=[C.CDLL(None)]
            except (OSError,TypeError):libraries=[]
        self.libraries=list(libraries);self.functions={}
        self.bind('avutil_version',U,[]);self.bind('av_version_info',C.c_char_p,[])
        version=self.av_version_info().decode('ascii','replace');util=self.avutil_version()>>16
        function=self.bind('avformat_version',U,[],False)
        if function:major=function()>>16
        else:
            match=re.search(r'(?:^|[^\d])(3|4|5|6|7|8)\.(\d+)',version)
            require(match,'audio.host_abi_unidentified',version=version)
            major=int(match.group(1))+54
        require(57<=major<=62 and util==major-2,'audio.host_abi_unsupported',format_major=major,util_major=util,version=version)
        self.major,self.util,self.version,self.Stream,self.Frame=major,util,version,stream_type(major),frame_type(util)
        self.FormatContext=context_type(major)
        # Static Kodi links may strip unused version accessors while exporting
        # the decoder functions that Kodi itself uses. Check these if present.
        codec_version=self.bind('avcodec_version',U,[],False);swr_version=self.bind('swresample_version',U,[],False)
        self.codec_major=codec_version()>>16 if codec_version else None
        self.resample_major=swr_version()>>16 if swr_version else None
        require((self.codec_major is None or self.codec_major==major) and (self.resample_major is None or self.resample_major=={57:2,58:3,59:4,60:4,61:5,62:6}[major]),'audio.host_abi_unsupported',version=version)
        for name,result,args in [
            ('av_malloc',P,[C.c_size_t]),('av_free',None,[P]),('av_dict_set',I,[C.POINTER(P),C.c_char_p,C.c_char_p,I]),('av_dict_free',None,[C.POINTER(P)]),
            ('avformat_alloc_context',P,[]),('avformat_open_input',I,[C.POINTER(P),C.c_char_p,P,C.POINTER(P)]),('avformat_find_stream_info',I,[P,P]),('av_find_best_stream',I,[P,I,I,I,C.POINTER(P),I]),('av_read_frame',I,[P,P]),('avformat_close_input',None,[C.POINTER(P)]),
            ('avio_alloc_context',P,[P,I,I,P,P,P,P]),('avcodec_alloc_context3',P,[P]),('avcodec_parameters_to_context',I,[P,P]),('avcodec_open2',I,[P,P,P]),('avcodec_send_packet',I,[P,P]),('avcodec_receive_frame',I,[P,P]),('avcodec_free_context',None,[C.POINTER(P)]),
            ('av_packet_alloc',P,[]),('av_packet_unref',None,[P]),('av_packet_free',None,[C.POINTER(P)]),('av_frame_alloc',P,[]),('av_frame_unref',None,[P]),('av_frame_free',None,[C.POINTER(P)]),('av_opt_get_int',I,[P,C.c_char_p,I,C.POINTER(L)]),
            ('swr_init',I,[P]),('swr_convert',I,[P,C.POINTER(BP),I,C.POINTER(BP),I]),('swr_get_delay',L,[P,L]),('swr_free',None,[C.POINTER(P)])]:self.bind(name,result,args)
        self.bind('av_opt_set_q',I,[P,C.c_char_p,Rational,I])
        if major==57:
            self.bind('avcodec_copy_context',I,[P,P]);self.bind('av_opt_set_int',I,[P,C.c_char_p,L,I])
        self.bind('avio_context_free',None,[C.POINTER(P)],False)
        self.new_layout=bool(self.bind('av_opt_get_chlayout',I,[P,C.c_char_p,I,C.POINTER(ChannelLayout)],False)) if util>=57 else False
        if self.new_layout:
            self.bind('av_channel_layout_default',None,[C.POINTER(ChannelLayout),I]);self.bind('av_channel_layout_uninit',None,[C.POINTER(ChannelLayout)])
            self.bind('swr_alloc_set_opts2',I,[C.POINTER(P),C.POINTER(ChannelLayout),I,I,C.POINTER(ChannelLayout),I,I,I,P])
        else:
            self.bind('av_get_default_channel_layout',L,[I]);self.bind('swr_alloc_set_opts',P,[P,L,I,I,L,I,I,I,P])
    def bind(self,name,result,args,required=True):
        for library in self.libraries:
            try:function=getattr(library,name)
            except AttributeError:continue
            function.restype,function.argtypes=result,args;self.functions[name]=function;setattr(self,name,function);return function
        if required:raise TenyError('audio.host_symbol_unavailable',detail={'symbol':name})
        return None
    def integer(self,context,name):
        value=L();result=self.av_opt_get_int(context,name.encode('ascii'),0,C.byref(value))
        require(result>=0,'audio.host_property_unavailable',property=name,error=result);return value.value
    def check(self,result):
        require(result>=0,'audio.host_decode',error=result)
        return result
    def stream(self,context,index):
        value=C.cast(context,C.POINTER(FormatPrefix)).contents
        require(0<value.nb_streams and bool(value.streams) and 0<=index<value.nb_streams,'audio.host_stream')
        stream=C.cast(value.streams[index],C.POINTER(self.Stream)).contents
        require(stream.index==index and bool(stream.codec if self.major==57 else stream.codecpar) and stream.time_base.den>0,'audio.host_abi_unsupported')
        return stream
    def copy_stream(self,target,source):
        if self.major==57:
            self.check(self.avcodec_copy_context(target.codec,source.codec));self.check(self.av_opt_set_int(target.codec,b'codec_tag',0,0))
        else:
            self.check(self.avcodec_parameters_copy(target.codecpar,source.codecpar));C.cast(target.codecpar,C.POINTER(ParameterPrefix)).contents.codec_tag=0

def resident_api():
    """Only the running Kodi process and DLLs under Kodi's own installation."""
    try:import xbmc
    except ImportError:raise TenyError('audio.kodi_host_required')
    libraries=[];errors=[]
    try:libraries.append(C.CDLL(None))
    except (OSError,TypeError) as error:errors.append(text(error))
    import xbmcvfs
    translate=getattr(xbmcvfs,'translatePath',None) or getattr(xbmc,'translatePath',None)
    roots=[text(translate('special://xbmcbin/')),text(translate('special://xbmc/'))]
    for name in ('XBMC_ANDROID_LIBS','KODI_ANDROID_LIBS'):
        if os.environ.get(name):roots.append(text(os.environ[name]))
    # Android loads libkodi in a local linker namespace; the process handle alone
    # need not expose its symbols. Only Kodi's own directories are considered.
    patterns=('avutil-*.dll','avcodec-*.dll','avformat-*.dll','swresample-*.dll') if os.name=='nt' else ('libkodi.so','libxbmc.so','libavutil.so*','libavcodec.so*','libavformat.so*','libswresample.so*','libavutil.*.dylib','libavcodec.*.dylib','libavformat.*.dylib','libswresample.*.dylib')
    seen=set()
    for root in roots:
        for sub in ('','system','system/ffmpeg','system/players/VideoPlayer','lib','Frameworks'):
            for pattern in patterns:
                for path in sorted(glob.glob(os.path.join(root,sub,pattern))):
                    if path in seen:continue
                    seen.add(path)
                    try:libraries.append(C.CDLL(path))
                    except OSError as error:errors.append(text(error))
    try:return API(libraries)
    except TenyError as error:
        error.detail=dict(error.detail or {},candidate_load_errors=errors);raise

class Input(object):
    READ=C.CFUNCTYPE(I,P,BP,I);SEEK=C.CFUNCTYPE(L,P,L,I)
    def __init__(self,api,source,cancel=None,local_url=None,live=False,loopback_url=None):
        self.api,self.source,self.cancel=api,source,cancel;self.error=None;self.context=P();self.io=P();self.buffer=P();self.closed=False
        self.read_callback=self.READ(self.read);self.seek_callback=self.SEEK(self.seek)
        self.interrupt_callback=InterruptFunction(lambda opaque:1 if self.closed or self.cancel and self.cancel() else 0)
        try:
            self.buffer=P(api.av_malloc(32768));require(self.buffer.value,'audio.memory')
            self.io=P(api.avio_alloc_context(self.buffer,32768,0,None,C.cast(self.read_callback,P),None,None if live else C.cast(self.seek_callback,P)));require(self.io.value,'audio.memory')
            self.buffer=P() # AVIO owns and may replace the original buffer.
            self.context=P(api.avformat_alloc_context());require(self.context.value,'audio.memory')
            C.cast(self.context,C.POINTER(FormatPrefix)).contents.pb=self.io.value
            C.cast(self.context,C.POINTER(api.FormatContext)).contents.interrupt_callback=Interrupt(self.interrupt_callback,None)
            options=P()
            try:
                if loopback_url:
                    from .compat import urlsplit
                    parsed=urlsplit(loopback_url);require(parsed.scheme=='http' and parsed.hostname=='127.0.0.1','transport.local_auth')
                api.check(api.av_dict_set(C.byref(options),b'protocol_whitelist',b'http,tcp,crypto' if loopback_url else b'file,crypto' if local_url else b'',0))
                if live:
                    api.check(api.av_dict_set(C.byref(options),b'probesize',b'65536',0));api.check(api.av_dict_set(C.byref(options),b'analyzeduration',b'1000000',0))
                    api.check(api.av_dict_set(C.byref(options),b'allowed_extensions',b'ALL',0))
                filename=loopback_url or local_url
                result=api.avformat_open_input(C.byref(self.context),filename.encode('utf8') if filename else None,None,C.byref(options));self.check(result)
            finally:api.av_dict_free(C.byref(options))
            self.check(api.avformat_find_stream_info(self.context,None))
        except Exception:self.close();raise
    def check_cancel(self):
        if self.cancel and self.cancel():raise TenyError('job.cancelled')
    def read(self,opaque,target,size):
        try:
            self.check_cancel();data=self.source.read(size)
            require(data is not None,'audio.reader_would_block')
            if not data:return -541478725 # AVERROR_EOF, never a temporary shortage.
            require(len(data)<=size,'audio.invalid_reader');C.memmove(target,data,len(data));return len(data)
        except Exception as error:self.error=error;return -5
    def seek(self,opaque,offset,whence):
        try:
            self.check_cancel()
            if whence&0x10000:
                current=self.source.tell();self.source.seek(0,2);size=self.source.tell();self.source.seek(current,0);return size
            self.source.seek(offset,whence&~0x20000);return self.source.tell()
        except (IOError,OSError,AttributeError):return -29
        except Exception as error:self.error=error;return -5
    def check(self,result):
        self.check_cancel()
        if self.error:raise self.error
        self.api.check(result)
    def close(self):
        if self.closed:return
        self.closed=True;api=self.api
        if self.context.value:api.avformat_close_input(C.byref(self.context))
        if self.io.value:
            api.av_free(C.cast(self.io,C.POINTER(IoPrefix)).contents.buffer)
            if 'avio_context_free' in api.functions:api.avio_context_free(C.byref(self.io))
            else:api.av_free(self.io);self.io=P()
        if self.buffer.value:api.av_free(self.buffer);self.buffer=P()

class Decoder(object):
    def __init__(self,reader):
        self.reader,self.api=reader,reader.api;api=self.api;self.codec=P();self.frame=P();self.packet=P();self.swr=P();self.layout=None;self.closed=False
        try:
            decoder=P();self.index=api.av_find_best_stream(reader.context,1,-1,-1,C.byref(decoder),0);reader.check(self.index)
            self.codec=P(api.avcodec_alloc_context3(decoder));self.packet=P(api.av_packet_alloc());self.frame=P(api.av_frame_alloc())
            require(self.codec.value and self.packet.value and self.frame.value,'audio.memory')
            source=api.stream(reader.context,self.index)
            api.check(api.avcodec_copy_context(self.codec,source.codec) if api.major==57 else api.avcodec_parameters_to_context(self.codec,source.codecpar));api.check(api.avcodec_open2(self.codec,decoder,None))
            self.time_base=api.stream(reader.context,self.index).time_base
            api.check(api.av_opt_set_q(self.codec,b'pkt_timebase',self.time_base,0))
        except Exception:self.close();raise
    def resample(self,frame=None):
        api=self.api;rate=api.integer(self.codec,'ar')
        if frame is not None:
            channels=ChannelLayout()
            try:
                if api.new_layout:
                    api.check(api.av_opt_get_chlayout(self.codec,b'ch_layout',0,C.byref(channels)));layout_id=channels.mask_or_map
                    if channels.order==2:
                        describe=api.bind('av_channel_layout_describe',I,[C.POINTER(ChannelLayout),C.c_char_p,C.c_size_t])
                        buffer=C.create_string_buffer(256);size=describe(C.byref(channels),buffer,len(buffer));api.check(size)
                        if size>=len(buffer):buffer=C.create_string_buffer(size+1);api.check(describe(C.byref(channels),buffer,len(buffer)))
                        layout_id=buffer.value
                    signature=(rate,frame.format,channels.order,channels.nb_channels,layout_id)
                else:signature=(rate,frame.format,api.integer(self.codec,'ac'),api.integer(self.codec,'channel_layout'))
                require(rate>0 and signature[3 if api.new_layout else 2]>0,'audio.host_layout')
                if self.layout!=signature:
                    if self.swr.value:api.swr_free(C.byref(self.swr))
                    if api.new_layout:
                        output=ChannelLayout();api.av_channel_layout_default(C.byref(output),2)
                        try:api.check(api.swr_alloc_set_opts2(C.byref(self.swr),C.byref(output),3,RATE,C.byref(channels),frame.format,rate,0,None))
                        finally:api.av_channel_layout_uninit(C.byref(output))
                    else:
                        layout=signature[3] or api.av_get_default_channel_layout(signature[2]);self.swr=P(api.swr_alloc_set_opts(None,3,3,RATE,layout,frame.format,rate,0,None))
                    require(self.swr.value,'audio.memory');api.check(api.swr_init(self.swr));self.layout=signature
            finally:
                if api.new_layout:api.av_channel_layout_uninit(C.byref(channels))
        if not self.swr.value:return array.array('f')
        count=((api.swr_get_delay(self.swr,rate)+(frame.nb_samples if frame is not None else 0))*RATE+rate-1)//rate+32
        storage=(C.c_float*(count*2))();out=(BP*1)(C.cast(storage,BP));actual=api.swr_convert(self.swr,out,count,frame.extended_data if frame is not None else None,frame.nb_samples if frame is not None else 0);api.check(actual)
        samples=array.array('f');raw=C.string_at(storage,actual*8)
        if hasattr(samples,'frombytes'):samples.frombytes(raw)
        else:samples.fromstring(raw)
        return samples
    def receive(self,timed=False):
        api=self.api
        while True:
            self.reader.check_cancel();result=api.avcodec_receive_frame(self.codec,self.frame)
            if result in (-errno.EAGAIN,-541478725):return
            api.check(result)
            try:
                frame=C.cast(self.frame,C.POINTER(api.Frame)).contents
                delay=api.swr_get_delay(self.swr,api.integer(self.codec,'ar')) if self.swr.value else 0
                samples=self.resample(frame)
                stamp=None if frame.pts==-(1<<63) else frame.pts*self.time_base.num*1000/self.time_base.den-delay*1000/api.integer(self.codec,'ar')
                yield (stamp,samples) if timed else samples
            finally:api.av_frame_unref(self.frame)
    def blocks(self,timed=False):
        api=self.api
        while True:
            self.reader.check_cancel();result=api.av_read_frame(self.reader.context,self.packet)
            if self.reader.error:raise self.reader.error
            if result==-541478725:break
            api.check(result)
            try:
                if C.cast(self.packet,C.POINTER(PacketPrefix)).contents.stream_index!=self.index:continue
                result=api.avcodec_send_packet(self.codec,self.packet)
                if result==-errno.EAGAIN:
                    for block in self.receive(timed):yield block
                    result=api.avcodec_send_packet(self.codec,self.packet)
                api.check(result)
                for block in self.receive(timed):yield block
            finally:api.av_packet_unref(self.packet)
        api.check(api.avcodec_send_packet(self.codec,None))
        for block in self.receive(timed):yield block
        while True:
            block=self.resample()
            if not block:break
            yield (None,block) if timed else block
    def close(self):
        if self.closed:return
        self.closed=True;api=self.api
        if self.swr.value:api.swr_free(C.byref(self.swr))
        if self.frame.value:api.av_frame_free(C.byref(self.frame))
        if self.packet.value:api.av_packet_free(C.byref(self.packet))
        if self.codec.value:api.avcodec_free_context(C.byref(self.codec))

def decoder_api():
    try:return resident_api()
    except TenyError as error:
        if os.name!='nt' or error.code not in ('audio.host_symbol_unavailable','audio.host_abi_unidentified','audio.host_abi_unsupported'):raise
        return None # Windows' static codec has no public exports. Use its OS API.

def blocks(path,cancel=None,progress=None,api=None):
    if api is None:api=decoder_api()
    if api is None:
        from .windows_media import blocks as system_blocks
        iterator=system_blocks(path,cancel,progress)
        try:
            for block in iterator:yield block
        finally:iterator.close()
        return
    source=open_vfs(path);reader=decoder=None
    try:
        reader=Input(api,source,cancel);decoder=Decoder(reader);count=0
        for block in decoder.blocks():
            count+=len(block)//2
            if progress:progress(count,None)
            yield block
    finally:
        if decoder:decoder.close()
        if reader:reader.close()
        source.close()

def stream_blocks(source,cancel=None,api=None,loopback_url=None):
    """Non-seekable input from the authenticated local gateway only."""
    if api is None:api=decoder_api()
    if api is None:
        from .windows_media import stream_blocks as system_blocks
        iterator=system_blocks(source,cancel,loopback_url=loopback_url)
        try:
            for block in iterator:yield block
        finally:iterator.close()
        return
    reader=decoder=None
    try:
        reader=Input(api,source,cancel,live=True,loopback_url=loopback_url);decoder=Decoder(reader)
        for block in decoder.blocks():yield block
    finally:
        if decoder:decoder.close()
        if reader:reader.close()
        source.close()

def pcm(path,cancel=None,progress=None,api=None):
    """Small explicit probe helper; runtime preparation consumes blocks()."""
    samples=array.array('f');iterator=blocks(path,cancel,progress,api)
    try:
        for block in iterator:samples.extend(block)
    finally:iterator.close()
    return Pcm(samples)

class TimedPcm(object):
    """Place decoded blocks on one 48 kHz clock, preserving gaps and priming."""
    def __init__(self,origin_ms=0,precision_ms=0):self.origin_ms=origin_ms;self.precision=max(0,int(round(precision_ms*RATE/2000)));self.samples=array.array('f')
    def append(self,pts_ms,samples):
        require(len(samples)%2==0,'audio.channels')
        position=len(self.samples)//2 if pts_ms is None else int(round((pts_ms-self.origin_ms)*RATE/1000))
        if position<0:
            samples=samples[min(len(samples),-position*2):];position=0
        cursor=len(self.samples)//2
        if abs(position-cursor)<=self.precision:position=cursor
        if position>cursor:self.samples.extend(array.array('f',[0.])*((position-cursor)*2))
        if position<cursor:samples=samples[min(len(samples),(cursor-position)*2):]
        self.samples.extend(samples)
    def result(self):return Pcm(self.samples)

def timed_blocks(iterator,origin_ms=0,precision_ms=0):
    """PTS placement with bounded silence blocks, not a growing PCM array."""
    cursor=0;precision=max(0,int(round(precision_ms*RATE/2000)))
    try:
        for stamp,samples in iterator:
            position=cursor if stamp is None else int(round((stamp-origin_ms)*RATE/1000))
            if position<0:samples=samples[min(len(samples),-position*2):];position=0
            if abs(position-cursor)<=precision:position=cursor
            while position>cursor:
                count=min(4096,position-cursor);yield array.array('f',[0.])*(count*2);cursor+=count
            if position<cursor:samples=samples[min(len(samples),(cursor-position)*2):]
            if samples:yield samples;cursor+=len(samples)//2
    finally:
        if hasattr(iterator,'close'):iterator.close()

def local_input(api,path,cancel=None):
    """Only hydrated local data. HLS children can open file/crypto, never HTTP."""
    source=open_vfs(path)
    try:return Input(api,source,cancel,path if path.lower().endswith('.m3u8') else None)
    except BaseException:source.close();raise

def video_demux(path,cancel=None):
    api=decoder_api()
    if api is not None:return Demux(path,cancel,api)
    if path.lower().endswith('.m3u8'):
        from .transport_demux import Demux as TransportDemux
        return TransportDemux(path,cancel)
    head=b''
    if path.lower().endswith(('.ts','.m2ts','.bin')):
        with open(path,'rb') as source:head=source.read(377)
    if len(head)>=377 and head[0:1]==head[188:189]==head[376:377]==b'G':
        from .transport_demux import Demux as TransportDemux
        return TransportDemux(path,cancel)
    from .windows_video import Demux as SystemDemux
    return SystemDemux(path,cancel)

def video_output(demux,output):
    if hasattr(demux,'video_spec'):
        from .matroska_data import Output
        return Output(demux,output)
    return MatroskaOutput(demux,output)

class Demux(object):
    """A handle lease over the source; packets remain compressed."""
    def __init__(self,path,cancel=None,api=None):
        self.api=api or resident_api();self.path,self.cancel=path,cancel;self.reader=local_input(self.api,path,cancel);self.packet=P();self.closed=False
        try:
            self.video=self.api.av_find_best_stream(self.reader.context,0,-1,-1,None,0);self.reader.check(self.video)
            self.audio=self.api.av_find_best_stream(self.reader.context,1,-1,-1,None,0)
            require(self.audio>=0 or self.audio==-1381258232,'audio.host_decode',error=self.audio)
            indices=[self.video]+([self.audio] if self.audio>=0 else [])
            starts=[self.api.stream(self.reader.context,i) for i in indices]
            self.origin_ms=min([s.start_time*s.time_base.num*1000/s.time_base.den for s in starts if s.start_time!=-(1<<63)] or [0])
            self.duration_ms=max([s.duration*s.time_base.num*1000/s.time_base.den for s in starts if s.duration>0] or [0])
            self.packet=P(self.api.av_packet_alloc());require(self.packet.value,'audio.memory')
        except BaseException:self.close();raise
    def original_pcm(self,progress=None,cache=None):
        if self.audio<0:return Pcm(array.array('f'))
        if cache is not None:
            from .pcm_store import prepare
            from .storage import file_digest
            def producer():
                reader=local_input(self.api,self.path,self.cancel);decoder=None;iterator=None
                try:
                    decoder=Decoder(reader);iterator=timed_blocks(decoder.blocks(True),self.origin_ms,decoder.time_base.num*1000/decoder.time_base.den)
                    for block in iterator:yield block
                finally:
                    if iterator:iterator.close()
                    if decoder:decoder.close()
                    reader.close();reader.source.close()
            return prepare(cache,{'source':file_digest(self.path),'decoder':self.api.version,'origin_ms':self.origin_ms},producer,self.cancel,progress)
        reader=local_input(self.api,self.path,self.cancel);decoder=None
        try:
            decoder=Decoder(reader);output=TimedPcm(self.origin_ms,decoder.time_base.num*1000/decoder.time_base.den)
            for stamp,samples in decoder.blocks(True):
                output.append(stamp,samples)
                if progress:progress(len(output.samples)//2,None)
            return output.result()
        finally:
            if decoder:decoder.close()
            reader.close();reader.source.close()
    def packets(self):
        api=self.api;stream=api.stream(self.reader.context,self.video);tb=stream.time_base
        require(tb.den>0,'media.time_base')
        while True:
            self.reader.check_cancel();result=api.av_read_frame(self.reader.context,self.packet)
            if self.reader.error:raise self.reader.error
            if result==-541478725:return
            api.check(result)
            try:
                p=C.cast(self.packet,C.POINTER(PacketPrefix)).contents
                if p.stream_index!=self.video:continue
                pts=p.pts if p.pts!=-(1<<63) else p.dts
                require(pts!=-(1<<63),'media.timestamp_missing')
                dts=p.dts if p.dts!=-(1<<63) else pts
                yield {'data':C.string_at(p.data,p.size),'pts_ms':pts*tb.num*1000/tb.den-self.origin_ms,'dts_ms':dts*tb.num*1000/tb.den-self.origin_ms,'keyframe':bool(p.flags&1),'duration_ms':p.duration*tb.num*1000/tb.den}
            finally:api.av_packet_unref(self.packet)
    def close(self):
        if self.closed:return
        self.closed=True
        if self.packet.value:self.api.av_packet_free(C.byref(self.packet))
        self.reader.close();self.reader.source.close()

class MatroskaOutput(object):
    """Use Kodi's installed public muxer to preserve codec-private data/BSFs."""
    WRITE=C.CFUNCTYPE(I,P,BP,I)
    SEEK=C.CFUNCTYPE(L,P,L,I)
    def __init__(self,demux,output):
        self.api,self.output,self.error=demux.api,output,None;api=self.api
        self.context,self.io,self.packet=P(),P(),P();self.closed=False;self.header=False
        functions=[('avformat_alloc_output_context2',I,[C.POINTER(P),P,C.c_char_p,C.c_char_p]),('avformat_new_stream',P,[P,P]),('avcodec_parameters_copy',I,[P,P]),('avformat_write_header',I,[P,C.POINTER(P)]),('av_interleaved_write_frame',I,[P,P]),('av_write_trailer',I,[P]),('avformat_free_context',None,[P]),('av_new_packet',I,[P,I])]
        for name,result,args in functions:api.bind(name,result,args)
        self.write_callback=self.WRITE(self.write);self.seek_callback=self.SEEK(self.seek)
        pcm_reader=None
        try:
            api.check(api.avformat_alloc_output_context2(C.byref(self.context),None,b'matroska',None));require(self.context.value,'audio.memory')
            buffer=P(api.av_malloc(32768));require(buffer.value,'audio.memory')
            self.io=P(api.avio_alloc_context(buffer,32768,1,None,None,C.cast(self.write_callback,P),C.cast(self.seek_callback,P)))
            if not self.io.value:api.av_free(buffer);raise TenyError('audio.memory')
            C.cast(self.context,C.POINTER(FormatPrefix)).contents.pb=self.io.value
            self.video_stream=api.avformat_new_stream(self.context,None);require(self.video_stream,'audio.memory')
            source=api.stream(demux.reader.context,demux.video);target=C.cast(self.video_stream,C.POINTER(api.Stream)).contents
            api.copy_stream(target,source);target.time_base=source.time_base
            # A one-frame WAVE declares the PCM stream with the public demux API;
            # no handwritten cross-version AVCodecParameters audio layout is used.
            raw=struct.pack('<4sI4s4sIHHIIHH4sI',b'RIFF',40,b'WAVE',b'fmt ',16,1,2,RATE,RATE*4,4,16,b'data',4)+b'\0'*4
            pcm_reader=Input(api,io.BytesIO(raw));audio_index=api.av_find_best_stream(pcm_reader.context,1,-1,-1,None,0);pcm_reader.check(audio_index)
            self.audio_stream=api.avformat_new_stream(self.context,None);require(self.audio_stream,'audio.memory');audio=C.cast(self.audio_stream,C.POINTER(api.Stream)).contents
            api.copy_stream(audio,api.stream(pcm_reader.context,audio_index));audio.time_base=Rational(1,RATE)
            options=P()
            try:
                api.check(api.av_dict_set(C.byref(options),b'avoid_negative_ts',b'make_non_negative',0));api.check(api.avformat_write_header(self.context,C.byref(options)));self.check()
            finally:api.av_dict_free(C.byref(options))
            self.packet=P(api.av_packet_alloc());require(self.packet.value,'audio.memory');self.header=True
        except BaseException:self.close();raise
        finally:
            if pcm_reader:pcm_reader.close()
    def seek(self,opaque,offset,whence):
        try:
            if whence&0x10000:
                current=self.output.tell();self.output.seek(0,2);size=self.output.tell();self.output.seek(current);return size
            self.output.seek(offset,whence&~0x20000);return self.output.tell()
        except (IOError,OSError,ValueError) as error:self.error=error;return -5
    def write(self,opaque,data,size):
        try:self.output.write(C.string_at(data,size));return size
        except Exception as error:self.error=error;return -5
    def check(self):
        if self.error:raise self.error
    def packet_ms(self,video,data,pts_ms,dts_ms=None,keyframe=True,duration_ms=0):
        api=self.api;stream=C.cast(self.video_stream if video else self.audio_stream,C.POINTER(api.Stream)).contents;tb=stream.time_base
        api.check(api.av_new_packet(self.packet,len(data)))
        try:
            packet=C.cast(self.packet,C.POINTER(PacketPrefix)).contents;C.memmove(packet.data,data,len(data));packet.stream_index=stream.index
            packet.pts=int(round(pts_ms*tb.den/(tb.num*1000)));packet.dts=int(round((pts_ms if dts_ms is None else dts_ms)*tb.den/(tb.num*1000)));packet.duration=int(round(duration_ms*tb.den/(tb.num*1000)));packet.flags=1 if keyframe else 0
            result=api.av_interleaved_write_frame(self.context,self.packet);self.check();api.check(result)
        finally:api.av_packet_unref(self.packet)
    def finish(self):
        result=self.api.av_write_trailer(self.context);self.check();self.api.check(result)
    def close(self):
        if self.closed:return
        self.closed=True;api=self.api
        if self.packet.value:api.av_packet_free(C.byref(self.packet))
        if self.context.value:api.avformat_free_context(self.context);self.context=P()
        if self.io.value:
            api.av_free(C.cast(self.io,C.POINTER(IoPrefix)).contents.buffer)
            if 'avio_context_free' in api.functions:api.avio_context_free(C.byref(self.io))
            else:api.av_free(self.io);self.io=P()
