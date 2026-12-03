# -*- coding: utf-8 -*-
from __future__ import absolute_import,division,unicode_literals
import json
import os
import sys
import time
import uuid
import xbmc
import xbmcaddon
import xbmcgui
from .client import Client
from .compat import Queue,Empty,translate_path,text,quote,integer_types
from .localization import Localizer,theme
from .errors import TenyError,require
from . import error_ui
from . import about
from .navigation import Navigation,item_token,action_token,section_kind
from . import ui_launch

STEP={1:'caption_left',2:'caption_right',3:'previous',4:'next',12:'pause',13:'stop',14:'next',15:'previous',16:'ff',17:'rewind',79:'play',229:'toggle'}
BACK=(9,10,92,216,247)
ALPHABET=['']+list('АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ')+['A–Z','#']

class MainWindow(xbmcgui.WindowXML):
    def onInit(self):
        if self.app:self.app.events.put(('main_init',))
    def onClick(self,ident):
        if not self.app:return
        position=self.getControl(130 if ident==130 else 200).getSelectedPosition() if ident in (106,130,200) else -1
        token=None
        if ident in (106,130,200) and position>=0:
            try:token=self.getControl(130 if ident==130 else 200).getSelectedItem().getProperty('teny_action')
            except RuntimeError:return
        self.app.events.put(('click',ident,position,token))
    def onAction(self,action):
        if hasattr(self,'app') and self.app is None:return
        ident=action.getId()
        if ident in BACK:self.app.events.put(('main_back',))
        elif ident==117 and self.getFocusId()==200:self.onClick(106)

class SceneWindow(xbmcgui.WindowXMLDialog):
    def onInit(self):
        if getattr(self,'app',None):self.app.events.put(('scene_init',self.session_id))

class Overlay(xbmcgui.WindowXMLDialog):
    def onInit(self):
        if getattr(self,'app',None):self.app.events.put(('overlay_init',self.session_id,xbmcgui.getCurrentWindowDialogId()))
    def onClick(self,ident):
        if getattr(self,'app',None):self.app.events.put(('stage_click',ident,self.session_id))
    def onAction(self,action):
        if getattr(self,'app',None):self.app.events.put(('stage_action',action.getId(),self.session_id))

class TextWindow(xbmcgui.WindowXMLDialog):
    def onInit(self):self.events.put('init')
    def onAction(self,action):self.events.put(action.getId())
    def onClick(self,ident):self.events.put(7)

class UpdatesDialog(xbmcgui.WindowXMLDialog):
    def onInit(self):self.app.events.put(('updates_init',self.serial))
    def onClick(self,ident):self.app.events.put(('updates_action',ident,self.serial))
    def onAction(self,action):
        if action.getId() in BACK:self.app.events.put(('updates_action',504,self.serial))

