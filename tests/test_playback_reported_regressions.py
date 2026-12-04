"""Reported archive speech, preparation visibility and minimal-remote paths."""
import io,json,math,os,struct,threading,types,unittest,wave,zipfile
import test_loading as loading
import test_ui as ui
from teny.image import Image
from teny.service import Actor

class ArchiveSpeechRegression(unittest.TestCase):
    setUp=loading.LoadingContract.setUp
    tearDown=loading.LoadingContract.tearDown
    start=loading.LoadingContract.start
    stop=loading.LoadingContract.stop
    wait=loading.LoadingContract.wait
    job=loading.LoadingContract.job
    def test_auto_retains_original_recording_with_progress_saved_reopen_and_explicit_off(self):
        path=os.path.join(self.temp,'narrated.cbz');raw=io.BytesIO()
        with wave.open(raw,'wb') as sound:
            sound.setparams((1,2,48000,0,'NONE','not compressed'))
            sound.writeframes(b''.join(struct.pack('<h',int(2000*math.sin(2*math.pi*400*i/48000))) for i in range(4800)))
        manifest={'format':'teny-film-1','content_kind':'film','id':'narrated','title':'Narrated','frames':['one.png'],'archive_audio':['voice.wav']}
        with zipfile.ZipFile(path,'w') as archive:
            archive.writestr('film.json',json.dumps(manifest));archive.writestr('one.png',Image.solid(2,2).png_bytes());archive.writestr('voice.wav',raw.getvalue())
        item={'kind':'film','download_url':'https://site.test/narrated.cbz','id':'narrated','version':None,'size_bytes':os.path.getsize(path)}
        self.fetch.files[item['download_url']]=path
        self.assertEqual(self.actor.call('voice.settings',{'kind':'film'})['mode'],'off')
        self.actor.call('open',{'item':item,'voice':{'source':'off'},'resume':False})
        prior=self.wait(lambda state:self.actor.prepared and self.actor.session.resources_ready)
        self.assertFalse(self.actor.prepared.bundle.index['archive_enabled'])
        muted_copy=prior['current'];self.actor.call('command',{'command':'close'})
        entered=threading.Event();released=threading.Event();original=self.actor.formats.pcm
        def held(*args,**kwargs):
            entered.set()
            while not released.wait(.01):
                if kwargs.get('cancel') and kwargs['cancel']():return original(*args,**kwargs)
            return original(*args,**kwargs)
        self.actor.formats.pcm=held
        try:
            self.actor.call('open',{'item':muted_copy,'prefer_audio':True,'resume':False})
            self.assertTrue(entered.wait(2))
            pending=self.wait(lambda state:(state.get('preparation') or {}).get('stage')=='audio')
            self.assertEqual(pending['preparation']['generation'],pending['generation']);self.assertIsNone(pending['preparation']['total'])
            self.assertTrue(pending.get('frame'),'The ready image must not wait for soundtrack decoding')
        finally:released.set()
        state=self.wait(lambda state:self.actor.prepared and self.actor.session.resources_ready)
        self.assertIsNone(state['preparation']);self.assertGreater(self.actor.plan.required_end,0)
        self.assertEqual(self.actor.prepared.bundle.index['options']['voice_source'],'archive')
        self.assertEqual(self.actor.call('voice.options')['mode'],'auto')
        self.assertEqual(self.actor.call('voice.settings',{'kind':'film'})['mode'],'off')
        self.assertFalse(self.actor.call('voice.settings',{'item':state['current']})['choice'])
        self.assertTrue(self.actor.plan.segments);self.assertGreater(max(abs(self.actor.plan.segments[0].value(i,0)) for i in range(100)),0)
        self.actor.call('command',{'command':'close'})
        saved=self.job(self.actor.call('download',{'item':item,'voice':{'source':'auto'}})['job_id']);self.assertEqual(saved['state'],'ready',saved)
        copy=next(c for c in self.actor.call('copies',{'content_key':saved['content_key']}) if c.get('copy_id')==saved['copy_id'])
        calls=list(self.fetch.calls);self.fetch.online=False
        self.actor.call('open',{'item':copy,'voice':{'source':'auto'},'resume':False})
        self.wait(lambda state:self.actor.prepared and self.actor.session.resources_ready)
        self.assertGreater(self.actor.plan.required_end,0);self.assertEqual(self.fetch.calls,calls)
        self.actor.call('command',{'command':'close'})
        self.actor.call('voice.choose',{'item':copy,'voice':{'source':'off'}})
        self.actor.call('open',{'item':copy,'prefer_audio':True,'resume':False})
        self.wait(lambda state:self.actor.prepared and self.actor.session.resources_ready)
        self.assertEqual(self.actor.plan.required_end,0);self.assertEqual(self.actor.prepared.bundle.index['options']['voice_source'],'off')
        self.actor.call('command',{'command':'close'})
        self.actor.call('voice.choose',{'item':copy,'voice':{'source':'auto'}})
        self.actor.call('open',{'item':copy,'resume':False})
        self.wait(lambda state:self.actor.prepared and self.actor.session.resources_ready)
        self.assertGreater(self.actor.plan.required_end,0);self.assertEqual(self.fetch.calls,calls)
        self.assertTrue(os.path.isfile(path))

