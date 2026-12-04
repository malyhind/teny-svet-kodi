"""Hand-shadow text overlays preserve the action and use authored translations."""
import copy,json,os,sys,unittest,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'addons/script.module.teny.codecs/lib'))
from teny.content_language import select_language,validate,localize,metadata_text
from teny.errors import TenyError
import test_actor as actors
import test_loading as loading

LANGUAGES=('ru','en','es','fr','de')
def lesson():
    value={'objective':'source objective','equipment':['source lamp'],'steps':[{'id':'one','kind':'setup','diagram':'frame.png','title':'source title','instruction':'source instruction','success':'source success','correction':'source correction'},
        {'id':'two','kind':'setup','diagram':'frame.png','title':'second source','instruction':'second instruction'}],'locales':{}}
    for language in LANGUAGES:
        value['locales'][language]={'objective':language+' objective','equipment':[language+' lamp'],'steps':{'one':{field:language+' '+field for field in ('title','instruction','success','correction')},'two':{'title':language+' second','instruction':language+' instruction two'}}}
    return value

class ContentLanguageContract(unittest.TestCase):
    def test_exact_case_base_regional_order_and_author_fallback(self):
        cases=[(['ru','en','en-GB'],'EN-gb','en-GB'),(['ru','en','en-GB'],'en-AU','en'),(['ru','en-US','en-GB'],'en-AU','en-GB'),(['ru','es-ES'],'es','es-ES'),(['ru','zh-Hant-TW'],'zh-Hant','zh-Hant-TW'),(['ru','de'],'ja','ru')]
        for available,wanted,expected in cases:
            with self.subTest(wanted=wanted,available=available):self.assertEqual(select_language(available,wanted),expected)
    def test_all_five_languages_overlay_text_and_preserve_every_technical_field(self):
        source=lesson();original=copy.deepcopy(source);validate(source,'lesson')
        for language in LANGUAGES:
            result=localize(source,'lesson',language)
            self.assertEqual(result['objective'],language+' objective');self.assertEqual(result['equipment'],[language+' lamp'])
            self.assertEqual([row['id'] for row in result['steps']],['one','two'])
            self.assertEqual(result['steps'][0]['instruction'],language+' instruction');self.assertEqual(result['steps'][0]['diagram'],'frame.png')
        self.assertEqual(source,original)
    def test_partial_and_empty_values_fall_back_to_root_without_sticky_translations(self):
        source=lesson();source['locales']['fr']={'objective':'','equipment':[],'steps':{'one':{'title':''}}}
        result=localize(source,'lesson','fr-CA');self.assertEqual(result['objective'],'');self.assertEqual(result['equipment'],[])
        self.assertEqual(result['steps'][0]['title'],'');self.assertEqual(result['steps'][0]['instruction'],'source instruction')
        self.assertEqual(result['steps'][1],source['steps'][1]);self.assertEqual(localize(source,'lesson','it')['steps'][0]['title'],'ru title')
    def test_invalid_ids_types_duplicate_tags_and_technical_overrides_are_rejected(self):
        variants=[{'en':{'steps':{'unknown':{'title':'x'}}}},{'en':{'steps':{'one':{'hold_ms':100}}}},{'en':{'steps':{'one':{'instruction':[]}}}},
            {'en':{'equipment':'lamp'}},{'en':{'steps':[]}},{'EN':{},'en':{}},{'en_US':{}},{'en\n':{}},{'en':{'assignments':[]}}]
        for locales in variants:
            with self.subTest(locales=locales):
                value=lesson();value['locales']=locales
                with self.assertRaises(TenyError) as error:validate(value,'lesson')
                self.assertEqual(error.exception.code,'format.invalid_locales')
    def test_score_text_cannot_change_assignments_episode_movement_or_timing(self):
        source={'setup':'source setup','cues':[{'id':'entrance','episode_id':'a','scene_id':'scene','title':'source title','instruction':'source instruction','assignments':[{'performer':1,'node_id':'n'}],'hold_ms':1200}],
            'locales':{'de':{'setup':'de setup','cues':{'entrance':{'title':'de title','operator_note':'de note','line':'de line'}}}}}
        validate(source,'score');result=localize(source,'score','de-DE');self.assertEqual(result['setup'],'de setup')
        for key in ('episode_id','scene_id','assignments','hold_ms'):self.assertEqual(result['cues'][0][key],source['cues'][0][key])
        for forbidden in ('episode_id','scene_id','assignments','notation','hold_ms','tracks'):
            broken=copy.deepcopy(source);broken['locales']['de']['cues']['entrance'][forbidden]='wrong'
            with self.subTest(forbidden=forbidden),self.assertRaises(TenyError):validate(broken,'score')
    def test_manifest_titles_and_descriptions_use_the_same_regional_fallback(self):
        item={'title':'Original','description':'Original description','language':'ru','titles':{'en-US':'American','en-GB':'British'},'descriptions':{'es':'Descripción'}}
        self.assertEqual(metadata_text(item,'en-AU')['title'],'British');self.assertEqual(metadata_text(item,'es-ES')['description'],'Descripción')
        self.assertEqual(metadata_text(item,'de')['title'],'Original');self.assertEqual(item['title'],'Original')

