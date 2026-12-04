"""Declared nominal tracks own their times; text never owns the media clock."""
import copy,json,tempfile,unittest,zipfile
from pathlib import Path
from types import SimpleNamespace
import test_actor as actors
import test_loading as loading
from teny.engine import Prepared
from teny.errors import TenyError
from teny.formats import Package
from teny.text import parse_vtt,vtt_cues,project_captions
from teny.text_flow import windows_for

def install_bank(module):
    root=Path(actors.ROOT);lock=json.loads((root/'docs/spec/bundled-content-lock.json').read_text());base=Path(module)/'resources/bundled';base.mkdir();items=[]
    from teny.identity import package_key,package_revision
    for row in lock['entries']:
        if row['kind']!='figure':continue
        path=root/'source-data/bundled'/row['install_path']
        with zipfile.ZipFile(path) as archive:metadata=json.loads(archive.read('manifest.json'))
        items.append(dict(metadata,kind='figure',path=str(path),content_key=package_key(metadata['schema'],'teny',metadata['id']),revision_key=package_revision(metadata)))
    (base/'index.json').write_text(json.dumps({'items':items}))
    return lock

class SubtitleTracksContract(unittest.TestCase):
    def test_manifest_track_precedes_block_fallback_and_complete_voice_precedes_track(self):
        with tempfile.TemporaryDirectory(prefix='teny-vtt-track-') as folder:
            path=Path(folder)/'nominal.vtt';path.write_text('WEBVTT\n\nb\n00:00:00.500 --> 00:00:00.900\nText\n')
            block={'id':'b','text':'Text','at_ms':100,'read_ms':100};unit={'id':'one','duration_ms':1000,'text_blocks':[block]}
            context=SimpleNamespace(units=[unit],language='en',root=folder,text={},metadata={'subtitle_tracks':[{'id':'one-en','language':'en','episode_id':'one','path':'nominal.vtt'}]})
            empty=SimpleNamespace(voice_windows=[],voice_language=None)
            self.assertEqual([(v['start_ms'],v['end_ms']) for v in windows_for(context,0,empty)],[(500,900)])
            complete=SimpleNamespace(voice_language='en',voice_windows=[{'block_ids':['b'],'start_ms':200,'end_ms':400,'required':True}]);original=copy.deepcopy(complete.__dict__)
            self.assertEqual([(v['start_ms'],v['end_ms']) for v in windows_for(context,0,complete)],[(200,400)]);self.assertEqual(complete.__dict__,original)
            complete.voice_language='ru';self.assertEqual([(v['start_ms'],v['end_ms']) for v in windows_for(context,0,complete)],[(500,900)])
    def test_whole_show_track_supports_optional_ids_and_projects_without_new_clock(self):
        data='WEBVTT\n\n00:00.750 --> 00:01.250\nAcross the boundary\n\nend\n00:01.500 --> 00:01.900\nFinish &amp; rest\n'
        cues=vtt_cues(data,2000);units=[{'id':'one','duration_ms':1000},{'id':'two','duration_ms':1000}];original=copy.deepcopy(units)
        windows=project_captions(cues,units);self.assertEqual([(v['start_ms'],v['end_ms'],v['text']) for v in windows['one']],[(750,1000,'Across the boundary')])
        self.assertEqual([(v['start_ms'],v['end_ms'],v['text']) for v in windows['two']],[(0,250,'Across the boundary'),(500,900,'Finish & rest')]);self.assertEqual(units,original)
    def test_empty_and_invalid_tracks_are_not_confused_with_block_fallback(self):
        context=SimpleNamespace(units=[{'id':'one','duration_ms':1000,'text_blocks':[{'id':'b','text':'Should not appear','at_ms':0,'read_ms':100}]}],language='en',metadata={},text={},nominal_subtitles=lambda index:[])
        self.assertEqual(windows_for(context,0,SimpleNamespace()),[])
        with self.assertRaises(TenyError):vtt_cues('WEBVTT\n\n00:00.500 --> 00:01.100\nToo long\n',1000)
        with self.assertRaises(TenyError):parse_vtt('WEBVTT\n\n00:00:00.000 --> 00:00:00.100\nText\n',[{'id':'b','text':'Text'}],1000)
    def test_package_rejects_external_caption_path_and_duplicate_language(self):
        for tracks in [[{'language':'en','path':'../outside.vtt'}],[{'language':'en','path':'captions.vtt'},{'language':'EN','path':'captions.vtt'}]]:
            with self.subTest(tracks=tracks),tempfile.TemporaryDirectory(prefix='teny-vtt-invalid-') as folder:
                path=Path(folder)/'invalid.teny-hands';manifest={'schema':'teny-hands-2','id':'invalid','version':'1','language':'ru','kind':'lesson','lesson':'lesson.json','captions':tracks}
                with zipfile.ZipFile(path,'w') as archive:
                    archive.writestr('manifest.json',json.dumps(manifest));archive.writestr('lesson.json',json.dumps({'steps':[{'id':'one','title':'One'}]}));archive.writestr('captions.vtt','WEBVTT\n')
                with self.assertRaises(TenyError):Package(str(path))