class PreparationVisibility(unittest.TestCase):
    def test_modal_player_callback_does_not_turn_temporary_pause_into_user_pause(self):
        actor=object.__new__(Actor);commands=[]
        actor.session=types.SimpleNamespace(generation=7,session_id='view',kind='film',modal_pause=True,dispatch=commands.append)
        actor.media=types.SimpleNamespace(owned=lambda:True);actor.native_clip=None;actor.suspended=False;actor.system_pause_session=None;actor.process_events=lambda:None
        actor.worker_message({'type':'player_paused','generation':7});self.assertEqual(commands,[])
        actor.session.modal_pause=False;actor.worker_message({'type':'player_paused','generation':7});self.assertEqual(commands,['pause'])
    def test_old_generations_completed_jobs_and_closed_sessions_do_not_keep_indicator(self):
        actor=object.__new__(Actor);actor.session=types.SimpleNamespace(phase='preparing',generation=4,media_pending=False)
        actor.jobs={'old':dict(id='old',kind='unit',state='running',generation=3,done=1,total=2),'now':dict(id='now',kind='unit',state='running',generation=4,done=10,total=20,stage='audio')}
        self.assertEqual(actor.preparation()['job_id'],'now')
        actor.jobs['now']['state']='ready';self.assertIsNone(actor.preparation())
        actor.session.media_pending=True;self.assertEqual(actor.preparation()['stage'],'audio_buffer')
        actor.session.phase='closed';self.assertIsNone(actor.preparation())

