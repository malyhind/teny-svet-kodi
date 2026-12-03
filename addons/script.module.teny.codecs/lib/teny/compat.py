from __future__ import absolute_import, division, unicode_literals
import json
import os
import sys
import time
try:
    from urllib.parse import urlsplit, urlunsplit, urljoin, quote as _quote, unquote as _unquote
    from queue import Queue, Empty, PriorityQueue
    from http import client as http_client
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from socketserver import ThreadingMixIn
    text_type, binary_type = str, bytes
    integer_types=(int,)
except ImportError:
    from urlparse import urlsplit, urlunsplit, urljoin
    from urllib import quote as _quote, unquote as _unquote
    from Queue import Queue, Empty, PriorityQueue
    import httplib as http_client
    from BaseHTTPServer import BaseHTTPRequestHandler, HTTPServer
    from SocketServer import ThreadingMixIn
    text_type, binary_type = unicode, str
    integer_types=(int,long)

PY2 = sys.version_info[0] == 2
try:iter_range=xrange
except NameError:iter_range=range

def text(value):
    if isinstance(value, text_type): return value
    if isinstance(value, binary_type): return value.decode('utf-8')
    return text_type(value)

def utf8(value):
    return value.encode('utf-8') if isinstance(value, text_type) else value

def quote(value,safe='/'):
    return _quote(utf8(value),safe=utf8(safe)) if PY2 else _quote(value,safe=safe)

def unquote(value):
    return text(_unquote(utf8(value))) if PY2 else _unquote(value)

def json_bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')

def makedirs(path):
    if not os.path.isdir(path):
        try: os.makedirs(path)
        except OSError:
            if not os.path.isdir(path): raise

def replace(source, target):
    if hasattr(os, 'replace'): os.replace(source, target)
    elif os.name == 'nt':
        import ctypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        move = kernel.MoveFileExW
        move.argtypes, move.restype = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32], ctypes.c_int
        if not move(text(source), text(target), 0x1 | 0x8): raise ctypes.WinError()
    else: os.rename(source, target)

def atomic_write(path, data):
    import uuid
    makedirs(os.path.dirname(os.path.abspath(path)))
    temporary = path + '.' + uuid.uuid4().hex + '.pending'
    try:
        with open(temporary, 'wb') as stream:
            stream.write(utf8(data)); stream.flush(); os.fsync(stream.fileno())
        replace(temporary, path)
    finally:
        if os.path.exists(temporary): os.unlink(temporary)

def translate_path(path):
    import xbmc
    import xbmcvfs
    function = getattr(xbmcvfs, 'translatePath', None) or getattr(xbmc, 'translatePath')
    return text(function(path))

def monotonic():
    if hasattr(time, 'monotonic'): return time.monotonic()
    return _clock()

def _make_clock():
    if os.name == 'nt':
        # Python2 on Windows already exposes QueryPerformanceCounter here.
        # Python3 selects time.monotonic before calling this legacy helper.
        return time.clock
    import ctypes
    if sys.platform == 'darwin':
        lib = ctypes.CDLL('/usr/lib/libSystem.B.dylib')
        class Timebase(ctypes.Structure): _fields_ = [('numer', ctypes.c_uint32), ('denom', ctypes.c_uint32)]
        rate = Timebase(); lib.mach_timebase_info(ctypes.byref(rate))
        lib.mach_absolute_time.restype = ctypes.c_uint64
        return lambda: lib.mach_absolute_time() * rate.numer / rate.denom / 1000000000.0
    freebsd=sys.platform.startswith('freebsd');seconds=ctypes.c_long
    if freebsd:
        import platform
        if platform.machine().lower() not in ('i386','i486','i586','i686','x86','amd64','x86_64'):seconds=ctypes.c_int64
    class Timespec(ctypes.Structure): _fields_ = [('seconds', seconds), ('nanoseconds', ctypes.c_long)]
    lib = ctypes.CDLL(None)
    if not hasattr(lib, 'clock_gettime'): lib = ctypes.CDLL('librt.so.1')
    lib.clock_gettime.argtypes = [ctypes.c_int, ctypes.POINTER(Timespec)]
    def clock():
        result = Timespec()
        if lib.clock_gettime(4 if freebsd else 1, ctypes.byref(result)): raise OSError('clock_gettime')
        return result.seconds + result.nanoseconds / 1000000000.0
    return clock

_clock = _make_clock() if not hasattr(time, 'monotonic') else time.monotonic

def open_vfs(path):
    if '://' not in path: return open(path, 'rb')
    import xbmcvfs
    class Reader(object):
        def __init__(self): self.file = xbmcvfs.File(path, 'r')
        def read(self, size=-1): return bytes(self.file.readBytes(0 if size<0 else size))
        def seek(self, offset, whence=0): return self.file.seek(offset, whence)
        def tell(self): return self.file.seek(0, 1)
        def seekable(self): return True
        def close(self): self.file.close()
    return Reader()