class RealWordlessActorContract(unittest.TestCase):
    setUp=actors.ActorContract.setUp
    tearDown=actors.ActorContract.tearDown
    prepared=actors.ActorContract.prepared
    def test_real_wordless_show_keeps_five_score_languages_without_empty_subtitle_controls(self):
        root=Path(actors.ROOT)
        self.actor.call('shutdown');self.actor.thread.join(3)
        module=Path(self.folder)/'module';lock=install_bank(module);entry=next(row for row in lock['entries'] if row['id']=='dve-obezyany-holden')
        from teny.service import Actor
        self.actor=Actor(str(module),str(Path(self.folder)/'profile')).start();self.assertTrue(self.actor.ready.wait(2));self.actor.call('health')
        self.actor.call('open',{'item':{'path':str(root/'source-data/bundled'/entry['install_path'])},'resume':False});self.prepared(timeout=20)
        self.actor.call('command',{'command':'pause'});before=self.actor.call('snapshot');plan=self.actor.plan;calls=[]
        for name in ('start','stop','seek','pause'):setattr(self.actor.media,name,lambda *args,_name=name,**kwargs:calls.append(_name))
        for language in ('ru','en','es','fr','de'):
            state=self.actor.call('command',{'command':'text_preference','key':'text_language','value':language});options=self.actor.call('text.languages')
            self.assertEqual(options['selected'],language);self.assertEqual(set(options['languages']),{'ru','en','es','fr','de'})
            self.assertFalse(options['text']);self.assertTrue(options['score']);self.assertTrue(state['text_available']);self.assertEqual(state['caption'],'')
            self.assertTrue(self.actor.call('score.text').strip());self.assertIs(self.actor.plan,plan)
            for key in ('session_id','generation','index','time_ms','transport_intent','explicit_pause'):self.assertEqual(state[key],before[key])
        self.assertEqual(calls,[])
    def test_real_repka_text_selection_keeps_audio_plan_with_host_decoder_stub(self):
        root=Path(actors.ROOT);lock=json.loads((root/'docs/spec/bundled-content-lock.json').read_text());entry=next(row for row in lock['entries'] if row['id']=='repka');path=root/'source-data/bundled'/entry['install_path']
        with zipfile.ZipFile(path) as archive:text=json.loads(archive.read('text.json'))
        # NullMedia has no Kodi decoder. Substitute only that host boundary;
        # the real package, voice assignments and actor transitions stay intact.
        import array
        from teny.audio import Pcm,milliseconds
        self.actor.formats.pcm=lambda path,resource=None,*args,**kwargs:Pcm(array.array('f',[0.0])*(2*milliseconds(resource['duration_ms'])))
        self.actor.call('settings.set',{'key':'ui_language','value':'ru'});self.actor.call('open',{'item':{'path':str(path)},'resume':False});self.prepared(timeout=30)
        self.actor.call('command',{'command':'pause'});before=self.actor.call('snapshot');plan=self.actor.plan;self.assertEqual(plan.voice_language,'ru');self.assertTrue(plan.voice_windows);calls=[]
        for name in ('start','stop','seek','pause'):setattr(self.actor.media,name,lambda *args,_name=name,**kwargs:calls.append(_name))
        for language in ('ru','en','es','fr','de'):
            state=self.actor.call('command',{'command':'text_preference','key':'text_language','value':language});self.assertEqual(self.actor.call('text.languages')['selected'],language)
            self.assertEqual(self.actor.call('full_text'),'\n\n'.join(row['text'] for row in text['locales'][language]['paragraphs']))
            self.assertIs(self.actor.plan,plan);self.assertEqual(plan.voice_language,'ru')
            for key in ('session_id','generation','index','time_ms','transport_intent','explicit_pause'):self.assertEqual(state[key],before[key])
        self.assertEqual(calls,[])