class PlaybackMenusRegression(unittest.TestCase):
    setUp=ui.UserInterfaceContract.setUp
    stage=ui.UserInterfaceContract.stage
    def test_progress_has_known_and_unknown_volume_and_never_takes_focus(self):
        self.stage();overlay=self.app.overlay;before=overlay.focus
        self.app.loading_key=(None,2);self.app.loading_since=-100000
        self.app.draw_preparation({'phase':'preparing','generation':2,'preparation':{'generation':2,'stage':'audio','done':25,'total':100}})
        self.assertEqual(overlay.getProperty('teny.loading_determinate'),'true');self.assertEqual(overlay.getControl(321).percent,25)
        self.assertIn('25%',overlay.getControl(322).label);self.assertEqual(overlay.focus,before)
        self.app.draw_preparation({'phase':'preparing','generation':2,'preparation':{'generation':2,'stage':'audio','done':0,'total':None}})
        self.assertEqual(overlay.getProperty('teny.loading_indeterminate'),'true')
        self.app.draw_preparation({'phase':'preparing','generation':3,'preparation':{'generation':2,'stage':'audio','done':25,'total':100}})
        self.assertEqual(overlay.getProperty('teny.loading'),'false');self.assertEqual(overlay.focus,before)
    def test_primary_remote_menu_keeps_frequent_applicable_controls_visible(self):
        self.stage();state={'session_id':'current','phase':'paused','explicit_pause':True,'kind':'film','unit_count':53,'current':{'title':'Narrated'},'control_open':False}
        self.app.monitor=types.SimpleNamespace(abortRequested=lambda:False);self.client.sync=lambda *args,**kwargs:state
        self.app.update_stage=lambda *args,**kwargs:None
        self.app.control_dialog()
        self.assertEqual(ui.Dialog.messages[-1][1],[self.app.tr(k) for k in ('play','mode','sound','more','close_work')])
        state['text_available']=True;self.app.control_dialog();self.assertIn(self.app.tr('text'),ui.Dialog.messages[-1][1])
        state['explicit_pause']=False;state['transport_intent']='play';commands=[];self.app.command_sync=lambda key:commands.append(key);ui.Dialog.answers=[0]
        self.app.control_dialog();self.assertEqual(ui.Dialog.messages[-1][1][0],self.app.tr('pause'));self.assertEqual(commands,['pause'])
        self.app.state=state;ui.Dialog.messages=[];self.app.more_dialog()
        self.assertIn(self.app.tr('stop'),ui.Dialog.messages[-1][1]);self.assertNotIn(self.app.tr('mode'),ui.Dialog.messages[-1][1]);self.assertNotIn(self.app.tr('text'),ui.Dialog.messages[-1][1])
    def test_controls_follow_content_and_state_without_repeating_settings_or_voice(self):
        self.stage();self.app.monitor=types.SimpleNamespace(abortRequested=lambda:False)
        state={'session_id':'current','phase':'paused','explicit_pause':True,'unit_count':3,'current':{'content_key':'work'},'control_open':False}
        self.client.sync=lambda *args,**kwargs:state;self.app.update_stage=lambda *args,**kwargs:None
        for kind,count,text in [('film',53,False),('slides',12,False),('theatre',8,True),('hands',6,True),('figure',6,True),('lesson',6,True),('video',1,False)]:
            state.update(kind=kind,unit_count=count,text_available=text);self.app.state=state
            self.app.control_dialog();primary=ui.Dialog.messages[-1][1]
            self.assertEqual(self.app.tr('text') in primary,text)
            self.assertEqual(self.app.tr('mode') in primary,count>1 and kind not in ('video','figure','lesson'))
            self.assertIn(self.app.tr('sound'),primary);self.assertIn(self.app.tr('close_work'),primary)
            self.app.more_dialog();secondary=ui.Dialog.messages[-1][1]
            for key in ('voice','settings','text','mode'):self.assertNotIn(self.app.tr(key),secondary)
            self.assertIn(self.app.tr('info'),secondary);self.assertIn(self.app.tr('favorite'),secondary)
        for phase in ('stopped','closed','final','error'):
            state['phase']=phase;self.app.more_dialog();self.assertNotIn(self.app.tr('stop'),ui.Dialog.messages[-1][1])
        state.update(phase='preparing',unit_count=0,text_available=False);self.app.control_dialog()
        self.assertNotIn(self.app.tr('sound'),ui.Dialog.messages[-1][1])
    def test_slides_do_not_offer_speech_and_frame_commands_use_frame_names(self):
        self.stage();self.app.state.update(kind='slides',unit_count=12)
        self.client.sync=lambda method,*args,**kwargs:{'values':{'music_selection':{'mode':'package'}}} if method=='settings.get' else {}
        self.app.sound_dialog();labels=ui.Dialog.messages[-1][1]
        self.assertNotIn(self.app.tr('voice'),labels);self.assertNotIn(self.app.tr('voice_gain'),labels)
        self.assertIn(self.app.tr('music_source'),labels);self.assertIn(self.app.tr('projector_effects'),labels)
        for kind in ('film','slides'):
            self.app.state['kind']=kind;self.app.more_dialog();labels=ui.Dialog.messages[-1][1]
            self.assertIn(self.app.tr('repeat_frame'),labels);self.assertIn(self.app.tr('jump_frame'),labels)
            self.assertNotIn(self.app.tr('repeat_unit'),labels)

if __name__=='__main__':unittest.main()
