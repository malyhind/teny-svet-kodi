"""Public libxmp4 C API for an unchanged ready desktop decoder.

The provider selects this API where the existing OpenMPT binary needs a newer
OS. Output uses the same bounded float-stereo iterator and owned disk cache.
"""
from __future__ import absolute_import, division, unicode_literals
import array
import ctypes as C
from .audio import RATE
from .compat import open_vfs
from .errors import TenyError, require

class Event(C.Structure):
    _fields_=[(name,C.c_ubyte) for name in ('note','ins','vol','fxt','fxp','f2t','f2p','flag')]

class ChannelInfo(C.Structure):
    _fields_=[('period',C.c_uint),('position',C.c_uint),('pitchbend',C.c_short)]+[(name,C.c_ubyte) for name in ('note','instrument','sample','volume','pan','reserved')]+[('event',Event)]

class FrameInfo(C.Structure):
    _fields_=[(name,C.c_int) for name in ('pos','pattern','row','num_rows','frame','speed','bpm','time','total_time','frame_time')]+[('buffer',C.c_void_p)]+[(name,C.c_int) for name in ('buffer_size','total_size','volume','loop_count','virt_channels','virt_used','sequence')]+[('channel_info',ChannelInfo*64)]

class API(object):
    backend='libxmp4'
    def __init__(self,library):
        self.library=library
        require(C.c_int.in_dll(library,'xmp_vercode').value>>16==4,'audio.decoder_unavailable')
        for name,result,args in [
            ('xmp_create_context',C.c_void_p,[]),('xmp_free_context',None,[C.c_void_p]),
            ('xmp_load_module_from_memory',C.c_int,[C.c_void_p,C.c_void_p,C.c_long]),
            ('xmp_release_module',None,[C.c_void_p]),('xmp_start_player',C.c_int,[C.c_void_p,C.c_int,C.c_int]),
            ('xmp_play_frame',C.c_int,[C.c_void_p]),('xmp_get_frame_info',None,[C.c_void_p,C.POINTER(FrameInfo)]),
            ('xmp_end_player',None,[C.c_void_p])]:
            try:fn=getattr(library,name)
            except AttributeError:raise TenyError('audio.decoder_unavailable',detail={'symbol':name})
            fn.restype,fn.argtypes=result,args;setattr(self,name,fn)

def blocks(path,cancel=None,progress=None,api=None,duration_ms=None):
    require(api is not None,'audio.decoder_unavailable')
    reader=open_vfs(path);data=bytearray()
    try:
        while True:
            if cancel and cancel():raise TenyError('job.cancelled')
            piece=reader.read(128*1024)
            if not piece:break
            data.extend(piece)
    finally:reader.close()
    context=api.xmp_create_context();require(context,'audio.invalid_tracker')
    loaded=started=False
    try:
        storage=(C.c_ubyte*len(data)).from_buffer(data)
        require(api.xmp_load_module_from_memory(context,C.cast(storage,C.c_void_p),len(data))==0,'audio.invalid_tracker')
        loaded=True;del storage,data
        require(api.xmp_start_player(context,RATE,0)==0,'audio.invalid_tracker');started=True
        position=0;limit=None if duration_ms is None else int(duration_ms*RATE/1000);info=FrameInfo()
        while limit is None or position<limit:
            if cancel and cancel():raise TenyError('job.cancelled')
            status=api.xmp_play_frame(context)
            if status==-1:break  # -XMP_END, the public API's end marker.
            require(status==0,'audio.invalid_tracker')
            api.xmp_get_frame_info(context,C.byref(info))
            if info.loop_count>0:break  # Same finite-play rule as the official example.
            size=info.buffer_size
            require(0<=size<=5*RATE*2//20 and size%4==0 and (not size or info.buffer),'audio.invalid_decoder_block')
            frames=size//4 if limit is None else min(size//4,limit-position)
            for offset in range(0,frames,2048):
                if cancel and cancel():raise TenyError('job.cancelled')
                count=min(2048,frames-offset);raw=C.string_at(info.buffer+offset*4,count*4);signed=array.array('h')
                if hasattr(signed,'frombytes'):signed.frombytes(raw)
                else:signed.fromstring(raw)
                samples=array.array('f',(value/32768.0 for value in signed));position+=count
                if progress:progress(position,limit)
                yield samples
    finally:
        if started:api.xmp_end_player(context)
        if loaded:api.xmp_release_module(context)
        api.xmp_free_context(context)
