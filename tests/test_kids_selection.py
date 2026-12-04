"""Children are an independent selection; test the changed public paths only."""
import copy,json,os,types,unittest,zipfile
from pathlib import Path
from unittest.mock import patch
import test_ui as ui
import test_browser as browser
import test_loading as loading
import test_thumbnail_library as thumbnails
from teny.acquire import verify_package
from teny.catalog_ui import ArtworkRefresh
from teny.errors import TenyError
from teny.image import Image

class KidsSettingsUI(unittest.TestCase):
    setUp=ui.UserInterfaceContract.setUp
    def configure_dialog(self,kind,result):
        configs={k:{'entry':{'mode':'kids'},'policy':{'mode':'hide','hidden':['history'],'shown':['nature']},'kids_topics':['fairy-tales'],'topics':['fairy-tales','history','adults']} for k in ('film','slides')}
        before=copy.deepcopy(configs);changes=[]
        def sync(method,params=None,**kwargs):
            if method=='catalog.settings':return copy.deepcopy(configs[params['kind']])
            if method=='catalog.configure':
                changes.append(copy.deepcopy(params));configs[params['kind']]['kids_topics']=params['patch']['policy']['kids_topics'];return configs[params['kind']]
            return {}
        self.client.sync=sync;ui.Dialog.answers=[1,-1]
        with patch.object(ui.Dialog,'multiselect',return_value=result,create=True) as select:
            self.app.catalog_kind_settings(kind)
        return before,configs,changes,select
    def test_native_multiselect_preserves_cancel_and_empty_is_an_explicit_selection(self):
        for kind in ('film','slides'):
            before,after,changes,select=self.configure_dialog(kind,None)
            self.assertEqual(after,before);self.assertEqual(changes,[])
            self.assertEqual(select.call_args.kwargs['preselect'],[0])
            self.assertEqual(select.call_args.args[1],[self.app.tr('topic_fairy-tales'),self.app.tr('topic_history')])
            before,after,changes,select=self.configure_dialog(kind,[])
            self.assertEqual(changes,[{'kind':kind,'patch':{'policy':{'kids_topics':[]}}}])
            self.assertEqual(after[kind]['policy'],before[kind]['policy'])
            self.assertEqual(after['slides' if kind=='film' else 'film'],before['slides' if kind=='film' else 'film'])
    def test_native_rubric_change_does_not_change_general_hide_or_entry(self):
        before,after,changes,_=self.configure_dialog('film',[1])
        self.assertEqual(changes,[{'kind':'film','patch':{'policy':{'kids_topics':['history']}}}])
        self.assertEqual(after['film']['policy'],before['film']['policy']);self.assertEqual(after['film']['entry'],before['film']['entry'])
    def test_card_membership_uses_settings_authorization_and_keeps_children_context(self):
        item={'kind':'film','content_key':'work','revision_key':'v1','catalog_collection':'kids','kids_included':True,'edition_id':'untrusted-ui-edition','topics':['history']}
        self.app.authorize_settings=lambda:False
        self.app.card_action('kids_remove',item);self.assertEqual(self.client.sync_calls,[])
        self.app.authorize_settings=lambda:True
        def sync(method,params=None,**kwargs):
            self.client.sync_calls.append((method,params));return {'included':False} if method=='catalog.kids.set' else {}
        self.client.sync=sync;self.app.card_action('kids_remove',item)
        self.assertEqual(self.client.sync_calls[0],('catalog.kids.set',{'item':{'content_key':'work','revision_key':'v1','catalog_collection':'kids'},'include':False}))
        self.assertEqual(self.client.sync_calls[-1][0],'settings.close');self.assertFalse(item['kids_included'])
        self.assertEqual(self.app.kids_action(item),'kids_add')
        self.assertIsNone(self.app.kids_action(dict(item,kind='theatre')))
        self.assertEqual(self.client.calls,[])
    def test_minimal_remote_can_reach_membership_through_card_actions(self):
        item={'kind':'slides','content_key':'work','kids_included':False}
        with patch.object(self.app,'select_menu',return_value=-1) as select:self.app.card_actions(item)
        self.assertIn('kids_add',select.call_args.args[1])
        item['kids_included']=True
        with patch.object(self.app,'select_menu',return_value=-1) as select:self.app.card_actions(item)
        self.assertIn('kids_remove',select.call_args.args[1]);self.assertNotIn('kids_add',select.call_args.args[1])

