from __future__ import absolute_import, division, unicode_literals
import array, hashlib, json, os, shutil, sys, tempfile, time, unittest, wave, zipfile
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0,os.path.join(ROOT,'addons/script.module.teny.codecs/lib'))
from teny.audio import AudioPlan, Pcm, Segment
from teny.errors import TenyError
from teny.sfx import SoundDeck, SoundSettings, copy_wave, prepare_effects, prepare_layers, projector_applicable,open_wave
from teny.service import Actor
from teny.kodi_media import NullMedia
from teny.gateway import save_private
from teny.image import Image
from teny.playback import Session
from teny.database import Database, Preferences
from types import SimpleNamespace

def wav(path,values,rate=1000,channels=1):
    with wave.open(path,'wb') as f:
        f.setparams((channels,2,rate,0,'NONE','not compressed'));a=array.array('h',values)
        if sys.byteorder!='little':a.byteswap()
        f.writeframes(a.tobytes())

def samples(path):
    with open_wave(path) as f:
        floating=f.getsampwidth()==4
        a=array.array('f' if floating else 'h');a.frombytes(f.readframes(f.getnframes()))
        if sys.byteorder!='little':a.byteswap()
        return [int(round(v*32768)) for v in a] if floating else list(a)

class Clock(object):
    value=0
    def __call__(self):return self.value

class Host(object):
    def __init__(self):
        self.calls=[];self.cache={};self.playing={'foreign.wav':b'foreign'};self.rpc_calls=[]
        self.settings={'lookandfeel.soundskin':'resource.uisounds.kodi','videoplayer.useomxplayer':True,'audiooutput.guisoundmode':1,'audiooutput.passthrough':True,'audiooutput.config':2,'audiooutput.samplerate':44100,'audiooutput.guisoundvolume':100}
    def rpc(self,method,params):
        self.rpc_calls.append((method,dict(params)));key=params['setting']
        if method=='Settings.GetSettingValue':return {'value':self.settings[key]}
        if method=='Settings.SetSettingValue':self.settings[key]=params['value'];return True
        raise AssertionError(method)
    def playSFX(self,path,useCached=True):
        # Model the pinned common GUIAudioManager: replacing a cached filename
        # discards/stops its previous AESound, not other filenames.
        if not useCached or path not in self.cache:
            self.playing.pop(path,None)
            with open(path,'rb') as stream:self.cache[path]=stream.read()
        self.playing[path]=self.cache[path];self.calls.append((os.path.basename(path),useCached,len(self.cache[path])))
    def stopSFX(self):raise AssertionError('Must not stop other addons sounds')

