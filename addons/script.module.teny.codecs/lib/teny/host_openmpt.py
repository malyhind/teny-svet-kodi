"""Public libopenmpt C API; the ready desktop dependency is installed by Kodi."""
from __future__ import absolute_import,division,unicode_literals
import array,ctypes as C,glob,os,xml.etree.ElementTree as ET
from .audio import RATE,Pcm
from .compat import open_vfs,text
from .errors import require,TenyError
P=C.c_void_p;I=C.c_int;F=C.c_float
def supported_platform():
    import xbmc
    return bool(xbmc.getCondVisibility('System.Platform.OSX') or
                xbmc.getCondVisibility('System.Platform.Windows') and not xbmc.getCondVisibility('System.Platform.UWP'))

class API(object):
    def __init__(self,library):
        self.library=library
        for name,result,args in [('openmpt_module_create_from_memory',P,[P,C.c_size_t,P,P,P]),('openmpt_module_destroy',None,[P]),('openmpt_module_set_repeat_count',I,[P,I]),('openmpt_module_read_interleaved_float_stereo',C.c_size_t,[P,I,C.c_size_t,C.POINTER(F)]),('openmpt_module_error_get_last',I,[P]),('openmpt_module_error_clear',None,[P])]:
            try:fn=getattr(library,name)
            except AttributeError:raise TenyError('audio.openmpt_symbol_unavailable',detail={'symbol':name})
            fn.restype,fn.argtypes=result,args;setattr(self,name,fn)
def resident_api():
    try:import xbmc,xbmcaddon,xbmcvfs
    except ImportError:raise TenyError('audio.kodi_host_required')
    require(supported_platform(),'audio.tracker_platform',supported_platforms=['macOS','Windows desktop'])
    from .openmpt_provider import installed_libraries
    try:
        providers=installed_libraries()
        if getattr(providers,'api','openmpt')=='libxmp4':
            from .host_xmp import API as DecoderAPI
        else:DecoderAPI=API
        api=DecoderAPI(providers[-1]);api.dependency_libraries=providers
        return api
    except (TenyError,RuntimeError,IOError,OSError,ValueError,KeyError):pass
    libraries=[];paths=[];translate=getattr(xbmcvfs,'translatePath',None) or getattr(xbmc,'translatePath',None)
    try:libraries.append(C.CDLL(None))
    except (OSError,TypeError):pass
    for root in (translate('special://xbmcbin/'),translate('special://xbmc/')):
        for sub in ('','system','lib'):
            for pattern in ('libopenmpt.so*','libopenmpt*.dylib','libopenmpt*.dll','openmpt*.dll'):paths.extend(glob.glob(os.path.join(text(root),sub,pattern)))
    try:
        root=text(translate(xbmcaddon.Addon('audiodecoder.openmpt').getAddonInfo('path')))
        metadata=ET.parse(os.path.join(root,'addon.xml')).getroot()
        for extension in metadata.findall('./extension[@point="kodi.audiodecoder"]'):
            for name,value in extension.attrib.items():
                if name.startswith('library_'):
                    path=os.path.realpath(os.path.join(root,value))
                    if path.startswith(os.path.realpath(root)+os.sep):paths.append(path)
    except (RuntimeError,IOError,OSError,ET.ParseError):pass
    for path in sorted(set(paths)):
        try:libraries.append(C.CDLL(path))
        except OSError:pass
    for library in libraries:
        try:return API(library)
        except TenyError:pass
    raise TenyError('audio.decoder_unavailable',detail={'required':'installed Kodi libopenmpt public C API','formats':['MOD','XM','S3M','IT']})
def blocks(path,cancel=None,progress=None,api=None,duration_ms=None):
    api=api or resident_api()
    if getattr(api,'backend','openmpt')=='libxmp4':
        from .host_xmp import blocks as decoded
        iterator=decoded(path,cancel,progress,api,duration_ms)
        try:
            for values in iterator:yield values
        finally:iterator.close()
        return
    reader=open_vfs(path);data=bytearray();module=None
    try:
        while True:
            if cancel and cancel():raise TenyError('job.cancelled')
            block=reader.read(128*1024)
            if not block:break
            data.extend(block)
    finally:reader.close()
    storage=(C.c_ubyte*len(data)).from_buffer(data)
    log=C.CFUNCTYPE(None,C.c_char_p,P)(lambda message,user:None)
    module=api.openmpt_module_create_from_memory(C.cast(storage,P),len(data),C.cast(log,P),None,None);require(module,'audio.invalid_tracker')
    # libopenmpt has copied the data at creation; do not retain a second encoded copy.
    del storage,data
    try:
        require(api.openmpt_module_set_repeat_count(module,0),'audio.tracker_repeat')
        position=0;limit=None if duration_ms is None else int(duration_ms*RATE/1000)
        while limit is None or position<limit:
            if cancel and cancel():raise TenyError('job.cancelled')
            count=2048 if limit is None else min(2048,limit-position);buffer=(F*(count*2))()
            api.openmpt_module_error_clear(module)
            actual=api.openmpt_module_read_interleaved_float_stereo(module,RATE,count,buffer)
            require(0<=actual<=count,'audio.invalid_decoder_block');require(api.openmpt_module_error_get_last(module)==0,'audio.invalid_tracker')
            if not actual:break
            raw=C.string_at(buffer,actual*8);samples=array.array('f')
            if hasattr(samples,'frombytes'):samples.frombytes(raw)
            else:samples.fromstring(raw)
            position+=actual
            if progress:progress(position,limit)
            yield samples
    finally:api.openmpt_module_destroy(module)

def pcm(path,cancel=None,progress=None,api=None,duration_ms=None):
    samples=array.array('f');iterator=blocks(path,cancel,progress,api,duration_ms)
    try:
        for block in iterator:samples.extend(block)
    finally:iterator.close()
    return Pcm(samples)