class KidsBrowser(unittest.TestCase):
    setUp=browser.NativeBrowserContract.setUp
    browser=browser.NativeBrowserContract.browser
    def test_native_context_has_one_membership_action_and_scope_survives_reference(self):
        self.responses['catalog.query']={'items':[{'title':'A','kind':'film','content_key':'a','kids_included':True,'catalog_collection':'kids'},{'title':'B','kind':'slides','content_key':'b','kids_included':False}],'total':2}
        self.browser('list',{'collection':'kids'}).run()
        first=self.plugin.rows[0][1].context;second=self.plugin.rows[1][1].context
        self.assertEqual(len([v for label,v in first if label==self.ui.tr('kids_remove')]),1)
        self.assertNotIn(self.ui.tr('kids_add'),[label for label,v in first])
        self.assertIn(self.ui.tr('kids_add'),[label for label,v in second])
        url=self.plugin.rows[0][0];params=browser.module.parameters(url.split('?',1)[1]);ref=json.loads(params['item'])
        self.assertEqual(ref['catalog_collection'],'kids');self.assertNotIn('kids_included',ref)
        self.assertEqual(self.plugin.properties['teny.catalog_policy'],'true')

class KidsRefresh(unittest.TestCase):
    def test_policy_refresh_waits_for_modal_close_and_coalesces_without_view_changes(self):
        gate=ArtworkRefresh();state={'plugin':'script.teny.svet','modal':True};calls=[]
        host=types.SimpleNamespace(getInfoLabel=lambda name:state['plugin'] if name=='Container.PluginName' else 'true' if name=='Container.Property(teny.catalog_policy)' else '',getCondVisibility=lambda name:state['modal'] if name=='System.HasModalDialog' else True,executebuiltin=calls.append)
        gate.notify('other','Other.catalog_policy');self.assertFalse(gate.policy_pending)
        gate.notify('script.teny.svet','Other.catalog_policy');gate.notify('script.teny.svet','Other.catalog_policy')
        self.assertFalse(gate.apply(host));state['modal']=False;state['plugin']='other';self.assertFalse(gate.apply(host))
        state['plugin']='script.teny.svet';self.assertTrue(gate.apply(host));self.assertFalse(gate.apply(host))
        self.assertEqual(calls,['Container.Refresh'])

class KidsThumbnailGeneration(unittest.TestCase):
    setUp=thumbnails.LibraryContract.setUp
    tearDown=thumbnails.LibraryContract.tearDown
    item=thumbnails.LibraryContract.item
    def test_policy_change_invalidates_active_old_plan_and_keeps_stored_files(self):
        from teny.service import Actor
        library=self.library;library.configure(collection='kids');library.start([self.item()],'old','old-job')
        old=library.next_task();pending=library.obtain(old,lambda:False)
        calls=[]
        actor=Actor.__new__(Actor);actor.thumbnails=library;actor.thumbnail_steps={};actor.jobs={}
        actor.media=types.SimpleNamespace(xbmc=types.SimpleNamespace(executebuiltin=calls.append))
        def replan():library.start([self.item(cover='/covers/new.jpg')],'new','new-job');return {'scheduled':True}
        with patch.object(actor,'start_thumbnails',side_effect=replan) as start:
            actor.kids_policy_changed('film',{'kids_added':[]},{'kids_added':['new-child']})
            self.assertEqual(start.call_count,1)
        self.assertEqual(calls,['NotifyAll(script.teny.svet,catalog_policy)'])
        self.assertEqual(library.active,'new-job');self.assertFalse(library.state['paused'])
        self.assertFalse(library.accept(old,pending));self.assertEqual(library.state['done'],0)
        task=library.next_task();self.assertTrue(library.accept(task,library.obtain(task,lambda:False)))
        library.finish();self.assertEqual(library.snapshot()['stored'],1)

