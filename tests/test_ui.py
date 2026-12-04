# -*- coding: utf-8 -*-
"""Input/route traces against the real App, with a small documented Kodi API fake.

This verifies state and command ownership, not native rendering or audio output.
"""
from __future__ import absolute_import,division,unicode_literals
import importlib.util
import os
import sys
import types
import unittest
import xml.etree.ElementTree as ET
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0,os.path.join(ROOT,'addons/script.module.teny.codecs/lib'))
sys.path.insert(0,os.path.join(ROOT,'tools'))
from build import light_skin

class Control(object):
    def __init__(self,*args,**kwargs):self.items=[];self.position=0;self.visible=True;self.enabled=True;self.label='';self.text_writes=0
    def reset(self):self.items=[]
    def addItems(self,items):self.items.extend(items)
    def getSelectedPosition(self):return self.position
    def selectItem(self,position):self.position=position
    def setLabel(self,value):self.label=value
    def setPercent(self,value):self.percent=value
    def setText(self,value):self.label=value;self.text_writes+=1
    def setVisible(self,value):self.visible=value
    def setEnabled(self,value):self.enabled=value
    def setPosition(self,x,y):self.geometry=(x,y)
    def setHeight(self,value):self.height=value

class Window(object):
    events=[]
    def __init__(self,*args,**kwargs):self.controls={};self.focus=200;self.closed=False;self.fail_add=False;self.properties={}
    def setProperty(self,key,value):self.properties[key]=value
    def getProperty(self,key):return self.properties.get(key,'')
    def getControl(self,ident):return self.controls.setdefault(ident,Control())
    def setFocusId(self,ident):self.focus=ident
    def getFocusId(self):return self.focus
    def show(self):self.closed=False
    def close(self):self.closed=True;self.events.append('window.close')
    def addControl(self,control):
        if self.fail_add:raise RuntimeError('fixture: texture allocation failed')
        self.controls[id(control)]=control
    def removeControl(self,control):self.controls.pop(id(control),None)

class ListItem(object):
    def __init__(self,**kwargs):self.values=kwargs
    def setArt(self,art):self.art=art
    def setProperty(self,key,value):self.values[key]=value
    def getProperty(self,key):return self.values.get(key,'')
    def setInfo(self,kind,value):self.info=(kind,value)
    def addContextMenuItems(self,value):self.context=value

class Dialog(object):
    answers=[];messages=[];options=[];rows=[]
    def select(self,title,labels,**kwargs):
        self.rows.append(labels)
        self.messages.append((title,[row.values.get('label','') if isinstance(row,ListItem) else row for row in labels]))
        self.options.append(kwargs);return self.answers.pop(0) if self.answers else -1
    def contextmenu(self,labels):return self.select('',labels)
    def ok(self,*args):self.messages.append(args)
    def notification(self,*args,**kwargs):self.messages.append(args)
    def textviewer(self,*args):self.messages.append(args)

class Keyboard(object):
    confirmed=True;value='сказки'
    def __init__(self,*args):pass
    def doModal(self):pass
    def isConfirmed(self):return self.confirmed
    def getText(self):return self.value

names=('xbmc','xbmcaddon','xbmcgui','xbmcvfs');previous={n:sys.modules.get(n) for n in names}
try:
    for name in names:sys.modules[name]=types.ModuleType(name)
    gui=sys.modules['xbmcgui'];gui.WindowXML=Window;gui.WindowXMLDialog=Window;gui.ControlImage=Control;gui.ListItem=ListItem;gui.Dialog=Dialog
    sys.modules['xbmc'].Keyboard=Keyboard
    spec=importlib.util.spec_from_file_location('teny.app',os.path.join(ROOT,'addons/script.module.teny.codecs/lib/teny/app.py'))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
finally:
    for name,value in previous.items():
        if value is None:sys.modules.pop(name,None)
        else:sys.modules[name]=value
module.translate_path=lambda value:value
from teny.navigation import Navigation,item_token,action_token

class Client(object):
    def __init__(self):self.calls=[];self.sync_calls=[]
    def submit(self,method,params=None,callback=None):self.calls.append((method,params or {},callback))
    def sync(self,method,params=None,**kwargs):
        self.sync_calls.append((method,params or {}));Window.events.append(method)
        return {} if method!='full_text' else 'Text'
    def answer(self,method,value=None,error=None,occurrence=-1):
        callbacks=[c for c in self.calls if c[0]==method and c[2]]
        callbacks[occurrence][2](value,error)
    def close(self):Window.events.append('client.close')

