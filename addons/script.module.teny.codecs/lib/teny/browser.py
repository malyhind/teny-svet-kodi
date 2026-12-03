# -*- coding: utf-8 -*-
"""Kodi owns directory rendering and navigation; this module supplies its data."""
from __future__ import absolute_import,division,unicode_literals
import json
import copy
import os
import sys
import uuid
import xbmc
import xbmcgui
import xbmcplugin
from .app import App,ALPHABET
from .compat import text,quote,unquote,text_type,integer_types,urlsplit
from .errors import TenyError,require
from .navigation import section_kind
from .identity import key as identity_key

ADDON='script.teny.svet'
BASE='plugin://'+ADDON+'/'
QUERY_KEYS=set(['kind','hand_type','collection','series','series_namespace','series_label','topic','q','year','author','artist','sound_types','with_sound','source','initial','sort','offset','view'])
REF_KEYS=('content_key','revision_key','copy_id','kind','resume','collection_id','catalog_collection','general_card')

def reference(item):
    require(isinstance(item,dict) and item.get('content_key'),'catalog.item_missing')
    result={k:item[k] for k in REF_KEYS if item.get(k) is not None}
    if item.get('general_card'):
        result.pop('revision_key',None);result.pop('copy_id',None)
    result['catalogued']=True
    return result

def checked_query(value):
    require(isinstance(value,dict) and set(value).issubset(QUERY_KEYS),'ui.invalid_route')
    for key,current in value.items():
        if key=='offset':require(isinstance(current,integer_types) and not isinstance(current,bool) and current>=0,'ui.invalid_route')
        elif key=='sound_types':require(isinstance(current,list) and all(isinstance(v,text_type) for v in current),'ui.invalid_route')
        elif key=='with_sound':require(isinstance(current,bool),'ui.invalid_route')
        else:require(isinstance(current,text_type),'ui.invalid_route')
    require(value.get('kind') in (None,'film','slides','theatre','hands','figure','lesson'),'catalog.invalid_kind')
    return dict(value)

def location(route='root',query=None,item=None,**params):
    values=dict(params,route=route)
    if query is not None:values['query']=json.dumps(checked_query(query),ensure_ascii=False,separators=(',',':'))
    if item is not None:values['item']=json.dumps(reference(item),ensure_ascii=False,separators=(',',':'))
    # Kodi rebuilds parent history by stripping URL options on Container.Update
    # with replace. A flat plugin base returns to the real root in one Back.
    return BASE+'?'+'&'.join(quote(text(k),safe='')+'='+quote(text(v),safe='') for k,v in sorted(values.items()))

def parameters(raw):
    result={}
    for part in raw.lstrip('?').split('&'):
        if not part:continue
        key,sep,value=part.partition('=');key=unquote(key);require(sep and key not in result,'ui.invalid_route')
        result[key]=unquote(value)
    return result

def video_info(entry,info):
    getter=getattr(entry,'getVideoInfoTag',None);tag=getter() if getter else None
    if tag is not None and all(hasattr(tag,name) for name in ('setTitle','setPlot','setYear')):
        tag.setTitle(text(info['title']));tag.setPlot(text(info['plot']))
        if 'year' in info:tag.setYear(info['year'])
    else:entry.setInfo('video',info)