class KidsRuntime(unittest.TestCase):
    setUp=loading.LoadingContract.setUp
    tearDown=loading.LoadingContract.tearDown
    start=loading.LoadingContract.start
    stop=loading.LoadingContract.stop
    wait=loading.LoadingContract.wait
    job=loading.LoadingContract.job
    def configure(self,kind,**policy):return self.actor.call('catalog.configure',{'kind':kind,'patch':{'policy':policy}})
    def own_film(self,kind='film',ident='history-work',topic='history'):
        path=Path(self.temp)/(ident+'.cbz')
        manifest={'format':'teny-film-1','content_kind':kind,'id':ident,'title':ident,'topics':[topic],'frames':['one.png']}
        with zipfile.ZipFile(path,'w') as archive:
            archive.writestr('film.json',json.dumps(manifest));archive.writestr('one.png',Image.solid(2,2).png_bytes())
        verified=verify_package(str(path));item=dict(verified['metadata'],kind=kind,path=str(path),content_key=verified['content_key'],revision_key=verified['revision_key'])
        self.actor.catalog.bundled.append(item);return item,path
    def include(self,item,value=True):
        return self.actor.call('catalog.kids.set',{'item':{k:item[k] for k in ('content_key','revision_key','catalog_collection') if item.get(k)},'include':value})
    def test_manual_addition_is_independent_of_general_hidden_rubric_and_rpc_metadata_is_not_trusted(self):
        item,_=self.own_film();self.configure('film',kids_topics=[])
        forged=dict(item,edition_id='forged-edition',kind='slides',topics=['adults'])
        result=self.actor.call('catalog.kids.set',{'item':forged,'include':True})
        self.assertEqual(result['kind'],'film');self.assertEqual(result['item_id'],item['content_key'])
        self.configure('film',hidden=['history'])
        self.assertEqual(self.actor.call('catalog.query',{'kind':'film'})['total'],0)
        children=self.actor.call('catalog.query',{'kind':'film','collection':'kids'})['items'];self.assertEqual(len(children),1)
        child=children[0];self.assertTrue(child['kids_included']);self.assertEqual(child['catalog_collection'],'kids')
        self.assertEqual(self.actor.call('catalog.item',{'item':child})['content_key'],item['content_key'])
        with self.assertRaises(TenyError):self.actor.call('catalog.item',{'item':dict(child,catalog_collection='all')})
        self.assertTrue(self.actor.call('copies',{'content_key':item['content_key'],'catalog_collection':'kids'}))
        self.assertEqual(self.actor.call('copies',{'content_key':item['content_key']}),[])
        self.assertTrue(self.actor.call('favorites.toggle',{'content_key':item['content_key'],'catalog_collection':'kids'}))
        self.assertEqual(self.actor.call('catalog.query',{'view':'favorites','collection':'kids'})['total'],1)
        self.assertEqual(self.actor.call('catalog.query',{'view':'favorites'})['total'],0)
        # A settings action can undo exclusion from the still-open child viewer,
        # even though its old child reference no longer belongs to the selection.
        self.include(child,False);self.assertEqual(self.actor.call('catalog.query',{'collection':'kids'})['total'],0)
        self.include(child,True);self.assertEqual(self.actor.call('catalog.query',{'collection':'kids'})['total'],1)
    def test_hidden_child_opens_downloads_reopens_offline_and_deletes_only_saved_copy(self):
        for kind in ('film','slides'):
            item,path=self.own_film(kind,kind+'-history')
            self.configure(kind,kids_topics=['history'],hidden=['history'])
            child=self.actor.call('catalog.query',{'kind':kind,'collection':'kids','q':'history'})['items'][0]
            self.actor.call('open',{'item':child,'resume':False})
            state=self.wait(lambda state:self.actor.prepared and self.actor.session.resources_ready or state.get('error'))
            self.assertIsNone(state.get('error'),state);self.assertEqual(state['current']['catalog_collection'],'kids')
            self.actor.call('command',{'command':'close'})
            saved=self.job(self.actor.call('download',{'item':child})['job_id']);self.assertEqual(saved['state'],'ready',saved)
            self.stop();self.fetch.online=False;before=list(self.fetch.calls);self.start()
            query={'kind':kind,'view':'downloaded','collection':'kids'};result=self.actor.call('catalog.query',query)
            self.assertEqual(result['total'],1);child=result['items'][0]
            self.actor.call('open',{'item':child,'resume':False})
            state=self.wait(lambda state:self.actor.prepared and self.actor.session.resources_ready or state.get('error'))
            self.assertIsNone(state.get('error'),state);self.assertEqual(self.fetch.calls,before)
            self.actor.call('command',{'command':'close'});self.include(child,False)
            self.assertEqual(self.actor.call('catalog.query',query)['total'],0);self.assertTrue(path.is_file())
            # Selection changes preserve the saved copy, metadata and source.
            self.configure(kind,hidden=[])
            self.assertIn(saved['copy_id'],[copy['copy_id'] for copy in self.actor.call('copies',{'content_key':item['content_key']}) if copy.get('copy_id')])
            self.include(item,True)
            child=self.actor.call('catalog.query',query)['items'][0]
            result=self.actor.call('storage.delete',{'content_key':child['content_key'],'copy_id':child['copy_id'],'catalog_collection':'kids'})
            for ident in result.get('jobs',[]) or ([result['job_id']] if result.get('job_id') else []):self.assertEqual(self.job(ident)['state'],'ready')
            self.assertTrue(path.is_file())
    def test_pin_adults_and_wrong_reference_cannot_silently_change_children(self):
        child,_=self.own_film();adult,_=self.own_film(ident='adult',topic='adults')
        self.actor.call('settings.set',{'key':'adult_access','value':True})
        for item in (adult,dict(child,content_key='missing')):
            with self.assertRaises(TenyError):self.include(item)
        self.actor.call('pin.set',{'pin':'1234'});self.actor.call('settings.close')
        with self.assertRaises(TenyError):self.include(child)
        self.assertNotIn('kids_added',self.actor.call('catalog.settings',{'kind':'film'})['policy'])
        self.actor.call('pin.verify',{'pin':'1234'});self.include(child);self.actor.call('settings.close')
        with self.assertRaises(TenyError):self.include(child,False)
        self.assertIn(child['content_key'],self.actor.call('catalog.settings',{'kind':'film'})['policy']['kids_added'])
    def test_video_preparation_keeps_the_film_child_policy(self):
        from teny.identity import archive_key,archive_revision
        path=Path(self.temp)/'video.mp4';path.write_bytes(b'\x00\x00\x00\x18ftyp'+b'fixture'*100)
        url='https://video.test/history.mp4';self.fetch.files[url]=str(path)
        item={'kind':'film','id':'history-video','catalogued':True,'edition_id':'history-video','copy_key':'test:video','sequence_id':'video-sequence','frame_count':1,'title':'History video','topics':['history'],'playback':{'video':url}}
        item['content_key']=archive_key('teny','film',item['edition_id'],item['copy_key']);item['revision_key']=archive_revision(item)
        self.actor.catalog.bundled=[item];self.configure('film',kids_topics=['history'],hidden=['history'])
        child=self.actor.call('catalog.query',{'kind':'film','collection':'kids'})['items'][0]
        with patch.object(self.actor,'register_source',wraps=self.actor.register_source) as register:
            self.actor.call('open',{'item':child,'resume':False})
            state=self.wait(lambda state:register.called or state.get('error'))
            self.assertTrue(register.called,state);self.assertEqual(register.call_args.args[0].kind,'video')
            self.assertNotEqual((state.get('error') or {}).get('code'),'policy.denied')
    def test_enabled_kids_thumbnails_replan_on_membership_change_and_respect_manual_pause(self):
        item,_=self.own_film();item.update(cover='/covers/history.png',cover_stamp='r1')
        image=Path(self.temp)/'cover.png';Image.solid(8,6).save(str(image));self.fetch.files['https://site.test/covers/history.png?v=r1']=str(image)
        self.actor.network_config['online']=True;self.actor.startup_check=False
        self.configure('film',kids_topics=[],hidden=['history'])
        self.actor.call('thumbnails.configure',{'collection':'kids'})
        initial=self.actor.call('thumbnails.start');self.assertEqual(self.job(initial['job_id'])['total'],0)
        # A manual addition must update the enabled plan without a second Start.
        self.configure('film',hidden=[]);self.include(item);self.configure('film',hidden=['history'])
        self.wait(lambda state:self.actor.call('thumbnails.state')['stored']==1)
        state=self.actor.call('thumbnails.state');self.assertEqual(state['stored'],1)
        self.actor.call('thumbnails.pause');before=list(self.fetch.calls)
        self.include(dict(item,catalog_collection='kids'),False)
        state=self.actor.call('thumbnails.state');self.assertTrue(state['paused']);self.assertEqual(self.fetch.calls,before)

if __name__=='__main__':unittest.main()