class HandTextActorContract(unittest.TestCase):
    setUp=actors.ActorContract.setUp
    tearDown=actors.ActorContract.tearDown
    prepared=actors.ActorContract.prepared
    def package(self,show=False):
        path=Path(self.folder)/('translated-show.teny-hands' if show else 'translated-lesson.teny-hands')
        manifest={'schema':'teny-hands-2','standard_version':'2.0.0','id':'translated-show' if show else 'translated-lesson','version':'1','kind':'show' if show else 'lesson','language':'ru','title':'Source','description':'Source description'}
        files={}
        if show:
            manifest.update(scene='scene.json',timeline='timeline.json',score='score.json',script_revision='1')
            files={'scene.json':{'width':2,'height':2,'nodes':[]},'timeline.json':{'episodes':[{'id':'one','duration_ms':600000,'action_ms':600000,'initial':[]}]},
                'score.json':{'setup':'source setup','cues':[{'id':'one','episode_id':'one','instruction':'source instruction','hold_ms':600000}],
                    'locales':{tag:{'setup':tag+' setup','cues':{'one':{'instruction':tag+' instruction','operator_note':tag+' operator'}}} for tag in LANGUAGES}}}
        else:manifest['lesson']='lesson.json';files['lesson.json']=lesson()
        with zipfile.ZipFile(path,'w') as archive:
            archive.writestr('manifest.json',json.dumps(manifest));archive.writestr('frame.png',Path(self.image).read_bytes())
            for name,value in files.items():archive.writestr(name,json.dumps(value))
        return path
    def test_auto_and_manual_switches_preserve_step_plan_transport_and_persist_offline(self):
        path=self.package();self.actor.call('settings.set',{'key':'ui_language','value':'en'})
        self.actor.call('open',{'item':{'path':str(path)},'resume':False});state=self.prepared(timeout=20)
        self.assertEqual(self.actor.prepared.language,'en');self.assertIn('en instruction',state['caption'])
        self.actor.call('command',{'command':'next'});state=self.prepared(timeout=20);self.assertEqual(state['index'],1)
        self.actor.call('command',{'command':'pause'});before=self.actor.call('snapshot');plan=self.actor.plan;media=self.actor.media;calls=[]
        for name in ('start','stop','seek','pause'):setattr(media,name,lambda *a,_name=name,**kw:calls.append(_name))
        self.actor.call('settings.set',{'key':'ui_language','value':'fr'})
        self.assertEqual(self.actor.call('text.languages')['preference'],'auto');self.assertEqual(self.actor.prepared.language,'fr')
        changed=self.actor.call('command',{'command':'text_preference','key':'text_language','value':'es'})
        self.assertIn('es instruction two',changed['caption']);self.actor.call('settings.set',{'key':'ui_language','value':'de'})
        self.assertEqual(self.actor.prepared.language,'es');self.assertIs(self.actor.plan,plan);self.assertEqual(calls,[])
        for key in ('index','generation','session_id','time_ms','transport_intent','explicit_pause'):self.assertEqual(changed[key],before[key])
        self.assertEqual([unit['id'] for unit in self.actor.session.units],['one','two']);self.assertIn('es objective',self.actor.call('full_text'))
        self.actor.call('command',{'command':'close'});self.actor.call('storage.clear_temp')
        self.assertTrue(path.is_file());self.actor.call('open',{'item':{'path':str(path)},'resume':False});reopened=self.prepared(timeout=20)
        self.assertEqual(self.actor.prepared.language,'es');self.assertIn('es instruction',reopened['caption'])
        self.assertEqual(set(self.actor.call('text.languages')['languages']),set(LANGUAGES))
    def test_score_uses_same_saved_language_and_never_replaces_action_or_voice_plan(self):
        path=self.package(show=True);self.actor.call('open',{'item':{'path':str(path)},'resume':False});self.prepared(timeout=20)
        self.actor.call('command',{'command':'pause'});before=self.actor.call('snapshot');units=copy.deepcopy(self.actor.prepared.units);plan=self.actor.plan;calls=[]
        for name in ('start','stop','seek','pause'):setattr(self.actor.media,name,lambda *a,_name=name,**kw:calls.append(_name))
        self.actor.call('command',{'command':'text_preference','key':'text_language','value':'de-DE'})
        self.assertTrue(self.actor.call('text.languages')['score']);self.assertIn('de operator',self.actor.call('score.text'))
        self.assertEqual(self.actor.prepared.units,units);self.assertIs(self.actor.plan,plan);self.assertEqual(calls,[])
        after=self.actor.call('snapshot')
        for key in ('index','generation','session_id','time_ms','transport_intent','explicit_pause'):self.assertEqual(after[key],before[key])