class SfxContract(unittest.TestCase):
    def test_natural_completion_never_replays_a_silent_sound_or_discards_a_ready_slot(self):
        self.deck._play('click',os.path.join(self.assets,'frame-click.wav'));calls=list(self.host.calls)
        self.clock.value+=1;self.deck.tick()
        self.assertEqual(self.host.calls,calls);self.assertFalse(self.deck.slots['click']['active'])
        self.deck._play('click',os.path.join(self.assets,'frame-click.wav'))
        self.assertTrue(self.host.calls[-1][1])
    def setUp(self):
        self.root=tempfile.mkdtemp(prefix='teny-sfx-');self.assets=os.path.join(self.root,'assets');os.makedirs(self.assets)
        wav(os.path.join(self.assets,'projector.wav'),[10000]*500)
        wav(os.path.join(self.assets,'frame-click.wav'),[10000,-10000]*10)
        self.host=Host();self.clock=Clock();self.deck=SoundDeck(self.host,self.host.rpc,self.root,self.assets,self.clock)
    def tearDown(self):self.deck.close();shutil.rmtree(self.root)
    def effects(self,**kwargs):
        return prepare_effects(self.assets,os.path.join(self.root,'variants'),hum=True,click=True,hum_gain=.2,click_gain=.3,**kwargs)
    def test_static_level_trim_and_cancel_keep_the_previous_file(self):
        target=os.path.join(self.root,'output.wav');source=os.path.join(self.assets,'frame-click.wav')
        copy_wave(source,target,.5,offset_ms=1)
        self.assertEqual(samples(target)[0],-5000)
        with open(target,'rb') as stream:previous=stream.read()
        with self.assertRaises(TenyError):copy_wave(source,target,.1,cancel=lambda:True)
        with open(target,'rb') as stream:self.assertEqual(stream.read(),previous)
        self.assertFalse(any(name.endswith('.pending') for name in os.listdir(self.root)))
    def test_hum_edges_are_prepared_for_complementary_overlap(self):
        effects=self.effects();a=samples(effects['hum']['path']);period=int(effects['hum']['period_ms'])
        self.assertEqual(a[0],0);self.assertEqual(a[300],2000)
        for frame in (0,37,150,299):self.assertLessEqual(abs(a[period+frame]+a[frame]-2000),1)
    def test_hum_persists_between_frames_and_click_is_deduplicated(self):
        e=self.effects();self.deck.effects(e['hum'],e['click'])
        self.deck.frame_changed(('session',0));self.deck.frame_changed(('session',0))
        self.deck.frame_changed(('session',1));self.deck.effects(e['hum'],e['click'])
        self.assertEqual([c[0] for c in self.host.calls].count('hum0.wav'),1)
        self.assertEqual([c[0] for c in self.host.calls].count('click.wav'),2)
        self.clock.value=e['hum']['period_ms']/1000.+.01;self.deck.tick()
        self.assertEqual([c[0] for c in self.host.calls].count('hum1.wav'),1)
    def test_pause_and_close_do_not_stop_foreign_sounds_or_change_volumes(self):
        original=dict(self.host.settings);e=self.effects();self.deck.effects(e['hum'],e['click'])
        self.assertEqual(self.host.settings['audiooutput.guisoundmode'],2)
        self.assertFalse(self.host.settings['audiooutput.passthrough'])
        self.assertFalse(self.host.settings['videoplayer.useomxplayer'])
        self.assertEqual(self.host.settings['audiooutput.config'],original['audiooutput.config'])
        self.assertEqual(self.host.settings['audiooutput.samplerate'],original['audiooutput.samplerate'])
        self.assertFalse(any(m=='Settings.SetSettingValue' and p['setting'] in ('audiooutput.config','audiooutput.samplerate') for m,p in self.host.rpc_calls))
        self.deck.frame_changed(('s',0));self.deck.pause()
        self.assertIsNone(self.deck.hum)
        self.assertEqual(self.host.playing['foreign.wav'],b'foreign')
        self.deck.close();self.assertEqual(self.host.settings,original)
        self.assertFalse(os.path.exists(self.deck.root))
        self.assertFalse(any(p.get('setting') in ('audiooutput.guisoundvolume','volume') for m,p in self.host.rpc_calls))
    def test_crash_recovery_restores_routing_and_preserves_a_user_change(self):
        original=dict(self.host.settings);self.deck.acquire();self.host.settings['audiooutput.guisoundmode']=0
        recovered=SoundSettings(self.host.rpc,self.deck.settings.path);recovered.recover()
        expected=dict(original,**{'audiooutput.guisoundmode':0});self.assertEqual(self.host.settings,expected)
    def test_old_fixed_rate_lease_recovers_before_new_routing_leaves_device_format_alone(self):
        original=dict(self.host.settings);path=self.deck.settings.path
        save_private(path,{'audiooutput.config':{'before':2,'applied':1},'audiooutput.samplerate':{'before':44100,'applied':48000}})
        self.host.settings.update({'audiooutput.config':1,'audiooutput.samplerate':48000})
        base=self.host.rpc
        def rpc(method,params):
            if params['setting']=='audiooutput.samplerate' and self.host.settings['audiooutput.config']!=1:raise AssertionError('Sample rate must restore while Fixed exposes it')
            return base(method,params)
        recovered=SoundSettings(rpc,path);recovered.recover();self.assertEqual(self.host.settings,original)
        self.host.rpc_calls=[];recovered.acquire()
        self.assertFalse(any(m=='Settings.SetSettingValue' and p['setting'] in ('audiooutput.config','audiooutput.samplerate') for m,p in self.host.rpc_calls))
        recovered.release();self.assertEqual(self.host.settings,original)
    def test_quit_keeps_restoration_journal_until_next_process_recovers_saved_applied_values(self):
        original=dict(self.host.settings);self.deck.monitor=SimpleNamespace(abortRequested=lambda:True)
        self.deck.acquire();applied=dict(self.host.settings);self.deck.close()
        self.assertEqual(self.host.settings,original);self.assertTrue(os.path.isfile(self.deck.settings.path))
        self.host.settings=applied
        recovered=SoundSettings(self.host.rpc,self.deck.settings.path);recovered.recover()
        self.assertEqual(self.host.settings,original);self.assertFalse(os.path.exists(recovered.path))
        self.assertFalse(os.path.exists(recovered.path))
    def test_resume_uses_only_the_remaining_part_of_a_ready_layer(self):
        source=os.path.join(self.assets,'frame-click.wav');layer={'bus':'voice','path':source,'duration_ms':20}
        self.deck.start_layers([layer],0);self.deck.pause();self.deck.start_layers([layer],7)
        self.assertEqual(len(samples(os.path.join(self.deck.root,'layer-voice.wav'))),13)
        self.assertEqual(samples(os.path.join(self.deck.root,'layer-voice.wav'))[0],-10000)
    def test_negative_native_preroll_starts_layers_at_the_beginning(self):
        source=os.path.join(self.assets,'frame-click.wav')
        self.deck.start_layers([{'bus':'voice','path':source,'duration_ms':20}],-25)
        self.assertEqual(len(samples(os.path.join(self.deck.root,'layer-voice.wav'))),20)
    def test_pcm_only_sink_may_hide_optional_routing_controls(self):
        original=self.host.rpc
        def rpc(method,params):
            if params['setting']=='audiooutput.passthrough':raise TenyError('runtime.kodi_rpc',detail={'code':-32602})
            return original(method,params)
        settings=SoundSettings(rpc,os.path.join(self.root,'hidden-routing.json'));before=dict(self.host.settings)
        settings.acquire();self.assertIn('audiooutput.passthrough',settings.unavailable)
        settings.release();self.assertEqual(self.host.settings,before)
    def test_projector_effects_are_not_applied_to_shadow_or_hand_theatre(self):
        for kind in ('film','slides','video'):self.assertTrue(projector_applicable(kind))
        for kind in ('theatre','hands','lesson','figure'):self.assertFalse(projector_applicable(kind))
    def test_gui_volume_is_compensated_in_ready_data_without_changing_it(self):
        self.host.settings['audiooutput.guisoundvolume']=25
        effects=prepare_effects(self.assets,os.path.join(self.root,'compensated'),click=True,click_gain=1,gui_level=self.deck.gui_level())
        self.deck.effects(click=effects['click']);self.deck.frame_changed(('s',0))
        stored=samples(os.path.join(self.deck.root,'click.wav'))[0]
        self.assertEqual(stored,40000) # > S16; kept as float until Kodi's GUI gain
        self.assertEqual(stored*.25,10000)
        self.assertEqual(self.host.settings['audiooutput.guisoundvolume'],25)
    def test_packaged_effects_have_the_recorded_hashes_and_portable_pcm(self):
        folder=os.path.join(ROOT,'addons/script.module.teny.codecs/resources/audio')
        with open(os.path.join(folder,'sources.json')) as f:entries=json.load(f)
        self.assertEqual(len(entries),2)
        for entry in entries:
            path=os.path.join(folder,entry['file'])
            with open(path,'rb') as f:
                raw=f.read();self.assertEqual(hashlib.sha256(raw).hexdigest(),entry['sha256'])
                self.assertEqual(raw[20:22],b'\x01\x00') # ordinary PCM, readable by Python2.7/3.11 wave
            with wave.open(path,'rb') as f:
                self.assertEqual((f.getnchannels(),f.getsampwidth(),f.getframerate()),(2,2,48000))
                self.assertEqual(f.getnframes(),entry['frames'])
                self.assertEqual(hashlib.sha256(f.readframes(f.getnframes())).hexdigest(),entry['pcm_sha256'])