class Addon(object):
    def __init__(self):self.native_values={};self.native_opens=0
    def getSetting(self,key):return self.native_values.get(key,'')
    def setSetting(self,key,value):self.native_values[key]=value
    def openSettings(self):self.native_opens+=1
    def getAddonInfo(self,key):return os.path.join(ROOT,'addons/script.teny.svet') if key=='path' else '/unused-profile'

class UserInterfaceContract(unittest.TestCase):
    def setUp(self):
        from unittest.mock import patch
        publishing=patch.object(module.ui_launch,'publish',return_value=True);publishing.start();self.addCleanup(publishing.stop)
        self.client=Client();self.app=module.App(self.client,Addon(),object());self.app.window=Window()
        Dialog.answers=[];Dialog.messages=[];Dialog.options=[];Window.events=[];Keyboard.confirmed=True
    def stage(self,session='current'):
        self.app.scene=Window();self.app.overlay=Window();self.app.active_session=session;self.app.state={'session_id':session}
    def test_exit_during_preparation_closes_frontend_even_before_scene_exists(self):
        a=self.app;a.open_item({'path':'/first','content_key':'first'});a.request_exit();a.close_ui()
        self.assertIsNone(a.scene);self.assertEqual(self.client.sync_calls[-1],('frontend.close',{'frontend_id':a.frontend_id}))
        self.assertEqual(Window.events[-1],'client.close')
    def test_addon_exit_closes_owned_session_and_windows_without_quitting_kodi(self):
        from unittest.mock import patch
        a=self.app;self.stage();a.request_exit()
        with patch.object(module.xbmc,'executebuiltin',side_effect=lambda name:Window.events.append(name),create=True):a.close_ui()
        self.assertEqual(Window.events[0],'frontend.close');self.assertEqual(Window.events[-1],'client.close');self.assertNotIn('Quit',Window.events)
    def test_library_and_viewer_menus_leave_exit_to_standard_back(self):
        a=self.app;self.stage();a.state={'kind':'video','unit_count':0};Dialog.answers=[-1];a.more_dialog()
        self.assertTrue(a.running);self.assertEqual(Dialog.messages[-1][1],[a.tr('info')])
    def test_viewer_material_actions_are_direct_and_do_not_repeat_copy_or_info(self):
        a=self.app;self.stage();a.state={'kind':'theatre','unit_count':2,'current':{'kind':'theatre','content_key':'work','ownership':'managed-saved'}}
        Dialog.answers=[-1];a.more_dialog();labels=Dialog.messages[-1][1]
        for key in ('favorite','download','delete','copies','info'):self.assertEqual(labels.count(a.tr(key)),1)
        for key in ('card_actions','exit_addon','voice','settings'):self.assertNotIn(a.tr(key),labels)
    def test_download_queue_remains_accessible_in_native_storage_without_a_new_pin_gate(self):
        a=self.app;opened=[];a.authorize_settings=lambda:(_ for _ in ()).throw(AssertionError('Queue must retain its prior access policy'))
        a.show_jobs=lambda:opened.append('jobs');a.native_setting_action('jobs');self.assertEqual(opened,['jobs'])
        from teny.settings_schema import CATEGORIES
        self.assertIn(('action','jobs'),dict(CATEGORIES)['storage'])
    def test_collection_cancel_or_reselect_keeps_native_query_and_epoch(self):
        from test_browser import module as native
        Commands=native.Commands
        from unittest.mock import patch
        a=Commands(self.client,Addon(),object());a.nav.enter('library','slides',{'kind':'slides','collection':'kids','offset':60,'topic':'poetry'})
        before=a.nav.snapshot();epoch=a.nav.epoch
        with patch.object(module.xbmc,'executebuiltin',create=True) as update:
            for choice in [-1,1]:
                Dialog.answers=[choice];a.choose_collection()
                self.assertEqual(a.nav.snapshot(),before);self.assertEqual(a.nav.epoch,epoch)
            update.assert_not_called();Dialog.answers=[0];a.choose_collection();update.assert_called_once()
        self.assertEqual(a.query,{'kind':'slides'})
    def test_global_kids_topic_filter_uses_read_only_context_not_invalid_kind_settings(self):
        from test_browser import module as native
        Commands=native.Commands
        a=Commands(self.client,Addon(),object());a.nav.enter('search',query={'collection':'kids','q':'сказки'})
        def sync(method,params=None,**kwargs):
            self.client.sync_calls.append((method,params));self.assertEqual(method,'catalog.topics')
            return {'topics':['fairy-tales','poetry']}
        self.client.sync=sync;Dialog.answers=[1,2]
        with unittest.mock.patch.object(module.xbmc,'executebuiltin',create=True):a.filter_dialog()
        self.assertEqual(self.client.sync_calls,[('catalog.topics',{'kind':None,'collection':'kids'})])
        self.assertEqual(a.query,{'collection':'kids','q':'сказки','topic':'poetry'})
        self.assertEqual(Dialog.messages[-1][1][0],a.tr('all_kids_topics'))
    def test_embedded_apple_input_uses_remote_gui_instead_of_touch_factory(self):
        from unittest.mock import patch
        for platform in ['System.Platform.IOS','System.Platform.TVOS']:
            a=self.app;a.settings['remote_keyboard_layout']='ru';calls=[]
            adapter=types.ModuleType('teny.remote_keyboard');adapter.prompt=lambda *args:calls.append(args) or 'entered'
            with patch.dict(sys.modules,{'teny.remote_keyboard':adapter}),patch.object(module.xbmc,'getCondVisibility',side_effect=lambda name:name==platform,create=True):
                self.assertEqual(a.keyboard_text('password','saved',True),'entered')
            self.assertEqual(calls[0],(a.path,a.tr('password'),'saved',True,a.tr,'ru'))
    def test_proxy_cancelled_password_does_not_replace_existing_network_settings(self):
        from unittest.mock import patch
        a=self.app;Dialog.answers=[1]
        with patch.object(a,'keyboard_text',side_effect=['proxy.example','user',None]),patch.object(Dialog,'numeric',return_value='8080',create=True):a.network_settings()
        self.assertFalse(any(m=='network.configure' for m,p in self.client.sync_calls))
        Dialog.answers=[1]
        with patch.object(a,'keyboard_text',side_effect=['proxy.example','','']),patch.object(Dialog,'numeric',return_value='8080',create=True):a.network_settings()
        self.assertEqual(self.client.sync_calls[-1][1]['proxy'],{'host':'proxy.example','port':8080,'username':'','password':''})
    def settings_backend(self):
        values={'mode':'manual','text_enabled':True,'text_size':32,'frame_seconds':7,'resume_prompt':True,'theme':'dark','ui_language':'ru'}
        def sync(method,params=None,**kwargs):
            self.client.sync_calls.append((method,params or {}))
            if method=='settings.access':return False
            if method=='pin.verify':return True
            if method=='settings.get':return {'values':dict(values),'pin_protected':True}
            if method=='settings.set':values[params['key']]=params['value'];return True
            return {}
        self.client.sync=sync;return values
    def test_native_language_choice_uses_PO_names_and_preserves_playback_and_navigation(self):
        import copy,shutil,tempfile
        from pathlib import Path
        from unittest.mock import patch
        from teny.localization import Localizer
        values=self.settings_backend();a=self.app
        a.settings=dict(values,text_language='fr',voice_language='en');a.active_session='owned';a.state={'session_id':'owned','time_ms':1234,'index':3,'explicit_pause':True}
        a.nav.enter('library','theatre',{'kind':'theatre','topic':'poetry'});a.window.setFocusId(103)
        before=(copy.deepcopy(a.nav.current),copy.deepcopy(a.state),a.window.focus,dict(a.settings))
        with tempfile.TemporaryDirectory() as folder:
            shutil.copytree(Path(ROOT)/'addons/script.module.teny.codecs/resources/language',Path(folder)/'language')
            path=Path(folder)/'language/resource.language.it_it/strings.po';path.parent.mkdir()
            path.write_text('msgctxt "#32002"\nmsgid "English"\nmsgstr "Italiano"\n')
            a.tr=Localizer('ru',native=False,resources=folder);choices=['auto']+[row['value'] for row in a.tr.languages()];Dialog.answers=[0,choices.index('it-it'),-1]
            with patch.object(module.xbmc,'getLanguage',return_value='en',create=True),patch.object(module.xbmc,'ISO_639_1',1,create=True):a.appearance_settings()
            self.assertEqual(values['ui_language'],'it-it');self.assertEqual(a.tr.language,'it-it')
            self.assertEqual(Dialog.messages[1][1],['Как в Kodi']+[row['name'] for row in a.tr.languages()])
            self.assertEqual(a.setting_value('language'),'Italiano')
            self.assertEqual((a.nav.current,a.state,a.window.focus),before[:3])
            self.assertEqual({k:v for k,v in a.settings.items() if k!='ui_language'},{k:v for k,v in before[3].items() if k!='ui_language'})
            self.assertEqual(self.client.sync_calls,[('settings.set',{'key':'ui_language','value':'it-it'})])
    def test_native_settings_opens_once_after_one_pin_without_a_group_wrapper(self):
        from unittest.mock import patch
        values=self.settings_backend();home=Window()
        with patch.object(module.xbmcgui,'Window',return_value=home,create=True):self.app.show_settings()
        self.assertEqual(self.app.addon.native_opens,1)
        self.assertEqual(sum(m=='pin.verify' for m,p in self.client.sync_calls),1)
        self.assertTrue(values['text_enabled']);self.assertFalse(Dialog.messages)
    def test_standalone_native_settings_leaves_relock_to_the_addon_id_monitor(self):
        from unittest.mock import patch
        from teny.native_settings import SettingsProjection
        self.settings_backend();events=[];sync=self.client.sync;home=Window()
        def recorded(method,*args,**kwargs):events.append(method);return sync(method,*args,**kwargs)
        self.client.sync=recorded;self.app.window=None
        with patch.object(module.xbmcgui,'Window',return_value=home,create=True):self.app.show_settings()
        self.assertNotIn('settings.close',events)
        mirror=SettingsProjection(self.app.addon,self.client,home);mirror.refresh();mirror.close()
        self.assertIn('settings.close',events);self.assertIsNone(self.app.window)
    def test_cancelled_native_settings_does_not_send_any_value_changes(self):
        from unittest.mock import patch
        values=self.settings_backend()
        with patch.object(module.xbmcgui,'Window',return_value=Window(),create=True):self.app.show_settings()
        self.assertTrue(values['text_enabled']);self.assertFalse(any(m=='settings.set' for m,p in self.client.sync_calls))
    def test_native_configure_uses_localized_categories_and_direct_native_controls(self):
        root=ET.parse(os.path.join(ROOT,'addons/script.teny.svet/resources/settings.xml')).getroot()
        self.assertGreater(len(root.findall('category')),1)
        self.assertTrue(root.findall('.//setting[@type="bool"]'))
        self.assertFalse(any(row.get('action')=='RunScript(script.teny.svet,settings)' for row in root.findall('.//setting')))

    def test_reset_filters_preserves_hands_subsection(self):
        from test_browser import module as native
        Commands=native.Commands
        a=Commands(self.client,Addon(),object());a.nav.enter('library','hands',{'kind':'hands','hand_type':'lesson','topic':'nature','offset':60},base_query={'kind':'hands','hand_type':'lesson'})
        Dialog.answers=[9]
        with unittest.mock.patch.object(module.xbmc,'executebuiltin',create=True):a.filter_dialog()
        self.assertEqual(a.query,{'kind':'hands','hand_type':'lesson'})
    def test_old_snapshot_cannot_close_or_unblock_poll_for_new_session(self):
        self.stage();a=self.app;a.pending_poll=True
        a.update_stage({'session_id':'old','phase':'closed'},None,'old')
        self.assertTrue(a.pending_poll);self.assertIsNotNone(a.scene)
    def test_queued_input_from_hidden_or_closed_window_is_ignored(self):
        a=self.app;a.nav.enter('library','film',{'kind':'film'});self.stage()
        for event in [('click',101,-1),('main_init',),('main_back',)]:a.handle(event)
        self.assertEqual(a.route,'library');self.assertEqual(a.query,{'kind':'film'});self.assertFalse(self.client.calls)
        a.scene=None;a.overlay=None
        for event in [('overlay_init',),('stage_action',7),('stage_click',401),('updates_init',),('updates_action',502)]:a.handle(event)
        self.assertFalse(self.client.calls)
    def test_input_from_old_overlay_does_not_reach_new_owner(self):
        self.stage();a=self.app
        a.handle(('stage_action',13,'previous-session'));self.assertFalse(self.client.calls)
    def test_domain_restart_without_session_returns_from_old_viewer(self):
        a=self.app;a.nav.enter('library','film',{'kind':'film'});a.return_screen=a.nav.snapshot();self.stage()
        a.update_stage({'phase':'closed'},None,'current');self.assertIsNone(a.scene);self.assertEqual(a.route,'library')
    def test_command_error_from_previous_session_is_not_shown_over_current_viewer(self):
        self.stage();a=self.app;a.command('pause');callback=self.client.calls[-1][2]
        a.active_session='replacement';callback(None,RuntimeError('previous failure'))
        self.assertFalse(Dialog.messages)
    def test_closed_white_session_returns_to_library(self):
        a=self.app;a.nav.enter('library','film',{'kind':'film'});a.return_screen=a.nav.snapshot();self.stage()
        a.update_stage({'session_id':'current','phase':'closed','white_field':True},None,'current')
        self.assertIsNone(a.scene);self.assertEqual(a.route,'library')
    def test_frame_ack_is_sent_only_after_successful_texture_publication(self):
        self.stage();a=self.app;old=Control();a.surface=old;a.scene.addControl(old);a.scene.fail_add=True
        state={'session_id':'current','phase':'preparing','frame':'/page.png','frame_generation':7,'sequence':11}
        a.update_stage(state,None);self.assertIs(a.surface,old);self.assertFalse(any(c[0]=='frame_published' for c in self.client.calls))
        a.scene.fail_add=False;a.update_stage(state,None)
        ack=[c for c in self.client.calls if c[0]=='frame_published'][-1][1]
        self.assertEqual(ack,{'generation':7,'sequence':11,'session_id':'current'});self.assertNotIn(id(old),a.scene.controls)
    def test_mouse_and_audio_download_updates_do_not_reallocate_or_resize_the_frame(self):
        from unittest.mock import patch
        self.stage();a=self.app;a.native_ui=True;created=[]
        class Picture(Control):
            def __init__(self,*args,**kwargs):
                super(Picture,self).__init__(*args,**kwargs);self.rectangle=args[:4];created.append(self)
        state={'session_id':'current','phase':'waiting','frame':'/page.png','frame_generation':7,'sequence':11,'index':13,'unit_count':53}
        with patch.object(module.xbmcgui,'ControlImage',Picture),patch.object(module.xbmc,'getInfoLabel',return_value='',create=True):
            a.update_stage(state,None);first=a.surface;rectangle=first.rectangle
            for position in range(1,12):
                for mouse_action in range(100,111):a.stage_action(mouse_action)
                progress={'id':'whole-track','state':'running','stage':'archive_audio','done':position,'total':12} if position<11 else None
                a.update_stage(dict(state,time_ms=position*1000,voice_download=progress),None)
                self.assertIs(a.surface,first);self.assertEqual(first.rectangle,rectangle)
        self.assertEqual(created,[first]);self.assertEqual(sum(m=='frame_published' for m,p,c in self.client.calls),1)
        self.assertFalse(any(m=='command' for m,p,c in self.client.calls))
    def test_resume_cancel_is_explicit_and_session_bound(self):
        self.stage();Dialog.answers=[-1]
        self.app.update_stage({'session_id':'current','phase':'preparing','resume_required':True,'resume':{'index':12,'title':'Saved'}},None)
        self.assertEqual(self.client.calls[-1][1],{'choice':'cancel','session_id':'current'})
        self.assertIn('13',Dialog.messages[-1][0]);self.assertIn('Saved',Dialog.messages[-1][0])
    def test_translated_resume_and_subsequent_stage_share_module_translation_helper(self):
        self.stage();self.app.tr=module.Localizer('en');Dialog.answers=[-1]
        current={'title':'Source title','titles':{'en':'Giraffe'},'language':'ru'}
        self.app.update_stage({'session_id':'current','phase':'preparing','resume_required':True,
            'resume':{'index':1,'title':'Source title'},'current':current},None)
        self.assertIn('Giraffe',Dialog.messages[-1][0]);self.assertNotIn('Source title',Dialog.messages[-1][0])
        self.app.update_stage({'session_id':'current','phase':'waiting','current':current,'kind':'figure','index':1,'unit_count':6},None)
        self.assertEqual(self.app.overlay.getControl(311).label,'Giraffe')
    def test_modal_restores_actual_parent_control_and_white_ignores_hidden_clicks(self):
        self.stage();a=self.app;a.overlay.focus=404;a.panel_open_last=True
        a.modal('text',lambda:None);self.client.answer('command',{})
        self.assertEqual(a.overlay.focus,404);self.assertEqual(self.client.sync_calls[0][1]['focus'],404)
        before=len(self.client.calls);a.state['white_field']=True;a.stage_click(401);a.stage_action(14)
        self.assertEqual(len(self.client.calls),before);a.stage_action(10);self.assertEqual(self.client.calls[-1][1]['command'],'leave_white')
    def test_unavailable_mode_and_finished_play_are_skipped_by_focus(self):
        self.stage();a=self.app
        a.update_stage({'session_id':'current','phase':'final','control_open':True,'kind':'figure','unit_count':1},None)
        self.assertFalse(a.overlay.getControl(401).enabled);self.assertFalse(a.overlay.getControl(402).enabled);self.assertEqual(a.overlay.focus,405)
        before=len(self.client.calls);a.stage_click(401);a.stage_click(402);self.assertEqual(len(self.client.calls),before)
    def test_hand_view_white_and_light_are_not_offered_for_a_film(self):
        self.stage();a=self.app;a.state.update(kind='film',unit_count=5)
        Dialog.answers=[-1];a.more_dialog();labels=Dialog.messages[-1][1]
        for key in ('view_hands','view_shadow','white','light'):self.assertNotIn(a.tr(key),labels)
    def test_copy_selection_sends_exact_copy_and_revision(self):
        a=self.app;Dialog.answers=[1]
        a.show_copies({'content_key':'work','title':'Work'})
        values=[{'content_key':'work','revision_key':'one','copy_id':'c1','state':'ready','managed_uri':'/one'},
                {'content_key':'work','revision_key':'two','copy_id':'c2','state':'ready','managed_uri':'/two'}]
        self.client.answer('copies',values)
        request=[c for c in self.client.calls if c[0]=='open'][-1][1]['item']
        self.assertEqual(request['copy_id'],'c2');self.assertEqual(request['revision_key'],'two')
    def test_error_dialog_and_update_failure_use_localized_summary_without_changing_view(self):
        import copy
        from teny.errors import TenyError
        a=self.app;before=copy.deepcopy(a.nav.current);a.window.focus=104
        a.error(TenyError('transport.tls','UNTRANSLATED_BACKEND_MESSAGE'))
        self.assertEqual(Dialog.messages[-1][0],a.tr('failed'));self.assertTrue(Dialog.messages[-1][1].startswith(a.tr('error.network')))
        self.assertNotIn('UNTRANSLATED_BACKEND_MESSAGE',Dialog.messages[-1][1]);self.assertEqual(a.nav.current,before);self.assertEqual(a.window.focus,104)
    def test_cached_news_read_has_no_date_links_or_extra_dialog_and_keeps_navigation(self):
        import copy
        a=self.app;before=copy.deepcopy(a.nav.current);a.window.focus=104
        item={'id':'one','title':'Заметка','date_published':'2026-01-01T00:00:00Z'}
        def cached(method,params=None,**kwargs):
            self.client.sync_calls.append((method,params or {}));return {'item':item,'body':'Текст заметки'}
        self.client.sync=cached;a.show_news(dict(item,scope_id='public'))
        self.assertEqual(Dialog.messages,[('Заметка','Текст заметки')]);self.assertEqual(a.nav.current,before);self.assertEqual(a.window.focus,104)
        self.assertEqual(self.client.sync_calls,[('news.read',{'id':'one','scope_id':'public','language':a.tr.language})]);self.assertFalse(self.client.calls)
    def test_news_selector_and_reader_use_effective_language_from_one_cached_document(self):
        import shutil,tempfile
        from teny.database import Database
        from teny.news import News,localized,markdown
        from teny.service import Actor
        from test_news_multilingual import multilingual_feed
        folder=tempfile.mkdtemp(prefix='teny-news-ui-')
        db=Database(os.path.join(folder,'db.sqlite'),os.path.join(ROOT,'docs/spec/contracts/profile-schema.sql'))
        self.addCleanup(shutil.rmtree,folder);self.addCleanup(db.close)
        calls=[];feed=multilingual_feed()
        def network(method,params):calls.append(method);return {'status':200,'value':feed,'headers':{}}
        news=News(db,network);news.refresh();calls=[];actor=Actor.__new__(Actor);actor.news=news
        self.client.sync=lambda method,params=None,**kwargs:actor.dispatch(method,params or {})
        before=self.app.nav.snapshot();self.app.window.focus=104
        for language in ('ru','en','es','fr','de'):
            self.app.tr=module.Localizer(language);Dialog.messages=[];Dialog.answers=[0]
            self.app.news_list();expected=localized(feed['items'][0],language)
            self.assertEqual(Dialog.messages[-1],(expected['title'],markdown(expected['content_text'])))
            self.assertEqual(Dialog.messages[0][1],[expected['title']]);self.assertEqual(self.app.nav.snapshot(),before)
            self.assertEqual(self.app.window.focus,104)
        self.assertFalse(calls);self.assertFalse(self.client.calls)
    def test_empty_news_error_is_not_displayed_as_a_successful_empty_feed(self):
        errors=[];self.app.error=lambda error:errors.append(error.code)
        self.client.sync=lambda *args,**kwargs:{'items':[],'error':{'code':'news.schema'}}
        self.app.news_list();self.assertEqual(errors,['news.schema']);self.assertFalse(Dialog.messages)
        self.client.sync=lambda *args,**kwargs:{'items':[],'error':None}
        self.app.news_list();self.assertEqual(Dialog.messages,[(self.app.tr('news'),self.app.tr('empty_news'))])
    def test_news_home_toggle_is_reachable_with_ok_back_and_does_not_disable_fetching(self):
        values=self.settings_backend();values['news_on_home']=True;Dialog.answers=[1,-1]
        self.app.news_settings();self.assertFalse(values['news_on_home'])
        self.assertEqual([p for m,p in self.client.sync_calls if m=='settings.set'],[{'key':'news_on_home','value':False}])
        self.assertTrue(any(self.app.tr('off') in label for label in Dialog.messages[-1][1]))
        self.assertTrue(any(self.app.tr('news_on_home') in label for label in Dialog.messages[-1][1]))
        self.assertFalse(any(self.app.tr('show_on_home') in label for label in Dialog.messages[-1][1]))
    def test_empty_news_remains_accessible_in_settings(self):
        self.client.sync=lambda method,params=None:{'items':[],'scope_id':'public'}
        self.app.news_list();self.assertEqual(Dialog.messages,[(self.app.tr('news'),self.app.tr('empty_news'))])
    def test_about_has_installed_version_authorship_and_native_return_without_network(self):
        import copy
        a=self.app;before=copy.deepcopy(a.nav.current);a.addon=types.SimpleNamespace(getAddonInfo=lambda key:'1.2.3' if key=='version' else '')
        Dialog.answers=[0,-1];a.about_settings()
        self.assertIn('1.2.3',Dialog.messages[0][0]);self.assertIn('Дмитрий Малыхин aka Timon_Crazy',Dialog.messages[1][1])
        self.assertEqual(Dialog.options[-1]['preselect'],0);self.assertEqual(a.nav.current,before);self.assertFalse(self.client.calls);self.assertFalse(self.client.sync_calls)
    def test_source_info_returns_to_same_named_source_and_keeps_licence_credit(self):
        from teny import about
        Dialog.answers=[5,0,-1,-1];self.app.source_settings(about.load())
        self.assertTrue(any(isinstance(row[1],str) and 'YleArkisto' in row[1] and 'CC-BY-4.0' in row[1] for row in Dialog.messages))
        self.assertEqual(Dialog.options[-1]['preselect'],5);self.assertFalse(self.client.calls);self.assertFalse(self.client.sync_calls)
    def test_licences_are_read_locally_when_optional_desktop_provider_is_absent(self):
        from unittest.mock import patch
        from teny import about
        Dialog.answers=[0,-1]
        with patch.object(module.xbmcaddon,'Addon',side_effect=RuntimeError('not installed'),create=True):self.app.license_settings(about.load())
        self.assertTrue(any(isinstance(row[1],str) and 'Permission is hereby granted' in row[1] for row in Dialog.messages))
        self.assertEqual(Dialog.options[-1]['preselect'],0);self.assertFalse(self.client.calls);self.assertFalse(self.client.sync_calls)
    def test_qr_uses_existing_image_window_ok_or_back_without_touching_player_or_session(self):
        import copy
        from unittest.mock import patch
        from teny import about
        for close_action in (7,92):
            created=[];images=[];builtins=[]
            class QRWindow(Window):
                def __init__(self,*args):super().__init__(*args);created.append(self)
                def close(self):self.closed=True;Window.events.append('window.close')
                def show(self):
                    super().show()
                    for event in ('init',1,'init',2,close_action):self.events.put(event)
            def image(*args,**kwargs):
                control=Control();control.source=args[4];images.append(control);return control
            a=self.app;self.stage();a.state.update(time_ms=1234,explicit_pause=True);a.settings['theme']='dark'
            a.monitor=types.SimpleNamespace(abortRequested=lambda:False,waitForAbort=lambda seconds:False)
            before=copy.deepcopy((a.state,a.nav.current));row=about.load()['links'][0]
            with patch.object(module,'TextWindow',QRWindow),patch.object(module.xbmcgui,'ControlImage',side_effect=image),patch.object(module.xbmc,'executebuiltin',side_effect=builtins.append,create=True):a.project_qr(row)
            self.assertEqual((a.state,a.nav.current),before);self.assertFalse(builtins);self.assertFalse(self.client.calls);self.assertFalse(self.client.sync_calls)
            self.assertEqual(len(images),2);self.assertFalse(any(id(image) in created[0].controls for image in images))
            self.assertEqual(created[0].getControl(3).label,row['url']);self.assertIn(self.app.tr('qr_code'),created[0].getControl(1).label)
    def test_kodi_xml_focus_references_and_main_ids_are_present_in_both_themes(self):
        folder=os.path.join(ROOT,'addons/script.teny.svet/resources/skins/Default/1080i')
        for filename,required in [('Overlay.xml',{310,311,312,400,401,402,403,404,405,406})]:
            root=ET.parse(os.path.join(folder,filename)).getroot()
            ids={int(c.get('id')) for c in root.iter('control') if c.get('id')}
            self.assertTrue(required<=ids,filename)
            for tag in ('onleft','onright','onup','ondown','defaultcontrol'):
                for value in root.iter(tag):
                    if value.text and value.text.isdigit():self.assertIn(int(value.text),ids,filename+':'+tag)
    def test_download_action_uses_exact_card_and_does_not_start_or_close_viewer(self):
        a=self.app;item={'content_key':'work','revision_key':'old','copy_id':'owned','kind':'slides'};epoch=a.nav.epoch;Dialog.answers=[3];a.card_actions(item)
        self.assertEqual(self.client.calls[-1][:2],('download',{'item':item}));self.assertEqual(a.nav.epoch,epoch);self.assertFalse(any(c[0] in ('open','command') for c in self.client.calls))
    def test_retry_download_passes_original_job_without_opening_another_session(self):
        job={'id':'interrupted','kind':'download','state':'interrupted','done':25,'total':100};self.client.sync=lambda method,params=None:[job] if method=='jobs' else {};Dialog.answers=[0,0];self.app.show_jobs()
        self.assertEqual(self.client.calls[-1][:2],('job.retry',{'job_id':'interrupted'}))
    def test_voice_reply_after_leaving_card_does_not_open_a_stale_selection_dialog(self):
        self.app.choose_voice({'content_key':'one'});self.app.nav.renew();before=list(Dialog.messages);self.client.answer('voices',[{'id':'voice','version':'1'}]);self.assertEqual(Dialog.messages,before)
    def test_unicode_file_identity_and_navigation_snapshot_are_lossless(self):
        token=item_token({'path':'/Фильмы/Ёжик.pdf'});self.assertIn('Ёжик',token)
        nav=Navigation();nav.enter('search',query={'q':'ёжик'});saved=nav.snapshot();nav.current['query']['q']='changed'
        nav.restore(saved);self.assertEqual(nav.current['query']['q'],'ёжик')
    def sound_fixture(self,config,music=None):
        self.stage();self.app.state.update(kind='theatre',music=music or {})
        def sync(method,params=None,**kwargs):
            self.client.sync_calls.append((method,params or {}))
            if method=='settings.get':return {'values':{'music_selection':config}}
            if method=='music.stations':return [{'title':'One','url':'https://example.test/1'},{'title':'Two','url':'https://example.test/2'}]
            return {}
        self.client.sync=sync
    def test_sound_radio_choice_uses_presets_and_keeps_modal_session(self):
        self.sound_fixture({'mode':'package'});Dialog.answers=[3,3,1];self.app.sound_dialog()
        self.assertIn(('music.configure',{'selection':{'mode':'radio','title':'Two','url':'https://example.test/2'}}),self.client.sync_calls)
        self.assertEqual(self.client.sync_calls[0][1]['session_id'],'current')
        self.assertEqual(self.client.calls[-1][1]['command'],'modal_leave')
    def test_sound_cancelled_file_picker_does_not_change_music_or_open_media(self):
        self.sound_fixture({'mode':'package'});Dialog.answers=[3,5]
        from unittest.mock import patch
        with patch.object(Dialog,'browse',return_value='',create=True):self.app.sound_dialog()
        self.assertFalse(any(method in ('music.configure','open') for method,p in self.client.sync_calls))
    def test_sound_live_title_and_retry_use_current_music_state(self):
        self.sound_fixture({'mode':'stream','url':'https://example.test/live'},{'title':'Радио','live':True,'error':{'code':'transport.offline'}})
        Dialog.answers=[4];self.app.sound_dialog();self.assertIn(('Сейчас звучит','Радио\nПрямой эфир'),Dialog.messages)
        Dialog.answers=[5];self.app.sound_dialog();self.assertIn(('music.retry',{}),self.client.sync_calls)

if __name__=='__main__':unittest.main()
