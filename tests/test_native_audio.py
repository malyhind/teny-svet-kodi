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
                def play(self,url,**kwargs):self.url=url
            module.Player=Player
            with patch.dict(sys.modules,{'xbmc':module}):media=KodiMedia(Queue())
            media.start('http://127.0.0.1/media');media.seek(1500)
            # isPlaying can already be true before the usable stream callback.
            media.seek(2000);self.assertEqual(media.player.seeks,[]);media.player.onPlayBackStarted()
            if version.startswith('21'):self.assertEqual(media.pending_seek,2000);media.player.onAVStarted()
            self.assertIsNone(media.pending_seek);self.assertEqual(media.player.seeks[-1],2.0)
            media.player.onAVStarted();media.player.onPlayBackStarted()
            self.assertEqual(media.player.seeks,[2.0]);self.assertEqual(media.events.qsize(),1)
            media.seek(0);self.assertEqual(media.player.seeks,[2.0,0.0],'An explicit rewind must still work')
    def test_initial_position_is_queued_before_play_without_a_second_start_or_seek(self):
        for version in ('17.6','21.3'):
            for position in (0,1350):
                for video in (False,True):
                    module=types.ModuleType('xbmc');module.getInfoLabel=lambda label:version
                    gui=types.ModuleType('xbmcgui')
                    class ListItem(object):
                        def __init__(self,**kwargs):self.values={};self.path=kwargs.get('path')
                        def setProperty(self,key,value):self.values[key]=value
                    class Player(object):
                        def __init__(self):self.calls=[];self.url=None;self.seeks=[]
                        def play(self,url,**kwargs):self.url=url;self.calls.append(kwargs)
                        def isPlaying(self):return self.url is not None
                        def getPlayingFile(self):return self.url
                        def seekTime(self,value):self.seeks.append(value)
                    module.Player=Player;gui.ListItem=ListItem
                    with patch.dict(sys.modules,{'xbmc':module,'xbmcgui':gui}):
                        media=KodiMedia(Queue());media.start('http://127.0.0.1/media',start_ms=position,video=video,generation=7)
                    call=media.player.calls[0];self.assertTrue(call['windowed'])
                    if position:self.assertEqual(float(call['listitem'].values['StartOffset']),position/1000.0)
                    else:self.assertNotIn('listitem',call)
                    media.player.onPlayBackStarted();media.player.onAVStarted();media.player.onAVStarted()
                    self.assertEqual(media.player.seeks,[]);self.assertEqual(len(media.player.calls),1);self.assertEqual(media.events.qsize(),1)
    def test_a_new_file_cannot_inherit_a_queued_seek_from_the_previous_file(self):
        module=types.ModuleType('xbmc');module.getInfoLabel=lambda label:'21.3'
        class Player(object):
            def play(self,*args,**kwargs):pass
        module.Player=Player
        with patch.dict(sys.modules,{'xbmc':module}):media=KodiMedia(Queue())
        media.start('http://127.0.0.1/first');media.seek(6000)
        media.start('http://127.0.0.1/second');self.assertIsNone(media.pending_seek);self.assertFalse(media.started)
    def test_audio_and_video_start_with_the_same_windowed_asynchronous_python_api(self):
        module=types.ModuleType('xbmc');module.getInfoLabel=lambda label:'21.3'
        calls=[]
        class Player(object):
            def play(self,*args,**kwargs):calls.append((args,kwargs))
        module.Player=Player
        with patch.dict(sys.modules,{'xbmc':module}):media=KodiMedia(Queue())
        media.rpc=lambda *args:(_ for _ in ()).throw(AssertionError('No synchronous Player.Open'))
        for video in (False,True):media.start('http://127.0.0.1/own-media',video=video,generation=3)
        self.assertEqual(calls,[(('http://127.0.0.1/own-media',),{'windowed':True})]*2)
if __name__=='__main__':unittest.main()