class ReadyLayerContract(unittest.TestCase):
    def setUp(self):self.root=tempfile.mkdtemp(prefix='teny-layers-')
    def tearDown(self):shutil.rmtree(self.root)
    def test_prepares_separate_buses_and_reuses_verified_files(self):
        plan=AudioPlan('one',[Segment(Pcm([.5,.5]*48)),Segment(Pcm([.25,.25]*96),bus='music')],[],1)
        layers=prepare_layers(plan,self.root,{'voice':.5,'music':1},duck_gain=1)
        bybus={v['bus']:v for v in layers}
        self.assertEqual(samples(bybus['voice']['path']),[8192]*96)
        self.assertEqual(samples(bybus['music']['path']),[8192]*192)
        self.assertEqual(prepare_layers(plan,self.root,{'voice':.5,'music':1},duck_gain=1),layers)
    def test_indefinite_loop_is_retained_for_full_plan_unless_video_bounds_it(self):
        plan=AudioPlan('one',[Segment(Pcm([.1,.1]*48),loop=True,bus='music')],[],0)
        self.assertIsNone(prepare_layers(plan,self.root,{}))
        layers=prepare_layers(plan,self.root,{},duration_ms=5)
        with open_wave(layers[0]['path']) as f:self.assertEqual(f.getnframes(),240)
    def test_cancelled_preparation_publishes_no_files_and_keeps_other_ready_plan(self):
        plan=AudioPlan('one',[Segment(Pcm([.2,.2]*4096))],[],1)
        previous=prepare_layers(plan,self.root,{'voice':.3})
        with self.assertRaises(TenyError):prepare_layers(plan,self.root,{'voice':.5},cancel=lambda:True)
        self.assertEqual(prepare_layers(plan,self.root,{'voice':.3}),previous)
        self.assertFalse(any(n.endswith('.pending') for n in os.listdir(self.root)))
    def test_ducking_is_prepared_in_music_without_changing_voice(self):
        plan=AudioPlan('one',[Segment(Pcm([.2,.2]*960)),Segment(Pcm([.4,.4]*1920),bus='music')],[],20)
        layers={v['bus']:v for v in prepare_layers(plan,self.root,{},duck_gain=.25)}
        self.assertTrue(all(abs(x-6554)<=1 for x in samples(layers['voice']['path'])))
        music=samples(layers['music']['path']);self.assertLess(music[1918],music[0])
    def test_a_corrupt_empty_receipt_cannot_silently_remove_required_buses(self):
        plan=AudioPlan('one',[Segment(Pcm([.1,.1]*48))],[],1)
        layers=prepare_layers(plan,self.root,{})
        with open(os.path.join(os.path.dirname(layers[0]['path']),'ready.json'),'w') as stream:json.dump([],stream)
        with self.assertRaises(TenyError):prepare_layers(plan,self.root,{})
    def test_real_music_scope_uses_its_saved_position(self):
        audio={'resources':[{'id':'music','duration_ms':2}],'music':[{'resource_id':'music','scope':'package','repeat':'once'}]}
        plan=AudioPlan.for_unit(audio,{'id':'one'},lambda r:Pcm([.1,.1]*48+[.3,.3]*48),scope_times={'package_ms':1,'episode_ms':0})
        layer=prepare_layers(plan,self.root,{},duck_gain=1)[0]
        self.assertEqual(samples(layer['path']),[9830]*96)
    def test_primary_audio_has_no_gui_correction_but_extra_layer_does(self):
        plan=AudioPlan('one',[Segment(Pcm([.5,.5]*48)),Segment(Pcm([.25,.25]*96),bus='music')],[],1)
        layers={v['bus']:v for v in prepare_layers(plan,self.root,{},gui_level=25,primary_audio=True,duck_gain=1)}
        self.assertTrue(layers['music']['primary']);self.assertFalse(layers['voice']['primary'])
        self.assertEqual(samples(layers['music']['path'])[0],8192)
        self.assertEqual(samples(layers['voice']['path'])[0]*.25,16384)