class App(object):
    def __init__(self,client=None,addon=None,monitor=None):
        self.addon=addon or xbmcaddon.Addon('script.teny.svet');self.path=translate_path(self.addon.getAddonInfo('path'))
        self.profile=translate_path(self.addon.getAddonInfo('profile'))
        self.events=Queue();self.client=client or Client(self.profile);self.running=True
        self.frontend_id=uuid.uuid4().hex
        self.monitor=monitor or xbmc.Monitor();self.nav=Navigation();self.items=[]
        self.window=None;self.scene=None;self.overlay=None;self.surface=None;self.main_xml=None
        self.frame_key=None;self.state={};self.pending_poll=False;self.last_poll=0;self.last_back=0;self.last_error=None
        self.seq=0;self.resume_dialog=False
        self.white_surface=None
        self.panel_open_last=False
        self.settings={};self.tr=Localizer('ru')
        self.updates_window=None;self.update_poll=False;self.update_last_poll=0
        self.update_serial=0;self.update_parent=None;self.update_intent=None;self.update_opening=False
        self.opening=None;self.open_serial=0;self.active_session=None;self.return_screen=None
        self.home_history_rows=[];self.home_news_rows=[];self.list_total=0
        self.reset_focus=True;self.current_item={}
        self.native_ui=False
        self.control_dialog_active=False;self.last_snapshot_serial=0
        self.caption_key=None;self.caption_binding=False;self.caption_target=None
        self.overlay_window_id=None
        self.caption_turns=[]
        self.exit_to_kodi=False
        self.caption_surface=None;self.caption_image_key=None
        self.notice_revision=None;self.catalogue_notice_changed=False

    @property
    def route(self):return self.nav.current['route']
    @property
    def kind(self):return self.nav.current['kind']
    @property
    def query(self):return self.nav.current['query']
    @property
    def focus_token(self):return self.nav.current['focus']
    @focus_token.setter
    def focus_token(self,value):self.nav.current['focus']=value

    def remember_focus(self):
        if not self.window:return
        try:
            position=self.window.getControl(200).getSelectedPosition()
            if 0<=position<len(self.items):self.focus_token=item_token(self.items[position])
            self.nav.current['position']=max(0,position)
            self.nav.current['focus_control']=self.window.getFocusId()
        except (RuntimeError,AttributeError):pass

    def navigate(self,route,kind=None,query=None,base_query=None):
        self.remember_focus();self.nav.enter(route,kind,query,base_query);self.reset_focus=True
        self.render_current()

    def render_current(self):
        if self.route=='home':self.render_home()
        else:self.reload()

    def prepare(self):
        try:self.client.sync('health',timeout=2)
        except Exception:
            xbmc.executebuiltin('RunScript(service.teny.svet)')
            # Bounded local service startup, no network/server readiness polling.
            for attempt in range(20):
                if self.monitor.waitForAbort(0.1):return
                try:self.client.sync('health',timeout=0.3);break
                except Exception:
                    if attempt==19:raise TenyError('service.unavailable','Не удалось запустить службу дополнения')
        self.settings=self.client.sync('settings.get')['values']
        system=xbmc.getLanguage(xbmc.ISO_639_1,True)
        self.tr=Localizer(self.settings.get('ui_language','auto'),system=system)

    def start(self,settings_only=False,native=True,operation=None):
        self.prepare();self.native_ui=native
        if settings_only:
            try:self.show_settings()
            finally:self.client.close()
            return
        if not native:raise TenyError('ui.invalid_route')
        self.nav.enter('native',push=False)
        try:
            if native and operation:operation()
            while self.running and not self.monitor.abortRequested():
                self.client.pump()
                owner=self.overlay or self.scene or self.window
                if owner and ui_launch.poll(owner,self.frontend_id):self.show_settings()
                while True:
                    try:event=self.events.get_nowait()
                    except Empty:break
                    self.handle(event)
                if not self.running:break
                if native and not (self.scene or self.opening is not None or self.updates_window) and self.client.idle():break
                if self.scene and not self.pending_poll and time.time()-self.last_poll>=0.1:
                    session=self.active_session
                    self.pending_poll=True;self.last_poll=time.time();self.client.submit('snapshot',callback=lambda value,error,session=session:self.update_stage(value,error,session))
                if self.updates_window and not self.update_poll and time.time()-self.update_last_poll>=1:
                    serial=self.update_serial
                    self.update_poll=True;self.update_last_poll=time.time();self.client.submit('updates.state',callback=lambda value,error,serial=serial:self.updates_state(value,error,serial))
                self.monitor.waitForAbort(0.025)
        finally:
            self.close_ui()

    def request_exit(self):
        self.opening=None;self.open_serial+=1;self.nav.renew()
        self.running=False
        self.exit_to_kodi=self.native_ui

    def close_ui(self):
        ui_launch.release(self.overlay or self.scene or self.window,self.frontend_id,xbmcgui)
        try:self.client.sync('frontend.close',{'frontend_id':self.frontend_id},timeout=5)
        except Exception:pass
        scene=self.scene;home=self.exit_to_kodi;self.exit_to_kodi=False
        for window in (self.updates_window,self.overlay,self.window):
            if window:window.app=None;window.close()
        if scene:scene.app=None
        if scene:scene.close()
        if home:
            # Scene is a dialog: close it before activating another window.
            # The underlying catalogue stays active throughout the close.
            xbmc.executebuiltin('ActivateWindow(Home)',True)
        self.updates_window=self.overlay=self.scene=self.window=None
        self.surface=self.white_surface=None
        self.client.close()

    def handle(self,event):
        if not self.running:return
        kind=event[0]
        if self.scene and kind in ('main_init','main_back','click'):return
        if not self.scene and kind in ('stage_click','stage_action','overlay_init'):return
        if not self.updates_window and kind in ('updates_init','updates_action'):return
        if kind in ('stage_click','stage_action') and len(event)>2 and event[2]!=self.active_session:return
        if kind=='overlay_init' and len(event)>1 and event[1]!=self.active_session:return
        if kind=='scene_init' and (not self.scene or event[1]!=self.active_session):return
        if kind=='updates_action' and len(event)>2 and event[2]!=self.update_serial:return
        if kind=='updates_init' and len(event)>1 and event[1]!=self.update_serial:return
        if kind=='main_init':ui_launch.publish(self.window,self.frontend_id);self.render_current()
        elif kind=='scene_init':ui_launch.publish(self.scene,self.frontend_id)
        elif kind=='main_back':self.back()
        elif kind=='click':self.click(event[1],event[2],event[3] if len(event)>3 else None)
        elif kind=='stage_click':self.stage_click(event[1])
        elif kind=='stage_action':self.stage_action(event[1])
        elif kind=='overlay_init':
            self.overlay.getControl(400).setVisible(False)
            if len(event)>2:self.overlay_window_id=event[2]
            ui_launch.publish(self.overlay,self.frontend_id,ident=self.overlay_window_id)
        elif kind=='updates_init':
            self.updates_window.getControl(502).setLabel(self.tr('open_kodi'));self.updates_window.getControl(503).setLabel(self.tr('advanced'));self.updates_window.getControl(504).setLabel(self.tr('back'))
            self.updates_window.setFocusId(502)
        elif kind=='updates_action':self.updates_action(event[1])

    def error(self,error):
        xbmcgui.Dialog().ok(self.tr('failed'),error_ui.message(error,self.tr))

    def keyboard_text(self,title,value='',hidden=False):
        visible=getattr(xbmc,'getCondVisibility',lambda name:False)
        if visible('System.Platform.IOS') or visible('System.Platform.TVOS'):
            from .remote_keyboard import prompt
            layout=self.settings.get('remote_keyboard_layout','auto')
            return prompt(self.path,self.tr(title),text(value),hidden,self.tr,None if layout=='auto' else layout)
        keyboard=xbmc.Keyboard(text(value),self.tr(title),hidden);keyboard.doModal()
        return text(keyboard.getText()) if keyboard.isConfirmed() else None

    def section_art(self,kind):
        kind=section_kind(kind)
        if kind not in ('film','slides','theatre','hands'):kind='theatre'
        base=os.path.join(self.path,'resources/media',kind)
        return base+'.jpg' if os.path.isfile(base+'.jpg') else base+'.png'

    def screen_action(self,item):return 'item:'+str(self.nav.epoch)+':'+action_token(item)

    def fill(self,title,items,selected=None):
        if not self.reset_focus:self.remember_focus();selected=self.focus_token
        selected=selected or self.focus_token
        # A Kodi container must not remain focused while its items are cleared.
        # Header 101 exists even before the first asynchronous listing arrives.
        self.window.setFocusId(101)
        self.items=items;control=self.window.getControl(200);control.reset()
        values=[]
        for item in items:
            entry=xbmcgui.ListItem(label=item.get('title',''),label2=item.get('description',''))
            art=item.get('art') or self.section_art(item.get('kind') or self.kind)
            if item.get('path') and item.get('cover'):
                art='zip://'+quote(item['path'],safe='')+'/'+item['cover']
            entry.setArt({'icon':art,'thumb':art});entry.setProperty('content_key',item_token(item));entry.setProperty('teny_action',self.screen_action(item));values.append(entry)
        control.addItems(values)
        self.window.getControl(110).setLabel(title)
        self.window.setProperty('teny.brandline',self.tr('brandline'))
        self.window.setProperty('teny.navigation_hint',self.tr('navigation_hint'))
        if self.route=='home':self.window.setProperty('teny.navigation_hint',self.tr('navigation_hint_home'))
        self.window.setProperty('teny.backdrop',self.section_art(self.kind))
        for ident,key in [(101,'home'),(103,'search'),(106,'more'),(107,'shows'),(108,'figure'),(109,'lessons')]:self.window.getControl(ident).setLabel(self.tr(key))
        self.window.getControl(113).setLabel(self.tr('exit'))
        hands=self.route=='library' and section_kind(self.kind)=='hands'
        self.window.setProperty('teny.hands_tabs','true' if hands else 'false')
        self.window.getControl(120).setVisible(hands)
        active=108 if self.kind=='figure' else 109 if self.query.get('hand_type')=='lesson' else 107
        self.window.setProperty('teny.hands_tab',str(active))
        alphabet=self.route=='library'
        self.window.setProperty('teny.alphabet','true' if alphabet else 'false')
        ribbon=self.window.getControl(130);ribbon.reset();letters=[]
        for letter in ALPHABET:
            entry=xbmcgui.ListItem(label=letter or self.tr('all'))
            entry.setProperty('teny_action','initial:'+str(self.nav.epoch)+':'+letter)
            entry.setProperty('teny_active','true' if letter==self.query.get('initial','') else 'false');letters.append(entry)
        ribbon.addItems(letters);ribbon.selectItem(ALPHABET.index(self.query.get('initial','')) if self.query.get('initial','') in ALPHABET else 0)
        ribbon.setPosition(606,246 if hands else 184);self.window.getControl(131).setPosition(392,246 if hands else 184)
        self.window.getControl(131).setLabel(self.tr('filters'));self.window.getControl(131).setVisible(alphabet);ribbon.setVisible(alphabet)
        self.window.getControl(132).setPosition(96,246 if hands else 184);self.window.getControl(132).setLabel(self.tr('all_kids'));self.window.getControl(132).setVisible(alphabet)
        top=302 if hands else 240 if alphabet else 184
        control.setPosition(96,top);control.setHeight(988-top)
        if hands:self.window.getControl(active).setLabel('● '+self.tr({107:'shows',108:'figure',109:'lessons'}[active]))
        fallback=min(self.nav.current.get('position',0),max(0,len(items)-1))
        position=next((i for i,item in enumerate(items) if item_token(item)==selected),fallback)
        if items:control.selectItem(position)
        focus=self.nav.current.get('focus_control',200)
        self.window.setFocusId(focus if focus in (101,103,106,113,200) or hands and focus in (107,108,109) or alphabet and focus in (130,131,132) else 200)
        self.reset_focus=False

    def render_home(self):
        epoch=self.nav.renew();self.home_history_rows=[];self.home_news_rows=[]
        self.compose_home()
        self.client.submit('history',callback=lambda value,error:self.home_history(value,error,epoch))
        self.client.submit('news.list',callback=lambda value,error:self.home_news(value,error,epoch))

    def compose_home(self):
        items=[{'title':self.tr(k),'description':self.tr(k+'_description'),'route':'section','section':k,'art':self.section_art(k)} for k in ('film','slides','theatre','hands')]
        latest={}
        for record in self.home_history_rows:
            kind=section_kind(record['kind'])
            if kind not in latest:latest[kind]=record
        for kind in ('film','slides','theatre','hands'):
            record=latest.get(kind)
            if record is None:continue
            metadata=json.loads(record['metadata_json'])
            items.append({'title':self.tr('continue')+': '+metadata.get('title',''),'route':'open','content_key':record['content_key'],
                          'revision_key':record['revision_key'],'copy_id':record.get('copy_id'),'kind':kind,'path':metadata.get('path'),'resume':True})
        for item in self.home_news_rows:items.append(item)
        self.window.setProperty('teny.context','')
        self.fill(self.tr('title'),items,self.focus_token)

    def home_history(self,history,error,epoch=None):
        if error or self.route!='home' or epoch is not None and not self.nav.accepts(epoch):return
        self.home_history_rows=history;self.compose_home()

    def home_news(self,result,error,epoch=None):
        if error or self.route!='home' or epoch is not None and not self.nav.accepts(epoch):return
        unread=set(result['unread']);self.home_news_rows=[]
        for item in result['items'][:3]:
            self.home_news_rows.append({'title':('● ' if item['id'] in unread else '')+item['title'],'description':item.get('summary',''),
                          'route':'news','id':item['id'],'scope_id':result['scope_id'],'content_key':'news:'+item['id']})
        self.compose_home()

    def show_news(self,item):
        # This reads the actor's durable snapshot only, without network I/O.
        value=self.client.sync('news.read',{'scope_id':item['scope_id'],'id':item['id']})
        xbmcgui.Dialog().textviewer(value['item']['title'],value['body'])

    def section(self,kind,hand_type=None,tab=False):
        if kind=='hands' and hand_type is None:hand_type='show'
        query=dict(self.query) if tab and section_kind(self.kind)=='hands' else {}
        query.pop('hand_type',None);query.pop('offset',None);query['kind']=kind
        if hand_type:query['hand_type']=hand_type
        self.remember_focus();self.nav.enter('library',kind,query,push=not tab);self.reset_focus=True
        if tab:self.nav.current['focus_control']=108 if kind=='figure' else 109 if hand_type=='lesson' else 107
        epoch=self.nav.epoch
        def entered(value,error):
            if not self.nav.accepts(epoch):return
            if error:return self.error(error)
            if not tab and isinstance(value,dict):
                self.query.update({k:v for k,v in value.get('entry_query',{}).items() if k in ('collection','topic')})
            self.nav.current['base_query']={'kind':kind}
            if hand_type:self.nav.current['base_query']['hand_type']=hand_type
            if self.query.get('collection')=='kids':self.nav.current['base_query']['collection']='kids'
            self.reload()
        self.client.submit('catalog.enter',{'kind':kind},entered)

    def reload(self):
        epoch=self.nav.renew();query=dict(self.query)
        self.client.submit('catalog.query',dict(query,limit=60),lambda value,error:self.list_result(value,error,epoch,query))
    def list_result(self,result,error,epoch=None,query=None):
        if epoch is not None and not self.nav.accepts(epoch):return
        if self.route not in ('library','search'):return
        if error:return self.error(error)
        query=query if query is not None else self.query
        self.list_total=result.get('total',len(result['items']))
        items=result['items']
        if not items:items=[{'title':self.tr('no_materials'),'route':'files'}]
        active=[self.filter_label(k,query[k]) for k in sorted(query) if k not in ('kind','hand_type','offset','collection','topic') and query[k] not in ('',None,[])]
        offset=int(query.get('offset',0))
        if offset>0:items=[{'title':self.tr('previous_page'),'route':'page','offset':max(0,offset-60),'id':'previous'}]+items
        if offset+60<self.list_total:items.append({'title':self.tr('next_page'),'route':'page','offset':offset+60,'id':'next'})
        title='search' if self.route=='search' else 'hands' if section_kind(self.kind)=='hands' else self.kind or 'library'
        path=[self.tr(title),self.tr('kids' if query.get('collection')=='kids' else 'all_works')]
        if query.get('topic'):path.append(self.tr('topic_'+query['topic']))
        self.window.setProperty('teny.context',' · '.join([' → '.join(path)]+active))
        self.fill(self.tr(title),items,self.focus_token)

    def filter_label(self,key,value):
        if key=='sound_types':value=', '.join(self.tr('sound_'+v) for v in value)
        elif key=='with_sound':value=self.tr('on' if value else 'off')
        elif key=='collection' and value=='kids':value=self.tr('kids')
        elif key=='topic':value=self.tr('topic_'+value)
        elif key=='sort':value=self.tr('sort_'+value)
        return self.tr(key)+': '+text(value)

    def library_menu(self,position):
        item=self.items[position] if 0<=position<len(self.items) else None
        keys=(['filters'] if self.route in ('library','search') else [])+['files','settings','updates','refresh','news']
        if item and item.get('content_key') and item.get('route')!='news':keys.insert(0,'card_actions')
        heading=self.tr('more')+(' · '+item.get('title','') if item and item.get('content_key') else '')
        selected=xbmcgui.Dialog().select(heading,[self.tr(k) for k in keys])
        if selected<0:return
        key=keys[selected]
        if key=='card_actions':self.card_actions(item)
        elif key=='files':self.open_file()
        elif key=='settings':self.show_settings()
        elif key=='updates':self.show_updates()
        elif key=='filters':self.filter_dialog()
        elif key=='refresh':self.client.submit('catalog.refresh',callback=lambda value,error:self.error(error) if error else xbmcgui.Dialog().notification(self.tr('library'),self.tr('loading')))
        elif key=='news':self.news_list()

    def choose_collection(self):
        selected=xbmcgui.Dialog().select(self.tr('collection'),[self.tr('all_works'),self.tr('kids')],preselect=1 if self.query.get('collection')=='kids' else 0)
        if selected<0:return
        self.set_collection('kids' if selected==1 else '')

    def set_collection(self,value):
        if value==self.query.get('collection',''):return
        self.remember_focus()
        for query in (self.query,self.nav.current['base_query']):
            if value:query['collection']=value
            else:query.pop('collection',None)
            query.pop('topic',None);query.pop('offset',None)
        self.nav.current['position']=0;self.focus_token=None;self.reset_focus=True
        self.reload()

    def filter_dialog(self,field=None):
        from .catalog import SOUND_TYPES
        keys=['collection','topic','year','author','artist','sound_types','source','initial','sort','reset']
        if field is None:
            selected=xbmcgui.Dialog().select(self.tr('filters'),[self.tr(k) for k in keys])
            if selected<0:return
            key=keys[selected]
        else:
            if field not in keys:raise TenyError('ui.invalid_route')
            key=field
        if self.route not in ('library','search'):
            self.remember_focus();self.nav.enter('search');self.reset_focus=True
        if key=='reset':self.nav.reset_filters();self.reload();return
        if key=='collection':self.choose_collection();return
        if key=='sound_types':
            indexes=xbmcgui.Dialog().multiselect(self.tr('with_sound'),[self.tr('sound_'+k) for k in SOUND_TYPES])
            if indexes is None:return
            self.query[key]=[SOUND_TYPES[i] for i in indexes]
        else:
            if key=='topic':
                try:topics=self.client.sync('catalog.topics',{'kind':self.kind,'collection':self.query.get('collection')})['topics']
                except Exception as error:return self.error(error)
                values=['']+topics;labels=[self.tr('all_kids_topics' if self.query.get('collection')=='kids' else 'all')]+[self.tr('topic_'+t) for t in values[1:]]
            elif key=='sort':values=['title','year_desc','year_asc'];labels=[self.tr('sort_'+k) for k in values]
            else:
                try:facets=self.client.sync('catalog.facets',{'kind':self.kind})
                except Exception as error:return self.error(error)
                values=['']+facets[key];labels=[self.tr('all')]+values[1:]
            choice=xbmcgui.Dialog().select(self.tr(key),labels,preselect=values.index(self.query.get(key,'')) if self.query.get(key,'') in values else 0)
            if choice<0:return
            if values[choice]:self.query[key]=values[choice]
            else:self.query.pop(key,None)
        self.query.pop('offset',None);self.reload()

    def show_jobs(self):
        try:jobs=self.client.sync('jobs')
        except Exception as error:return self.error(error)
        if not jobs:xbmcgui.Dialog().ok(self.tr('download_queue'),self.tr('no_jobs'));return
        labels=[]
        for job in jobs:
            progress=str(int(job['done']*100/job['total']))+'%' if job.get('total') else str(job.get('done',0))
            state=self.tr(job['state'])
            if state==job['state']:state=self.tr('failed' if job.get('error') else 'preparing')
            labels.append(error_ui.job_label(job['kind'],self.tr)+' · '+state+' · '+progress)
        selected=xbmcgui.Dialog().select(self.tr('download_queue'),labels)
        if selected>=0:
            job=jobs[selected]
            if job['state'] in ('queued','running'):
                if xbmcgui.Dialog().yesno(self.tr('cancel'),labels[selected]):self.client.submit('job.cancel',{'job_id':job['id']})
            elif job['kind'] in ('download','voice.import') and job['state'] in ('failed','cancelled','interrupted'):
                options=['retry','info']
                if (job.get('error') or {}).get('code','').startswith('storage.') and job.get('plan',{}).get('root',{}).get('uri'):options+=['save_internal','configure_storage']
                if job.get('plan',{}).get('staging_bundle'):options.append('discard_download')
                choice=xbmcgui.Dialog().select(self.tr('download_queue'),[self.tr(k) for k in options]);key=options[choice] if choice>=0 else None
                if key in ('retry','save_internal'):
                    params={'job_id':job['id']}
                    if key=='save_internal':
                        if not xbmcgui.Dialog().yesno(self.tr('save_internal'),self.tr('save_internal_confirm')):return
                        params['use_internal']=True
                    if job['kind']=='voice.import':
                        if self.authorize_settings():
                            try:self.loading_result(self.client.sync('job.retry',params),None)
                            finally:self.client.sync('settings.close')
                    else:self.client.submit('job.retry',params,self.loading_result)
                elif key=='info' and job.get('error'):self.error(TenyError(job['error']['code'],job['error'].get('message','')))
                elif key=='configure_storage':self.show_settings(section='storage')
                elif key=='discard_download' and xbmcgui.Dialog().yesno(self.tr(key),self.tr('discard_download_confirm')):
                    if job['kind']=='voice.import':
                        if self.authorize_settings():
                            try:self.loading_result(self.client.sync('job.discard',{'job_id':job['id']}),None)
                            finally:self.client.sync('settings.close')
                    else:self.client.submit('job.discard',{'job_id':job['id']},self.loading_result)
            elif job.get('error'):self.error(TenyError(job['error']['code'],job['error'].get('message','')))

    def news_list(self):
        value=self.client.sync('news.list')
        if not value['items']:xbmcgui.Dialog().ok(self.tr('news'),self.tr('empty_news'));return
        selected=xbmcgui.Dialog().select(self.tr('news'),[i['title'] for i in value['items']])
        if selected>=0:self.show_news(dict(value['items'][selected],scope_id=value['scope_id']))

    def news_settings(self):
        while self.running:
            self.refresh_settings()
            labels=[self.tr('news'),self.tr('show_on_home')+' · '+self.tr('on' if self.settings.get('news_on_home',True) else 'off')]
            choice=self.settings_select('news',['news','show_on_home'],labels)
            if choice<0:return
            if choice==0:self.news_list()
            elif choice==1:self.set_setting('news_on_home',not self.settings.get('news_on_home',True))

    def click(self,ident,position,token=None):
        self.last_back=0
        if ident in (106,200) and token:
            position=next((i for i,item in enumerate(self.items) if self.screen_action(item)==token),-1)
            if position<0 and ident==200:return
        if ident==101:self.opening=None;self.nav.home();self.reset_focus=True;self.render_home()
        elif ident==102:self.open_file()
        elif ident==103:
            value=self.keyboard_text('search',self.query.get('q',''))
            if value is not None:self.navigate('search',query={'q':value})
        elif ident==104:self.show_settings()
        elif ident==105:self.show_updates()
        elif ident==106:self.library_menu(position)
        elif ident==113:self.request_exit()
        elif ident==131 and self.route=='library':self.filter_dialog()
        elif ident==132 and self.route=='library':self.choose_collection()
        elif ident==130 and self.route=='library' and 0<=position<len(ALPHABET):
            letter=ALPHABET[position]
            if token!='initial:'+str(self.nav.epoch)+':'+letter:return
            self.remember_focus()
            if letter:self.query['initial']=letter
            else:self.query.pop('initial',None)
            self.query.pop('offset',None);self.nav.current['focus_control']=130;self.nav.current['position']=0
            self.focus_token=None;self.reset_focus=True;self.reload()
        elif ident in (107,108,109) and self.route=='library' and section_kind(self.kind)=='hands':
            self.section('figure' if ident==108 else 'hands','lesson' if ident==109 else None,tab=True)
        elif ident==200 and 0<=position<len(self.items):
            item=self.items[position];route=item.get('route')
            if route=='section':self.section(item['section'])
            elif route=='hands_type':self.section(item['section'],item.get('hand_type'))
            elif route=='files':self.open_file()
            elif route=='news':self.show_news(item)
            elif route=='page':self.query['offset']=item['offset'];self.focus_token=None;self.nav.current['position']=0;self.reset_focus=True;self.reload()
            else:self.open_item(item)

    def open_file(self):
        value=xbmcgui.Dialog().browse(1,self.tr('files'),'files','.teny|.teny-hands|.teny-figure|.teny-voice|.teny-film-voice|.cbz|.zip|.json|.png|.jpg|.jpeg|.webp',False,False,self.settings.get('read_folder',''))
        if value:
            if value.lower().endswith(('.teny-voice','.teny-film-voice')):self.import_voice_file(value)
            else:self.open_item({'path':value,'title':os.path.basename(value),'kind':self.kind or 'film'})

    def import_voice_file(self,path=None,protected=False):
        try:
            if not protected and not self.authorize_settings():return
            path=path or xbmcgui.Dialog().browse(1,self.tr('voice'),'files','.teny-voice|.teny-film-voice|.teny|.zip',False,False,self.settings.get('read_folder',''))
            if path:self.loading_result(self.client.sync('voice.import',{'path':path}),None)
        finally:
            if not protected:self.client.sync('settings.close')

    def open_item(self,item):
        if self.opening is not None:return
        self.remember_focus();self.focus_token=item_token(item);self.return_screen=self.nav.snapshot()
        self.open_serial+=1;serial=self.open_serial;epoch=self.nav.epoch;self.opening=serial
        def opened(result,error):
            if not self.running or self.opening!=serial or not self.nav.accepts(epoch):
                if self.opening==serial:self.opening=None
                if result and result.get('session_id'):self.client.submit('command',{'command':'close','session_id':result['session_id']})
                return
            self.opening=None
            if error:return self.error(error)
            self.current_item=item;self.active_session=result.get('session_id');self.nav.renew()
            self.last_snapshot_serial=result.get('snapshot_serial',0);self.caption_key=None;self.caption_target=None;self.overlay_window_id=None
            self.caption_surface=None;self.caption_image_key=None
            if self.window:self.window.close()
            self.scene=SceneWindow('Scene.xml',self.path,'Default','1080i');self.scene.app=self;self.scene.session_id=self.active_session;self.scene.show()
            filename='OverlayLight.xml' if theme(self.settings.get('theme','auto'))=='light' else 'Overlay.xml'
            self.overlay=Overlay(filename,self.path,'Default','1080i');self.overlay.app=self;self.overlay.session_id=self.active_session;self.overlay.show()
            self.state=result;self.frame_key=None
            self.notice_revision=result.get('notice_revision')
        request={'item':item,'resume':item.get('resume'),'frontend_id':self.frontend_id}
        if self.query.get('with_sound'):request['prefer_audio']=True
        self.client.submit('open',request,opened)

    def command(self,name,**params):
        if not self.active_session:return
        self.seq+=1
        params.update(command=name,command_id=uuid.uuid4().hex,origin='ui',seq=self.seq)
        params['session_id']=self.active_session
        session=self.active_session
        self.client.submit('command',params,lambda state,error:self.command_result(state,error,session))
    def command_result(self,state,error,expected_session=None):
        if expected_session is not None and expected_session!=self.active_session:return
        if error and self.active_session:self.error(error)
        elif state and state.get('session_id')==self.active_session and self.accept_snapshot(state):self.state=state

    def accept_snapshot(self,state):
        serial=state.get('snapshot_serial',0)
        if serial and serial<self.last_snapshot_serial:return False
        if serial:self.last_snapshot_serial=serial
        revision=state.get('notice_revision')
        if revision is not None:
            if self.notice_revision is not None and revision!=self.notice_revision:self.catalogue_notice_changed=True
            self.notice_revision=revision
        return True

    def command_sync(self,name,**params):
        self.seq+=1
        params.update(command=name,command_id=uuid.uuid4().hex,origin='ui',seq=self.seq,session_id=self.active_session)
        state=self.client.sync('command',params)
        if state and state.get('session_id')==self.active_session and self.accept_snapshot(state):self.state=state
        return state

    def update_stage(self,state,error,expected_session=None):
        if expected_session is not None and expected_session!=self.active_session:return
        self.pending_poll=False
        if error:
            if self.last_error!=text(error):self.last_error=text(error);self.error(error)
            return
        if not self.scene:return
        if state.get('phase')=='closed' and not state.get('session_id'):self.leave_stage();return
        if state.get('session_id')!=self.active_session:
            if self.native_ui:self.leave_stage()
            return
        if not self.accept_snapshot(state):return
        self.state=state
        if state.get('phase')=='closed':self.leave_stage();return
        self.scene.getControl(219).setVisible(state.get('kind') in ('figure','lesson'))
        if state.get('white_field'):
            if self.white_surface is None:
                self.white_surface=xbmcgui.ControlImage(0,0,1920,1080,os.path.join(self.path,'resources/media/white.png'))
                self.scene.addControl(self.white_surface)
            for ident in (310,311,312,315,400):self.overlay.getControl(ident).setVisible(False)
            self.overlay.setProperty('teny.captions_visible','false')
            self.panel_open_last=False
            return
        if self.white_surface is not None:
            self.scene.removeControl(self.white_surface);self.white_surface=None
        for ident in (310,311,312):self.overlay.getControl(ident).setVisible(True)
        if state.get('resume_required') and not self.resume_dialog:
            self.resume_dialog=True
            resume=state.get('resume') or {};title=resume.get('title') or self.current_item.get('title','')
            position=str(int(resume.get('index',0))+1)
            choice=xbmcgui.Dialog().select(self.tr('resume_question')+' · '+title+' · '+self.tr('position')+' '+position,[self.tr('continue'),self.tr('restart'),self.tr('cancel')])
            session=self.active_session
            self.client.submit('resume.choose',{'choice':'resume' if choice==0 else 'restart' if choice==1 else 'cancel','session_id':session},lambda value,error:self.command_result(value,error,session))
            self.resume_dialog=False;return
        if state.get('error') and state['error']!=self.last_error:
            self.last_error=state['error'];self.error(TenyError(state['error']['code'],state['error'].get('message','')))
        frame=state.get('frame');key=(frame,state.get('frame_generation'),state.get('sequence'))
        if frame and key!=self.frame_key:
            # Initial local filename + addControl allocates synchronously; setImage is not the barrier.
            new=xbmcgui.ControlImage(96,60,1728,810,frame,aspectRatio=2)
            try:self.scene.addControl(new)
            except (RuntimeError,IOError):
                self.error(TenyError('playback.frame_publication_failed'));return
            previous=self.surface;self.surface=new;self.frame_key=key
            if previous:self.scene.removeControl(previous)
            self.client.submit('frame_published',{'generation':state['frame_generation'],'sequence':state['sequence'],'session_id':self.active_session})
        opened=bool(state.get('control_open'));control=self.overlay.getControl(400);control.setVisible(opened and not self.native_ui)
        count=state.get('unit_count',0);kind=state.get('kind')
        transport=state.get('phase') not in ('closed','final','error') and (state.get('phase')!='preparing' or bool(count))
        self.overlay.getControl(401).setEnabled(transport)
        self.overlay.getControl(402).setEnabled(bool(count) and kind not in ('video','figure'))
        if opened and not self.panel_open_last and not self.native_ui:self.overlay.setFocusId(401)
        if opened and not self.native_ui and (self.overlay.getFocusId()==401 and not transport or self.overlay.getFocusId()==402 and (not count or kind in ('video','figure'))):self.overlay.setFocusId(405)
        show_dialog=opened and not self.panel_open_last and self.native_ui and not self.control_dialog_active
        self.panel_open_last=opened
        self.draw_caption(state)
        self.overlay.getControl(311).setLabel((state.get('current') or {}).get('title',''))
        for ident,label in [(401,'play' if state.get('explicit_pause') or state.get('transport_intent')=='stopped' else 'pause'),(402,'mode'),(403,'sound'),(404,'text'),(405,'more'),(406,'stop')]:self.overlay.getControl(ident).setLabel(self.tr(label))
        status=self.tr('preparing') if state.get('phase')=='preparing' else self.tr('complete') if state.get('phase')=='final' else self.tr('viewer_stopped') if state.get('transport_intent')=='stopped' else self.tr('pause') if state.get('explicit_pause') else ''
        if count:status=str(state.get('index',0)+1)+' / '+str(count)+(' · '+status if status else '')
        self.overlay.getControl(312).setLabel(status)
        self.draw_preparation(state)
        if show_dialog:self.control_dialog()

    def draw_preparation(self,state):
        pending=state.get('preparation')
        if pending and pending.get('generation')!=state.get('generation'):pending=None
        if state.get('phase') in ('closed','final','error'):pending=None
        self.overlay.setProperty('teny.loading','true' if pending else 'false')
        total=pending.get('total') if pending else None
        known=isinstance(total,integer_types+(float,)) and total>0
        self.overlay.setProperty('teny.loading_determinate','true' if pending and known else 'false')
        self.overlay.setProperty('teny.loading_indeterminate','true' if pending and not known else 'false')
        if not pending:return
        stage=pending.get('stage')
        label=self.tr('loading_soundtrack' if stage=='audio' else 'preparing_sound' if stage in ('audio_prepare','audio_buffer') else 'preparing' if stage=='text' else 'loading')
        if known:
            percent=max(0,min(100,int(100.*pending.get('done',0)/total)))
            self.overlay.getControl(321).setPercent(percent);label+=' · '+str(percent)+'%'
        self.overlay.getControl(322).setLabel(label)

    def caption_metrics(self):
        layout=self.state.get('caption_layout')
        if layout:return layout['page_count'],layout['page']
        try:
            count=int(xbmc.getInfoLabel('Container(310).NumPages') or 0)
            page=int(xbmc.getInfoLabel('Container(310).CurrentPage') or 1)-1
            return count,max(0,page)
        except (ValueError,TypeError):return 0,0

    def draw_caption(self,state):
        caption=state.get('caption','');cue=state.get('caption_cue') or {}
        layout=state.get('caption_layout')
        self.overlay.setProperty('teny.caption_panel','true' if caption else 'false')
        if layout:
            key=(self.active_session,state.get('generation'),layout['key'],layout['page'])
            self.overlay.getControl(310).setVisible(False);self.overlay.setProperty('teny.captions_visible','false')
            if key!=self.caption_image_key:
                new=xbmcgui.ControlImage(140,910,1640,145,layout['path'],aspectRatio=2)
                self.overlay.addControl(new);previous=self.caption_surface;self.caption_surface=new;self.caption_image_key=key
                if previous:self.overlay.removeControl(previous)
            self.caption_surface.setVisible(True);self.caption_binding=False;self.caption_turns=[];self.caption_target=None
            self.overlay.getControl(315).setVisible(layout['page_count']>1);self.overlay.getControl(315).setLabel(str(layout['page']+1)+' / '+str(layout['page_count']))
            return
        if self.caption_surface:self.caption_surface.setVisible(False)
        key=(self.active_session,state.get('generation'),cue.get('id'),cue.get('index'),caption)
        box=self.overlay.getControl(310);box.setVisible(bool(caption))
        self.overlay.setProperty('teny.captions_visible','true' if caption else 'false')
        if key!=self.caption_key:
            self.caption_key=key;self.caption_binding=True;self.caption_target=None
            self.caption_turns=[entry for entry in self.caption_turns if entry[0]==key]
            box.setText(caption)
            self.overlay.getControl(315).setVisible(False)
            return
        if not self.native_ui:return
        # Text layout occurs in Kodi's next GUI Process pass. Read its own
        # measured pages on a subsequent controller turn, never guess width.
        if self.caption_binding:self.caption_binding=False;return
        count,current=self.caption_metrics()
        if not caption or not count:return
        if self.caption_turns:
            queued,direction=self.caption_turns.pop(0)
            if queued==key:self.turn_caption(direction);return
        if state.get('caption_manual'):
            wanted=state.get('caption_visual_page',0)
            wanted=count-1 if wanted<0 else min(wanted,count-1)
        else:
            start,end=cue.get('start_ms',0),cue.get('end_ms',0)
            fraction=max(0.,state.get('time_ms',0)-start)/max(1.,end-start)
            wanted=min(count-1,int(fraction*count)) if cue else 0
        target=(key,count,wanted)
        if target!=self.caption_target:
            window=self.overlay_window_id
            if window is None:return
            if wanted!=current:
                # The native last page clamps to rows-pageSize. A relative
                # PageUp can then skip a numbered page; anchor at zero first.
                for step in range(current+1):xbmc.executebuiltin('Control.Message(313,pageup,'+str(window)+')')
                for step in range(wanted):xbmc.executebuiltin('Control.Message(313,pagedown,'+str(window)+')')
            self.caption_target=target
        self.overlay.getControl(315).setVisible(count>1)
        self.overlay.getControl(315).setLabel(str(wanted+1)+' / '+str(count))

    def turn_caption(self,direction):
        if self.state.get('kind') not in ('theatre','hands'):
            self.command('caption_right' if direction>0 else 'caption_left');return
        if not self.state.get('caption') or not self.state.get('text_enabled',True):return
        count,page=self.caption_metrics()
        if self.caption_binding or not count:
            self.caption_turns.append((self.caption_key,direction));return
        if self.caption_target and self.caption_target[0]==self.caption_key and self.caption_target[1]==count:page=self.caption_target[2]
        cue=self.state.get('caption_cue') or {}
        self.command_sync('caption_turn',direction=direction,page=min(page,count-1),page_count=count,
                          generation=self.state.get('generation'),cue_index=cue.get('index',0))
        self.draw_caption(self.state)

    def control_dialog(self):
        self.control_dialog_active=True;selected='play';session=self.active_session
        try:
            while self.running and session==self.active_session and not self.monitor.abortRequested():
                state=self.client.sync('snapshot')
                if state.get('session_id')!=session or state.get('phase')=='closed':return
                self.update_stage(state,None,session)
                count=state.get('unit_count',0);kind=state.get('kind')
                options=[]
                if state.get('phase')=='final' and state.get('next_part'):options.append('collection_next')
                if state.get('phase') not in ('final','error') and (state.get('phase')!='preparing' or count):options+=['play']
                if count>1 and kind not in ('video','figure'):options.append('mode')
                if count:options.append('sound')
                if state.get('text_available'):options.append('text')
                options.append('more')
                options+=['close_work']
                heading=self.tr('viewer_control')+' · '+((state.get('current') or {}).get('title') or self.current_item.get('title',''))
                resume=state.get('explicit_pause') or state.get('transport_intent')=='stopped'
                labels=[self.tr('pause' if k=='play' and not resume else k) for k in options]
                choice=xbmcgui.Dialog().select(heading,labels,preselect=options.index(selected) if selected in options else 0)
                if choice<0:return
                selected=options[choice]
                if selected=='play':self.command_sync('play' if resume else 'pause');return
                if selected=='collection_next':self.open_next_part();return
                if selected=='close_work':
                    # The returned selection can still have a closing
                    # animation. Kodi refuses window activation while it is
                    # modal; finish only this dialog before leaving Scene.
                    xbmc.executebuiltin('Dialog.Close(selectdialog,true)',True)
                    self.command_sync('close');return
                if selected=='sound':self.sound_dialog()
                elif selected=='text':self.text_dialog()
                elif selected=='mode':self.mode_dialog()
                elif selected=='more':self.more_dialog()
        finally:
            if self.running and not self.monitor.abortRequested() and session==self.active_session and self.state.get('phase')!='closed' and self.state.get('control_open'):self.command_sync('close_control')
            self.control_dialog_active=False;self.panel_open_last=False
            if self.overlay:self.overlay.setFocusId(399)

    def text_dialog(self):
        selected='text_enabled'
        while self.running:
            enabled=self.state.get('text_enabled',True)
            values=self.state.get('text_preferences',{});languages=self.client.sync('text.languages')
            keys=['text_enabled','text_size','text_font','text_initials']
            if len(languages['languages'])>1:keys.append('text_language')
            keys+=['caption_global','full_text']
            labels=[self.tr(key) for key in keys]
            for i,key in enumerate(keys):
                if key=='text_enabled':labels[i]+=' · '+self.tr('on' if enabled else 'off')
                elif key=='text_size':labels[i]+=' · '+str(values.get('text_size',32))
                elif key=='text_font':labels[i]+=' · '+self.tr('font_'+values.get('text_font','package'))
                elif key=='text_initials':labels[i]+=' · '+self.tr('on' if values.get('text_initials',True) else 'off')
                elif key=='text_language':labels[i]+=' · '+str(languages['selected'])
            choice=xbmcgui.Dialog().select(self.tr('text'),labels,preselect=keys.index(selected) if selected in keys else 0)
            if choice<0:return
            selected=keys[choice]
            if selected=='text_enabled':self.command_sync('text_enabled',enabled=not enabled)
            elif selected=='caption_global':self.command_sync('text_reset')
            elif selected=='full_text':self.show_full_text()
            elif selected=='text_initials':self.command_sync('text_preference',key=selected,value=not values.get(selected,True))
            else:
                if selected=='text_size':options=[24,32,40,48];labels=[str(v) for v in options];current=values.get(selected,32)
                elif selected=='text_font':options=['package','standard'];labels=[self.tr('font_'+v) for v in options];current=values.get(selected,'package')
                else:options=languages['languages'];labels=options;current=languages['selected']
                answer=xbmcgui.Dialog().select(self.tr(selected),labels,preselect=options.index(current) if current in options else 0)
                if answer>=0:self.command_sync('text_preference',key=selected,value=options[answer])

    def stage_action(self,ident):
        if self.state.get('white_field'):
            if ident in BACK or ident==7:self.command('leave_white')
            return
        if ident in BACK:
            if self.state.get('control_open'):self.command('close_control')
            else:self.command('close')
        elif ident==7 and not self.state.get('control_open'):
            self.command('open_control')
        elif self.native_ui and not self.state.get('control_open') and ident in (1,2):self.turn_caption(1 if ident==2 else -1)
        elif not self.state.get('control_open') and ident in STEP:self.command(STEP[ident])
        elif ident in (12,13,14,15,16,17,79,229):self.command(STEP[ident])

    def stage_click(self,ident):
        if not self.panel_open_last or self.state.get('white_field'):return
        if ident==401 and self.state.get('phase') not in ('closed','final','error') and (self.state.get('phase')!='preparing' or self.state.get('unit_count')):self.command('play' if self.state.get('explicit_pause') or self.state.get('transport_intent')=='stopped' else 'pause')
        elif ident==402:
            if not self.state.get('unit_count') or self.state.get('kind') in ('video','figure'):return
            value=xbmcgui.Dialog().select(self.tr('mode'),[self.tr('manual'),self.tr('auto')])
            if value>=0:self.command('set_mode',mode='manual' if value==0 else 'auto')
        elif ident==403:self.sound_dialog()
        elif ident==404:self.show_full_text()
        elif ident==405:self.more_dialog()
        elif ident==406:self.command('stop')

    def modal(self,owner,operation):
        session=self.active_session
        try:focus=self.overlay.getFocusId()
        except (AttributeError,RuntimeError):focus=403 if owner=='sound' else 405
        self.client.sync('command',{'command':'modal_enter','owner':owner,'focus':focus,'session_id':session})
        try:return operation()
        finally:
            def returned(value,error):
                if session!=self.active_session:return
                if error:return self.error(error)
                if session==self.active_session and self.overlay and self.panel_open_last and not self.native_ui:self.overlay.setFocusId(focus)
            self.client.submit('command',{'command':'modal_leave','owner':owner,'session_id':session},returned)

    def sound_dialog(self):
        def operation():
            from .sfx import projector_applicable
            options=['music_gain','music_source']
            if self.state.get('kind')!='slides':options[0:0]=['voice','voice_gain']
            voices=self.client.sync('voice.options')
            if voices.get('error'):options.append('retry')
            if voices.get('variants'):options[0:0]=['voice_language','voice_variant']
            if projector_applicable(self.state.get('kind')):
                options.append('projector_effects')
            if self.state.get('kind')=='video':options.insert(0,'original_video_gain')
            values=self.client.sync('settings.get')['values']
            config=values.get('music_selection') or {'mode':'package'}
            music=self.state.get('music',{})
            if config.get('mode') not in ('package','off'):options+=['music_now']
            if music.get('error'):options+=['music_retry']
            if config.get('mode') in ('file','folder'):options+=['music_next','music_shuffle','music_repeat']
            labels=[self.tr(k)+' · '+self.tr('enabled_state' if values.get(k) else 'disabled_state') if k in ('projector_hum','frame_click') else self.tr(k) for k in options]
            for i,name in enumerate(options):
                if name=='voice':
                    modes={'off':'no_voice','auto':'automatic','archive':'archive_voice','package':'package_voice'}
                    if voices.get('mode') in modes:labels[i]+=' · '+self.tr(modes[voices['mode']])
                    if voices.get('mode')=='auto' and voices.get('source')=='archive':labels[i]+=' · '+self.tr('archive_voice')
                if name.endswith('_gain') and name in values:labels[i]+=' · '+str(int(round(100*values[name])))+'%'
                if name=='voice_gain' and voices.get('unrecorded'):labels[i]+=' · '+self.tr('voice_recording_missing')
                if name=='voice' and voices.get('error'):labels[i]+=' · '+self.tr('failed')
                if name=='music_now':labels[i]=music.get('title') or self.tr('music_'+config.get('mode','package'))
                if name in ('music_shuffle','music_repeat'):labels[i]+=' · '+self.tr('enabled_state' if config.get('shuffle' if name=='music_shuffle' else 'repeat',name=='music_repeat') else 'disabled_state')
            selected=xbmcgui.Dialog().select(self.tr('sound'),labels)
            if selected<0:return
            key=options[selected]
            if key=='voice':self.choose_voice(self.state['current'])
            elif key=='retry':self.client.sync('voice.retry')
            elif key in ('voice_language','voice_variant'):
                choices=sorted(set(v['language'] for v in voices['variants'])) if key=='voice_language' else [None]+[v['id'] for v in voices['variants'] if v['language']==voices['language']]
                labels=choices if key=='voice_language' else [self.tr('automatic')]+[next(v.get('narrator') or v['id'] for v in voices['variants'] if v['id']==ident) for ident in choices[1:]]
                current=voices['language'] if key=='voice_language' else voices['variant'];answer=xbmcgui.Dialog().select(self.tr(key),labels,preselect=choices.index(current) if current in choices else 0)
                if answer>=0:self.command_sync('voice_preference',key=key,value=choices[answer])
            elif key in ('projector_hum','frame_click'):
                self.client.sync('settings.set',{'key':key,'value':not values.get(key,False)})
            elif key=='projector_effects':self.effects_dialog()
            elif key.endswith('_gain'):
                current=values.get(key,1.)
                value=xbmcgui.Dialog().select(self.tr(key),[str(x)+'%' for x in range(0,101,10)],preselect=min(range(11),key=lambda i:abs(i/10.-current)))
                if value>=0:self.client.sync('settings.set',{'key':key,'value':value/10.0})
            elif key=='music_source':
                modes=['package','off','rain','radio','stream','file','folder']
                choice=xbmcgui.Dialog().select(self.tr(key),[self.tr('music_'+m) for m in modes])
                if choice<0:return
                mode=modes[choice];next_config={'mode':mode}
                if mode=='radio':
                    stations=self.client.sync('music.stations')
                    station=xbmcgui.Dialog().select(self.tr('radio'),[s['title'] for s in stations])
                    if station<0:return
                    next_config.update(stations[station])
                elif mode=='stream':
                    value=self.keyboard_text('stream_url',config.get('url','') if config.get('mode') in ('radio','stream') else 'https://')
                    if not value:return
                    next_config['url']=value
                elif mode in ('file','folder'):
                    from .music import EXTENSIONS
                    value=xbmcgui.Dialog().browse(0 if mode=='folder' else 1,self.tr('music_'+mode),'files','' if mode=='folder' else '|'.join(EXTENSIONS))
                    if not value:return
                    next_config.update(path=value,shuffle=config.get('shuffle',False),repeat=config.get('repeat',True))
                self.client.sync('music.configure',{'selection':next_config})
            elif key=='music_next':self.client.sync('music.next')
            elif key=='music_retry':self.client.sync('music.retry')
            elif key=='music_now':
                title=music.get('title') or self.tr('music_'+config.get('mode','package'))
                seconds=int(music.get('offset_ms',0)/1000)
                detail=self.tr('music_live') if music.get('live') else '%d:%02d'%(seconds//60,seconds%60)
                xbmcgui.Dialog().textviewer(self.tr('music_now'),title+'\n'+detail)
            elif key in ('music_shuffle','music_repeat'):
                field='shuffle' if key=='music_shuffle' else 'repeat';config[field]=not config.get(field,field=='repeat')
                self.client.sync('music.configure',{'selection':config})
        self.modal('sound',operation)

    def effects_dialog(self):
        keys=['projector_hum']
        if self.state.get('kind')!='video':keys.append('frame_click')
        values=self.client.sync('settings.get')['values']
        gains={'projector_hum':'hum_gain','frame_click':'click_gain'}
        labels=[self.tr(key)+' · '+(str(int(100*values.get(gains[key],0)))+'%' if values.get(key) else self.tr('off')) for key in keys]
        index=xbmcgui.Dialog().select(self.tr('projector_effects'),labels)
        if index<0:return
        key=keys[index];levels=[0]+list(range(10,101,10))
        current=int(round(values.get(gains[key],0)*100)) if values.get(key) else 0
        choice=xbmcgui.Dialog().select(self.tr(key),[self.tr('off')]+[str(value)+'%' for value in levels[1:]],preselect=min(range(len(levels)),key=lambda i:abs(levels[i]-current)))
        if choice<0:return
        if choice:self.client.sync('settings.set',{'key':gains[key],'value':levels[choice]/100.})
        self.client.sync('settings.set',{'key':key,'value':bool(choice)})

    def mode_dialog(self):
        modes=['manual','auto'];value=xbmcgui.Dialog().select(self.tr('mode'),[self.tr(k) for k in modes],preselect=modes.index(self.state.get('mode','manual')))
        if value>=0:self.command_sync('set_mode',mode=modes[value])

    def more_dialog(self):
        kind=self.state.get('kind');count=self.state.get('unit_count',0);options=[]
        if self.state.get('phase') in ('preparing','running','waiting','paused'):options.append('stop')
        if self.state.get('phase')=='final' and self.state.get('next_part'):options.append('collection_next')
        if (self.state.get('current') or self.current_item).get('collections'):options.append('collection_parts')
        if kind!='video' and count>1:options.append('jump')
        if kind!='video' and count:options.append('repeat_unit')
        if count:options.append('restart')
        if kind in ('hands','lesson','figure'):options+=['view_hands','view_shadow','white']
        if kind in ('theatre','hands','lesson','figure'):options.append('light')
        if (self.state.get('current') or self.current_item).get('content_key'):options.append('copies')
        current=self.state.get('current') or self.current_item
        if current.get('content_key'):
            options+=['favorite','download']
            if current.get('update_available'):options.append('update_work')
            if current.get('ownership') in ('managed-temp','managed-saved'):options.append('delete')
        options+=['info']
        names={'repeat_unit':'repeat_frame','jump':'jump_frame'} if kind in ('film','slides') else {}
        def operation():return xbmcgui.Dialog().select(self.tr('more'),[self.tr(names.get(k,k)) for k in options])
        index=self.modal('more',operation)
        if index<0:return
        key=options[index]
        if key in ('repeat_unit','restart','stop'):self.command(key)
        elif key=='text':self.text_dialog()
        elif key=='collection_next':self.open_next_part()
        elif key=='collection_parts':self.show_collection_parts(self.state.get('current') or self.current_item,from_viewer=True)
        elif key=='jump':
            value=xbmcgui.Dialog().numeric(0,self.tr('jump'))
            if value:self.command('jump',index=max(0,int(value)-1))
        elif key in ('view_hands','view_shadow'):self.command('view',view='hands' if key=='view_hands' else 'shadow')
        elif key=='white':self.command('white_field')
        elif key=='light':self.light_dialog()
        elif key=='info':self.info(self.state.get('current') or self.current_item)
        elif key=='copies':self.show_copies(self.state.get('current') or self.current_item,from_viewer=True)
        elif key in ('favorite','download','update_work','voice','delete'):self.modal('material',lambda:self.card_action(key,current))
        elif key=='settings':self.show_settings()

    def light_dialog(self):
        styles=['white','warm','theatrical','inverse'];session=self.active_session;selected=0
        while self.running and session==self.active_session:
            light=self.state.get('light',{});labels=[('✓ ' if light.get('style','warm')==key else '')+self.tr(key+'_style') for key in styles]
            labels+=[self.tr('light_side')+' · '+self.tr(light.get('side','rear')),self.tr('mirror')+' · '+self.tr('on' if light.get('mirror') else 'off')]
            index=xbmcgui.Dialog().select(self.tr('light'),labels,preselect=selected)
            if index<0:return
            selected=index
            if index<4:params={'style':styles[index]}
            else:
                values=['front','rear'] if index==4 else [False,True];current=light.get('side','rear') if index==4 else bool(light.get('mirror'))
                choice=xbmcgui.Dialog().select(self.tr('light_side' if index==4 else 'mirror'),[self.tr(value) if index==4 else self.tr('on' if value else 'off') for value in values],preselect=values.index(current))
                if choice<0:continue
                params={'side' if index==4 else 'mirror':values[choice]}
            params['session_id']=session
            try:self.command_result(self.client.sync('light',params),None,session)
            except TenyError as error:self.error(error);return

    def show_full_text(self):
        def operation():
            request=self.client.sync('text.document');job=request['job_id'];progress=xbmcgui.DialogProgress();progress.create(self.tr('full_text'),self.tr('preparing'))
            try:
                while self.running and not self.monitor.abortRequested():
                    result=self.client.sync('text.document.state',{'job_id':job})
                    if progress.iscanceled():self.client.submit('job.cancel',{'job_id':job});return
                    if result['state'] in ('failed','cancelled'):
                        if result.get('error'):self.error(TenyError(result['error']['code']))
                        return
                    if result['state']=='ready':break
                    self.monitor.waitForAbort(.1)
                else:return
            finally:progress.close()
            value=result.get('result') or {};pages=[dict(page,key=row['key']) for row in value.get('layouts',[]) for page in row['pages']]
            if not pages:xbmcgui.Dialog().ok(self.tr('full_text'),self.tr('no_text'));return
            filename='FullTextLight.xml' if theme(self.settings.get('theme','auto'))=='light' else 'FullText.xml'
            window=TextWindow(filename,self.path,'Default','1080i');window.events=Queue();window.show();index=0;surface=None;closed=False
            try:
                while not closed and self.running and not self.monitor.abortRequested():
                    # Kodi delivers WindowXML callbacks at its Python API
                    # yield points; a Python Queue wait alone does not pump
                    # onInit/onAction for this script's interpreter.
                    self.monitor.waitForAbort(.02)
                    try:action=window.events.get_nowait()
                    except Empty:continue
                    if action in BACK:break
                    if action==7:
                        options=['previous','next','plain_text','close_text'];choice=xbmcgui.Dialog().select(self.tr('full_text'),[self.tr(k) for k in options])
                        if choice==0:action=1
                        elif choice==1:action=2
                        elif choice==2:xbmcgui.Dialog().textviewer(self.tr('full_text'),self.client.sync('full_text'));continue
                        elif choice==3:break
                        else:continue
                    if action in (1,3):index=max(0,index-1)
                    elif action in (2,4):index=min(len(pages)-1,index+1)
                    elif action!='init':continue
                    window.getControl(1).setLabel(self.tr('full_text'));window.getControl(2).setLabel(str(index+1)+' / '+str(len(pages)))
                    window.getControl(3).setLabel(self.tr('text_page_help'))
                    new=xbmcgui.ControlImage(140,120,1640,810,pages[index]['path'],aspectRatio=2);window.addControl(new)
                    if surface:window.removeControl(surface)
                    surface=new
            finally:
                if surface:window.removeControl(surface)
                window.close();self.client.submit('text.document.release',{'job_id':job})
        self.modal('text',operation)

    def card_actions(self,item):
        options=['favorite','copies','info','download']
        if item.get('update_available'):options.append('update_work')
        if item.get('collections'):options.append('collection_parts')
        if item.get('kind')!='slides':options.append('voice')
        if item.get('ownership') in ('managed-temp','managed-saved'):options.append('delete')
        heading=self.tr('card_actions')+(' · '+item['title'] if item.get('title') else '')
        index=xbmcgui.Dialog().select(heading,[self.tr(k) for k in options])
        if index<0:return
        key=options[index]
        return self.card_action(key,item)

    def card_action(self,key,item):
        require(key in ('favorite','copies','info','download','update_work','collection_parts','voice','delete'),'ui.invalid_route')
        if key=='favorite' and item.get('content_key'):self.client.submit('favorites.toggle',{'content_key':item['content_key']})
        elif key=='copies' and item.get('content_key'):
            self.show_copies(item)
        elif key=='info':self.info(item)
        elif key=='download':
            request={'item':item}
            if self.query.get('with_sound'):request['prefer_audio']=True
            self.client.submit('download',request,self.loading_result)
        elif key=='update_work':self.client.submit('work.update',{'content_key':item['content_key']},self.loading_result)
        elif key=='collection_parts':self.show_collection_parts(item)
        elif key=='voice':self.choose_voice(item)
        elif key=='delete':
            if xbmcgui.Dialog().yesno(self.tr('delete'),self.tr('delete_confirm')+'\n\n'+self.copy_label(item)):
                self.client.submit('storage.delete',{'content_key':item['content_key'],'copy_id':item['copy_id']},self.loading_result)

    def loading_result(self,value,error):
        if error:return self.error(error)
        xbmcgui.Dialog().notification(self.tr('title'),self.tr('loading'))

    def choose_voice(self,item):
        epoch=self.nav.epoch;session=self.active_session if self.scene else None
        def result(values,error):
            if session:
                if session!=self.active_session or not self.scene:return
            elif not self.nav.accepts(epoch) or self.scene:return
            if error:return self.error(error)
            choices=[{}, {'source':'off'},{'source':'auto'},{'source':'package'}]
            labels=[self.tr('inherit'),self.tr('no_voice'),self.tr('automatic'),self.tr('package_voice')]
            if item.get('kind') in ('film','video'):choices.append({'source':'archive'});labels.append(self.tr('archive_voice'))
            for voice in values:
                for track in voice.get('tracks') or [{'id':voice.get('default_track'),'label':voice.get('title') or voice['id']}]:
                    choices.append({'id':voice['id'],'version':voice['version'],'track_id':track.get('id'),'source':'prepared'})
                    label=' · '.join(text(x) for x in (track.get('label') or voice.get('title') or voice['id'],track.get('language') or voice.get('language'),voice['version']) if x)
                    if track.get('mode',voice.get('mode'))=='text':label+=' · '+self.tr('voice_recording_missing')
                    if voice.get('size_bytes') is not None:label+=' · %.1f MiB'%(voice['size_bytes']/(1024.*1024))
                    labels.append(label)
            labels.append(self.tr('voice_auto_download'))
            selected=xbmcgui.Dialog().select(self.tr('voice'),labels)
            if selected==len(choices):self.voice_download_setting(item);return
            if selected>=0:self.client.submit('voice.choose',{'item':item,'voice':choices[selected]},lambda value,error:self.error(error) if error else None)
        if session:result(self.client.sync('voices',{'item':item}),None)
        else:self.client.submit('voices',{'item':item},result)

    def voice_download_setting(self,item):
        if not self.authorize_settings():return
        try:
            state=self.client.sync('voice.settings',{'item':item});values=[None,False,True]
            selected=xbmcgui.Dialog().select(self.tr('voice_auto_download'),[self.tr('inherit'),self.tr('off'),self.tr('on')],preselect=values.index(state['download_override']))
            if selected>=0:self.client.sync('settings.set',{'key':'auto_voice_'+state['kind'],'value':values[selected],'content_key':item['content_key']})
        finally:self.client.sync('settings.close')

    def copy_label(self,value,fallback=''):
        parts=[value.get('title') or fallback,value.get('version') or value.get('copy_key') or value.get('revision_key',''),self.tr(value.get('ownership','remote')),self.tr(value.get('state','remote')),value.get('managed_uri') or value.get('uri') or (value.get('bundle') or {}).get('uri') or value.get('source','')]
        if value.get('novelty') in ('new','new_version','updated'):parts.insert(1,self.tr('notice_'+value['novelty']))
        return ' · '.join(text(v) for v in parts if v)

    def open_next_part(self):
        session=self.active_session
        if not session or self.state.get('phase')!='final':return
        result=self.client.sync('collection.next',{'session_id':session})
        if session!=self.active_session or not self.scene:return
        item=result.get('item')
        if not item:return xbmcgui.Dialog().ok(self.tr('series'),self.tr('collection_end'))
        self.command_sync('close');self.leave_stage(replacing=True);self.open_item(dict(item,resume=False))

    def show_collection_parts(self,item,from_viewer=False):
        operation=lambda:self.collection_parts_dialog(item,from_viewer)
        return self.modal('collection_parts',operation) if from_viewer else operation()

    def collection_parts_dialog(self,item,from_viewer=False):
        from .collections import title
        session=self.active_session if from_viewer else None;epoch=self.nav.epoch;members=[m for m in item.get('collections',[]) if isinstance(m,dict) and m.get('id')]
        if not members:return
        selected=0 if len(members)==1 else xbmcgui.Dialog().select(self.tr('series'),[title(m,self.tr.language) for m in members])
        if selected<0:return
        member=members[selected];query={'series':member['id'],'series_namespace':item.get('namespace','teny'),'limit':60,'offset':0}
        if item.get('catalog_collection')=='kids':query['collection']='kids'
        while self.running:
            if session and (session!=self.active_session or not self.scene) or not session and not self.nav.accepts(epoch):return
            result=self.client.sync('catalog.query',query);parts=result['items'];pages=[]
            if query['offset']:pages.append(('previous_page',max(0,query['offset']-60)))
            if query['offset']+60<result['total']:pages.append(('next_page',query['offset']+60))
            labels=[]
            for part in parts:
                number=(next((m for m in part.get('collections',[]) if isinstance(m,dict) and m.get('id')==member['id']),{}) or {}).get('part_number')
                labels.append((text(number)+' · ' if number else '')+part.get('title',''))
            chosen=xbmcgui.Dialog().select(title(member,self.tr.language),labels+[self.tr(p[0]) for p in pages])
            if chosen<0:return
            if chosen>=len(parts):query['offset']=pages[chosen-len(parts)][1];continue
            if session and (session!=self.active_session or not self.scene) or not session and not self.nav.accepts(epoch):return
            if from_viewer:self.command_sync('close');self.leave_stage(replacing=True)
            self.open_item(parts[chosen]);return

    def show_copies(self,item,from_viewer=False):
        epoch=self.nav.epoch;session=self.active_session if from_viewer else None
        def result(values,error):
            if from_viewer:
                if session!=self.active_session or not self.scene:return
            elif not self.nav.accepts(epoch) or self.scene:return
            if error:return self.error(error)
            if not values:return xbmcgui.Dialog().ok(self.tr('copies'),self.tr('no_copies'))
            labels=[self.copy_label(value,item.get('title','')) for value in values]
            choice=xbmcgui.Dialog().select(self.tr('copies'),labels)
            if choice<0:return
            selected=values[choice]
            if selected.get('state') not in (None,'ready','viewable','remote'):
                return xbmcgui.Dialog().ok(self.tr('copies'),self.tr(selected['state']))
            if from_viewer:self.command_sync('close');self.leave_stage(replacing=True)
            self.open_item(selected)
        self.client.submit('copies',{'content_key':item['content_key'],'edition_id':item.get('edition_id')},result)

    def info(self,item):
        values=[item.get('title',''),item.get('description',''),item.get('author',''),item.get('artist',''),item.get('version','')]
        source=item.get('source');values.append(json.dumps(source,ensure_ascii=False) if isinstance(source,dict) else source or '')
        xbmcgui.Dialog().textviewer(self.tr('info'),'\n\n'.join(text(v) for v in values if v))

    def refresh_settings(self):
        data=self.client.sync('settings.get');self.settings.update(data.get('values',{}))
        self.pin_enabled=data.get('pin_protected',False)
        self.network_mode=data.get('network_mode',self.settings.get('network_mode','direct'))

    def setting_value(self,key):
        value=self.settings.get(key)
        if key=='language':return self.tr('system') if self.settings.get('ui_language','auto')=='auto' else self.tr.language_name(self.settings['ui_language'])
        if key=='theme':return self.tr({'auto':'theme_auto','light':'light_theme','dark':'dark_theme'}.get(value,'theme_auto'))
        if key=='network':return self.tr('home_server' if getattr(self,'network_mode','direct')=='home' else getattr(self,'network_mode','direct'))
        if key=='pin':return self.tr('enabled_state' if getattr(self,'pin_enabled',False) else 'disabled_state')
        if isinstance(value,bool):return self.tr('on' if value else 'off')
        if key=='mode':return self.tr(value or 'manual')
        if key in ('temp_budget','saved_budget'):return str(int(value or 0)//(1024*1024))+' MiB'
        if key in ('read_folder','save_folder'):return value or self.tr('default_folder')
        return text(value) if value is not None else ''

    def settings_rows(self,keys):
        rows=[]
        for key in keys:
            value=self.setting_value(key);rows.append(self.tr(key)+(' · '+value if value else ''))
        return rows

    def settings_select(self,title,keys,labels=None,heading=None):
        cursors=getattr(self,'settings_cursors',{});selected=xbmcgui.Dialog().select(self.tr(heading or title),labels or self.settings_rows(keys),preselect=cursors.get(title,0))
        if selected>=0:cursors[title]=selected
        self.settings_cursors=cursors;return selected

    def set_setting(self,key,value):
        try:self.client.sync('settings.set',{'key':key,'value':value})
        except TenyError as error:self.error(error);return False
        self.settings[key]=value;return True

    def authorize_settings(self):
        if self.client.sync('settings.access'):return True
        pin=self.keyboard_text('pin_enter',hidden=True)
        if pin is None:return False
        if self.client.sync('pin.verify',{'pin':pin}):return True
        xbmcgui.Dialog().ok(self.tr('failed'),self.tr('pin_incorrect'));return False

    def show_settings(self,section=None):
        def operation():
            if not self.authorize_settings():return
            from .native_settings import SettingsProjection
            mirror=SettingsProjection(self.addon,self.client,xbmcgui.Window(10000))
            mirror.refresh()
            self.addon.openSettings()
        try:self.modal('settings',operation) if self.scene else operation()
        except Exception as error:self.error(error)
        # The addon-ID settings monitor flushes OK before closing PIN access.
        if self.window and not self.scene and self.running and not self.refresh_main_appearance():self.render_current()

    def native_setting_action(self,key):
        from .settings_schema import ACCESS,CATEGORIES
        allowed=set(row[1] for category,rows in CATEGORIES for row in rows if isinstance(row,tuple) and row[0]=='action')
        require(key in allowed,'ui.invalid_route')
        self.settings_cursors={};self.refresh_settings()
        if key not in ('info','project_site','application_site','project_channel','sources','licenses','news','jobs'):
            if not self.authorize_settings():return
            xbmcgui.Window(10000).setProperty(ACCESS,'true')
        if key=='unlock_settings':return
        if key=='pin':
            first=self.keyboard_text('pin',hidden=True)
            if first is None:return
            again=self.keyboard_text('pin',hidden=True)
            if again is None:return
            if first!=again:xbmcgui.Dialog().ok(self.tr('failed'),self.tr('pin_mismatch'));return
            self.client.sync('pin.set',{'pin':first})
        elif key=='keyboard_layouts':self.keyboard_settings()
        elif key=='voice_import':self.import_voice_file(protected=True)
        elif key=='saved_voice':self.saved_voice_settings()
        elif key.startswith('catalog_'):self.catalog_kind_settings(key[len('catalog_'):])
        elif key=='refresh_catalogue':self.client.submit('catalog.refresh',callback=self.loading_result)
        elif key=='network':self.network_settings()
        elif key in ('read_folder','save_folder'):self.choose_storage_folder(key)
        elif key=='jobs':self.show_jobs()
        elif key in ('cleanup','cleanup_covers'):
            question='cleanup_covers_confirm' if key=='cleanup_covers' else 'cleanup_confirm'
            if xbmcgui.Dialog().yesno(self.tr(key),self.tr(question)):
                self.client.submit('storage.clear_covers' if key=='cleanup_covers' else 'storage.clear_temp',callback=self.loading_result)
        elif key=='news':self.news_list()
        elif key in ('check_update','prepare_update'):self.client.sync('updates.check' if key=='check_update' else 'updates.prepare')
        elif key=='open_kodi':xbmc.executebuiltin('ActivateWindow(AddonBrowser,addons://user/all/)')
        elif key in ('project_site','application_site','project_channel'):
            row=next(row for row in about.load()['links'] if row.get('label_key')==key)
            self.project_qr(row)
        else:
            data=about.load()
            if key=='info':xbmcgui.Dialog().textviewer(self.tr('about'),about.overview(data,self.addon.getAddonInfo('version'),self.tr))
            elif key=='sources':self.source_settings(data)
            else:self.license_settings(data)

    def voice_settings(self):
        keys=['film','theatre','hands','voice_import','saved']
        while self.running:
            selected=self.settings_select('voice',keys)
            if selected<0:return
            key=keys[selected]
            if key=='voice_import':self.import_voice_file(protected=True)
            elif key=='saved':self.saved_voice_settings()
            else:
                while self.running:
                    state=self.client.sync('voice.settings',{'kind':key});labels=[self.tr('voice')+' · '+self.tr('automatic' if state['mode']=='auto' else 'off'),self.tr('voice_auto_download')+' · '+self.tr('on' if state['auto_download'] else 'off')]
                    option=self.settings_select('voice_'+key,['voice','voice_auto_download'],labels,heading=self.tr('voice')+' · '+self.tr(key))
                    if option<0:break
                    values=['off','auto'] if option==0 else [False,True];current=state['mode'] if option==0 else state['auto_download']
                    answer=xbmcgui.Dialog().select(self.tr('voice' if option==0 else 'voice_auto_download'),[self.tr('off'),self.tr('automatic' if option==0 else 'on')],preselect=values.index(current))
                    if answer>=0:self.set_setting(('voice_mode_' if option==0 else 'auto_voice_')+key,values[answer])

    def saved_voice_settings(self):
        while self.running:
            values=self.client.sync('voice.saved');labels=[' · '.join(text(v) for v in (row.get('title') or row['id'],row['version'],row.get('base',{}).get('copy_key') or row.get('base',{}).get('package_id'),row.get('track_id')) if v) for row in values]
            if not labels:xbmcgui.Dialog().ok(self.tr('voice'),self.tr('no_copies'));return
            selected=xbmcgui.Dialog().select(self.tr('saved')+' · '+self.tr('voice'),labels)
            if selected<0:return
            row=values[selected]
            if xbmcgui.Dialog().yesno(self.tr('voice_remove'),labels[selected]):
                self.loading_result(self.client.sync('voice.delete',{'copy_id':row['copy_id'],'key':row.get('key')}),None);return

    def about_settings(self):
        data=about.load();version=self.addon.getAddonInfo('version')
        keys=['info']+[row['id'] for row in data['links']]+['sources','licenses']
        labels=[self.tr('info')]+[about.label(row,self.tr) for row in data['links']]+[self.tr('sources'),self.tr('licenses')]
        while self.running:
            selected=self.settings_select('about',keys,labels,heading=self.tr('about')+' · '+text(version))
            if selected<0:return
            if selected==0:xbmcgui.Dialog().textviewer(self.tr('about'),about.overview(data,version,self.tr))
            elif selected<=len(data['links']):self.project_qr(data['links'][selected-1])
            elif keys[selected]=='sources':self.source_settings(data)
            else:self.license_settings(data)

    def source_settings(self,data):
        rows=data['sources'];labels=[about.label(row,self.tr) for row in rows]
        while self.running:
            selected=self.settings_select('sources',[row['id'] for row in rows],labels)
            if selected<0:return
            row=rows[selected]
            while self.running:
                choice=self.settings_select('source_'+row['id'],['info','qr_code'],heading=about.label(row,self.tr))
                if choice<0:break
                if choice==0:xbmcgui.Dialog().textviewer(about.label(row,self.tr),about.source_info(row,self.tr))
                else:self.project_qr(row)

    def license_settings(self,data):
        provider=None
        try:provider=translate_path(xbmcaddon.Addon('script.module.teny.openmpt').getAddonInfo('path'))
        except (RuntimeError,ValueError,AttributeError):pass
        rows=about.license_entries(data,provider_root=provider)
        while self.running:
            choice=self.settings_select('licenses',[row['name'] for row in rows],[row['name'] for row in rows])
            if choice<0:return
            row=rows[choice];xbmcgui.Dialog().textviewer(row['name'],about.license_text(row))

    def project_qr(self,row):
        # Reuse the image/text window. Native ShowPicture stops Kodi's video.
        path=about.resource(about.module_root(),row['qr'])
        filename='FullTextLight.xml' if theme(self.settings.get('theme','auto'))=='light' else 'FullText.xml'
        window=TextWindow(filename,self.path,'Default','1080i');window.events=Queue();window.show();surface=None
        try:
            while self.running and not self.monitor.abortRequested():
                self.monitor.waitForAbort(.02)
                try:action=window.events.get_nowait()
                except Empty:continue
                if action in BACK or action==7:break
                if action!='init':continue
                window.getControl(1).setLabel(about.label(row,self.tr)+' · '+self.tr('qr_code'))
                window.getControl(2).setLabel('OK / '+self.tr('back'));window.getControl(3).setLabel(row['url'])
                new=xbmcgui.ControlImage(140,120,1640,810,path,aspectRatio=2);window.addControl(new)
                if surface:window.removeControl(surface)
                surface=new
        finally:
            if surface:window.removeControl(surface)
            window.close()

    def access_settings(self):
        while self.running:
            self.refresh_settings();choice=self.settings_select('access',['pin'])
            if choice<0:return
            first=self.keyboard_text('pin',hidden=True)
            if first is None:continue
            again=self.keyboard_text('pin',hidden=True)
            if again is None:continue
            if first!=again:xbmcgui.Dialog().ok(self.tr('failed'),self.tr('pin_mismatch'));continue
            try:self.client.sync('pin.set',{'pin':first})
            except TenyError as error:self.error(error)

    def appearance_settings(self):
        keys=['language','theme','keyboard_layouts']
        while self.running:
            index=self.settings_select('appearance',keys)
            if index<0:return
            key=keys[index]
            if key=='language':
                languages=self.tr.languages();values=['auto']+[row['value'] for row in languages];current=self.settings.get('ui_language','auto')
                if current!='auto':current=self.tr.selection(current)
                value=xbmcgui.Dialog().select(self.tr('language'),[self.tr('system')]+[row['name'] for row in languages],preselect=values.index(current) if current in values else 0)
                if value>=0:
                    tag=values[value]
                    if self.set_setting('ui_language',tag):self.tr=Localizer(tag,system=xbmc.getLanguage(xbmc.ISO_639_1,True),native=self.tr.native,resources=self.tr.resources)
            elif key=='theme':
                values=['auto','light','dark'];value=xbmcgui.Dialog().select(self.tr('theme'),[self.tr('theme_auto'),self.tr('light_theme'),self.tr('dark_theme')],preselect=values.index(self.settings.get('theme','auto')))
                if value>=0:self.set_setting('theme',values[value])
            else:self.keyboard_settings()

    def storage_settings(self):
        keys=['read_folder','save_folder','temp_budget','saved_budget','protect_favorites','cleanup','cleanup_covers']
        while self.running:
            choice=self.settings_select('storage',keys)
            if choice<0:return
            key=keys[choice]
            if key in ('read_folder','save_folder'):
                self.choose_storage_folder(key)
            elif key in ('temp_budget','saved_budget'):
                value=xbmcgui.Dialog().numeric(0,self.tr(key)+' (MiB)',str(int(self.settings.get(key,0))//(1024*1024)))
                if value:self.set_setting(key,int(value)*1024*1024)
            elif key=='protect_favorites':
                value=xbmcgui.Dialog().select(self.tr(key),[self.tr('off'),self.tr('on')],preselect=int(bool(self.settings.get(key,True))))
                if value>=0:self.set_setting(key,bool(value))
            elif key=='cleanup_covers':
                if xbmcgui.Dialog().yesno(self.tr(key),self.tr('cleanup_covers_confirm')):self.client.submit('storage.clear_covers',callback=self.loading_result)
            elif xbmcgui.Dialog().yesno(self.tr('cleanup'),self.tr('cleanup_confirm')):self.client.submit('storage.clear_temp',callback=self.loading_result)

    def choose_storage_folder(self,key):
        choice=xbmcgui.Dialog().select(self.tr(key),[self.tr('folder_choose'),self.tr('default_folder')])
        if choice<0:return
        value='' if choice==1 else xbmcgui.Dialog().browse(0,self.tr('folder_choose'),'files','',False,False,self.settings.get(key,'') or '')
        if choice==0 and not value:return
        result=self.client.sync('storage.select',{'key':key,'uri':value});dialog=xbmcgui.DialogProgress();dialog.create(self.tr(key),self.tr('loading'))
        try:
            while not self.monitor.abortRequested():
                if dialog.iscanceled():self.client.sync('job.cancel',{'job_id':result['job_id']});return
                job=next((j for j in self.client.sync('jobs') if j['id']==result['job_id']),None)
                if job and job['state'] in ('ready','failed','cancelled'):
                    if job['state']=='ready':self.refresh_settings()
                    elif job.get('error'):self.error(TenyError(job['error']['code']))
                    return
                self.monitor.waitForAbort(.1)
            self.client.sync('job.cancel',{'job_id':result['job_id']})
        finally:dialog.close()

    def keyboard_settings(self):
        visible=getattr(xbmc,'getCondVisibility',lambda name:False)
        if visible('System.Platform.IOS') or visible('System.Platform.TVOS'):
            chosen=xbmcgui.Dialog().select(self.tr('keyboard_layouts'),[self.tr('system'),'English','Русский'])
            if chosen>=0:
                layout=['auto','en','ru'][chosen];self.client.sync('settings.set',{'key':'remote_keyboard_layout','value':layout});self.settings['remote_keyboard_layout']=layout
            return
        from .kodi_keyboard import layouts,configure
        current=layouts();options=current['options']
        selected=xbmcgui.Dialog().multiselect(self.tr('keyboard_layouts'),[x['label'] for x in options],preselect=[i for i,x in enumerate(options) if x['value'] in current['selected']])
        if selected is not None:configure([options[i]['value'] for i in selected])

    def catalog_settings(self):
        from .catalog_settings import KINDS
        choices=list(KINDS)+['adult_access','auto_update_installed']
        while self.running:
            selected=self.settings_select('catalog_settings',choices)
            if selected<0:return
            kind=choices[selected]
            if kind in ('adult_access','auto_update_installed'):
                choice=xbmcgui.Dialog().select(self.tr(kind),[self.tr('off'),self.tr('on')],preselect=int(bool(self.settings.get(kind))))
                if choice>=0:self.set_setting(kind,bool(choice))
            else:self.catalog_kind_settings(kind)

    def catalog_kind_settings(self,kind):
        from .policy import TOPICS
        keys=['catalog_entry','catalog_policy_mode','catalog_policy_topics']
        while self.running:
            config=self.client.sync('catalog.settings',{'kind':kind});entry=config['entry'];policy=config['policy']
            name=self.tr('kids') if entry['mode']=='kids' else self.tr('all_works')
            if entry.get('topic'):name=(self.tr('kids')+' · ' if entry['mode']=='kids' else '')+self.tr('topic_'+entry['topic'])
            field='shown' if policy.get('mode')=='only' else 'hidden';topics=policy.get(field,[])
            labels=[self.tr('catalog_entry')+' · '+name,self.tr('catalog_policy_mode')+' · '+self.tr('only_selected' if field=='shown' else 'hide_selected'),self.tr('catalog_policy_topics')+' · '+str(len(topics))]
            choice=self.settings_select('catalog_'+kind,keys,labels,heading=kind)
            if choice<0:return
            patch=None
            if keys[choice]=='catalog_entry':
                values=[{'mode':'all'},{'mode':'kids'}];labels=[self.tr('all_works'),self.tr('kids')]
                for topic in config['kids_topics']:
                    if topic in ('adults','for-adults'):continue
                    values.append({'mode':'kids','topic':topic});labels.append(self.tr('kids')+' · '+self.tr('topic_'+topic))
                for topic in config.get('topics',TOPICS):
                    if topic=='for-adults' or topic=='adults' and not self.settings.get('adult_access'):continue
                    values.append({'mode':'topic','topic':topic});labels.append(self.tr('topic_'+topic))
                selected=xbmcgui.Dialog().select(self.tr('catalog_entry'),labels,preselect=next((i for i,v in enumerate(values) if v==entry),0))
                if selected>=0:patch={'entry':values[selected]}
            elif keys[choice]=='catalog_policy_mode':
                selected=xbmcgui.Dialog().select(self.tr('catalog_policy_mode'),[self.tr('hide_selected'),self.tr('only_selected')],preselect=1 if field=='shown' else 0)
                if selected>=0:patch={'policy':{'mode':['hide','only'][selected]}}
            else:
                current=topics;known=config.get('topics',TOPICS);topics=sorted(set(known).union(current)-set(['for-adults']));labels=[self.tr('topic_'+t) if t in known or t in TOPICS else t for t in topics]
                selected=xbmcgui.Dialog().multiselect(self.tr('only_selected' if field=='shown' else 'hide_selected'),labels,preselect=[i for i,t in enumerate(topics) if t in current])
                if selected is not None:patch={'policy':{field:[topics[i] for i in selected]}}
            if patch:
                try:self.client.sync('catalog.configure',{'kind':kind,'patch':patch})
                except TenyError as error:self.error(error)

    def network_settings(self):
        modes=['direct','http-proxy','socks5','home'];labels=['direct','http-proxy','socks5','home_server']
        current=getattr(self,'network_mode',self.settings.get('network_mode','direct'))
        index=xbmcgui.Dialog().select(self.tr('network'),[self.tr(k) for k in labels],preselect=modes.index(current) if current in modes else 0)
        if index<0:return
        config={'network_mode':modes[index],'online':True,'public_base':'https://tenireel.ru'}
        if index==3:
            base=self.keyboard_text('home_server','http://')
            if not base:return
            config['home_base']=base
        elif index in (1,2):
            host=self.keyboard_text('host')
            if not host:return
            port=xbmcgui.Dialog().numeric(0,self.tr('port'),'8080' if index==1 else '1080')
            if not host or not port:return
            user=self.keyboard_text('username')
            if user is None:return
            password=self.keyboard_text('password',hidden=True)
            if password is None:return
            config['proxy']={'host':host,'port':int(port),'username':user,'password':password}
        self.client.sync('network.configure',config)
        self.network_mode=modes[index]

    def show_updates(self):
        if self.updates_window:return
        self.update_serial+=1;serial=self.update_serial;self.update_poll=False
        self.update_parent=None;self.update_intent=None;self.update_opening=False
        if self.scene:
            focus=self.overlay.getFocusId();self.update_parent=(self.active_session,focus)
            self.client.sync('command',{'command':'modal_enter','owner':'updates','focus':focus,'session_id':self.active_session})
        self.updates_window=UpdatesDialog('Updates.xml',self.path,'Default','1080i');self.updates_window.app=self;self.updates_window.serial=serial;self.updates_window.show()
        self.client.submit('updates.state',callback=lambda value,error:self.updates_state(value,error,serial))

    def updates_state(self,value,error,serial=None):
        if serial is not None and serial!=self.update_serial:return
        self.update_poll=False
        if not self.updates_window:return
        if error:self.updates_window.getControl(501).setText(error_ui.message(error,self.tr));return
        if self.update_intent and value.get('handoff_id')==self.update_intent and value.get('handoff')=='ready':self.close_updates(launch=True);return
        available=value.get('available') or {}
        status=self.tr('update_available') if available.get('available') else self.tr('update_current')
        release=value.get('release') if available.get('available') else value.get('installed_version')
        if release:status+=' '+text(release)
        if value.get('ready'):status+='\n'+self.tr('update_prepared')
        if value.get('activity')=='prepare':status+='\n'+self.tr('preparing')
        if value.get('busy'):status+='\n'+self.tr('loading')
        if value.get('error'):status+='\n\n'+error_ui.message(value['error'],self.tr)
        self.updates_window.getControl(500).setLabel(self.tr('updates'))
        self.updates_window.getControl(501).setText(status+'\n\n'+self.tr('update_policy_details'))
        self.updates_window.getControl(502).setEnabled(bool(value.get('available')) and not value.get('busy',False) and not self.update_opening)

    def updates_action(self,ident):
        if ident==502:
            if self.update_opening:return
            serial=self.update_serial;intent=uuid.uuid4().hex;self.update_intent=intent;self.update_opening=True
            self.updates_window.getControl(502).setEnabled(False)
            def opened(value,error):
                if serial!=self.update_serial:
                    self.client.submit('updates.cancel_handoff',{'intent_id':intent});return
                self.update_opening=False
                if error:return self.error(error)
                self.client.submit('updates.state',callback=lambda value,error:self.updates_state(value,error,serial))
            self.client.submit('updates.open',{'intent_id':intent},callback=opened)
        elif ident==503:
            options=['check_update','prepare_update','update_interval','update_mode','show_on_home']
            choice=xbmcgui.Dialog().select(self.tr('advanced'),[self.tr(k) for k in options])
            if choice in (0,1):self.client.submit('updates.check' if choice==0 else 'updates.prepare',callback=lambda value,error:self.error(error) if error else None)
            elif choice==2:
                intervals=['manual','startup','1h','6h','24h'];selected=xbmcgui.Dialog().select(self.tr('update_interval'),[self.tr('interval_'+k) for k in intervals])
                if selected>=0:self.client.submit('settings.set',{'key':'update_interval','value':intervals[selected]},self.settings_result)
            elif choice==3:
                modes=['check_only','check_and_download'];selected=xbmcgui.Dialog().select(self.tr('update_mode'),[self.tr(k) for k in modes])
                if selected>=0:self.client.submit('settings.set',{'key':'update_mode','value':modes[selected]},self.settings_result)
            elif choice==4:
                value=xbmcgui.Dialog().yesno(self.tr('show_on_home'),self.tr('show_on_home'))
                self.client.submit('settings.set',{'key':'update_on_home','value':value},self.settings_result)
        elif ident==504:
            self.close_updates()

    def close_updates(self,launch=False):
        if not self.updates_window:return
        self.updates_window.close();self.updates_window=None;self.update_serial+=1;self.update_poll=False
        parent=self.update_parent;self.update_parent=None
        intent=self.update_intent;self.update_intent=None;self.update_opening=False
        try:
            if intent:self.client.sync('updates.launch' if launch else 'updates.cancel_handoff',{'intent_id':intent})
        except TenyError as error:self.error(error)
        if parent and self.scene and parent[0]==self.active_session:
            self.client.submit('command',{'command':'modal_leave','owner':'updates','session_id':parent[0]})
            if self.panel_open_last:self.overlay.setFocusId(parent[1])

    def settings_result(self,value,error):
        if error:self.error(error)
        else:self.settings=self.client.sync('settings.get')['values']

    def playback_settings(self):
        keys=['mode','text_enabled','text_size','text_font','text_initials','frame_seconds','resume_prompt']
        while self.running:
            choice=self.settings_select('show',keys)
            if choice<0:return
            key=keys[choice]
            if key=='mode':
                selected=xbmcgui.Dialog().select(self.tr(key),[self.tr('manual'),self.tr('auto')],preselect=0 if self.settings.get('mode','manual')=='manual' else 1)
                if selected<0:continue
                value=['manual','auto'][selected]
            elif key in ('text_enabled','text_initials','resume_prompt'):
                selected=xbmcgui.Dialog().select(self.tr(key),[self.tr('off'),self.tr('on')],preselect=int(bool(self.settings.get(key,True))))
                if selected<0:continue
                value=bool(selected)
            elif key=='text_size':
                options=[24,32,40,48];selected=xbmcgui.Dialog().select(self.tr(key),[str(v) for v in options],preselect=options.index(self.settings.get(key,32)) if self.settings.get(key,32) in options else 1)
                if selected<0:continue
                value=options[selected]
            elif key=='text_font':
                options=['package','standard'];selected=xbmcgui.Dialog().select(self.tr(key),[self.tr('font_'+v) for v in options],preselect=options.index(self.settings.get(key,'package')))
                if selected<0:continue
                value=options[selected]
            elif key=='frame_seconds':
                from .slide_timing import INTERVALS,interval
                selected=xbmcgui.Dialog().select(self.tr(key),[str(v) for v in INTERVALS],preselect=INTERVALS.index(interval(self.settings.get(key))))
                if selected<0:continue
                value=INTERVALS[selected]
            else:
                answer=xbmcgui.Dialog().numeric(0,self.tr(key),str(self.settings.get(key,32 if key=='text_size' else 8)))
                if not answer:continue
                value=int(answer)
            self.set_setting(key,value)

    def refresh_main_appearance(self,remember=True):
        if not self.main_xml:return False
        filename='MainLight.xml' if theme(self.settings.get('theme','auto'))=='light' else 'Main.xml'
        if filename==self.main_xml:return False
        if remember:self.remember_focus()
        self.reset_focus=True;previous=self.window;ui_launch.release(previous,self.frontend_id,xbmcgui)
        previous.close();previous.app=None
        self.window=MainWindow(filename,self.path,'Default','1080i');self.window.app=self;self.main_xml=filename
        self.window.show();return True

    def leave_stage(self,replacing=False):
        if not self.scene:return
        ui_launch.release(self.overlay or self.scene,self.frontend_id,xbmcgui);self.scene.app=None;self.overlay.app=None
        self.overlay.close();self.scene.close();self.scene=self.overlay=self.surface=self.white_surface=None;self.frame_key=None
        self.caption_surface=None;self.caption_image_key=None
        self.active_session=None;self.pending_poll=False;self.panel_open_last=False;self.last_error=None
        if self.native_ui:
            if not replacing:self.running=False
            return
        if self.return_screen:self.nav.restore(self.return_screen)
        self.reset_focus=True;self.last_back=0
        if not self.refresh_main_appearance(remember=False):self.window.show()

    def back(self):
        if self.opening is not None:
            self.opening=None;self.nav.renew();self.client.submit('frontend.close',{'frontend_id':self.frontend_id})
            return
        self.remember_focus()
        if self.nav.back():self.last_back=0;self.reset_focus=True;self.render_current();return
        if self.route!='home':self.nav.home();self.reset_focus=True;self.render_home();return
        self.request_exit()

def main(argv=None):
    args=sys.argv[1:] if argv is None else argv
    if not args:
        xbmc.executebuiltin('RunAddon(script.teny.svet)');return
    settings_only=args==['settings']
    action=args[1] if len(args)==2 and args[0]=='setting' else None
    if not settings_only and not action:raise TenyError('ui.invalid_route')
    if action:
        app=App()
        try:app.start(native=True,operation=lambda:app.native_setting_action(action))
        except Exception as error:app.error(error);app.client.close()
        return
    if settings_only and ui_launch.request_settings():return
    app=App()
    try:app.start(settings_only=settings_only)
    except Exception as error:app.error(error);app.client.close()