class HandTextStorageContract(unittest.TestCase):
    setUp_base=loading.LoadingContract.setUp
    tearDown=loading.LoadingContract.tearDown
    start=loading.LoadingContract.start
    stop=loading.LoadingContract.stop
    wait=loading.LoadingContract.wait
    job=loading.LoadingContract.job
    offer=loading.LoadingContract.offer
    package=HandTextActorContract.package
    def setUp(self):
        self.setUp_base();self.folder=self.temp;self.image=str(Path(self.temp)/'frame.png')
        from teny.image import Image
        Image.solid(2,2).save(self.image)
    def test_download_selected_storage_restart_offline_cleanup_delete_keep_language_and_original(self):
        from teny.offers import normalize
        path=self.package()
        with zipfile.ZipFile(path) as archive:manifest=json.loads(archive.read('manifest.json'))
        item=normalize('hands',dict(manifest,download_url='/translated-lesson.teny-hands',package_url='/translated-lesson.teny-hands',size_bytes=path.stat().st_size),'https://site.test','public')
        self.fetch.files[item['download_url']]=str(path);self.offer(item);selected=Path(self.temp)/'selected-storage';selected.mkdir()
        self.actor.call('settings.set',{'key':'save_folder','value':str(selected)})
        saved=self.job(self.actor.call('download',{'item':item})['job_id']);self.assertEqual(saved['state'],'ready',saved)
        copies=self.actor.call('copies',{'content_key':saved['content_key']});copy_item=next(row for row in copies if row.get('copy_id')==saved['copy_id'])
        self.actor.call('open',{'item':copy_item,'resume':False});self.wait(lambda state:state.get('frame') and self.actor.prepared and self.actor.session.resources_ready)
        self.actor.call('command',{'command':'text_preference','key':'text_language','value':'de'});self.actor.call('command',{'command':'close'})
        self.stop();self.fetch.online=False;before=list(self.fetch.calls);self.start();self.actor.call('storage.clear_temp')
        copy_item=next(row for row in self.actor.call('copies',{'content_key':saved['content_key']}) if row.get('copy_id')==saved['copy_id'])
        self.assertTrue(str(copy_item['managed_uri']).startswith(str(selected)))
        self.actor.call('open',{'item':copy_item,'resume':False});opened=self.wait(lambda state:state.get('frame') and self.actor.prepared and self.actor.session.resources_ready)
        self.assertIn('de instruction',opened['caption']);self.assertEqual(self.actor.call('text.languages')['preference'],'de');self.assertEqual(self.fetch.calls,before)
        self.actor.call('command',{'command':'close'});deleted=self.job(self.actor.call('storage.delete',{'content_key':saved['content_key'],'copy_id':saved['copy_id']})['job_id'])
        self.assertEqual(deleted['state'],'ready',deleted);self.assertTrue(path.is_file())
        self.actor.call('open',{'item':{'path':str(path)},'resume':False});self.wait(lambda state:state.get('frame') and self.actor.prepared and self.actor.session.resources_ready)
        self.assertEqual(self.actor.call('text.languages')['preference'],'de');self.assertEqual(self.fetch.calls,before)

class HandTextMenuContract(unittest.TestCase):
    def setUp(self):
        import test_ui as ui
        self.ui=ui;ui.UserInterfaceContract.setUp(self)
        self.app.state={'text_enabled':True,'text_preferences':{}};self.calls=[]
        self.languages={'languages':['ru','en','es','fr','de'],'selected':'en','preference':'en-GB','score':True}
        self.client.sync=lambda method,*args,**kwargs:self.languages if method=='text.languages' else 'Translated score'
        self.app.command_sync=lambda command,**params:self.calls.append((command,params))
    def choose(self,key):
        chosen=[False]
        def menu(title,keys,labels,**kwargs):
            self.assertIn('text_language',keys);self.assertIn('score_text',keys)
            if chosen[0]:return -1
            chosen[0]=True;return keys.index(key)
        self.app.select_menu=menu
    def test_native_language_select_includes_auto_five_languages_and_correct_manual_preselection(self):
        self.choose('text_language');self.ui.Dialog.answers=[2];self.app.text_dialog()
        title,labels=self.ui.Dialog.messages[-1];self.assertEqual(len(labels),6);self.assertEqual(labels[0],self.app.tr('automatic'))
        self.assertIn('English',labels[2]);self.assertEqual(self.ui.Dialog.options[-1]['preselect'],2)
        self.assertEqual(self.calls,[('text_preference',{'key':'text_language','value':'en'})])
    def test_score_opens_in_native_textviewer_without_a_transport_command(self):
        self.languages['text']=False;self.choose('score_text')
        original=self.app.select_menu
        def menu(title,keys,labels,**kwargs):
            self.assertEqual(keys,['text_language','score_text']);return original(title,keys,labels,**kwargs)
        self.app.select_menu=menu;self.app.text_dialog();self.assertEqual(self.ui.Dialog.messages[-1],(self.app.tr('score_text'),'Translated score'));self.assertEqual(self.calls,[])

if __name__=='__main__':unittest.main()