class Media(NullMedia):
    def __init__(self,events):
        self.events=events;self.xbmc=Host();self.rpc=self.xbmc.rpc;self.url=None;self.position=0;self.paused=False;self.started=[]
    def start(self,url,origin=0,video=False,generation=0):
        self.url=url;self.started.append((url,video));self.generation=generation
    def owned(self):return self.url is not None
    def time_ms(self):return self.position if self.owned() else None
    def stop(self):self.url=None
    def pause(self,value):self.paused=bool(value)
    def seek(self,time_ms):self.position=time_ms

class ActorEffectsContract(unittest.TestCase):
    def setUp(self):
        self.root=tempfile.mkdtemp(prefix='teny-effect-actor-');module=os.path.join(self.root,'module');profile=os.path.join(self.root,'profile')
        os.makedirs(os.path.join(module,'resources','audio'));os.makedirs(profile)
        shutil.copyfile(os.path.join(ROOT,'docs/spec/contracts/profile-schema.sql'),os.path.join(module,'resources/profile-schema.sql'))
        for name in ('projector.wav','frame-click.wav'):wav(os.path.join(module,'resources','audio',name),[1000]*500)
        save_private(os.path.join(profile,'network.json'),{'online':False})
        self.actor=Actor(module,profile,media_factory=Media).start();self.assertTrue(self.actor.ready.wait(2));self.actor.call('health')
        self.host=self.actor.media.xbmc;self.original=dict(self.host.settings)
        image=os.path.join(self.root,'image.png');Image.solid(2,2).save(image)
        self.package=os.path.join(self.root,'film.cbz')
        with zipfile.ZipFile(self.package,'w') as archive:
            archive.writestr('film.json',json.dumps({'format':'teny-film-1','id':'effects','frames':['a.png','b.png']}))
            archive.write(image,'a.png');archive.write(image,'b.png')
    def tearDown(self):
        self.actor.call('shutdown');self.actor.thread.join(3);self.assertFalse(self.actor.thread.is_alive());shutil.rmtree(self.root)
    def ready_frame(self):
        deadline=time.time()+3
        while time.time()<deadline:
            state=self.actor.call('snapshot')
            if state.get('error'):self.fail(str(state['error']))
            if state.get('frame') and self.actor.session.resources_ready and state['frame_generation']==state['generation']:return state
            time.sleep(.01)
        self.fail('Frame not prepared: '+str(state))
    def publish(self,state):
        return self.actor.call('frame_published',{'session_id':state['session_id'],'generation':state['generation'],'sequence':state['sequence']})
    def test_real_actor_publishes_effects_once_and_preserves_hum_between_frames(self):
        self.actor.call('settings.set',{'key':'projector_hum','value':True});self.actor.call('settings.set',{'key':'frame_click','value':True})
        self.actor.call('open',{'item':{'path':self.package},'resume':False})
        first=self.ready_frame();self.assertEqual(self.host.calls,[])
        self.publish(first);self.publish(first)
        self.assertEqual([x[0] for x in self.host.calls].count('hum0.wav'),1)
        self.assertEqual([x[0] for x in self.host.calls].count('click.wav'),1)
        self.actor.call('command',{'command':'next'});second=self.ready_frame();self.publish(second)
        self.assertEqual([x[0] for x in self.host.calls].count('hum0.wav'),1)
        self.assertEqual([x[0] for x in self.host.calls].count('click.wav'),2)
        self.actor.call('command',{'command':'close'})
        self.assertEqual(self.host.settings,self.original)
        self.assertEqual(self.host.playing['foreign.wav'],b'foreign')
    def test_pause_setting_change_and_continue_preserve_frame_without_extra_click(self):
        self.actor.call('settings.set',{'key':'projector_hum','value':True});self.actor.call('settings.set',{'key':'frame_click','value':True})
        self.actor.call('open',{'item':{'path':self.package},'resume':False});first=self.ready_frame();self.publish(first)
        self.actor.call('command',{'command':'pause'});before=len(self.host.calls)
        self.actor.call('settings.set',{'key':'hum_gain','value':.4})
        self.assertEqual(len(self.host.calls),before)
        self.actor.call('command',{'command':'play'});state=self.ready_frame();self.publish(state)
        self.assertEqual(state['index'],0)
        # Stops use silent WAV replacements; count actual click recordings only.
        self.assertEqual(len([x for x in self.host.calls if x[0]=='click.wav' and x[2]>46]),1)
        self.assertIsNotNone(self.actor.sfx.hum)
    def test_failed_hum_repeat_closes_session_and_restores_settings(self):
        self.actor.call('settings.set',{'key':'projector_hum','value':True})
        self.actor.call('open',{'item':{'path':self.package},'resume':False});self.publish(self.ready_frame())
        original=self.host.playSFX
        def fail_repeat(path,useCached=True):
            if os.path.basename(path)=='hum1.wav' and os.path.getsize(path)>46:raise RuntimeError('repeat failed')
            return original(path,useCached)
        self.host.playSFX=fail_repeat;self.actor.sfx.hum['next']=0
        deadline=time.time()+2
        while time.time()<deadline:
            state=self.actor.call('snapshot')
            if state['phase']=='error':break
            time.sleep(.01)
        self.assertEqual(state['phase'],'error');self.assertEqual(state['error']['code'],'audio.sfx_failed')
        self.assertEqual(self.host.settings,self.original);self.assertIsNone(self.actor.sfx.hum)
        self.assertTrue(self.actor.sfx.closed);self.assertEqual(self.host.playing['foreign.wav'],b'foreign')
    def test_clear_temp_preserves_active_effects_then_removes_generated_audio_offline(self):
        self.actor.call('settings.set',{'key':'projector_hum','value':True})
        self.actor.call('open',{'item':{'path':self.package},'resume':False});self.publish(self.ready_frame())
        variants=os.path.join(self.actor.profile,'cache','effect-waves')
        self.actor.call('storage.clear_temp');self.assertTrue(os.path.isdir(variants))
        self.actor.call('command',{'command':'close'})
        derived=os.path.join(self.actor.profile,'cache','bundles','inactive','audio-layers');os.makedirs(derived)
        with open(os.path.join(derived,'generated.wav'),'wb') as f:f.write(b'generated')
        with open(self.package,'rb') as f:original=f.read()
        self.actor.call('storage.clear_temp')
        deadline=time.time()+3
        while time.time()<deadline:
            jobs=self.actor.call('jobs')
            if all(j['state'] in ('ready','cancelled','failed') for j in jobs) and not os.path.exists(variants):break
            time.sleep(.01)
        self.assertFalse(os.path.exists(variants));self.assertFalse(os.path.exists(derived))
        with open(self.package,'rb') as f:self.assertEqual(f.read(),original)
        self.actor.call('open',{'item':{'path':self.package},'resume':False});self.publish(self.ready_frame())
        self.assertIsNotNone(self.actor.sfx.hum)

