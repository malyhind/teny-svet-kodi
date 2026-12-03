"""Codec-port choice; source-only fallbacks retain native-first preparation."""
from __future__ import absolute_import,division,unicode_literals
import os
from .compat import urlsplit
from .errors import TenyError

UNAVAILABLE=('audio.kodi_host_required','audio.host_symbol_unavailable','audio.host_abi_unidentified','audio.host_abi_unsupported','audio.system_decoder_unavailable','audio.system_decoder_layout')

def source_required():
    try:
        import xbmc
        return False
    except ImportError:return True

def decoder_api():
    from .host_ffmpeg import decoder_api as native
    return native()

def file_blocks(path,cancel=None,progress=None):
    native_failure=None;portable=os.path.splitext(urlsplit(path).path)[1].lower() in ('.flac','.m4a')
    if not portable or not source_required():
        native=None
        try:from .host_ffmpeg import blocks as native
        except (ImportError,OSError):pass
        if native is not None:
            iterator=native(path,cancel,progress);published=False
            try:
                for block in iterator:
                    published=True;yield block
                return
            except TenyError as error:
                unavailable=UNAVAILABLE+('audio.system_decoder',) if portable else UNAVAILABLE
                if published or not portable or error.code not in unavailable:raise
                native_failure=error
            finally:iterator.close()
    if not portable:raise TenyError('audio.decoder_unavailable',detail={'extension':os.path.splitext(urlsplit(path).path)[1].lower()})
    from .source_audio import blocks
    iterator=blocks(path,cancel,progress)
    try:
        for block in iterator:yield block
    except TenyError as error:
        if native_failure and error.code=='audio.decoder_unavailable':raise native_failure
        raise
    finally:iterator.close()

def stream_blocks(source,cancel=None,api=None,loopback_url=None):
    if api is None:api=decoder_api()
    from .host_ffmpeg import stream_blocks as decode
    iterator=decode(source,cancel,api,loopback_url)
    try:
        for block in iterator:yield block
    finally:iterator.close()
