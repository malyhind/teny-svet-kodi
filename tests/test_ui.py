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
    answers=[];messages=[];options=[]
    def select(self,title,labels,**kwargs):self.messages.append((title,labels));self.options.append(kwargs);return self.answers.pop(0) if self.answers else -1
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
    def test_single_back_at_root_exits_addon_without_quitting_kodi(self):
        a=self.app;a.render_home();a.back();self.assertFalse(a.running)
        self.assertFalse(Dialog.messages)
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
        a=self.app;a.render_home();Dialog.answers=[-1];a.library_menu(0)
        self.assertTrue(a.running);self.assertNotIn(a.tr('exit_addon'),Dialog.messages[-1][1])
        self.assertNotIn(a.tr('jobs'),Dialog.messages[-1][1])
        self.stage();a.state={'kind':'video','unit_count':0};Dialog.answers=[-1];a.more_dialog()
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
    def test_back_cancels_preparing_level_without_also_exiting_root(self):
        a=self.app;a.open_item({'path':'/first','content_key':'first'});a.back();self.assertTrue(a.running);self.assertIsNone(a.opening)
        self.assertEqual(self.client.calls[-1][:2],('frontend.close',{'frontend_id':a.frontend_id}))
    def test_back_restores_parent_query_page_and_exact_focus_after_viewer_init(self):
        a=self.app;a.render_home();a.window.getControl(200).selectItem(3)
        a.section('hands');self.assertEqual(a.query,{'kind':'hands','hand_type':'show'});a.click(109,-1)
        self.client.answer('catalog.enter',False);self.client.answer('catalog.query',{'items':[{'title':'A','content_key':'a'},{'title':'B','content_key':'b'}],'total':2})
        a.query.update(topic='fairy-tales',offset=60);a.window.getControl(200).selectItem(1)
        a.open_item(a.items[1]);self.client.answer('open',{'session_id':'viewer','phase':'preparing'})
        a.leave_stage();a.handle(('main_init',))
        self.assertEqual(a.route,'library');self.assertEqual(a.query['offset'],60);self.assertEqual(a.query['hand_type'],'lesson')
        self.client.answer('catalog.query',{'items':[{'content_key':'a'},{'content_key':'b'}],'total':62})
        self.assertEqual(a.items[a.window.getControl(200).position]['content_key'],'b')
        a.back();self.assertEqual(a.route,'home');self.assertEqual(a.window.getControl(200).position,3)
    def test_hands_tabs_are_lateral_and_not_an_extra_back_stack(self):
        a=self.app;a.render_home();a.section('hands');self.client.answer('catalog.enter',False)
        self.client.answer('catalog.query',{'items':[],'total':0});self.assertTrue(a.window.getControl(120).visible)
        for ident,kind,subtype in [(108,'figure',None),(109,'hands','lesson'),(107,'hands','show')]:
            a.click(ident,-1);self.client.answer('catalog.enter',False);self.client.answer('catalog.query',{'items':[],'total':0})
            self.assertEqual(a.kind,kind);self.assertEqual(a.query.get('hand_type'),subtype);self.assertEqual(len(a.nav.stack),1)
        a.back();self.assertEqual(a.route,'home');self.assertFalse(a.window.getControl(120).visible)
    def test_alphabet_preserves_filters_resets_page_and_rejects_late_screen_command(self):
        a=self.app;a.section('hands','lesson');self.client.answer('catalog.enter',False)
        self.client.answer('catalog.query',{'items':[],'total':0});a.query.update(topic='nature',offset=60)
        position=module.ALPHABET.index('Б');old='initial:'+str(a.nav.epoch)+':Б'
        a.click(130,position,old);self.assertEqual(a.query,{'kind':'hands','hand_type':'lesson','topic':'nature','initial':'Б'})
        self.client.answer('catalog.query',{'items':[],'total':0});self.assertEqual(a.window.focus,130)
        a.click(130,position,old);self.assertEqual(len([c for c in self.client.calls if c[0]=='catalog.query']),2)
        a.click(130,0,'initial:'+str(a.nav.epoch)+':');self.assertNotIn('initial',a.query);self.assertEqual(a.query['topic'],'nature')
    def test_context_action_on_header_does_not_target_an_unfocused_card(self):
        w=module.MainWindow();calls=[];w.onClick=calls.append
        action=types.SimpleNamespace(getId=lambda:117)
        for control in [101,108,130,131]:w.setFocusId(control);w.onAction(action)
        self.assertFalse(calls);w.setFocusId(200);w.onAction(action);self.assertEqual(calls,[106])
    def test_late_catalog_reply_does_not_replace_search_or_newer_query(self):
        a=self.app;a.section('film');self.client.answer('catalog.enter',False)
        old=[c for c in self.client.calls if c[0]=='catalog.query'][-1][2]
        a.click(103,-1);self.assertEqual(a.route,'search');self.assertEqual(a.query,{'q':'сказки'})
        self.client.answer('catalog.query',{'items':[{'content_key':'new'}],'total':1})
        old({'items':[{'content_key':'old'}],'total':1},None)
        self.assertEqual(a.items[0]['content_key'],'new')
    def test_default_kids_entry_is_context_and_lateral_hands_tab_keeps_filters(self):
        a=self.app;a.section('film');self.client.answer('catalog.enter',{'entry_query':{'collection':'kids','topic':'fairy-tales'}})
        self.assertEqual(a.query,{'kind':'film','collection':'kids','topic':'fairy-tales'})
        Dialog.answers=[9];a.filter_dialog();self.assertEqual(a.query,{'kind':'film','collection':'kids'})
        a.section('hands','show');self.client.answer('catalog.enter',False);a.query.update(topic='nature',initial='Б',offset=60)
        a.click(109,-1);self.client.answer('catalog.enter',{'entry_query':{'topic':'history'}})
        self.assertEqual(a.query,{'kind':'hands','hand_type':'lesson','topic':'nature','initial':'Б'})
    def test_visible_kids_selector_preserves_other_filters_without_changing_preferences(self):
        a=self.app;a.nav.enter('library','film',{'kind':'film','topic':'history','offset':60,'author':'Author','initial':'Б'},base_query={'kind':'film'})
        a.fill(a.tr('film'),[{'content_key':'work'}]);a.window.setFocusId(132);Dialog.answers=[1];a.click(132,-1)
        self.assertEqual(a.query,{'kind':'film','collection':'kids','author':'Author','initial':'Б'})
        self.assertEqual(a.nav.current['base_query'],{'kind':'film','collection':'kids'})
        self.assertFalse(self.client.sync_calls)
        self.client.answer('catalog.query',{'items':[{'content_key':'child'}],'total':1})
        self.assertEqual(a.window.getFocusId(),132)
        self.assertIn(a.tr('film')+' → '+a.tr('kids'),a.window.properties['teny.context'])
        Dialog.answers=[9];a.filter_dialog();self.assertEqual(a.query,{'kind':'film','collection':'kids'})
    def test_collection_cancel_or_reselect_keeps_page_query_focus_and_epoch(self):
        a=self.app;a.nav.enter('library','slides',{'kind':'slides','collection':'kids','offset':60,'topic':'poetry'})
        a.fill(a.tr('slides'),[]);a.window.setFocusId(132);before=a.nav.snapshot();epoch=a.nav.epoch
        for choice in [-1,1]:
            Dialog.answers=[choice];a.click(132,-1)
            self.assertEqual(a.nav.snapshot(),before);self.assertEqual(a.nav.epoch,epoch);self.assertEqual(a.window.getFocusId(),132)
        self.assertFalse(self.client.calls)
        Dialog.answers=[0];a.click(132,-1)
        self.assertEqual(a.query,{'kind':'slides'});self.assertNotIn('collection',a.nav.current['base_query'])
    def test_pending_entry_default_cannot_replace_explicit_collection(self):
        a=self.app;a.section('film');a.set_collection('kids')
        self.client.answer('catalog.enter',{'entry_query':{'topic':'history'}})
        self.assertEqual(a.query,{'kind':'film','collection':'kids'})
        self.assertEqual(sum(m=='catalog.query' for m,p,c in self.client.calls),1)
    def test_each_section_uses_its_own_entry_and_explicit_children_path(self):
        a=self.app
        for kind in ['film','slides','theatre','hands']:
            a.section(kind);self.client.answer('catalog.enter',{'entry_query':{'collection':'kids','topic':'poetry'}})
            self.client.answer('catalog.query',{'items':[],'total':0})
            self.assertEqual(self.client.calls[-2][:2],('catalog.enter',{'kind':kind}))
            self.assertIn(a.tr(kind)+' → '+a.tr('kids')+' → '+a.tr('topic_poetry'),a.window.properties['teny.context'])
            self.assertTrue(a.window.getControl(132).visible)
    def test_global_kids_topic_filter_uses_read_only_context_not_invalid_kind_settings(self):
        a=self.app;a.nav.enter('search',query={'collection':'kids','q':'сказки'})
        def sync(method,params=None,**kwargs):
            self.client.sync_calls.append((method,params));self.assertEqual(method,'catalog.topics')
            return {'topics':['fairy-tales','poetry']}
        self.client.sync=sync;Dialog.answers=[1,2];a.filter_dialog()
        self.assertEqual(self.client.sync_calls,[('catalog.topics',{'kind':None,'collection':'kids'})])
        self.assertEqual(a.query,{'collection':'kids','q':'сказки','topic':'poetry'})
        self.assertEqual(Dialog.messages[-1][1][0],a.tr('all_kids_topics'))
    def test_kids_breadcrumb_and_catalogue_context_survive_viewer_return(self):
        a=self.app;a.nav.enter('library','slides',{'kind':'slides','collection':'kids','topic':'poetry','offset':60})
        a.list_result({'items':[{'content_key':'child','kind':'slides'}],'total':61},None)
        self.assertIn(a.tr('slides')+' → '+a.tr('kids')+' → '+a.tr('topic_poetry'),a.window.properties['teny.context'])
        a.window.setFocusId(132);a.open_item(a.items[-1]);self.client.answer('open',{'session_id':'child-viewer','phase':'preparing'})
        a.leave_stage();a.handle(('main_init',));self.client.answer('catalog.query',{'items':[{'content_key':'child'}],'total':61})
        self.assertEqual(a.query,{'kind':'slides','collection':'kids','topic':'poetry','offset':60});self.assertEqual(a.window.getFocusId(),132)
    def test_cancelled_on_screen_search_does_not_change_screen_query_or_focus(self):
        a=self.app;a.render_home();a.window.setFocusId(103);Keyboard.confirmed=False
        before=dict(a.nav.current);a.click(103,-1)
        self.assertEqual(a.nav.current,before);self.assertEqual(a.window.focus,103)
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
    def test_current_card_name_and_all_removed_toolbar_commands_are_in_more(self):
        self.app.items=[{'content_key':'work','title':'Selected work'}];self.app.library_menu(0)
        title,labels=Dialog.messages[-1];self.assertIn('Selected work',title)
        for key in ['files','settings','updates','card_actions']:self.assertIn(self.app.tr(key),labels)
        self.assertNotIn(self.app.tr('exit_addon'),labels)
    def test_native_configure_uses_localized_categories_and_direct_native_controls(self):
        root=ET.parse(os.path.join(ROOT,'addons/script.teny.svet/resources/settings.xml')).getroot()
        self.assertGreater(len(root.findall('category')),1)
        self.assertTrue(root.findall('.//setting[@type="bool"]'))
        self.assertFalse(any(row.get('action')=='RunScript(script.teny.svet,settings)' for row in root.findall('.//setting')))

    def test_theme_rebuild_keeps_card_and_header_focus_without_reopening_media(self):
        a=self.app;a.render_home();a.window.getControl(200).selectItem(2);a.window.setFocusId(106)
        a.main_xml='Main.xml';a.settings['theme']='light';old=a.window
        self.assertTrue(a.refresh_main_appearance());a.handle(('main_init',))
        self.assertTrue(old.closed);self.assertEqual(a.main_xml,'MainLight.xml');self.assertEqual(a.window.getFocusId(),106)
        self.assertEqual(a.window.getControl(200).position,2);self.assertFalse(any(m in ('open','command') for m,p,c in self.client.calls))
    def test_theme_change_on_return_does_not_replace_saved_focus_with_closed_window_focus(self):
        a=self.app;a.render_home();a.remember_focus();a.return_screen=a.nav.snapshot();a.return_screen['focus_control']=106
        self.stage();a.window.setFocusId(0);a.main_xml='Main.xml';a.settings['theme']='light';a.leave_stage();a.handle(('main_init',))
        self.assertEqual(a.window.getFocusId(),106)
    def test_catalogue_update_moves_focus_before_reset_and_restores_selected_card(self):
        from unittest.mock import patch
        a=self.app;a.render_home();a.window.getControl(200).selectItem(2);a.window.setFocusId(200)
        control=a.window.getControl(200);reset=control.reset;during=[]
        def guarded_reset():during.append(a.window.getFocusId());reset()
        with patch.object(control,'reset',side_effect=guarded_reset):a.compose_home()
        self.assertEqual(during,[101]);self.assertEqual(a.window.getFocusId(),200);self.assertEqual(control.position,2)
    def test_home_replies_compose_once_and_keep_user_focus_on_header(self):
        a=self.app;a.render_home();a.window.setFocusId(103)
        news={'items':[{'id':'1','title':'News'}],'unread':['1'],'scope_id':'public'}
        self.client.answer('news.list',news)
        self.client.answer('history',[{'kind':'lesson','content_key':'lesson','revision_key':'r','metadata_json':'{"title":"Lesson"}'}])
        self.assertEqual(len(a.items),6);self.assertEqual(a.window.focus,103)
        self.client.answer('news.list',news);self.assertEqual(len(a.items),6)
        a.section('slides');self.client.answer('news.list',news);self.assertEqual(a.route,'library')
    def test_reset_filters_preserves_hands_subsection(self):
        a=self.app;a.section('hands','lesson');a.query.update(topic='nature',offset=60)
        Dialog.answers=[9];a.filter_dialog()
        self.assertEqual(a.query,{'kind':'hands','hand_type':'lesson'})
    def test_cancelled_open_closes_only_its_session_and_allows_next_open(self):
        a=self.app;a.render_home();item={'path':'/first','content_key':'first'};a.open_item(item);a.open_item(item)
        self.assertEqual(len([c for c in self.client.calls if c[0]=='open']),1)
        a.back();a.open_item({'path':'/second','content_key':'second'})
        self.client.answer('open',{'session_id':'obsolete'},occurrence=0)
        self.assertIsNone(a.scene);self.assertEqual(self.client.calls[-1][1],{'command':'close','session_id':'obsolete'})
        self.client.answer('open',{'session_id':'new'},occurrence=1);self.assertEqual(a.active_session,'new')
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
    def test_click_on_previous_catalog_snapshot_does_not_open_replaced_item(self):
        a=self.app;a.nav.enter('library','film',{'kind':'film'})
        old={'content_key':'work','revision_key':'old','title':'Old'};token=action_token(old)
        a.fill('Film',[{'content_key':'work','revision_key':'new','title':'New'}]);a.handle(('click',200,0,token))
        self.assertFalse(any(c[0]=='open' for c in self.client.calls))
    def test_pending_query_rejects_old_card_ok_but_more_keeps_general_commands(self):
        a=self.app;a.nav.enter('library','film',{'kind':'film'})
        a.list_result({'items':[{'content_key':'old','title':'Old','revision_key':'same'}],'total':1},None)
        token=a.window.getControl(200).items[0].values['teny_action']
        a.set_collection('kids');a.click(200,0,token);self.assertFalse(any(m=='open' for m,p,c in self.client.calls))
        a.click(106,0,token);self.assertNotIn(a.tr('card_actions'),Dialog.messages[-1][1])
        for key in ['files','settings']:self.assertIn(a.tr(key),Dialog.messages[-1][1])
        self.assertNotIn(a.tr('exit_addon'),Dialog.messages[-1][1])
    def test_current_screen_card_token_opens_its_section(self):
        a=self.app;a.render_home();token=a.window.getControl(200).items[0].values['teny_action']
        a.click(200,0,token);self.assertEqual(a.kind,'film');self.assertEqual(a.route,'library')
    def test_input_from_old_overlay_and_old_updates_dialog_does_not_reach_new_owner(self):
        self.stage();a=self.app
        a.handle(('stage_action',13,'previous-session'));self.assertFalse(self.client.calls)
        a.show_updates();serial=a.update_serial
        a.handle(('updates_action',504,serial-1));self.assertIsNotNone(a.updates_window)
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
    def test_resume_cancel_is_explicit_and_session_bound(self):
        self.stage();Dialog.answers=[-1]
        self.app.update_stage({'session_id':'current','phase':'preparing','resume_required':True,'resume':{'index':12,'title':'Saved'}},None)
        self.assertEqual(self.client.calls[-1][1],{'choice':'cancel','session_id':'current'})
        self.assertIn('13',Dialog.messages[-1][0]);self.assertIn('Saved',Dialog.messages[-1][0])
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
        a=self.app;a.render_home();Dialog.answers=[1]
        a.show_copies({'content_key':'work','title':'Work'})
        values=[{'content_key':'work','revision_key':'one','copy_id':'c1','state':'ready','managed_uri':'/one'},
                {'content_key':'work','revision_key':'two','copy_id':'c2','state':'ready','managed_uri':'/two'}]
        self.client.answer('copies',values)
        request=[c for c in self.client.calls if c[0]=='open'][-1][1]['item']
        self.assertEqual(request['copy_id'],'c2');self.assertEqual(request['revision_key'],'two')
    def test_update_manager_handoff_closes_modal_before_launch_and_ignores_old_dialog_reply(self):
        a=self.app;a.show_updates();old=a.update_serial;a.close_updates();a.show_updates()
        a.updates_state({'handoff':'ready'},None,old);self.assertIsNotNone(a.updates_window)
        Window.events=[];a.update_intent='current-intent';a.updates_state({'handoff':'ready','handoff_id':'current-intent'},None,a.update_serial)
        self.assertIsNone(a.updates_window);self.assertEqual(Window.events[:2],['window.close','updates.launch'])
    def test_update_dialog_does_not_call_partial_or_missing_preparation_ready(self):
        a=self.app;a.show_updates()
        value={'available':{'available':True},'release':'1.2.3','prepared':{'one':{'path':'missing'}},'ready':False}
        a.updates_state(value,None);label=a.updates_window.getControl(501).label
        self.assertIn('1.2.3',label);self.assertNotIn(a.tr('update_prepared'),label)
        value.update(ready=True);a.updates_state(value,None)
        self.assertIn(a.tr('update_prepared'),a.updates_window.getControl(501).label)
    def test_error_dialog_and_update_failure_use_localized_summary_without_changing_view(self):
        import copy
        from teny.errors import TenyError
        a=self.app;before=copy.deepcopy(a.nav.current);a.window.focus=104
        a.error(TenyError('transport.tls','UNTRANSLATED_BACKEND_MESSAGE'))
        self.assertEqual(Dialog.messages[-1][0],a.tr('failed'));self.assertTrue(Dialog.messages[-1][1].startswith(a.tr('error.network')))
        self.assertNotIn('UNTRANSLATED_BACKEND_MESSAGE',Dialog.messages[-1][1]);self.assertEqual(a.nav.current,before);self.assertEqual(a.window.focus,104)
        a.show_updates();a.updates_state(None,TenyError('service.request_timeout','UNTRANSLATED_BACKEND_MESSAGE'))
        self.assertTrue(a.updates_window.getControl(501).label.startswith(a.tr('error.service')))
        a.updates_state({'available':{'available':True},'release':'1.2.3','error':{'code':'repository.schema','message':'UNTRANSLATED_BACKEND_MESSAGE'}},None)
        label=a.updates_window.getControl(501).label;self.assertIn(a.tr('error.update'),label);self.assertIn('1.2.3',label);self.assertNotIn('UNTRANSLATED_BACKEND_MESSAGE',label)
    def test_cached_news_read_has_no_date_links_or_extra_dialog_and_keeps_navigation(self):
        import copy
        a=self.app;before=copy.deepcopy(a.nav.current);a.window.focus=104
        item={'id':'one','title':'Заметка','date_published':'2026-01-01T00:00:00Z'}
        def cached(method,params=None,**kwargs):
            self.client.sync_calls.append((method,params or {}));return {'item':item,'body':'Текст заметки'}
        self.client.sync=cached;a.show_news(dict(item,scope_id='public'))
        self.assertEqual(Dialog.messages,[('Заметка','Текст заметки')]);self.assertEqual(a.nav.current,before);self.assertEqual(a.window.focus,104)
        self.assertEqual(self.client.sync_calls,[('news.read',{'id':'one','scope_id':'public'})]);self.assertFalse(self.client.calls)
    def test_news_home_toggle_is_reachable_with_ok_back_and_does_not_disable_fetching(self):
        values=self.settings_backend();values['news_on_home']=True;Dialog.answers=[1,-1]
        self.app.news_settings();self.assertFalse(values['news_on_home'])
        self.assertEqual([p for m,p in self.client.sync_calls if m=='settings.set'],[{'key':'news_on_home','value':False}])
        self.assertTrue(any(self.app.tr('off') in label for label in Dialog.messages[-1][1]))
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
    def test_update_back_cancels_the_same_intent_even_if_open_reply_arrives_late(self):
        a=self.app;a.show_updates();a.updates_action(502);a.updates_action(502)
        requests=[c for c in self.client.calls if c[0]=='updates.open'];self.assertEqual(len(requests),1)
        intent=requests[0][1]['intent_id'];a.close_updates()
        self.assertEqual(self.client.sync_calls[-1],('updates.cancel_handoff',{'intent_id':intent}))
        self.client.answer('updates.open',True)
        self.assertEqual(self.client.calls[-1][:2],('updates.cancel_handoff',{'intent_id':intent}))
        a.show_updates();a.updates_state({'handoff':'ready','handoff_id':intent},None,a.update_serial)
        self.assertIsNotNone(a.updates_window)
    def test_kodi_xml_focus_references_and_main_ids_are_present_in_both_themes(self):
        folder=os.path.join(ROOT,'addons/script.teny.svet/resources/skins/Default/1080i')
        for filename,required in [('Main.xml',{101,103,106,107,108,109,110,114,120,132,200}),('MainLight.xml',{101,103,106,107,108,109,110,114,120,132,200}),('Overlay.xml',{310,311,312,400,401,402,403,404,405,406}),('Updates.xml',{500,501,502,503,504})]:
            if filename=='MainLight.xml':
                with open(os.path.join(folder,'Main.xml')) as source:root=ET.fromstring(light_skin(source.read()))
            else:root=ET.parse(os.path.join(folder,filename)).getroot()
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