class VideoLayerIntegration(unittest.TestCase):
    def test_native_video_is_not_demuxed_or_remuxed_and_layers_follow_transport(self):
        root=tempfile.mkdtemp(prefix='teny-video-layer-');db=None;deck=None
        try:
            db=Database(os.path.join(root,'profile.db'),os.path.join(ROOT,'docs/spec/contracts/profile-schema.sql'))
            actor=Actor.__new__(Actor);actor.prefs=Preferences(db);actor.profile=root;actor.module_root=os.path.join(ROOT,'addons/script.module.teny.codecs')
            actor.session=Session(kind='video',content_key='movie',clock=lambda:0);actor.session.open([{'id':'one','duration_ms':200}])
            actor.media=Media(None);deck=actor.sfx=SoundDeck(actor.media.xbmc,actor.media.rpc,root,os.path.join(actor.module_root,'resources/audio'))
            actor.sfx_epoch=None;actor.pending_click=None;actor.native_clip=None;actor.stream=None;actor.render_time=None;actor.plan=None;actor.jobs={}
            actor.queue_render=lambda **kwargs:None
            actor.gateway={'port':1234};registered=[]
            actor.gw=lambda method,params:registered.append(params) or {'path':'/original-video.mp4'}
            video=os.path.join(root,'video.mp4')
            with open(video,'wb') as stream:stream.write(b'compressed video and original audio remain unchanged')
            payload=AudioPlan('one',[Segment(Pcm([.1,.1]*4800)),Segment(Pcm([.2,.2]*9600),bus='music')],[],100)
            actor.prepared=SimpleNamespace(kind='video',units=actor.session.units,video_path=video,video_files={'video.mp4':video},bundle=SimpleNamespace(cache=root),audio_plan=lambda *args,**kwargs:payload)
            operations=[];actor.submit=lambda kind,operation,generation:operations.append(operation)
            actor.process_events();self.assertEqual(len(operations),1)
            actor.plan=operations[0](lambda:False,lambda *args:None)
            self.assertTrue(hasattr(actor.plan,'kodi_layers'));self.assertFalse(hasattr(actor.plan,'video_file'))
            actor.session.resources_ready=actor.session.published=True;actor.session.phase='running'
            actor.start_media();self.assertEqual(registered[-1]['files'],{'video.mp4':video})
            self.assertEqual(actor.media.xbmc.calls,[])
            actor.worker_message({'type':'player_started','generation':actor.session.generation})
            self.assertEqual({x[0] for x in actor.media.xbmc.calls},{'layer-voice.wav','layer-music.wav'})
            actor.session.dispatch('pause');actor.process_events();self.assertEqual(deck.layers,[])
            actor.media.position=50;actor.session.time_ms=50
            actor.session.dispatch('play');actor.process_events();actor.worker_message({'type':'player_resumed','generation':actor.session.generation})
            with open_wave(os.path.join(deck.root,'layer-voice.wav')) as stream:self.assertEqual(stream.getnframes(),2400)
            actor.media.position=80;actor.worker_message({'type':'player_seeked','generation':actor.session.generation})
            self.assertEqual(actor.session.time_ms,80)
            with open_wave(os.path.join(deck.root,'layer-voice.wav')) as stream:self.assertEqual(stream.getnframes(),960)
            with open(video,'rb') as stream:self.assertEqual(stream.read(),b'compressed video and original audio remain unchanged')
        finally:
            if deck:deck.close()
            if db:db.close()
            shutil.rmtree(root)

if __name__=='__main__':unittest.main()