class Commands(App):
    """Use shared domain commands without creating a catalogue WindowXML."""
    def reload(self):
        self.nav.renew()
        if not getattr(self,'defer_filters',False):xbmc.executebuiltin('Container.Update('+location('list',self.query)+',replace)')

    def collection_filters(self):
        """One optional filter form; apply once instead of reopening a menu."""
        before=copy.deepcopy(self.query);base_before=copy.deepcopy(self.nav.current['base_query']);kind_before=self.kind;self.defer_filters=True
        keys=['search_scope','collection','topic','initial','year','author','artist','source','sound_types','sort','reset']
        selected=0
        try:
            while self.running:
                labels=[self.tr('apply_filters')]
                for key in keys:
                    if key=='search_scope':value=self.tr(section_kind(self.query.get('kind')) or 'all')
                    elif key=='collection':value=self.tr('kids' if self.query.get('collection')=='kids' else 'all_works')
                    elif key=='reset':labels.append(self.tr(key));continue
                    else:
                        current=self.query.get(key)
                        labels.append(self.filter_label(key,current) if current not in (None,'',[]) else self.tr(key)+': '+self.tr('all'))
                        continue
                    labels.append(self.tr(key)+': '+value)
                choice=xbmcgui.Dialog().select(self.tr('filters'),labels,preselect=selected)
                if choice<0:
                    self.nav.current.update(query=before,base_query=base_before,kind=kind_before);return
                selected=choice
                if choice==0:
                    self.defer_filters=False;self.reload();return
                key=keys[choice-1]
                if key=='search_scope':
                    kinds=['','film','slides','theatre','hands'];current=section_kind(self.query.get('kind')) or ''
                    index=xbmcgui.Dialog().select(self.tr(key),[self.tr(value or 'all') for value in kinds],preselect=kinds.index(current))
                    if index<0:continue
                    for name in ('kind','hand_type','series','series_namespace','series_label','offset'):self.query.pop(name,None)
                    if kinds[index]:self.query['kind']=kinds[index]
                    self.nav.current['kind']=kinds[index] or None
                else:self.filter_dialog(key)
        finally:self.defer_filters=False

    def show_updates(self):
        def operation():
            while self.running:
                state=self.client.sync('updates.state');available=state.get('available') or {}
                status=self.tr('loading') if state.get('busy') else self.tr('update_available') if available.get('available') else self.tr('update_current')
                if state.get('prepared'):status+=' · '+self.tr('update_prepared')
                choices=['open_kodi','check_update','prepare_update','advanced']
                selected=xbmcgui.Dialog().select(self.tr('updates')+' · '+status,[self.tr(k) for k in choices])
                if selected<0:return
                if selected in (1,2):
                    self.client.sync('updates.check' if selected==1 else 'updates.prepare');continue
                if selected==3:self.update_preferences();continue
                if not available.get('available') or state.get('busy'):
                    xbmcgui.Dialog().ok(self.tr('updates'),status);continue
                intent=uuid.uuid4().hex;progress=None;launched=False
                try:
                    self.client.sync('updates.open',{'intent_id':intent})
                    progress=xbmcgui.DialogProgress();progress.create(self.tr('updates'),self.tr('loading'))
                    while not self.monitor.abortRequested() and not progress.iscanceled():
                        current=self.client.sync('updates.state')
                        if current.get('handoff_id')==intent and current.get('handoff')=='ready':
                            progress.close();progress=None
                            self.client.sync('updates.launch',{'intent_id':intent});launched=True;return
                        if current.get('error'):raise TenyError(current['error'].get('code','update.failed'))
                        if not current.get('busy') and current.get('handoff')!='preparing':raise TenyError('update.prepare_required')
                        self.monitor.waitForAbort(.2)
                finally:
                    if progress:progress.close()
                    if not launched:self.client.sync('updates.cancel_handoff',{'intent_id':intent})
        return self.modal('updates',operation) if self.scene else operation()

    def update_preferences(self):
        try:
            if self.authorize_settings():self.edit_update_preferences()
        finally:self.client.sync('settings.close')

    def edit_update_preferences(self):
        keys=['update_interval','update_mode','show_on_home']
        while self.running:
            selected=xbmcgui.Dialog().select(self.tr('advanced'),[self.tr(k) for k in keys])
            if selected<0:return
            self.refresh_settings();key=keys[selected]
            if key=='update_interval':
                values=['manual','startup','1h','6h','24h'];labels=[self.tr('interval_'+v) for v in values];setting=key
            elif key=='update_mode':values=['check_only','check_and_download'];labels=[self.tr(v) for v in values];setting=key
            else:values=[False,True];labels=[self.tr('off'),self.tr('on')];setting='update_on_home'
            current=self.settings.get(setting);choice=xbmcgui.Dialog().select(self.tr(key),labels,preselect=values.index(current) if current in values else 0)
            if choice>=0:self.set_setting(setting,values[choice])

