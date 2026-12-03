from __future__ import absolute_import,division,unicode_literals
import os,sys,unittest,types
from unittest.mock import patch
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)));sys.path.insert(0,os.path.join(ROOT,'addons/script.module.teny.codecs/lib'))
from teny.audio import AudioPlan
from teny.compat import Queue
from teny.kodi_media import KodiMedia
class NativeAudioContract(unittest.TestCase):
    def audio(self):return {'resources':[{'id':'s','kind':'file','path':'speech.mp3','duration_ms':1000}],'voices':[{'id':'ru','language':'ru','cues':[{'id':'c','episode_id':'one','resource_id':'s','at_ms':0,'from_ms':100,'until_ms':900}]}]}
    def test_common_voice_uses_kodi_directly_without_loading_a_pcm_decoder(self):
        p=AudioPlan.native_voice(self.audio(),{'id':'one'},lambda r:'/cache/'+r['path'],voice_language='ru')
        self.assertEqual(p.native_clip,{'path':'/cache/speech.mp3','from_ms':100,'until_ms':900,'duration_ms':800});self.assertEqual(p.segments,[]);self.assertEqual(p.required_end,800)
    def test_simultaneous_music_is_never_dropped_by_the_native_shortcut(self):
        audio=self.audio();audio['music']=[{'scope':'package','resource_id':'m'}];self.assertIsNone(AudioPlan.native_voice(audio,{'id':'one'},lambda r:r['path']))
        audio['music']=[{'scope':'episode','scope_id':'other','resource_id':'m'}];self.assertIsNotNone(AudioPlan.native_voice(audio,{'id':'one'},lambda r:r['path']))
    def test_delayed_or_multiple_cues_keep_the_full_timing_path(self):
        audio=self.audio();audio['voices'][0]['cues'][0]['at_ms']=200;self.assertIsNone(AudioPlan.native_voice(audio,{'id':'one'},lambda r:r['path']))
        audio['voices'][0]['cues'][0]['at_ms']=0;audio['voices'][0]['cues'].append(dict(audio['voices'][0]['cues'][0],id='two'));self.assertIsNone(AudioPlan.native_voice(audio,{'id':'one'},lambda r:r['path']))
    def test_seek_waits_for_av_started_on_modern_and_uses_playback_started_on_17(self):
        for version in ('17.6','21.3'):
            module=types.ModuleType('xbmc');module.getInfoLabel=lambda label:version
            class Player(object):
                def __init__(self):self.url=None;self.seeks=[]
                def isPlaying(self):return self.url is not None
                def getPlayingFile(self):return self.url
                def seekTime(self,value):self.seeks.append(value)
            module.Player=Player
            with patch.dict(sys.modules,{'xbmc':module}):media=KodiMedia(Queue())
            media.url=media.player.url='http://127.0.0.1/media';media.seek(1500)
            # A stopped decoder can have a URL while the AV stream is not ready.
            media.player.url=None;media.seek(2000);media.player.url=media.url;media.player.onPlayBackStarted()
            if version.startswith('21'):self.assertEqual(media.pending_seek,2000);media.player.onAVStarted()
            self.assertIsNone(media.pending_seek);self.assertEqual(media.player.seeks[-1],2.0)
    def test_audio_and_video_start_with_the_same_windowed_asynchronous_python_api(self):
        module=types.ModuleType('xbmc');module.getInfoLabel=lambda label:'21.3'
        class Player(object):
            def __init__(self):self.calls=[]
            def play(self,*args,**kwargs):self.calls.append((args,kwargs))
        module.Player=Player
        with patch.dict(sys.modules,{'xbmc':module}):media=KodiMedia(Queue())
        media.rpc=lambda *args:(_ for _ in ()).throw(AssertionError('No synchronous Player.Open'))
        for video in (False,True):media.start('http://127.0.0.1/own-media',video=video,generation=3)
        self.assertEqual(media.player.calls,[(('http://127.0.0.1/own-media',),{'windowed':True})]*2)
if __name__=='__main__':unittest.main()