class RealTranslatedStorageContract(unittest.TestCase):
    setUp=loading.LoadingContract.setUp
    tearDown=loading.LoadingContract.tearDown
    start=loading.LoadingContract.start
    stop=loading.LoadingContract.stop
    wait=loading.LoadingContract.wait
    job=loading.LoadingContract.job
    offer=loading.LoadingContract.offer
    def test_real_lesson_keeps_language_step_and_bank_after_saved_copy_restart_offline_cleanup_delete(self):
        self.stop();lock=install_bank(self.module);self.start();root=Path(actors.ROOT)
        entry=next(row for row in lock['entries'] if row['id']=='catalog-portrety-i-zdaniya');path=root/'source-data/bundled'/entry['install_path']
        with zipfile.ZipFile(path) as archive:manifest=json.loads(archive.read('manifest.json'))
        from teny.offers import normalize
        item=normalize('hands',dict(manifest,package_url='/translated-lesson.teny-hands',size_bytes=path.stat().st_size),'https://site.test','public');self.fetch.files[item['download_url']]=str(path);self.offer(item)
        saved_folder=Path(self.temp)/'selected-storage';saved_folder.mkdir();self.actor.call('settings.set',{'key':'save_folder','value':str(saved_folder)})
        saved=self.job(self.actor.call('download',{'item':item})['job_id']);self.assertEqual(saved['state'],'ready',saved)
        copy_item=next(row for row in self.actor.call('copies',{'content_key':saved['content_key']}) if row.get('copy_id')==saved['copy_id'])
        self.actor.call('open',{'item':copy_item,'resume':False});self.wait(lambda state:state.get('frame') and self.actor.prepared and self.actor.session.resources_ready)
        self.actor.call('command',{'command':'next'});self.wait(lambda state:state['index']==1 and self.actor.session.resources_ready);self.actor.call('command',{'command':'pause'})
        before=self.actor.call('snapshot');self.actor.call('command',{'command':'text_preference','key':'text_language','value':'fr'})
        current=self.actor.call('snapshot');self.assertEqual(current['index'],1);self.assertEqual(current['time_ms'],before['time_ms']);self.assertEqual(self.actor.call('text.languages')['selected'],'fr')
        caption=current['caption'];self.assertTrue(caption.strip());self.actor.call('command',{'command':'close'});self.stop();self.fetch.online=False;calls=list(self.fetch.calls);self.start();self.actor.call('storage.clear_temp')
        copy_item=next(row for row in self.actor.call('copies',{'content_key':saved['content_key']}) if row.get('copy_id')==saved['copy_id']);self.assertTrue(copy_item['managed_uri'].startswith(str(saved_folder)))
        self.actor.call('open',{'item':copy_item,'resume':True});reopened=self.wait(lambda state:state.get('frame') and self.actor.prepared and self.actor.session.resources_ready)
        self.assertEqual(reopened['index'],1);self.assertEqual(reopened['caption'],caption);self.assertEqual(self.actor.call('text.languages')['selected'],'fr');self.assertEqual(self.fetch.calls,calls)
        self.actor.call('command',{'command':'close'});deleted=self.job(self.actor.call('storage.delete',{'content_key':saved['content_key'],'copy_id':saved['copy_id']})['job_id']);self.assertEqual(deleted['state'],'ready',deleted)
        self.assertTrue(path.is_file());self.actor.call('open',{'item':{'path':str(path)},'resume':False});self.wait(lambda state:state.get('frame') and self.actor.prepared and self.actor.session.resources_ready)
        self.assertEqual(self.actor.call('text.languages')['preference'],'fr');self.assertEqual(self.fetch.calls,calls)

if __name__=='__main__':unittest.main()
