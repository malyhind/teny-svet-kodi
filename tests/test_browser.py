import importlib.util,json,os,sys,types,unittest
from unittest.mock import patch
import test_ui as fixtures

plugin=types.ModuleType('xbmcplugin')
with patch.dict(sys.modules,{'teny.app':fixtures.module,'xbmc':fixtures.module.xbmc,'xbmcgui':fixtures.module.xbmcgui,'xbmcplugin':plugin}):
    spec=importlib.util.spec_from_file_location('teny.browser',os.path.join(fixtures.ROOT,'addons/script.module.teny.codecs/lib/teny/browser.py'))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)

class Plugin(object):
    SORT_METHOD_NONE=0
    SORT_METHOD_UNSORTED=40
    def __init__(self):self.rows=[];self.calls=[];self.properties={}
    def setProperty(self,handle,key,value):self.properties[key]=value
    def setPluginCategory(self,*args):self.category=args[1]
    def setContent(self,*args):self.content=args[1]
    def addSortMethod(self,*args):self.sort=args[1]
    def addDirectoryItems(self,handle,rows,**kwargs):self.rows=rows
    def endOfDirectory(self,*args,**kwargs):self.calls.append((args,kwargs))

class NativeBrowserContract(unittest.TestCase):
    def test_continuation_uses_translated_title_before_section_prefix(self):
        self.ui.tr=fixtures.module.Localizer('en')
        metadata={'id':'giraffe','kind':'figure','title':'Source title','titles':{'en':'Giraffe'},'language':'ru'}
        self.responses['history']=[{'kind':'figure','content_key':'work','revision_key':'revision','copy_id':'copy','metadata_json':json.dumps(metadata)}]
        self.browser('list',{'view':'continue'}).run()
        label=self.plugin.rows[0][1].values['label']
        self.assertIn('Hand shadows: Giraffe',label);self.assertNotIn('Source title',label)

    def test_with_sound_category_is_exclusive_and_clears_the_previous_category_filters(self):
        query={'kind':'film','collection':'kids','topic':'fairy-tales','q':'test','source':'su','offset':60}
        self.browser('section',query).run();labels=[r[1].values['label'] for r in self.plugin.rows];self.assertIn(self.ui.tr('with_sound'),labels)
        self.assertEqual(labels[1],self.ui.tr('with_sound'));self.assertLess(labels.index(self.ui.tr('with_sound')),labels.index(self.ui.tr('filters')))
        self.assertTrue(self.plugin.rows[1][2]);self.assertEqual(self.plugin.rows[1][1].values['teny.row_role'],'navigation')
        self.assertTrue(self.plugin.rows[1][1].art['thumb'].endswith('/navigation/pictures/common/sound.png'))
        self.assertNotEqual(self.plugin.rows[1][1].art['thumb'],self.ui.section_art('film'))
        sound_query=json.loads(module.parameters(self.plugin.rows[1][0].split('?',1)[1])['query']);self.assertEqual(sound_query,{'kind':'film','with_sound':True})
        self.action('with_sound',query);expected={'kind':'film','with_sound':True};self.assertEqual(self.updated_query(),expected)
        self.action('with_sound',expected);expected.pop('with_sound');self.assertEqual(self.updated_query(),expected)
        self.browser('list',dict(expected,with_sound=True)).run();self.assertTrue(self.client.sync_calls[-1][1]['with_sound'])
        for invalid in (1,'yes',None):
            with self.assertRaises(Exception):module.checked_query({'kind':'film','with_sound':invalid})
        self.action('open',dict(expected,with_sound=True),item=json.dumps({'kind':'film','content_key':'work','revision_key':'v','copy_id':'copy'}))
        self.assertTrue(next(params for method,params,callback in reversed(self.client.calls) if method=='open')['prefer_audio'])
    def setUp(self):
        self.client=fixtures.Client();self.ui=module.Commands(self.client,fixtures.Addon(),object());self.ui.prepare=lambda:None
        self.ui.start=lambda native,operation:operation();self.plugin=Plugin();self.builtins=[]
        patcher=patch.object(module.xbmc,'executebuiltin',side_effect=self.builtins.append,create=True);patcher.start();self.addCleanup(patcher.stop)
        patcher=patch.object(module.xbmc,'getInfoLabel',return_value='',create=True);patcher.start();self.addCleanup(patcher.stop)
        self.home=fixtures.Window()
        patcher=patch.object(module.xbmcgui,'Window',return_value=self.home,create=True);patcher.start();self.addCleanup(patcher.stop)
        fixtures.Dialog.answers=[];fixtures.Dialog.messages=[];fixtures.Dialog.options=[]
        self.responses={'history':[],'news.list':{'items':[],'scope_id':'public','unread':[]},'catalog.query':{'items':[],'total':0},'catalog.enter':{'entry_query':{}}}
        def sync(method,params=None,**kwargs):self.client.sync_calls.append((method,params or {}));return self.responses[method]
        self.client.sync=sync
    def browser(self,route='root',query=None,**params):
        return module.Browser(1,dict(params,route=route,query=json.dumps(query or {})),self.ui,self.plugin)
    def action(self,route,query=None,**params):
        return module.Browser(-1,dict(params,route=route,query=json.dumps(query or {})),self.ui,self.plugin).run()
    def updated_query(self):
        value=self.builtins[-1];url=value[len('Container.Update('):].removesuffix(',replace)').removesuffix(')')
        return json.loads(module.parameters(url.split('?',1)[1])['query'])
    def test_root_contains_navigation_not_works_or_service_commands(self):
        self.browser().run();labels=[row[1].values['label'] for row in self.plugin.rows]
        for key in ['film','slides','theatre','hands','continue','favorites','downloaded','files','search']:self.assertIn(self.ui.tr(key),labels)
        for key in ['tools','settings','updates','jobs','exit_addon']:self.assertNotIn(self.ui.tr(key),labels)
        self.assertTrue(all(row[1].values['teny.row_role']!='work' for row in self.plugin.rows))
        self.assertTrue(all(row[2] for row in self.plugin.rows[:4]));self.assertEqual(self.plugin.content,'files');self.assertFalse(self.plugin.calls[-1][1]['cacheToDisc'])
        self.assertIsNone(getattr(self.ui,'window',None));self.assertFalse(self.builtins)
    def test_native_view_preserves_backend_page_order_instead_of_resorting_each_page(self):
        self.responses['catalog.query']={'items':[{'title':v,'kind':'film','content_key':v} for v in ['B','A']],'total':62}
        self.browser('list',{'kind':'film','sort':'year_desc'}).run()
        self.assertEqual(self.plugin.sort,self.plugin.SORT_METHOD_UNSORTED)
        self.assertEqual([r[1].values['teny.content_key'] for r in self.plugin.rows[:2]],['B','A'])
        self.assertEqual(module.parameters(self.plugin.rows[-1][0].split('?',1)[1])['route'],'page')
    def test_work_art_uses_only_owned_loopback_and_neutral_title_year(self):
        owned='http://127.0.0.1:19231/teny-svet-covers/namespace/capability/key'
        self.responses['catalog.query']={'items':[
            {'title':'Known','kind':'film','content_key':'one','year':1964,'artwork':{'key':'key','url':owned}},
            {'title':'Unknown','kind':'slides','content_key':'two','thumb':'https://archive.test/private','artwork':{'key':'bad','url':'https://archive.test/private'}}],'total':2}
        self.browser('list',{'kind':'film'}).run();one,two=[row[1] for row in self.plugin.rows]
        self.assertEqual(one.art['thumb'],owned);self.assertEqual(one.values['label'],'Known · 1964')
        self.assertEqual(two.art['thumb'],'DefaultVideo.png');self.assertEqual(two.values['label'],'Unknown · '+self.ui.tr('unknown_year'))
        self.assertEqual(json.loads(self.plugin.properties['teny.cover_keys']),['key'])
        self.assertTrue(self.client.sync_calls[-1][1]['artwork'])
    def test_resume_url_contains_only_exact_identity_without_manifest_or_credentials(self):
        metadata={'title':'Story','path':'/private/source','source':'https://user:secret@example.test/private','manifest':{'secret':'value'}}
        self.responses['history']=[{'kind':'film','content_key':'work','revision_key':'revision','copy_id':'copy','metadata_json':json.dumps(metadata)}]
        self.browser('list',{'view':'continue'}).run();url,entry,folder=self.plugin.rows[0]
        self.assertEqual(entry.info[1]['title'],entry.values['label'])
        ref=json.loads(module.parameters(url.split('?',1)[1])['item'])
        self.assertEqual(ref,{'kind':'film','content_key':'work','revision_key':'revision','copy_id':'copy','resume':True,'catalogued':True})
        for secret in ['private','secret','manifest','example']:self.assertNotIn(secret,url)
    def test_kids_entry_menu_names_context_and_keeps_commands_outside_work_listing(self):
        self.responses['catalog.enter']={'entry_query':{'collection':'kids','topic':'fairy-tales'}}
        self.responses['catalog.query']={'items':[{'title':'A','kind':'film','content_key':'work','revision_key':'v1'}],'total':1}
        self.browser('section',{'kind':'film'},entry='1').run()
        self.assertEqual(self.plugin.category,'Диафильмы → Детские → Сказки')
        self.assertEqual(self.client.sync_calls[-1],('catalog.enter',{'kind':'film'}))
        self.assertTrue(all(row[1].values['teny.row_role']!='work' for row in self.plugin.rows))
        listing=json.loads(module.parameters(self.plugin.rows[0][0].split('?',1)[1])['query'])
        self.assertEqual(listing,{'kind':'film','collection':'kids','topic':'fairy-tales'})
        labels=[row[1].values['label'] for row in self.plugin.rows]
        for key in ['all_works','topic','filters','initial']:self.assertIn(self.ui.tr(key),labels)
        self.browser('list',listing).run()
        self.assertEqual(len(self.plugin.rows),1)
        row=self.plugin.rows[-1];self.assertFalse(row[2]);self.assertEqual(row[1].values['IsPlayable'],'false');self.assertTrue(row[1].context)
        self.assertIsNone(getattr(self.ui,'window',None))
    def test_alphabet_cancel_and_selection_use_native_dialog_without_dropping_context(self):
        query={'kind':'slides','collection':'kids','topic':'poetry','offset':60}
        fixtures.Dialog.answers=[-1];self.action('alphabet',query);self.assertFalse(self.builtins)
        fixtures.Dialog.answers=[module.ALPHABET.index('Б')];self.action('alphabet',query)
        self.assertEqual(self.updated_query(),{'kind':'slides','collection':'kids','topic':'poetry','initial':'Б'})
        self.assertIn('route=list',self.builtins[-1])
    def test_hands_tabs_remain_lateral_and_keep_the_same_collection_filters(self):
        self.action('hand_tab',{'kind':'hands','hand_type':'show','topic':'nature','initial':'А','collection':'kids','offset':60},tab='figure')
        self.assertEqual(self.updated_query(),{'kind':'figure','topic':'nature','initial':'А','collection':'kids'})
        self.assertTrue(self.builtins[-1].endswith(',replace)'));self.assertFalse(self.client.sync_calls)
    def test_item_actions_use_the_supplied_identity_without_querying_or_reselecting_the_catalogue(self):
        item={'kind':'film','content_key':'work','revision_key':'v1','copy_id':'copy','title':'Selected'}
        self.responses['catalog.item']=item;fixtures.Dialog.answers=[3]
        self.action('item_actions',{'kind':'film'},item=json.dumps(module.reference(item)))
        self.assertEqual(self.client.calls[-1][:2],('download',{'item':item}))
        self.assertEqual([call[0] for call in self.client.sync_calls],['catalog.item'])
    def test_direct_context_download_uses_the_selected_copy_from_any_page(self):
        query={'kind':'slides','collection':'kids','initial':'Б','offset':60}
        item={'title':'Later page','kind':'slides','content_key':'work-61','revision_key':'v2','copy_id':'second'}
        self.responses['catalog.item']=item
        self.action('item_command',query,command='download',item=json.dumps(module.reference(item)))
        self.assertEqual(self.client.calls[-1][:2],('download',{'item':item}))
        self.assertEqual([call[0] for call in self.client.sync_calls],['catalog.item'])
        self.assertEqual(self.ui.query,query)
    def test_saved_views_open_results_directly_and_no_system_commands_appear_in_empty_content(self):
        self.browser().run()
        for row in self.plugin.rows:
            params=module.parameters(row[0].split('?',1)[1]);query=json.loads(params.get('query','{}'))
            if query.get('view') in ('continue','favorites','downloaded'):self.assertEqual(params['route'],'list')
        self.browser('list',{'view':'downloaded'}).run();self.assertEqual(self.plugin.rows,[])
        self.browser('list',{'kind':'theatre'}).run();self.assertEqual(self.plugin.rows,[])
        self.assertEqual(self.plugin.content,'videos');self.assertIn(self.ui.tr('no_materials'),self.plugin.category)
    def test_hands_navigation_is_separate_and_all_three_branches_keep_filters(self):
        query={'kind':'hands','collection':'kids','topic':'nature','initial':'А'}
        self.browser('section',query).run()
        for row,kind,hand_type in zip(self.plugin.rows[:3],['hands','figure','hands'],['show',None,'lesson']):
            params=module.parameters(row[0].split('?',1)[1]);current=json.loads(params['query'])
            self.assertTrue(row[2]);self.assertEqual(params['route'],'list')
            self.assertEqual(current,dict(query,kind=kind,**({'hand_type':hand_type} if hand_type else {})))
        self.responses['catalog.query']={'items':[{'title':'A','kind':'hands','content_key':'w'}],'total':1}
        self.browser('list',query).run();self.assertEqual([row[1].values['teny.row_role'] for row in self.plugin.rows],['work'])
    def test_news_do_not_mix_with_root_navigation_and_keep_scoped_article_urls(self):
        self.responses['news.list']={'items':[{'id':'one','title':'Article','summary':'Text'}],'scope_id':'public','unread':['one']}
        self.browser().run();self.assertFalse(any(row[1].values['teny.row_role']=='article' for row in self.plugin.rows))
        self.browser('news_page').run();row=self.plugin.rows[0];params=module.parameters(row[0].split('?',1)[1])
        self.assertEqual(row[1].values['teny.row_role'],'article');self.assertEqual(params['route'],'news_item');self.assertEqual(params['news_id'],'one')
        self.assertEqual(params['scope_key'],module.identity_key('feed-scope','public'))
    def test_news_home_list_and_article_pass_effective_language_to_cached_actor(self):
        import shutil,tempfile
        from teny.database import Database
        from teny.news import News,localized
        from teny.service import Actor
        from test_news_multilingual import multilingual_feed
        folder=tempfile.mkdtemp(prefix='teny-news-browser-')
        db=Database(os.path.join(folder,'db.sqlite'),os.path.join(fixtures.ROOT,'docs/spec/contracts/profile-schema.sql'))
        self.addCleanup(shutil.rmtree,folder);self.addCleanup(db.close)
        calls=[];feed=multilingual_feed()
        def network(method,params):calls.append(method);return {'status':200,'value':feed,'headers':{}}
        news=News(db,network);news.refresh();calls=[];actor=Actor.__new__(Actor);actor.news=news
        previous=self.client.sync
        self.client.sync=lambda method,params=None,**kwargs:actor.dispatch(method,params or {}) if method.startswith('news.') else previous(method,params,**kwargs)
        opened=[];self.ui.show_news=opened.append
        for language in ('ru','en','es','fr','de'):
            self.ui.tr=fixtures.module.Localizer(language);expected=localized(feed['items'][0],language)
            self.browser().run();row=next(r for r in self.plugin.rows if module.parameters(r[0].split('?',1)[1]).get('route')=='news_page')
            self.assertEqual(row[1].info[1]['plot'],expected['title'])
            self.browser('news_page').run();article=self.plugin.rows[0]
            self.assertTrue(article[1].values['label'].endswith(expected['title']))
            self.assertEqual(article[1].info[1]['plot'],expected['summary'])
            params=module.parameters(article[0].split('?',1)[1])
            self.action('news_item',news_id=params['news_id'],scope_key=params['scope_key'])
            self.assertEqual(opened[-1]['title'],expected['title']);self.assertEqual(opened[-1]['id'],'one')
        self.assertFalse(calls);self.assertEqual([item['id'] for item in news.unread()],['one'])
    def test_hiding_news_only_removes_home_entry_and_keeps_reader_in_native_settings(self):
        self.ui.settings['news_on_home']=False
        self.responses['news.list']={'items':[{'id':'one','title':'Article'}],'scope_id':'public','unread':['one']}
        self.browser().run();self.assertFalse(any(module.parameters(row[0].split('?',1)[1]).get('route')=='news_page' for row in self.plugin.rows))
        from teny.settings_schema import CATEGORIES
        self.assertIn(('action','news'),dict(CATEGORIES)['news'])
    def test_home_update_has_actual_version_and_correct_preparation_state(self):
        self.ui.settings['update_on_home']=True
        state={'available':{'available':True},'release':'1.2.3','ready':False};self.responses['updates.state']=state
        for ready,activity in [(False,None),(False,'prepare'),(True,None)]:
            state.update(ready=ready,activity=activity);self.browser().run();label=self.plugin.rows[0][1].values['label']
            self.assertIn('1.2.3',label);self.assertIn(self.ui.tr('update_prepared' if ready else 'update_available'),label)
            self.assertEqual(self.ui.tr('preparing') in label,activity=='prepare')
        self.ui.settings['update_on_home']=False;self.browser().run()
        self.assertFalse(any(module.parameters(row[0].split('?',1)[1]).get('route')=='updates' for row in self.plugin.rows))
    def test_direct_topic_menu_uses_the_current_section_policy_and_keeps_other_filters(self):
        query={'kind':'slides','collection':'kids','author':'Author','offset':60}
        self.responses['catalog.topics']={'topics':['nature','poetry']};fixtures.Dialog.answers=[2]
        self.action('topic',query)
        self.assertIn(('catalog.topics',{'kind':'slides','collection':'kids'}),self.client.sync_calls)
        self.assertEqual(self.updated_query(),{'kind':'slides','collection':'kids','author':'Author','topic':'poetry'})
        self.assertIn('route=list',self.builtins[-1])
    def test_cancelled_topic_selection_keeps_menu_query_and_does_not_reload(self):
        query={'kind':'theatre','collection':'kids','topic':'fairy-tales','offset':60}
        self.responses['catalog.topics']={'topics':['fairy-tales']};fixtures.Dialog.answers=[-1]
        self.action('topic',query);self.assertEqual(self.ui.query,query);self.assertFalse(self.builtins)
    def test_search_uses_the_current_scope_preserves_filters_and_opens_results(self):
        self.ui.keyboard_text=lambda *args:'ёжик'
        self.action('search',{'kind':'film','topic':'poetry','collection':'kids','offset':60})
        self.assertEqual(self.updated_query(),{'kind':'film','topic':'poetry','collection':'kids','q':'ёжик'})
        self.assertIn('route=list',self.builtins[-1]);self.assertFalse(fixtures.Dialog.messages)
        self.builtins[:]=[];self.ui.keyboard_text=lambda *args:None
        self.action('search',{'kind':'film'});self.assertFalse(self.builtins)
    def test_invalid_queries_and_duplicate_encoded_parameters_are_rejected(self):
        for query in [{'kind':'unknown'},{'offset':-1},{'offset':True},{'path':'/private'},{'sound_types':'archive'}]:
            with self.assertRaises(Exception):module.checked_query(query)
        with self.assertRaises(Exception):module.parameters('route=root&%72oute=list')
    def test_query_changes_do_not_create_a_phantom_parent_directory(self):
        for query in [{'kind':'film','collection':'kids'},{'kind':'figure','initial':'Б'},{'q':'сказки'}]:
            self.assertEqual(module.location('list',query).split('?',1)[0],module.BASE)
    def test_exit_uses_standard_back_and_never_quits_kodi(self):
        self.action('exit');self.assertEqual(self.builtins,['Action(Back)'])
    def test_return_from_viewer_keeps_the_native_container_without_refresh(self):
        opened=[];self.ui.open_item=opened.append;self.ui.open_file=lambda:opened.append('file')
        with patch.object(module.xbmc,'getInfoLabel',return_value=module.ADDON):
            self.action('open',item=json.dumps({'content_key':'work','revision_key':'v1','kind':'film'}))
            self.action('files')
        self.assertEqual(opened,[{'content_key':'work','revision_key':'v1','kind':'film','catalogued':True,'resume':None},'file'])
        self.assertFalse(self.builtins)
    def test_viewer_notice_change_refreshes_the_existing_catalogue_only_on_return(self):
        query={'kind':'figure','topic':'animals','offset':60}
        self.ui.open_item=lambda item:setattr(self.ui,'catalogue_notice_changed',True)
        with patch.object(module.xbmc,'getInfoLabel',return_value=module.ADDON):self.action('open',query,item=json.dumps({'content_key':'work'}))
        self.assertEqual(self.builtins,['Container.Refresh']);self.assertEqual(self.ui.query,query)
    def test_changed_UI_language_refreshes_the_same_native_query_only_on_return(self):
        from teny.localization import Localizer
        query={'kind':'theatre','topic':'poetry','offset':60}
        self.ui.show_settings=lambda:setattr(self.ui,'tr',Localizer('en',native=False))
        with patch.object(module.xbmc,'getInfoLabel',return_value=module.ADDON):self.action('settings',query)
        self.assertEqual(self.builtins,['Container.Refresh']);self.assertEqual(self.ui.query,query)
        self.builtins[:]=[]
        with patch.object(module.xbmc,'getInfoLabel',return_value=module.ADDON):self.action('settings',query)
        self.assertFalse(self.builtins)
    def test_folder_art_and_collection_description_use_standard_listitem_fields(self):
        browser=self.browser('series',{'kind':'theatre'})
        self.responses['catalog.collections']={'items':[{'id':'krylov-fables','namespace':'teny','title':'Fables','ready':0,'available':3,'declared':3,'conflict':False,'image_path':'/approved/r2.webp','description':'Three shadow plays'}]}
        browser.run();entry=self.plugin.rows[0][1]
        self.assertEqual(entry.art['thumb'],'/approved/r2.webp');self.assertIn('Three shadow plays',entry.info[1]['plot'])
        self.assertEqual(entry.values['teny.row_role'],'navigation');self.assertTrue(self.plugin.rows[0][2])
    def test_modern_video_metadata_uses_public_tag_setters_with_legacy_fallback_kept(self):
        seen=[];tag=types.SimpleNamespace(setTitle=lambda v:seen.append(('title',v)),setPlot=lambda v:seen.append(('plot',v)),setYear=lambda v:seen.append(('year',v)))
        entry=types.SimpleNamespace(getVideoInfoTag=lambda:tag)
        module.video_info(entry,{'title':'Текст','plot':'Описание','year':1961})
        self.assertEqual(seen,[('title','Текст'),('plot','Описание'),('year',1961)])
        old=fixtures.ListItem();module.video_info(old,{'title':'Old','plot':''});self.assertEqual(old.info,('video',{'title':'Old','plot':''}))

    def test_work_information_uses_native_plot_in_all_sections_without_extra_requests(self):
        for kind in ['film','slides','theatre','hands']:
            self.plugin=Plugin();self.client.sync_calls=[]
            self.responses['catalog.query']={'items':[{'title':'Story','kind':kind,'content_key':'work','year':1964,'author':'Author','description':'Summary','offline_complete':True}],'total':1}
            self.browser('list',{'kind':kind}).run();entry=self.plugin.rows[0][1]
            self.assertEqual(entry.info[1]['title'],'Story · 1964');self.assertEqual(entry.info[1]['year'],1964)
            for value in ['Автор: Author','Summary',self.ui.tr('card_offline_complete')]:self.assertIn(value,entry.info[1]['plot'])
            self.assertEqual([method for method,params in self.client.sync_calls],['catalog.query']);self.assertFalse(self.builtins)

if __name__=='__main__':unittest.main()
