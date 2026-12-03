"""Only the changed selection boundary; installed decoder numerics are retained."""
import array,io,os,shutil,sys,tempfile,types,unittest
from unittest.mock import patch
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0,os.path.join(ROOT,'addons/script.module.teny.codecs/lib'))
from teny import audio_decode,host_ffmpeg,source_audio
from teny.media_formats import MediaFormats
from teny.errors import TenyError

class MITAudioBoundary(unittest.TestCase):
    def test_mp3_file_uses_existing_native_port_even_without_Kodi_test_module(self):
        native=types.ModuleType('teny.host_ffmpeg');calls=[];token=lambda:False
        def blocks(path,cancel,progress):
            calls.append((path,cancel,progress))
            try:yield array.array('f',[.25,-.25])
            finally:calls.append('closed')
        native.blocks=blocks
        with patch.dict(sys.modules,{'teny.host_ffmpeg':native}),patch.object(audio_decode,'source_required',return_value=True):
            output=list(audio_decode.file_blocks('selected.MP3',token))
        self.assertEqual(list(output[0]),[.25,-.25]);self.assertEqual(calls,[('selected.MP3',token,None),'closed'])

    def test_Windows_finite_MP3_keeps_selected_PCM_cache_and_offline_reopen(self):
        root=tempfile.mkdtemp();path=os.path.join(root,'selected.mp3');cache=os.path.join(root,'chosen','pcm');calls=[]
        with open(path,'wb') as f:f.write(b'known encoded fixture identity')
        system=types.ModuleType('teny.windows_media')
        def blocks(file,cancel,progress):
            calls.append(file)
            try:yield array.array('f',[.25,-.25])*128
            finally:calls.append('closed')
        system.blocks=blocks
        try:
            with patch.object(host_ffmpeg,'decoder_api',return_value=None),patch.dict(sys.modules,{'teny.windows_media':system}):
                pcm=MediaFormats().pcm(path,cache=cache);self.assertEqual(pcm.frames,128);fingerprint=pcm.fingerprint;pcm.close()
            with patch.object(host_ffmpeg,'blocks',side_effect=AssertionError('offline decode')):
                again=MediaFormats().pcm(path,cache=cache);self.assertEqual(again.fingerprint,fingerprint);again.close()
            self.assertEqual(calls,[path,'closed']);self.assertTrue(os.path.isfile(path))
        finally:shutil.rmtree(root)

    def test_live_and_HLS_keep_existing_system_port_auth_cancel_and_close(self):
        system=types.ModuleType('teny.windows_media');calls=[];token=lambda:False
        def stream(source,cancel,loopback_url=None):
            calls.append((source,cancel,loopback_url))
            try:
                while True:yield array.array('f',[.25,-.25])
            finally:source.close()
        system.stream_blocks=stream
        for url in [None,'http://127.0.0.1:1234/authenticated/live.m3u8']:
            source=io.BytesIO(b'encoded MP3 or HLS source')
            with patch.object(host_ffmpeg,'decoder_api',return_value=None),patch.dict(sys.modules,{'teny.windows_media':system}):
                iterator=audio_decode.stream_blocks(source,token,loopback_url=url);self.assertEqual(list(next(iterator)),[.25,-.25]);iterator.close()
            self.assertTrue(source.closed);self.assertEqual(calls[-1],(source,token,url))

    def test_native_error_never_starts_another_MP3_decoder_and_lossless_is_retained(self):
        def failing(*args):
            if False:yield
            raise TenyError('audio.system_decoder')
        with patch.object(host_ffmpeg,'blocks',side_effect=failing):
            with self.assertRaises(TenyError) as error:list(audio_decode.file_blocks('file.mp3'))
        self.assertEqual(error.exception.code,'audio.system_decoder')
        path=os.path.join(ROOT,'tests/fixtures/source-flac/mono.flac');iterator=source_audio.blocks(path)
        try:self.assertTrue(next(iterator))
        finally:iterator.close()
        self.assertFalse(any(name.startswith('teny.vendor.pymp3') for name in sys.modules))

if __name__=='__main__':unittest.main()