class Browser(object):
    def __init__(self,handle,params=None,ui=None,plugin=None):
        self.handle=handle;self.params=params or {};self.ui=ui or Commands();self.plugin=plugin or xbmcplugin
        self.query=checked_query(json.loads(self.params.get('query','{}')));self.rows=[]
    @property
    def tr(self):return self.ui.tr
    def row(self,label,url,folder=False,item=None,art=None,description='',role=None):
        entry=xbmcgui.ListItem(label=label,label2=description)
        entry.setProperty('IsPlayable','false')
        entry.setProperty('teny.row_role',role or ('work' if item else 'navigation' if folder else 'command'))
        icon=art or 'DefaultFolder.png' if folder else art or 'DefaultFile.png'
        entry.setArt({'icon':icon,'thumb':icon})
        if folder and description:video_info(entry,{'title':label,'plot':description})
        if item:
            entry.setProperty('teny.content_key',item.get('content_key',''))
            if item.get('artwork') and art!='DefaultVideo.png':entry.setProperty('teny.cover_id',item['artwork']['key'])
            entry.setArt({'icon':'DefaultVideo.png','thumb':art or 'DefaultVideo.png'})
            info={'title':label,'plot':item.get('description','') or description}
            year=text(item.get('year') or '')
            if year.isdigit():info['year']=int(year)
            video_info(entry,info)
            actions=['favorite','download','copies','info']
            if item.get('update_available'):actions.append('update_work')
            if item.get('kind')!='slides':actions.append('voice')
            if item.get('ownership') in ('managed-temp','managed-saved'):actions.append('delete')
            context=[(self.tr(key),'RunPlugin('+location('item_command',self.query,item,command=key)+')') for key in actions]
            context.extend([(self.tr('filters'),'RunPlugin('+location('filters',self.query)+')'),
                            (self.tr('search'),'RunPlugin('+location('search',self.query)+')')])
            entry.addContextMenuItems(context)
        self.rows.append((url,entry,folder))
    def command(self,key,route=None,query=None,**params):
        self.row(self.tr(key),location(route or key,self.query if query is None else query,**params))
    def work(self,item,label=None):
        value=item.get('artwork') or {};art=value.get('url','');parsed=urlsplit(art)
        if parsed.scheme!='http' or parsed.hostname!='127.0.0.1' or parsed.username or parsed.password or not parsed.path.startswith('/teny-svet-covers/'):art='DefaultVideo.png'
        title=label or item.get('title','');year=text(item.get('year') or '')
        if self.query.get('series'):
            from .collections import membership
            number=(membership(item,self.query['series']) or {}).get('part_number')
            if number:title=text(number)+' · '+title
        notice=self.tr('notice_'+item['novelty']) if item.get('novelty') in ('new','new_version','updated') else ''
        self.row(title+' · '+(year or self.tr('unknown_year'))+(' · '+notice if notice else ''),location('open',self.query,item),item=item,art=art,description=year)
    def finish(self,title,content='files'):
        self.plugin.setProperty(self.handle,'teny.catalog_art','true' if self.params.get('route') in ('facets','series') else '')
        keys=[row[1].getProperty('teny.cover_id') for row in self.rows if row[1].getProperty('teny.cover_id')]
        self.plugin.setProperty(self.handle,'teny.cover_keys',json.dumps(keys))
        self.plugin.setPluginCategory(self.handle,title);self.plugin.setContent(self.handle,content)
        # Preserve globally paged backend order. Kodi labels NONE as "Date";
        # UNSORTED uses the same SortByNone with the correct "Default" label.
        self.plugin.addSortMethod(self.handle,self.plugin.SORT_METHOD_UNSORTED)
        self.plugin.addDirectoryItems(self.handle,self.rows,totalItems=len(self.rows))
        self.plugin.endOfDirectory(self.handle,cacheToDisc=False)
    def root(self):
        if self.ui.settings.get('update_on_home'):
            update=self.ui.client.sync('updates.state')
            if (update.get('available') or {}).get('available'):
                notice=self.tr('update_prepared' if update.get('ready') else 'update_available')+' '+text(update.get('release') or '')
                if update.get('activity')=='prepare':notice+=' · '+self.tr('preparing')
                self.row(notice,location('updates'))
        for kind in ['film','slides','theatre','hands']:
            self.row(self.tr(kind),location('section',{'kind':kind},entry='1'),True,art=self.ui.section_art(kind),description=self.tr(kind+'_description'))
        for view in ['continue','favorites','downloaded']:
            self.row(self.tr(view),location('list',{'view':view}),True)
        self.command('files')
        self.command('search')
        news=self.ui.client.sync('news.list')
        if self.ui.settings.get('news_on_home',True) and news.get('items'):
            unread=set(news.get('unread',[]))
            self.row(('● ' if unread else '')+self.tr('news'),location('news_page'),True,description=news['items'][0]['title'])
        self.finish(self.tr('home'))
    def enter_query(self):
        kind=self.query.get('kind')
        if self.params.get('entry')=='1' and kind:
            entry=self.ui.client.sync('catalog.enter',{'kind':kind})
            self.query.update({k:v for k,v in entry.get('entry_query',{}).items() if k in ('collection','topic')})
            if kind=='hands':self.query['hand_type']='show'
    def heading(self):
        kind=self.query.get('kind');view=self.query.get('view')
        label=self.tr('search') if 'q' in self.query else self.tr(view or section_kind(kind) or 'library')
        path=[label]
        if section_kind(kind)=='hands':path.append(self.tr('figure' if kind=='figure' else 'lessons' if self.query.get('hand_type')=='lesson' else 'shows'))
        if view!='continue':path.append(self.tr('kids' if self.query.get('collection')=='kids' else 'all_works'))
        if self.query.get('topic'):path.append(self.tr('topic_'+self.query['topic']))
        if self.query.get('series'):path.append(self.query.get('series_label') or self.query['series'])
        conditions=[self.ui.filter_label(k,self.query[k]) for k in sorted(self.query) if k not in ('kind','collection','topic','hand_type','offset','view','series','series_namespace','series_label') and self.query[k] not in ('',[])]
        return ' · '.join([' → '.join(path)]+conditions)
    def section(self):
        self.enter_query();kind=self.query.get('kind');view=self.query.get('view')
        if section_kind(kind)=='hands':
            for value,label in [('show','shows'),('figure','figure'),('lesson','lessons')]:
                query=dict(self.query,kind='figure' if value=='figure' else 'hands');query.pop('offset',None);query.pop('hand_type',None)
                if value!='figure':query['hand_type']=value
                self.row(self.tr(label),location('list',query),True,art=self.ui.section_art('hands'))
        else:
            current=self.query.get('collection')=='kids'
            for position,kids in enumerate((current,not current)):
                query=dict(self.query);query.pop('offset',None)
                if kids:query['collection']='kids'
                else:query.pop('collection',None)
                if kids!=current:query.pop('topic',None)
                label=self.tr('kids' if kids else 'all_works')
                if query.get('topic'):label+=' · '+self.tr('topic_'+query['topic'])
                self.row(label,location('list',query),True,art=self.ui.section_art(kind) if kind else None)
                if position==0 and kind=='film' and view!='continue':
                    sound_query=dict(self.query,with_sound=True);sound_query.pop('offset',None)
                    self.row(self.tr('with_sound'),location('list',sound_query),True)
        if kind in ('theatre','hands','lesson') and not view:self.row(self.tr('series'),location('series',self.query),True)
        if view!='continue':
            for key,field in [('topic','topic'),('initial','initial')]:
                self.row(self.tr(key),location('facets',self.query,field=field),True)
            self.command('filters','filters')
            self.command('search')
        self.finish(self.heading())

    def facets(self):
        field=self.params.get('field');require(field in ('topic','initial'),'ui.invalid_route')
        if field=='initial':values=list(ALPHABET);labels=[value or self.tr('all') for value in values]
        else:
            data=self.ui.client.sync('catalog.topics',{'kind':self.query.get('kind'),'collection':self.query.get('collection'),'language':self.ui.tr.language})
            values=['']+data['topics']
            labels=[self.tr('all')]+[self.tr('topic_'+value) if self.tr('topic_'+value)!='topic_'+value else data.get('labels',{}).get(value) or value for value in values[1:]]
        for value,label in zip(values,labels):
            query=dict(self.query);query.pop('offset',None);query.pop(field,None)
            if value:query[field]=value
            self.row(label,location('list',query),True,art=data.get('artwork',{}).get(value) if field=='topic' else None)
        self.finish(self.heading()+' · '+self.tr('topic' if field=='topic' else 'initial'))
    def services(self):
        for key in ['files','jobs','refresh_catalogue','settings','updates']:self.command(key)
        self.row(self.tr('news'),location('news_page'),True)
        self.finish(self.tr('tools'))
    def series(self):
        result=self.ui.client.sync('catalog.collections',dict(self.query,language=self.ui.tr.language))
        for group in result['items']:
            label=group['title'];counts=self.tr('collection_counts').format(ready=group['ready'],available=group['available'],total=group['declared'] or '—')
            if group['conflict']:counts+=' · '+self.tr('collection_conflict')
            query=dict(self.query,series=group['id'],series_namespace=group['namespace'],series_label=label);query.pop('offset',None)
            self.row(label,location('list',query),True,art=group.get('image_path'),description=counts+'\n'+group['description'] if group.get('description') else counts)
        self.finish(self.heading()+' · '+self.tr('series'))
    def news(self):
        news=self.ui.client.sync('news.list');unread=set(news.get('unread',[]))
        for item in news.get('items',[]):
            self.row(('● ' if item['id'] in unread else '')+item['title'],location('news_item',news_id=item['id'],scope_key=identity_key('feed-scope',news['scope_id'])),description=item.get('summary',''),role='article')
        self.finish(self.tr('news') if self.rows else self.tr('news')+' · '+self.tr('no_news'))
    def works(self,query=None,artwork=False):
        query=self.query if query is None else query
        if query.get('view')!='continue':return self.ui.client.sync('catalog.query',dict(query,limit=60,**({'artwork':True} if artwork else {})))
        items=[]
        latest=set()
        for row in self.ui.client.sync('history',{'artwork':True} if artwork else None):
            kind='film' if row['kind']=='video' else section_kind(row['kind'])
            if kind not in ('film','slides','theatre','hands') or kind in latest:continue
            latest.add(kind);metadata=json.loads(row['metadata_json'])
            item=dict(metadata,kind=kind,content_key=row['content_key'],revision_key=row['revision_key'],copy_id=row.get('copy_id'),resume=True,collection_id=row.get('collection_id'),catalog_collection=row.get('catalog_collection'))
            if row.get('artwork'):item['artwork']=row['artwork']
            items.append(item)
        offset=query.get('offset',0)
        return {'items':items[offset:offset+60],'total':len(items)}
    def library(self):
        self.enter_query();result=self.works(artwork=True)
        for item in result['items']:
            label=self.tr(section_kind(item.get('kind')))+': '+item.get('title','') if self.query.get('view')=='continue' else None
            self.work(item,label)
        offset=self.query.get('offset',0)
        if offset:self.row(self.tr('previous_page'),location('list',dict(self.query,offset=max(0,offset-60))),True)
        if offset+60<result['total']:self.row(self.tr('next_page'),location('list',dict(self.query,offset=offset+60)),True)
        self.finish(self.heading()+(' · '+self.tr('no_materials') if not result['items'] else ''),'videos')
    def action_picker(self):
        query=dict(self.query)
        while self.ui.running:
            result=self.works(query);items=result['items'];offset=query.get('offset',0)
            if not items:xbmcgui.Dialog().ok(self.tr('card_actions'),self.tr('no_materials'));return
            labels=[i['title']+(' · '+text(i['year']) if i.get('year') else '') for i in items]
            pages=[]
            if offset:pages.append(('previous_page',max(0,offset-60)))
            if offset+60<result['total']:pages.append(('next_page',offset+60))
            chosen=xbmcgui.Dialog().select(self.tr('card_actions'),labels+[self.tr(p[0]) for p in pages])
            if chosen<0:return
            if chosen<len(items):
                item=self.ui.client.sync('catalog.item',{'item':reference(items[chosen])})
                self.ui.card_actions(item);return
            query['offset']=pages[chosen-len(items)][1]
    def resolved_item(self):
        supplied=json.loads(self.params.get('item','{}'))
        return self.ui.client.sync('catalog.item',{'item':reference(supplied)})
    def action(self):
        route=self.params.get('route','root')
        language_before=[]
        def operation():
            language_before.append(self.ui.tr.language)
            base={k:v for k,v in self.query.items() if k in ('kind','hand_type','collection','view','series','series_namespace','series_label')}
            self.ui.nav.enter('search' if 'q' in self.query else 'library',self.query.get('kind'),self.query,base,push=False)
            if route=='open':self.ui.open_item(dict(reference(json.loads(self.params['item'])),resume=json.loads(self.params['item']).get('resume')))
            elif route=='item_actions':self.ui.card_actions(self.resolved_item())
            elif route=='item_command':self.ui.card_action(self.params.get('command'),self.resolved_item())
            elif route=='actions':
                if self.params.get('item'):self.ui.card_actions(self.resolved_item())
            elif route=='collection':self.ui.choose_collection()
            elif route=='filters':self.ui.collection_filters()
            elif route=='topic':self.ui.filter_dialog('topic')
            elif route=='with_sound':
                require(self.query.get('kind')=='film','ui.invalid_route')
                if self.ui.query.get('with_sound'):self.ui.query.pop('with_sound',None)
                else:
                    self.ui.query['with_sound']=True;self.ui.client.submit('voices.refresh')
                self.ui.query.pop('offset',None);self.ui.reload()
            elif route=='alphabet':
                letters=[v or self.tr('all') for v in ALPHABET];current=self.query.get('initial','')
                selected=xbmcgui.Dialog().select(self.tr('initial'),letters,preselect=ALPHABET.index(current) if current in ALPHABET else 0)
                if selected>=0:
                    if ALPHABET[selected]:self.ui.query['initial']=ALPHABET[selected]
                    else:self.ui.query.pop('initial',None)
                    self.ui.query.pop('offset',None);self.ui.reload()
            elif route=='hand_tab':
                tab=self.params.get('tab');require(tab in ('show','figure','lesson'),'ui.invalid_route')
                self.ui.query.update(kind='figure' if tab=='figure' else 'hands');self.ui.query.pop('hand_type',None);self.ui.query.pop('offset',None)
                if tab!='figure':self.ui.query['hand_type']=tab
                self.ui.reload()
            elif route=='search':
                value=self.ui.keyboard_text('search',self.query.get('q',''))
                if value is None:return
                query=dict(self.query,q=value);query.pop('offset',None)
                xbmc.executebuiltin('Container.Update('+location('list',query)+')')
            elif route=='files':self.ui.open_file()
            elif route=='jobs':self.ui.show_jobs()
            elif route=='refresh_catalogue':self.ui.client.submit('catalog.refresh',callback=self.ui.loading_result)
            elif route=='news':self.ui.news_list()
            elif route=='news_item':
                news=self.ui.client.sync('news.list')
                require(identity_key('feed-scope',news['scope_id'])==self.params.get('scope_key'),'news.stale_scope')
                item=next((i for i in news['items'] if i['id']==self.params.get('news_id')),None);require(item,'news.item_missing')
                self.ui.show_news(dict(item,scope_id=news['scope_id']))
            elif route=='settings':self.ui.show_settings()
            elif route=='storage':self.ui.show_settings(section='storage')
            elif route=='updates':self.ui.show_updates()
            elif route=='exit':xbmc.executebuiltin('Action(Back)')
            else:raise TenyError('ui.invalid_route')
        self.ui.start(native=True,operation=operation)
        # Refresh only when the returned state actually changed a notice.
        language_changed=bool(language_before and language_before[0]!=self.ui.tr.language)
        if (route=='news_item' or language_changed or self.ui.catalogue_notice_changed) and xbmc.getInfoLabel('Container.PluginName')==ADDON:xbmc.executebuiltin('Container.Refresh')
    def run(self):
        if self.handle<0:
            self.action();return
        self.ui.prepare()
        route=self.params.get('route','root')
        if route=='root':self.root()
        elif route=='section':self.section()
        elif route=='list':self.library()
        elif route=='services':
            self.plugin.endOfDirectory(self.handle,succeeded=False,cacheToDisc=False)
            self.ui.show_settings()
        elif route=='facets':self.facets()
        elif route=='news_page':self.news()
        elif route=='series':self.series()
        else:raise TenyError('ui.invalid_route')

def main(argv=None):
    args=sys.argv if argv is None else argv
    handle=int(args[1]) if len(args)>1 else -1
    ui=Commands()
    try:Browser(handle,parameters(args[2] if len(args)>2 else ''),ui).run()
    except Exception as error:
        ui.error(error)
        if handle>=0:xbmcplugin.endOfDirectory(handle,succeeded=False,cacheToDisc=False)
    finally:
        if ui.client.running:ui.close_ui() if ui.scene or ui.opening is not None else ui.client.close()
