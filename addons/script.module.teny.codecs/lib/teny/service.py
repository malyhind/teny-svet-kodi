# -*- coding: utf-8 -*-
from __future__ import absolute_import,division,unicode_literals
import json
import os
import threading
import time
import uuid
import hashlib
import sqlite3
from .compat import Queue,Empty,BaseHTTPRequestHandler,HTTPServer,ThreadingMixIn,http_client,translate_path,makedirs,json_bytes,text,integer_types
from .database import Database,Preferences
from . import ui_launch
from .policy import AccessPolicy,ProductPolicy
from .catalog import Catalog,CatalogRefresh
from .gateway import load_json,save_private,local_rpc,snapshot_runtime,serve_file
from .artwork import Artwork
from .jobs import Workers,Journal,TRANSIENT
from .playback import Session
from .engine import Prepared
from .audio import Mixer,MixStream,milliseconds
from .scene import Light
from .text import nominal_windows,voice_windows,pages
from .kodi_media import KodiMedia,NullMedia
from .errors import TenyError,require
from .updates import UpdateController,RepositoryConfigurator
from .news import News,markdown,localized as localized_news
from .media_formats import MediaFormats
from .identity import key
from .loading import Loading
from .ready import Ready
from .sfx import SoundDeck,projector_applicable,prepare_effects,prepare_layers
from .music import Music,selection as music_selection
from .text_flow import TextFlow,TEXT_KEYS,validate as validate_text,windows_for

class Request(object):
    def __init__(self,method,params):self.method,self.params,self.event,self.result,self.error=method,params,threading.Event(),None,None

class Actor(Loading,TextFlow):
    def __init__(self,module_root,profile,media_factory=None,fetcher_factory=None):
        self.module_root,self.profile=module_root,profile
        self.queue=Queue();self.workers=Workers(self.queue)
        self.media=(media_factory or (lambda events:NullMedia()))(self.queue)
        self.sfx=SoundDeck(self.media.xbmc,self.media.rpc,profile,os.path.join(module_root,'resources','audio')) if hasattr(self.media,'xbmc') else None
        self.sfx_epoch=None;self.pending_click=None
        self.music=None
        self.session,self.prepared,self.current,self.plan,self.stream=None,None,None,None,None
        self.frame,self.sequence,self.rendering,self.render_time=None,0,False,None
        self.frame_generation,self.frame_sequence=0,0
        self.pending_resume=None;self.native_clip=None
        self.light=Light();self.jobs={};self.stopping=False;self.error=None;self.gateway=None;self.formats=MediaFormats()
        self.thread=threading.Thread(target=self.run,name='TenyActor');self.thread.daemon=True
        self.ready=threading.Event()
        self.startup_error=None
        self.updater=None;self.update_busy=False;self.home_dirty=False
        self.news=None;self.news_jobs={};self.suspended=False;self.last_schedule=0;self.startup_check=True
        self.system_pause_session=None
        self.journal=None;self.published_frame=None;self.offered_frame=None;self.render_files=set();self.ack_sequence=0
        self.update_handoff=None
        self.update_intent=None;self.cancelled_update_intents=set()
        self.catalog_refresh=None;self.catalog_jobs={};self.client_version=None
        self.fetcher_factory=fetcher_factory;self.offers_jobs={};self.loading_jobs={};self.delete_jobs={};self.voice_jobs={}
        self.artwork=None;self.thumbnails=None;self.thumbnail_steps={}
        self.snapshot_serial=0
        self.caption_layouts={};self.text_pending=None
        self.collection_epoch=0;self.collection_next_cache=None
    def start(self):self.thread.start();return self
    def call(self,method,params=None,timeout=20):
        if self.startup_error:raise self.startup_error
        request=Request(method,params or {});self.queue.put(request)
        if not request.event.wait(timeout):raise TenyError('service.request_timeout')
        if request.error:raise request.error
        return request.result
    def run(self):
        try:
            self.db=Database(os.path.join(self.profile,'profile.sqlite'),os.path.join(self.module_root,'resources/profile-schema.sql'))
            self.prefs=Preferences(self.db);self.policy=AccessPolicy(self.prefs,defaults=load_json(os.path.join(self.module_root,'resources/catalog/kids-defaults.json')))
            if self.sfx:self.sfx.recover()
            self.catalog=Catalog(self.module_root,self.db,self.policy,self.profile)
            if not self.db.readonly:self.catalog.register_bundled()
            self.journal=Journal(self.db)
            if not self.db.readonly:self.jobs=self.journal.recover()
            self.network_config=load_json(os.path.join(self.profile,'network.json'),{})
            self.configure_news()
            self.configure_catalog()
            self.scan_installed_updates()
            self.gateway=load_json(os.path.join(self.profile,'gateway.json'))
            self.music=Music(self.profile,os.path.join(self.module_root,'resources','audio'),self.gw,self.gateway or {},MediaFormats())
            config=load_json(os.path.join(self.module_root,'resources/release-config.json'))
            self.client_version=(config or {}).get('functional_version')
            self.product=ProductPolicy(config)
            if config:
                installed={}
                try:
                    import xbmcaddon
                    for ident in ('script.teny.svet','service.teny.svet','service.teny.gateway','script.module.teny.codecs'):installed[ident]=xbmcaddon.Addon(ident).getAddonInfo('version')
                    try:installed['repository.teny.svet']=xbmcaddon.Addon('repository.teny.svet').getAddonInfo('version')
                    except RuntimeError:pass
                    try:installed['script.module.teny.openmpt']=xbmcaddon.Addon('script.module.teny.openmpt').getAddonInfo('version')
                    except RuntimeError:pass
                except ImportError:pass
                for line,source in self.product.repositories().items():
                    updater=UpdateController(self.profile,self.gw,line,source['info_url'],source['datadir'],installed)
                    seed=os.path.join(self.module_root,'resources/bootstrap-index-'+line+'.xml')
                    if os.path.isfile(seed) and self.gateway:
                        try:
                            with open(seed,'rb') as stream:updater.seed(stream.read())
                        except (TenyError,IOError,OSError) as error:self.error=TenyError('service.repository_pending',text(error)).as_dict()
                    if line==config['line']:self.updater=updater
                try:
                    import xbmc,xbmcaddon
                    repo=xbmcaddon.Addon('repository.teny.svet')
                    RepositoryConfigurator(self.profile,translate_path(repo.getAddonInfo('path')),self.gateway,xbmc.executebuiltin).activate()
                except (ImportError,RuntimeError,TenyError,OSError):pass
            self.resume_thumbnails()
            self.ready.set()
            while not self.stopping:
                try:message=self.queue.get(timeout=0.04)
                except Empty:message=None
                if isinstance(message,Request):
                    try:message.result=self.dispatch(message.method,message.params)
                    except TenyError as error:message.error=error
                    except Exception as error:message.error=TenyError('runtime.command',text(error))
                    finally:message.event.set()
                elif message:
                    try:self.worker_message(message)
                    except Exception as error:self.error=TenyError('runtime.result',text(error)).as_dict()
                try:
                    if hasattr(self.media,'pump_events'):self.media.pump_events()
                    self.tick();self.schedule()
                except Exception as error:self.error=TenyError('runtime.tick',text(error)).as_dict()
        except Exception as error:
            self.startup_error=error if isinstance(error,TenyError) else TenyError('service.startup',text(error))
        finally:
            if self.artwork:self.artwork.close()
            if getattr(self,'music',None):self.save_music();self.music.close()
            self.ready.set();self.close_stream();self.media.stop();self.workers.close()
            if self.sfx:self.sfx.close()
            if self.session and hasattr(self,'db') and not self.db.readonly:self.persist()
            if self.prepared:self.prepared.close()
            if hasattr(self,'db'):self.db.close()

    def gw(self,method,params=None):
        self.gateway=self.gateway or load_json(os.path.join(self.profile,'gateway.json'))
        require(self.gateway,'service.gateway_unavailable')
        return local_rpc(self.gateway,method,params,timeout=2 if method not in ('download','fetch_json') else 120)

    def snapshot(self):
        self.snapshot_serial+=1
        caption=self.caption()
        result=self.session.snapshot() if self.session else {'phase':'closed','generation':0}
        result.update(frame=self.frame,sequence=self.frame_sequence,frame_generation=self.frame_generation,current=self.policy.kids_metadata(self.current) if self.current else self.current,error=self.error,
                      caption=caption,jobs=[j for j in self.jobs.values() if j['kind']!='render'],light=dict(self.light.__dict__))
        result['voice_download']=self.voice_download()
        result['resume_required']=self.pending_resume is not None
        if self.pending_resume:result['resume']=dict(self.pending_resume['saved'],title=(self.current or {}).get('title',''))
        result['unit_count']=len(self.session.units) if self.session else 0
        result['text_available']=bool(self.prepared and (self.prepared.has_text or self.prepared.metadata.get('score')))
        result['snapshot_serial']=self.snapshot_serial
        result['notice_revision']=[self.catalog.editions.revision(),self.catalog.availability_revision]
        if self.session and self.session.phase=='final':result['next_part']=self.next_collection_part()
        if self.session and self.session.text_pages:
            cue=self.session.text_pages[min(self.session.text_page,len(self.session.text_pages)-1)]
            if isinstance(cue,dict):result['caption_cue']=dict(cue,index=self.session.text_page,count=len(self.session.text_pages))
        if getattr(self,'music',None):result['music']=self.music.snapshot()
        result['preparation']=self.preparation()
        self.text_state(result)
        return result

    def preparation(self):
        if not self.session or self.session.phase in ('closed','final','error'):return None
        pending=[j for j in self.jobs.values() if j.get('generation')==self.session.generation and j['kind'] in ('open','unit') and j['state']=='running']
        if pending:
            job=pending[-1]
            return {'job_id':job['id'],'generation':self.session.generation,'stage':job.get('stage','content' if job['kind']=='open' else 'audio'),'done':job.get('done',0),'total':job.get('total')}
        if self.session.media_pending:
            return {'generation':self.session.generation,'stage':'audio_buffer','done':0,'total':None}
        return None

    def voice_download(self):
        context=self.prepared
        job=self.jobs.get(getattr(context,'voice_download_id',None))
        if not job or not self.session or self.session.phase=='closed':return None
        if job['state'] not in ('running','failed'):return None
        value={key:job.get(key) for key in ('id','state','done','total','error')}
        value['stage']='archive_audio' if job['plan'].get('archive_audio') else 'audio_package'
        return value

    def caption(self):
        if not self.session or not self.prepared:return ''
        if not self.session.text_enabled:return ''
        if self.session.phase=='preparing' and not self.session.resources_ready:return ''
        if self.session.text_pages:
            if not getattr(self.session,'caption_manual',False):
                available=[i for i,p in enumerate(self.session.text_pages) if p['start_ms']<=self.session.time_ms]
                if not available:return ''
                self.session.text_page=available[-1]
            page=self.session.text_pages[min(self.session.text_page,len(self.session.text_pages)-1)]
            return page['text'] if isinstance(page,dict) else page
        return self.prepared.caption(self.session.index)

    def submit(self,kind,operation,generation=None,plan=None):
        ident=self.workers.submit(kind,operation,generation)
        self.jobs[ident]={'id':ident,'kind':kind,'state':'running','done':0,'total':None,'generation':generation,'plan':plan or {}}
        if self.journal and not self.db.readonly:self.journal.save(self.jobs[ident])
        return ident

    def configure_news(self):
        base=self.network_config.get('public_base','https://tenireel.ru')
        home=self.network_config.get('home_base','') if self.network_config.get('network_mode')=='home' else ''
        scope=key('scope1','news','home',home) if home else 'news:public'
        self.news=News(self.db,self.gw,scope,base)

    def configure_catalog(self):
        self.collection_epoch+=1
        home=self.network_config.get('home_base','') if self.network_config.get('network_mode')=='home' else ''
        scope=key('scope1','catalog','home',home) if home else 'public'
        self.catalog.set_scope(scope)
        if not self.db.readonly:self.catalog_refresh=CatalogRefresh(self.catalog,self.db,self.gw,self.network_config.get('public_base','https://tenireel.ru'))
        self.configure_loading()
        from .catalog_art import CatalogArt
        self.catalog_art=CatalogArt(self.module_root,self.profile,scope,self.network_config.get('public_base','https://tenireel.ru'),self.fetcher,lambda:self.notify_catalog_art(scope))
        self.policy.resources=self.catalog_art
        self.catalog_art.remember(self.offers.items(),receive=False)
        self.offers.resources=self.catalog_art
        try:
            if self.artwork:self.artwork.configure(self.fetcher,scope,self.network_config.get('public_base','https://tenireel.ru'))
            else:self.artwork=Artwork(self.profile,self.fetcher,scope,self.network_config.get('public_base','https://tenireel.ru'),self.artwork_context,getattr(self.media,'rpc',None))
        except (TenyError,IOError,OSError):pass
        if self.catalog_refresh:self.catalog_refresh.fetcher=self.fetcher;self.catalog_refresh.resources=self.catalog_art
        if self.artwork and not self.db.readonly:
            from .thumbnail_library import ThumbnailLibrary
            for ident in self.thumbnail_steps:self.workers.cancel(ident)
            if self.thumbnails:
                previous=self.thumbnails.active
                if previous and previous in self.jobs:self.jobs[previous]['state']='interrupted';self.journal.save(self.jobs[previous])
                self.thumbnails.bind(self.fetcher,self.artwork,scope,self.network_config.get('public_base','https://tenireel.ru'))
            else:
                try:self.thumbnails=ThumbnailLibrary(self.profile,self.fetcher,self.artwork,scope,self.network_config.get('public_base','https://tenireel.ru'));self.thumbnail_error=None
                except (TenyError,IOError,OSError,sqlite3.Error) as error:self.thumbnail_error={'code':getattr(error,'code','storage.write_failed')}
            self.artwork.library=self.thumbnails

    def start_thumbnails(self,manual=False,revision=None):
        library=self.thumbnails;require(library,getattr(self,'thumbnail_error',{}).get('code','storage.write_failed') if getattr(self,'thumbnail_error',None) else 'storage.write_failed')
        if library.active:return {'scheduled':False,'job_id':library.active}
        if manual:library.state.update(enabled=True,paused=False);library.save()
        if not manual and (not library.state['enabled'] or library.state['paused']):return {'scheduled':False}
        if not self.network_config.get('online',True) or self.suspended:return {'scheduled':False,'offline':True}
        from .catalog import ArchiveIndex,validate_catalog
        pending=self.catalog_refresh.pending if self.catalog_refresh and os.path.isfile(self.catalog_refresh.pending) else None
        archive=ArchiveIndex(pending,self.catalog.namespace()) if pending else self.catalog.archive()
        revision=revision or (validate_catalog(archive.path) if archive else '')
        signature=key('thumbnail-set',self.catalog.scope,revision,library.state['collection'],json_bytes(self.policy.rule('film')).decode('utf8'),json_bytes(self.policy.defaults).decode('utf8'),json_bytes(self.prefs.get('adult_access')).decode('utf8'))
        if not library.wants_sync(signature,manual):return {'scheduled':False}
        query={'kind':'film'}
        if library.state['collection']=='kids':query['collection']='kids'
        items=self.catalog.query(query,all_items=True,archive_override=archive)['items']
        ident=uuid.uuid4().hex;library.start(items,signature,ident)
        self.jobs[ident]={'id':ident,'kind':'thumbnails','state':'running','done':library.state['done'],'total':library.state['total'],'plan':{'collection':library.state['collection']}}
        self.journal.save(self.jobs[ident]);self.next_thumbnail_step(ident)
        return {'scheduled':True,'job_id':ident}

    def resume_thumbnails(self):
        if not self.thumbnails:return {'scheduled':False}
        try:return self.start_thumbnails()
        except (TenyError,IOError,OSError,sqlite3.Error) as error:
            self.thumbnails.state.update(phase='partial',error={'code':getattr(error,'code','storage.write_failed')});self.thumbnails.save()
            return {'scheduled':False}

    def configure_thumbnails(self,params):
        library=self.thumbnails
        if 'enabled' in params:require(isinstance(params['enabled'],bool),'catalog.invalid_setting')
        paused=library.state['paused']
        if library.active:self.pause_thumbnails()
        if 'folder' in params or 'collection' in params:library.configure(params.get('folder'),params.get('collection'))
        enabled=params.get('enabled',library.state['enabled'])
        paused=paused if 'enabled' not in params else False
        library.state.update(enabled=enabled,paused=paused if enabled else False)
        if not enabled:library.state['phase']='idle'
        elif paused:library.state['phase']='paused'
        library.save();result=self.resume_thumbnails()
        return dict(library.snapshot(),offline=result.get('offline',False))

    def next_thumbnail_step(self,public_id):
        library=self.thumbnails;task=library.next_task()
        if task is None:
            library.finish();job=self.jobs[public_id]
            job.update(state='failed' if library.state.get('failed') else 'ready',done=library.state['done']+library.state['failed'],error=library.state.get('error'))
            self.journal.save(job);self.notify_catalog_art(self.catalog.scope);return
        ident=self.workers.submit('thumbnails.step',lambda cancel,progress:library.obtain(task,cancel))
        self.thumbnail_steps[ident]=(library,task,public_id)

    def pause_thumbnails(self):
        library=self.thumbnails;ident=library.active
        library.pause()
        for step,(_,task,public_id) in list(self.thumbnail_steps.items()):
            if public_id==ident:self.workers.cancel(step)
        if ident and ident in self.jobs:
            self.jobs[ident]['state']='cancelled';self.journal.save(self.jobs[ident])
        return True

    def kids_policy_changed(self,kind,before,after):
        if before==after:return
        host=getattr(self.media,'xbmc',None)
        if host:host.executebuiltin('NotifyAll(script.teny.svet,catalog_policy)')
        library=self.thumbnails
        if kind!='film' or not library or not library.state['enabled'] or library.state['collection']!='kids':return
        fields=('kids_topics','kids_added','kids_removed')
        if all(before.get(key)==after.get(key) for key in fields) or library.state['paused']:return
        if library.active:
            self.pause_thumbnails();library.state.update(paused=False,phase='interrupted');library.save()
        try:self.start_thumbnails()
        except (TenyError,IOError,OSError) as error:
            library.state.update(phase='partial',error={'code':getattr(error,'code','storage.write_failed')});library.save()

    def artwork_context(self):
        host=getattr(self.media,'xbmc',None)
        if not host or not hasattr(host,'getInfoLabel'):return None,None
        try:
            keys=json.loads(host.getInfoLabel('Container.Property(teny.cover_keys)') or '[]')
            return host.getInfoLabel('ListItem.Property(teny.cover_id)'),set(keys)
        except (ValueError,TypeError):return '',set()

    def notify_catalog_art(self,scope):
        if scope!=self.catalog.scope:return
        host=getattr(self.media,'xbmc',None)
        if host:host.executebuiltin('NotifyAll(script.teny.svet,catalog_art)')

    def decorate_artwork(self,items):
        if not self.artwork:return items
        values=[]
        for item in items:
            current=dict(item)
            if current.get('copy_id') and current.get('bundle'):
                try:current['bundle']=self.registry.receipt(current['copy_id'],self.catalog.scope)
                except TenyError:current.pop('bundle',None)
            values.append(current)
        return self.artwork.decorate(values)

    def refresh_catalog(self,manual=False):
        owner=self.catalog_refresh
        require(owner,'storage.newer_schema')
        online=self.network_config.get('online',True) and not self.suspended
        jobs=[];request=owner.begin(manual,online=online,client_version=self.client_version)
        if request:
            ident=self.submit('catalog.refresh',lambda cancel,progress:owner.fetch(request,cancel,progress),plan={'scope_id':owner.scope})
            self.catalog_jobs[ident]=owner;jobs.append(ident)
        offer_job=self.refresh_offers(manual)
        if offer_job:jobs.append(offer_job)
        return {'scheduled':bool(jobs),'job_id':jobs[0] if jobs else None,'jobs':jobs}

    def refresh_offers(self,manual=False,datasets=None):
        offers=self.offers;request=offers.begin(manual,self.network_config.get('online',True) and not self.suspended,datasets,client_version=self.client_version)
        if not request:return None
        ident=self.submit('offers.refresh',lambda cancel,progress:offers.fetch(request,cancel,progress),plan={'scope_id':offers.scope,'datasets':request['datasets']})
        self.offers_jobs[ident]=offers;return ident

    def refresh_news(self,manual=False):
        owner=self.news;request=owner.begin(manual,online=self.network_config.get('online',True) and not self.suspended)
        if not request:return {'scheduled':False}
        ident=self.submit('news.refresh',lambda cancel,progress:owner.fetch(request),plan={'scope_id':owner.scope})
        self.news_jobs[ident]=owner
        return {'scheduled':True,'job_id':ident}

    def begin_update(self,prepare=False,automatic=False):
        require(self.updater,'update.source_unconfigured');require(not self.update_busy,'update.busy')
        controller=self.updater
        if prepare:
            plan=controller.prepare_plan()
            controller.clear_error()
            operation=lambda cancel,progress:controller.fetch_prepare(plan,cancel,progress)
        else:
            controller.begin_check();operation=lambda cancel,progress:controller.fetch_check()
        self.update_busy=True
        self.home_dirty=True
        return {'job_id':self.submit('updates.prepare' if prepare else 'updates.check',operation,plan={'automatic':bool(automatic)})}

    def schedule(self):
        now=time.time()
        if now>=self.last_schedule and now-self.last_schedule<1:return
        self.last_schedule=now
        if getattr(self,'home_dirty',False) and ui_launch.refresh_home(getattr(self.media,'xbmc',None)):self.home_dirty=False
        if self.suspended or self.db.readonly or not self.network_config.get('online',True):return
        self.refresh_news()
        self.refresh_catalog()
        if self.updater and not self.update_busy and self.updater.due(self.prefs.get('update_interval'),self.startup_check):self.begin_update(automatic=True)
        self.startup_check=False

    def dispatch(self,method,params):
        if method=='thumbnails.state':return self.thumbnails.snapshot() if self.thumbnails else {'phase':'unavailable','error':getattr(self,'thumbnail_error',None)}
        if method.startswith('thumbnails.'):
            self.policy.require_settings();require(self.thumbnails,(getattr(self,'thumbnail_error',None) or {}).get('code','storage.write_failed'))
            if method=='thumbnails.start':return self.start_thumbnails(True)
            if method=='thumbnails.pause':return self.pause_thumbnails()
            if method=='thumbnails.configure':return self.configure_thumbnails(params)
            if method=='thumbnails.clear':
                if self.thumbnails.active:self.pause_thumbnails()
                return self.thumbnails.clear()
        if method=='health':return {'protocol':1,'profile_schema':1,'phase':self.session.phase if self.session else 'closed'}
        if method=='snapshot':self.offered_frame=self.frame;return self.snapshot()
        if method=='system.suspend':
            was_suspended=self.suspended
            self.suspended=bool(params.get('value'))
            if self.suspended and self.session and self.session.phase!='closed':
                self.system_pause_session=self.session.session_id
                self.session.dispatch('suspend');self.process_events()
            if was_suspended and not self.suspended:self.resume_thumbnails()
            return True
        if method=='jobs':return [j for j in self.jobs.values() if j['kind'] not in TRANSIENT]
        if method=='news.list':return dict(self.news.state(),scope_id=self.news.scope,items=self.news.items(params.get('language')),unread=[i['id'] for i in self.news.unread()],busy=self.news.busy)
        if method=='news.refresh':return self.refresh_news(True)
        if method=='news.read':
            require(params.get('scope_id')==self.news.scope,'news.stale_scope')
            item=next((i for i in self.news.items() if i['id']==params['id']),None);require(item,'news.item_missing')
            self.news.mark(item)
            item=localized_news(item,params.get('language'))
            return {'item':item,'body':markdown(item['content_text'])}
        if method=='catalog.query':
            query=dict(params);artwork=query.pop('artwork',False);result=self.catalog.query(query)
            if artwork:result['items']=self.decorate_artwork(result['items'])
            return result
        if method=='catalog.item':return self.resolve_loading_item({'item':params['item']})
        if method=='catalog.collections':
            query=dict(params);language=query.pop('language','en');groups=self.catalog.collections(query,language)
            from .catalog_art import localized
            for group in groups:
                kind=query.get('kind') or group.get('kind');kind='theatre' if kind=='teny-theatre-2-draft' else 'hands' if kind=='teny-hands-2' else kind
                art=self.catalog_art.collection(kind,group['id']);group['image_path']=self.catalog_art.collection_image(kind,group['id'])
                group['description']=localized(art.get('descriptions'),language) or art.get('description','')
            return {'items':groups}
        if method=='collection.next':
            require(self.session and params.get('session_id')==self.session.session_id and self.session.phase=='final','playback.stale_session')
            return {'item':self.next_collection_part(force=True)}
        if method=='catalog.enter':
            self.catalog.availability(reset=True)
            changed=self.catalog_refresh.enter() if self.catalog_refresh else False
            changed=self.offers.enter() or changed
            if changed:self.collection_epoch+=1;self.scan_installed_updates()
            if params.get('kind'):
                from .catalog_settings import CatalogSettings
                return {'changed':changed,'entry_query':CatalogSettings(self.prefs,self.policy).query(params['kind'])}
            return changed
        if method in ('catalog.settings','catalog.configure','catalog.topics','catalog.kids.set'):
            from .catalog_settings import CatalogSettings
            settings=CatalogSettings(self.prefs,self.policy,getattr(self,'catalog_art',None))
            if method=='catalog.topics':
                topics=settings.topics(params.get('kind'),params.get('collection'));kind=params.get('kind');language=params.get('language',self.prefs.get('ui_language'))
                from .catalog_art import localized
                resources=getattr(self,'catalog_art',None)
                return {'topics':topics,'labels':{ident:localized(resources.rubric(kind,ident).get('titles'),language) for ident in topics} if resources else {},'artwork':{ident:resources.rubric_image(kind,ident) for ident in topics} if resources else {}}
            if method=='catalog.settings':return settings.get(params['kind'])
            if method=='catalog.kids.set':
                self.policy.require_settings()
                require(isinstance(params.get('item'),dict) and params['item'].get('content_key') and isinstance(params.get('include'),bool),'catalog.invalid_setting')
                reference=params['item']
                item=self.catalog.find(reference['content_key'],None if reference.get('general_card') else reference.get('revision_key'),None if reference.get('general_card') else reference.get('copy_id'),for_settings=True)
                kind=item.get('kind');before=self.policy.rule(kind)
                result=settings.include_kids(item,params['include']);after=self.policy.rule(kind)
                if before!=after:self.collection_epoch+=1
                self.kids_policy_changed(kind,before,after);return result
            before=settings.get(params['kind'])['policy']
            result=settings.configure(params['kind'],params['patch']);self.collection_epoch+=1
            self.kids_policy_changed(result['kind'],before,result['policy']);return result
        if method=='catalog.refresh':return self.refresh_catalog(True)
        if method=='voices.refresh':
            ident=self.refresh_offers(True,['film-voices']);return {'scheduled':bool(ident),'job_id':ident}
        if method=='catalog.copies':
            archive=self.catalog.archive();require(archive,'catalog.missing')
            return self.policy.filter(archive.copies(params['edition_id']),params.get('catalog_collection'))
        if method=='catalog.facets':
            archive=self.catalog.archive();require(archive,'catalog.missing')
            query=dict(params,limit=100000,offset=0);items=archive.query(query,self.policy)['items']
            return {field:sorted(set(text(i.get(field,'')) for i in items if i.get(field))) for field in ('year','author','artist','initial','source')}
        if method=='settings.get':return {'values':dict((k,self.prefs.get(k)) for k in __import__('teny.database',fromlist=['DEFAULTS']).DEFAULTS),'language':self.prefs.get('ui_language'),'pin_protected':bool(self.prefs.get('pin')),'network_mode':self.network_config.get('network_mode','direct'),'online':self.network_config.get('online',True)}
        if method=='music.configure':
            self.policy.require_settings();config=music_selection(params.get('selection'))
            self.prefs.set('music_selection',config,params.get('content_key'));self.prefs.set('music_source',config['mode'],params.get('content_key'))
            if self.session and self.session.phase!='closed':self.session.dispatch('audio_changed');self.process_events()
            return True
        if method=='music.state':return self.music.snapshot() if self.music else {'mode':'package'}
        if method=='music.stations':return load_json(os.path.join(self.module_root,'resources','audio','radio-stations.json'),[])
        if method=='music.retry':
            self.policy.require_settings();self.save_music()
            if getattr(self,'music',None):self.music.close()
            if self.session and self.session.phase!='closed':self.session.dispatch('audio_changed');self.process_events()
            return True
        if method=='music.next':
            self.policy.require_settings();self.save_music();state=self.prefs.get('music_state') or {};saved=state.get('playlist')
            require(saved and saved.get('paths'),'audio.no_music_track')
            from .audio import Playlist
            config=self.prefs.get('music_selection') or {'mode':'package'}
            playlist=Playlist(saved['paths'],config.get('shuffle',False),config.get('repeat',True),saved=saved)
            if playlist.next() is None:playlist.time_ms=state.get('duration_ms',playlist.time_ms)
            state['playlist']=playlist.snapshot();self.prefs.set('music_state',state)
            if getattr(self,'music',None):self.music.close()
            if self.session and self.session.phase!='closed':self.session.dispatch('audio_changed');self.process_events()
            return True
        if method=='settings.set':
            self.policy.require_settings();key=params['key'];value=params.get('value')
            from .sections import SETTINGS as SECTION_SETTINGS
            section_change=key in SECTION_SETTINGS.values()
            if section_change:require(isinstance(value,bool) and not params.get('content_key'),'catalog.invalid_setting')
            if key=='online':
                require(isinstance(value,bool) and not params.get('content_key'),'network.invalid_setting')
                return self.dispatch('network.configure',dict(self.network_config,online=value))
            if key in TEXT_KEYS:validate_text(key,value,reset=params.get('content_key') is not None)
            if key=='remote_keyboard_layout':require(value in ('auto','en','ru'),'keyboard.invalid_layouts')
            if key in ('temp_budget','saved_budget'):
                require(isinstance(value,integer_types) and not isinstance(value,bool) and value>=0,'storage.quota')
                candidates=set(self.registry.temporary(self.catalog.scope,(self.session.copy_id,) if self.session else (),self.prefs.get('protect_favorites')))
                ownership='managed-temp' if key=='temp_budget' else 'managed-saved'
                from .storage_policy import internal
                protected=sum(row['bytes'] or 0 for row in self.db.query('SELECT copy_id,bytes,roots.uri FROM copies JOIN roots USING(root_id) WHERE ownership=?',(ownership,)) if (ownership!='managed-saved' or internal(self.profile,row['uri'])) and (ownership=='managed-saved' or row['copy_id'] not in candidates))
                require(value>=protected,'storage.protected_quota')
            if key.endswith('_gain') and value is not None:require(isinstance(value,(int,float)) and 0<=value<=4,'audio.invalid_gain')
            if key in ('projector_hum','frame_click') and value is not None:require(isinstance(value,bool),'audio.invalid_effect_setting')
            if key in ('auto_voice_film','auto_voice_theatre','auto_voice_hands') and value is not None:require(isinstance(value,bool),'voice.not_available')
            if key=='auto_update_installed':require(isinstance(value,bool) and not params.get('content_key'),'catalog.invalid_setting')
            if key=='frame_seconds':
                from .slide_timing import INTERVALS
                require(value is None and bool(params.get('content_key')) or isinstance(value,integer_types) and not isinstance(value,bool) and value in INTERVALS,'catalog.invalid_setting')
            if key in ('voice_mode_film','voice_mode_theatre','voice_mode_hands') and value is not None:require(value in ('off','auto'),'voice.not_available')
            self.prefs.set(key,value,params.get('content_key'))
            if section_change:
                self.collection_epoch+=1;self.home_dirty=True
                host=getattr(self.media,'xbmc',None)
                if host:host.executebuiltin('NotifyAll(script.teny.svet,catalog_policy)')
            if key=='adult_access' or key.startswith('catalog_policy_'):self.collection_epoch+=1
            if key=='auto_update_installed' and value:self.scan_installed_updates()
            if key=='saved_budget':self.refresh_saved_space()
            if key=='frame_seconds' and self.prepared and self.session:
                from .slide_timing import configure
                if configure(self.prepared,self.prefs.get(key,self.session.content_key),self.session):self.queue_text(self.snapshot().get('caption_state'))
            if key.startswith('voice_mode_') and self.session and self.prepared and self.session.phase!='closed':
                from .voice_policy import section
                if key=='voice_mode_'+str(section(self.prepared.kind)) and not self.prefs.get('voice_choice',self.session.content_key,author={}):self.pending_voice=(uuid.uuid4().hex,self.loading_options(self.current))
            if key.startswith('auto_voice_'):
                for ident,job in list(self.jobs.items()):
                    plan=job.get('plan',{})
                    if job['kind']=='voice.import' and plan.get('automatic') and plan.get('auto_kind') and key=='auto_voice_'+plan['auto_kind'] and not self.prefs.get(key,plan.get('auto_content')):self.workers.cancel(ident)
                if self.session and self.prepared:
                    from .voice_policy import section
                    kind=section(self.prepared.kind)
                    if kind and not self.prefs.get('auto_voice_'+kind,self.session.content_key):
                        for ident,context in list(self.voice_jobs.items()):
                            if context is self.prepared:self.workers.cancel(ident)
                    elif self.session.resources_ready:self.background_voices()
            if key in ('news_on_home','update_on_home'):self.home_dirty=True
            if key=='text_enabled' and self.session:
                self.session.dispatch('text_enabled',enabled=self.prefs.get('text_enabled',self.session.content_key));self.process_events()
            if key in TEXT_KEYS and self.session and self.prepared:
                if key=='text_language':
                    self.refresh_text_language()
                self.queue_text(self.snapshot().get('caption_state'))
            if key=='ui_language' and self.session and self.prepared and self.prefs.get('text_language',self.session.content_key)=='auto':
                self.refresh_text_language();self.queue_text(self.snapshot().get('caption_state'))
            return True
        if method=='pin.verify':return self.policy.verify(params['pin'])
        if method=='pin.set':
            self.policy.require_settings();self.policy.set_pin(params['pin']);self.policy.unlocked=True;return True
        if method=='settings.close':self.policy.close_settings();return True
        if method=='updates.state':
            value=self.updater.snapshot() if self.updater else {'available':None,'prepared':None}
            activity=next((job['kind'].split('.')[1] for job in getattr(self,'jobs',{}).values() if job['kind'].startswith('updates.') and job['state'] in ('running','cancelling')),None)
            value.update(busy=self.update_busy,activity=activity,handoff=self.update_handoff,handoff_id=self.update_intent);return value
        if method=='updates.cancel_handoff':
            intent=params.get('intent_id')
            if intent:
                self.cancelled_update_intents.add(intent)
                if intent==self.update_intent:self.update_intent=None;self.update_handoff=None
            return True
        if method=='updates.launch':
            require(params.get('intent_id') and params['intent_id']==self.update_intent and self.update_handoff=='ready' and not self.update_busy,'update.prepare_required')
            self.update_handoff=None;self.update_intent=None;self.open_update_manager();return True
        if method in ('updates.check','updates.prepare'):
            return self.begin_update(method=='updates.prepare')
        if method=='updates.open':
            intent=params.get('intent_id');require(intent,'update.intent_required')
            if intent in self.cancelled_update_intents:return False
            require(self.updater and self.updater.state.get('available'),'update.check_required')
            require(not self.update_busy,'update.busy')
            from .updates import version,BOOTSTRAPS
            prepared=self.updater.state.get('prepared') or {}
            missing=any(ident not in BOOTSTRAPS and version(p['version'])>version(self.updater.installed.get(ident,'0.0.0')) and (ident not in prepared or prepared[ident]['version']!=p['version'] or not os.path.isfile(prepared[ident]['path'])) for ident,p in self.updater.state['available']['packages'].items())
            self.update_intent=intent
            if missing:
                self.update_handoff='preparing';return self.begin_update(True)
            self.update_handoff='ready';return True
        if method=='settings.access':return not self.prefs.get('pin') or self.policy.unlocked
        if method=='download':return self.begin_download(params)
        if method=='work.update':return self.begin_work_update(params)
        if method=='job.retry':return self.retry_loading(params['job_id'],params.get('use_internal',False))
        if method=='job.discard':return self.discard_loading(params['job_id'])
        if method=='storage.delete':return self.delete_loading_copy(params)
        if method=='storage.select':return self.select_storage(params)
        if method=='storage.clear_temp':return self.clear_loading_cache()
        if method=='storage.clear_covers':
            self.policy.require_settings();result=self.artwork.clear() if self.artwork else {'cover_files_removed':0}
            host=getattr(self.media,'xbmc',None)
            if host:host.executebuiltin('NotifyAll(script.teny.svet,catalog_policy)')
            return result
        if method=='voices':return self.compatible_voices(self.resolve_loading_item(params) if params.get('item') or params.get('content_key') else None)
        if method=='voice.import':return self.begin_voice_import(params['path'])
        if method=='voice.saved':return self.saved_voices()
        if method=='voice.delete':return self.delete_voice(params)
        if method=='voice.retry':
            require(self.session and self.prepared,'playback.no_session');self.pending_voice=(uuid.uuid4().hex,self.loading_options(self.current));self.session.dispatch('repeat_unit');self.process_events();return True
        if method=='voice.download_retry':
            require(self.session and self.prepared and self.session.phase!='closed','playback.no_session')
            require(params.get('session_id',self.session.session_id)==self.session.session_id,'playback.stale_session')
            return self.background_voices(retry=True)
        if method=='voice.settings':
            from .voice_policy import section
            item=self.resolve_loading_item(params) if params.get('item') or params.get('content_key') else {};kind=section(item.get('kind')) or params.get('kind');require(kind in ('film','theatre','hands'),'voice.not_available')
            content=item.get('content_key')
            return {'kind':kind,'choice':self.prefs.get('voice_choice',content,author={}) if content else {},'auto_download':self.prefs.get('auto_voice_'+kind,content),'mode':self.prefs.get('voice_mode_'+kind,content),'download_override':self.db.preference(self.prefs.scope('auto_voice_'+kind,content),'auto_voice_'+kind) if content else None}
        if method=='voice.choose':
            item=self.resolve_loading_item(params);choice=params.get('voice',{})
            options=self.loading_options(item,{'voice':choice})
            require(item.get('content_key'),'catalog.item_missing');self.prefs.set('voice_choice',choice,item['content_key'])
            if self.session and self.session.phase!='closed' and item['content_key']==self.session.content_key:self.pending_voice=(uuid.uuid4().hex,options)
            return True
        if method=='open':return self.open(params)
        if method=='frontend.close':
            if self.session and params.get('frontend_id') and getattr(self.session,'frontend_id',None)==params['frontend_id']:
                self.session.dispatch('close');self.process_events();self.persist()
            return self.snapshot()
        if method=='command':
            require(self.session,'playback.no_session')
            session_id=params.pop('session_id',self.session.session_id)
            if session_id!=self.session.session_id:return self.snapshot()
            command=params.pop('command')
            if command in ('play','toggle') and self.suspended:return self.snapshot()
            if command=='text_reset':
                return self.change_text(reset=True)
            if command=='text_preference':
                require(params.get('key') in TEXT_KEYS,'text.invalid_font')
                return self.change_text(params['key'],params.get('value'))
            if command=='voice_preference':
                require(params.get('key') in ('voice_language','voice_variant'),'voice.not_available')
                options=self.dispatch('voice.options',{});value=params.get('value');key=params['key']
                allowed=[v['language'] for v in options['variants']] if key=='voice_language' else [v['id'] for v in options['variants'] if v['language']==options['language']]
                require(value is None or value in allowed,'voice.not_available')
                self.prefs.set(key,value,self.session.content_key)
                if key=='voice_language':self.prefs.set('voice_variant',None,self.session.content_key)
                self.session.dispatch('audio_changed');self.process_events();return self.snapshot()
            if command=='text_enabled':
                require(isinstance(params.get('enabled'),bool),'text.invalid_enabled')
                self.prefs.set('text_enabled',params['enabled'],self.session.content_key)
                if params['enabled'] and not self.caption_layouts:self.queue_text()
            if command=='caption_turn':
                state=self.snapshot().get('caption_layout')
                if state:params.update(page=state['page'],page_count=state['page_count'])
            if command=='play' and not self.session.units and self.session.phase=='stopped':
                return self.open({'item':self.current,'resume':False,'frontend_id':getattr(self.session,'frontend_id',None)},session_id=self.session.session_id)
            self.session.dispatch(command,**params)
            if command in ('play','toggle') and not self.session.explicit_pause:self.system_pause_session=None
            self.process_events();return self.snapshot()
        if method=='frame_published':
            if not self.session or params.get('session_id',self.session.session_id)!=self.session.session_id:return self.snapshot()
            sequence=params.get('sequence',self.frame_sequence)
            if self.session and params['generation']==self.frame_generation and sequence==self.frame_sequence and sequence>=self.ack_sequence:
                self.published_frame=self.frame;self.ack_sequence=sequence
                self.session.frame_published(params['generation']);self.process_events()
                if params['generation']==self.session.generation and self.session.transport_intent=='play' and not self.session.explicit_pause and not self.session.modal_pause:
                    self.pending_click=(self.session.session_id,self.session.index)
                    if self.session.resources_ready:self.activate_sounds()
            elif sequence>=self.ack_sequence and self.offered_frame:
                self.published_frame=self.offered_frame;self.ack_sequence=sequence
            self.cleanup_frames()
            return self.snapshot()
        if method=='resume.choose':
            if not self.session or params.get('session_id',self.session.session_id)!=self.session.session_id:return self.snapshot()
            require(self.pending_resume,'playback.no_resume_choice')
            require(params.get('choice') in ('resume','restart','cancel'),'playback.bad_resume_choice')
            saved=self.pending_resume['saved'] if params['choice']=='resume' else None
            self.pending_resume=None
            if params['choice']=='cancel':self.session.dispatch('close');self.process_events();return self.snapshot()
            self.session.open(self.prepared.units,self.prefs.get('mode'),saved)
            self.restore_collection(saved)
            self.session.text_enabled=self.prefs.get('text_enabled',self.session.content_key)
            self.process_events();return self.snapshot()
        if method=='light':
            params=dict(params);owner=params.pop('session_id',None)
            if owner:require(self.session and self.session.session_id==owner and self.session.phase!='closed','playback.stale_session')
            values=dict(self.light.__dict__);values.update(params);self.light=Light(**values)
            if self.session:self.queue_render(force=True)
            return self.snapshot()
        if method=='full_text':
            if not self.prepared:return ''
            return '\n\n'.join(p['text'] for p in self.prepared.text_paragraphs())
        if method=='score.text':return '\n\n'.join(p['text'] for p in self.prepared.text_paragraphs(True)) if self.prepared else ''
        if method=='text.languages':
            return {'languages':self.prepared.text_languages() if self.prepared else [],'selected':self.prepared.language if self.prepared else None,
                    'preference':self.prefs.get('text_language',self.session.content_key if self.session else None),
                    'text':bool(self.prepared and self.prepared.has_text),
                    'score':bool(self.prepared and self.prepared.metadata.get('score'))}
        if method=='voice.options':
            require(self.prepared and self.session,'playback.no_session');voices=self.prepared.audio.get('voices',[])
            from .voice_policy import section
            voice_kind=section(self.prepared.kind)
            choice=self.prefs.get('voice_choice',self.session.content_key,author={}) or {}
            mode=choice.get('source') or (self.prefs.get('voice_mode_'+voice_kind) if voice_kind else 'package')
            source=self.prepared.bundle.index.get('options',{}).get('voice_source','package') if hasattr(self.prepared,'bundle') else 'package'
            if hasattr(self.prepared,'bundle'):mode=self.prepared.bundle.index.get('options',{}).get('voice_mode',mode)
            if hasattr(self.prepared,'bundle') and self.prepared.bundle.index.get('options',{}).get('voice_source','package')!='package':voices=[]
            return {'mode':mode,'source':source,'variants':[dict(id=v['id'],language=v.get('language'),narrator=v.get('narrator',v['id'])) for v in voices],
                    'language':self.prefs.get('voice_language',self.session.content_key,author=self.prepared.metadata.get('language','ru')),'variant':self.prefs.get('voice_variant',self.session.content_key),
                    'unrecorded':self.session.index in getattr(getattr(self.prepared,'voices',None),'unrecorded',set()) or bool(self.session.resources_ready and getattr(self.plan,'unrecorded_voice',False)), 'error':getattr(self,'voice_error',None)}
        if method=='text.document':return self.text_document()
        if method=='text.document.state':
            job=self.jobs.get(params['job_id']);require(job and job['kind']=='text.document','job.not_found')
            return dict(job,result=getattr(self,'text_documents',{}).get(params['job_id']))
        if method=='text.document.release':
            getattr(self,'text_documents',{}).pop(params['job_id'],None);self.jobs.pop(params['job_id'],None);return True
        if method=='favorites.toggle':
            ck=params['content_key'];found=self.db.query('SELECT content_key FROM favorites WHERE content_key=?',(ck,))
            if not found and not self.db.query('SELECT content_key FROM works WHERE content_key=?',(ck,)):
                item=self.catalog.find(ck,collection=params.get('catalog_collection'))
                with self.db.transaction() as con:con.execute('INSERT OR IGNORE INTO works VALUES(?,?,?,?,?)',(ck,item.get('kind','film'),item.get('namespace','teny'),item.get('id',ck),json_bytes(item).decode('utf8')))
            with self.db.transaction() as con:
                if found:con.execute('DELETE FROM favorites WHERE content_key=?',(ck,))
                else:con.execute('INSERT INTO favorites VALUES(?,?)',(ck,str(time.time())))
            return not bool(found)
        if method=='history':
            from .sources import pdf_only
            rows=self.db.query('SELECT history.*,works.kind,releases.metadata_json FROM history JOIN works USING(content_key) JOIN releases ON releases.content_key=history.content_key AND releases.revision_key=history.revision_key ORDER BY updated_utc DESC')
            def visible(row):
                if row.get('copy_id') in self.catalog.replaced_bundled_copies:return False
                item=dict(json.loads(row['metadata_json']),kind=row['kind'])
                if pdf_only(item):
                    if not row.get('copy_id'):return False
                    try:item=self.catalog.find(row['content_key'],row['revision_key'],row['copy_id'])
                    except TenyError:return False
                saved=json.loads(row['position_json'])
                return self.policy.allowed(item,saved.get('catalog_collection'))
            rows=[row for row in rows if visible(row)]
            if params.get('artwork'):
                seen=set()
                for row in rows:
                    from .navigation import section_kind
                    kind=section_kind('film' if row['kind']=='video' else row['kind'])
                    if kind in seen:continue
                    seen.add(kind);item=dict(json.loads(row['metadata_json']),content_key=row['content_key'],revision_key=row['revision_key'],copy_id=row.get('copy_id'))
                    # The history position is durable; copy availability is
                    # current catalogue data, never an old release-level flag.
                    item.pop('offline_complete',None)
                    try:item=self.catalog.find(row['content_key'],row['revision_key'],row.get('copy_id'),collection=json.loads(row['position_json']).get('catalog_collection'))
                    except TenyError:pass
                    row['metadata_json']=json_bytes(item).decode('utf8')
                    decorated=self.decorate_artwork([item])[0]
                    if decorated.get('artwork'):row['artwork']=decorated['artwork']
            for row in rows:
                saved=json.loads(row['position_json']);row['collection_id']=saved.get('collection_id');row['catalog_collection']=saved.get('catalog_collection')
            return rows
        if method=='copies':return self.catalog.copies(params['content_key'],params.get('edition_id'),params.get('catalog_collection'))
        if method=='job.cancel':
            ident=params['job_id'];job=self.jobs.get(ident);require(job,'job.missing')
            if job['kind']=='thumbnails' and self.thumbnails and self.thumbnails.active==ident:return self.pause_thumbnails()
            self.workers.cancel(ident)
            if job['state']=='running':job['state']='cancelling';self.journal.save(job)
            return True
        if method=='network.configure':
            self.policy.require_settings()
            settings=dict(params);save_private(os.path.join(self.profile,'network.json'),settings)
            for ident,owner in self.news_jobs.items():self.workers.cancel(ident)
            for owners in (self.catalog_jobs,self.offers_jobs,self.loading_jobs,self.voice_jobs):
                for ident in owners:self.workers.cancel(ident)
            for ident,job in self.jobs.items():
                if job['kind'] in ('open','unit','render') and job['state']=='running':self.workers.cancel(ident)
            self.network_config=settings;self.configure_news();self.configure_catalog()
            return {'job_id':self.submit('network.configure',lambda cancel,progress:self.gw('configure',settings))}
        if method=='shutdown':self.stopping=True;return True
        raise TenyError('service.unknown_method',method)

    def open(self,params,session_id=None):
        item=self.resolve_loading_item(params)
        scope=self.catalog.scope;acquire=self.make_acquirer();root_spec=self.registry.root_spec('open',self.prefs)
        requests=[self.open_request(item,params,root_spec)]
        if item.get('general_card') and item.get('content_key'):
            seen=set([(item.get('copy_id'),item.get('revision_key'),item.get('download_url'))])
            for candidate in sorted(self.catalog.copies(item['content_key'],collection=item.get('catalog_collection')),key=self.catalog.preference,reverse=True):
                ident=(candidate.get('copy_id'),candidate.get('revision_key'),candidate.get('download_url'))
                if ident in seen or candidate.get('unsupported_features') or candidate.get('state') not in ('ready','viewable','remote') or not self.policy.allowed(candidate,item.get('catalog_collection')):continue
                seen.add(ident)
                try:
                    candidate=self.resolve_loading_item({'item':candidate})
                    candidate.update({k:item[k] for k in ('collection_id','catalog_collection') if k in item})
                    requests.append(self.open_request(candidate,params,root_spec))
                except TenyError as error:
                    if error.code not in ('storage.copy_missing','storage.source_missing','voice.not_available'):raise
        for ident in self.voice_jobs:self.workers.cancel(ident)
        if self.session and self.session.phase!='closed':self.session.dispatch('close');self.process_events();self.persist()
        previous_generation=self.session.generation if self.session else 0
        self.current=dict(item);self.current.pop('metadata_json',None)
        self.selected_input_copy=item.get('copy_id');self.opened_marker=None
        self.pending_voice=None
        self.voice_error=None
        self.error=None
        self.pending_resume=None
        if self.prepared:self.prepared.close()
        self.prepared=None;self.plan=None;self.render_time=None
        self.frame=None;self.offered_frame=None
        self.session=Session(item.get('content_key',''),item.get('revision_key',''),kind=item.get('kind','theatre'))
        if session_id:self.session.session_id=session_id
        self.session.frontend_id=params.get('frontend_id')
        self.session.copy_id=item.get('copy_id')
        self.session.phase='preparing';self.session.generation=previous_generation+1
        generation=self.session.generation
        bank={(i['id'],i['version']):i['path'] for i in self.catalog.bundled if i['kind']=='figure'}
        saved=None
        if params.get('resume'):
            rows=self.db.query('SELECT position_json FROM history WHERE content_key=? AND revision_key=?',(self.session.content_key,self.session.revision_key))
            if rows:saved=json.loads(rows[0]['position_json'])
        media_formats=self.formats;cache=os.path.join(self.profile,'cache')
        def prepare(cancel,progress):
            from .source_open import available_copy
            context,selected,missing=available_copy(requests,acquire,root_spec,media_formats,bank,cache,cancel,progress)
            return {'context':context,'item':selected,'unavailable_copies':missing,'saved':saved if selected.get('revision_key')==item.get('revision_key') else None,'resume_choice':params.get('resume'),'scope_id':scope}
        self.submit('open',prepare,generation,plan={'scope_id':scope});return self.snapshot()

    def open_request(self,item,params,root):
        item=dict(item);path=item.get('path')
        if not path and item.get('managed_uri') and not item.get('bundle'):path=os.path.join(item['managed_uri'],'source.package')
        if path:item['path']=path
        options=self.loading_options(item,params)
        options['language']=self.selected_text_language(item.get('content_key'))
        used=self.db.query("SELECT COALESCE(SUM(bytes),0) AS used FROM copies JOIN roots USING(root_id) WHERE roots.uri=? AND ownership='managed-temp' AND copy_id!=?",(root['uri'],item.get('copy_id','')))[0]['used']
        options['budget']=max(0,self.prefs.get('temp_budget')-used);import_id=item.get('import_id')
        if path and not import_id:
            path_id=hashlib.sha256(path.encode('utf8')).hexdigest();import_id=self.db.preference('import_ids',path_id)
            if not import_id:import_id=uuid.uuid4().hex;self.db.set_preference('import_ids',path_id,import_id)
        return {'item':item,'path':path,'options':options,'import_id':import_id}

    def process_events(self):
        for event in self.session.drain():
            if event['generation']!=self.session.generation:continue
            kind=event['type']
            if kind=='prepare':
                self.error=None
                self.close_stream();self.media.stop();self.render_time=None;self.plan=None
                self.caption_layouts={};self.text_pending=None
                generation=self.session.generation;index=self.session.index;skip=self.session.voice_policy=='skip';prepared=self.prepared
                scope_times=self.session.music_clock()
                if not prepared:continue
                self.queue_render(force=True)
                gains={name:self.prefs.get(name+'_gain',self.session.content_key) for name in ('voice','music','hum','click','original_video')};duck=self.prefs.get('duck_gain',self.session.content_key)
                effects=self.effect_options();native=bool(self.sfx);gui=self.sfx.gui_level() if self.sfx else 100
                config=self.prefs.get('music_selection',self.session.content_key) or {'mode':self.prefs.get('music_source',self.session.content_key)}
                manager=getattr(self,'music',None);saved_music=self.prefs.get('music_state');media_position=self.session.time_ms
                music_request=uuid.uuid4().hex
                if manager:
                    try:manager.configure(config,saved_music);manager.reserve(music_request)
                    except TenyError as error:self.sound_failed(error);continue
                effect_cache=os.path.join(self.profile,'cache','effect-waves');assets=os.path.join(self.module_root,'resources','audio')
                text_options=self.text_options();text_cache=self.text_cache();text_session=self.session.session_id
                voice_language=self.prefs.get('voice_language',self.session.content_key,author=prepared.metadata.get('language','ru'));voice_variant=self.prefs.get('voice_variant',self.session.content_key)
                def unit(cancel,progress,context=prepared,position=index,skip_voice=skip,clocks=scope_times,levels=gains,duck_gain=duck,effect_options=effects,use_sfx=native,gui_level=gui,music_config=config,music_manager=manager,request=music_request,play_position=media_position,text_settings=text_options,text_folder=text_cache,owner=text_session,narration_language=voice_language,narration_variant=voice_variant):
                    require(use_sfx or music_config['mode'] in ('package','off'),'audio.kodi_host_required')
                    progress(0,None,stage='audio')
                    plan=context.audio_plan(position,skip_voice,voice_language=narration_language,voice_id=narration_variant,cancel=cancel,progress=progress,scope_times=clocks,allow_native=levels['voice']==1,music_override=music_config['mode']!='package',allow_native_music=levels['music']==1)
                    progress(0,None,stage='audio_prepare')
                    plan.start_levels=dict(levels);plan.start_duck_gain=duck_gain
                    plan.effect_options=effect_options
                    plan.start_gui_level=gui_level
                    if use_sfx:
                        plan.effects=prepare_effects(assets,effect_cache,hum_gain=levels['hum'],click_gain=levels['click'],cancel=cancel,gui_level=gui_level,**effect_options)
                        if context.kind!='video' or levels['original_video']==1:
                            duration=context.units[position].get('duration_ms') if context.kind=='video' else None
                            cache=os.path.join(context.bundle.cache,'audio-layers') if hasattr(context,'bundle') else os.path.join(context.root,'audio-layers')
                            layers=prepare_layers(plan,cache,levels,cancel,progress,duration,duck_gain,gui_level,context.kind!='video')
                            if layers is not None:
                                plan.kodi_layers=layers
                                if layers and context.kind!='video':
                                    primary=next(layer for layer in layers if layer['primary'])
                                    plan.native_clip={'path':primary['path'],'from_ms':0,'until_ms':primary['duration_ms'],'duration_ms':primary['duration_ms']}
                                    plan.kodi_layers=[layer for layer in layers if layer is not primary]
                        if music_manager:plan.music_serial=music_manager.prepare(plan,levels['music'],duck_gain,gui_level,play_position,cancel,request)
                    if context.kind=='video' and (plan.segments or levels['original_video']!=1) and not hasattr(plan,'kodi_layers'):
                        from .video_mix import prepare
                        if getattr(context,'video_remote',None):context.local_video(cancel,progress)
                        identity={'assets':sorted((k,v['sha256']) for k,v in context.bundle.index['assets'].items())}
                        plan.video_file=prepare(context.video_path,plan,os.path.join(context.bundle.cache,'video-mix'),identity,levels,duck_gain,cancel,progress)
                    plan.text_windows=windows_for(context,position,plan)
                    progress(0,None,stage='text')
                    plan.text_layouts=context.prepare_text(plan.text_windows,text_settings,text_folder,cancel) if text_settings['text_enabled'] else []
                    plan.text_options=text_settings;plan.text_session=owner
                    return plan
                pending=getattr(self,'pending_voice',None)
                if pending:
                    voice_acquirer=self.make_acquirer();voice_root=self.registry.root_spec('open',self.prefs);voice_item=dict(self.current)
                    if not voice_item.get('bundle'):voice_item.update(path=prepared.path,import_id=prepared.metadata['id'])
                    voice_options=dict(pending[1],budget=self.prefs.get('temp_budget'),position=index)
                    def changed_unit(cancel,progress,original=unit,change=pending,request_item=voice_item,options=voice_options,acquire=voice_acquirer,root=voice_root,language=prepared.language,formats=self.formats,previous=prepared):
                        bundle=None;replacement=None
                        try:
                            bundle=acquire.create(request_item,root,'open',options,cancel,progress)
                            replacement=Ready(bundle,acquire,formats,language,cancel,progress)
                            from .slide_timing import configure
                            configure(replacement,getattr(previous,'frame_seconds',8))
                            plan=original(cancel,progress,context=replacement);plan.prepared_context=replacement;plan.voice_change=change[0];return plan
                        except TenyError as error:
                            if replacement:replacement.close()
                            elif bundle:bundle.close()
                            if error.code=='job.cancelled':raise
                            plan=original(cancel,progress,context=previous);plan.voice_change=change[0];plan.voice_failure=error.as_dict();return plan
                        except BaseException:
                            if replacement:replacement.close()
                            elif bundle:bundle.close()
                            raise
                    self.submit('unit',changed_unit,generation)
                else:self.submit('unit',unit,generation)
            elif kind=='media_start':
                try:self.start_media()
                except TenyError as error:self.error=error.as_dict();self.session.phase='error';self.close_stream();self.media.stop()
            elif kind=='media_pause':
                if getattr(self,'music',None):self.music.pause(self.sfx);self.save_music()
                if self.sfx:self.sfx.pause();self.sfx_epoch=None;self.pending_click=None
                if self.stream:self.stream.set_pause(True)
                self.media.pause(True)
            elif kind in ('media_stop','cancel_previous'):
                if getattr(self,'music',None):
                    self.music.pause(self.sfx);self.save_music()
                    if self.session.phase in ('closed','stopped','error','final'):self.music.close()
                if self.sfx:
                    self.sfx.stop_layers();self.sfx_epoch=None
                self.close_stream();self.media.stop()
                if self.sfx and self.session.phase in ('closed','stopped','error','final'):
                    self.sfx.close();self.pending_click=None
                if self.session.phase=='closed':
                    for ident in self.voice_jobs:self.workers.cancel(ident)
                for ident,job in list(self.jobs.items()):
                    if job['state']=='running' and job.get('generation') not in (None,self.session.generation):self.workers.cancel(ident)
            elif kind=='persist':self.persist()
            elif kind=='render':self.queue_render(force=True)
            elif kind=='seek_video':
                self.media.generation=self.session.generation;self.media.seek(event['time_ms'])

        self.record_opened()

    def record_opened(self):
        catalog=getattr(self,'catalog',None);session=self.session
        if not catalog or not hasattr(catalog,'editions') or not session or not session.published or not session.resources_ready or session.phase in ('closed','error','preparing'):return
        if session.kind=='video' and not self.media.owned():return
        copy_id=getattr(self,'selected_input_copy',None) or session.copy_id
        if (self.current or {}).get('ownership')=='managed-temp':copy_id=session.copy_id
        marker=(session.session_id,session.content_key,session.revision_key,copy_id)
        if getattr(self,'opened_marker',None)==marker:return
        catalog.editions.opened(dict(self.current or {},content_key=session.content_key,revision_key=session.revision_key),copy_id);self.opened_marker=marker

    def start_media(self):
        if self.plan and hasattr(self.plan,'start_levels'):
            levels={name:self.prefs.get(name+'_gain',self.session.content_key) for name in ('voice','music','hum','click','original_video')}
            gui=self.sfx.gui_level() if getattr(self,'sfx',None) else 100
            if levels!=self.plan.start_levels or self.prefs.get('duck_gain',self.session.content_key)!=self.plan.start_duck_gain or getattr(self.plan,'effect_options',self.effect_options())!=self.effect_options() or getattr(self.plan,'start_gui_level',gui)!=gui:
                self.session.dispatch('audio_changed');self.process_events();return
        if getattr(self,'music',None) and self.music.resume_needed(getattr(self.plan,'music_serial',None)):
            self.session.dispatch('audio_changed');self.process_events();return
        if getattr(self,'sfx',None) and (getattr(self.plan,'effects',None) or getattr(self.plan,'kodi_layers',None) or getattr(self.plan,'music_serial',None) is not None):
            self.sfx.acquire()
        clip=getattr(self.plan,'native_clip',None)
        if clip:
            if self.session.time_ms>=clip['duration_ms']:self.activate_sounds();return
            if self.native_clip:
                if self.session.time_ms<clip['duration_ms']:self.media.pause(False)
                return
            self.native_clip=dict(clip)
            info=self.gw('register_media',{'epoch':self.session.generation,'path':clip['path'],'filename':os.path.basename(clip['path'])})
            url='http://127.0.0.1:'+str(self.gateway['port'])+info['path'];self.session.media_pending=True
            self.media.start(url,-clip['from_ms'],generation=self.session.generation,start_ms=clip['from_ms']+self.session.time_ms)
            return
        if self.prepared and self.session.kind=='video':
            if self.media.owned():self.media.pause(False);return
            mixed=getattr(self.plan,'video_file',None)
            remote=getattr(self.prepared,'video_remote',None)
            if remote and not mixed:
                info=self.gw('register_media',dict(remote,epoch=self.session.generation,live=True,video=True))
            else:
                files={os.path.basename(mixed):mixed} if mixed else dict(self.prepared.video_files);name=os.path.basename(mixed or self.prepared.video_path)
                info=self.gw('register_media',{'epoch':self.session.generation,'files':files,'filename':name})
            url='http://127.0.0.1:'+str(self.gateway['port'])+info['path'];self.session.media_pending=True
            self.media.start(url,0,video=True,generation=self.session.generation,start_ms=self.session.time_ms)
            return
        if self.plan and hasattr(self.plan,'kodi_layers'):
            self.activate_sounds();return
        if not self.plan or not self.plan.segments:
            self.activate_sounds();return
        if self.stream:
            self.stream.set_pause(False);self.media.pause(False);return
        gains=getattr(self.plan,'start_levels',None) or {name:self.prefs.get(name+'_gain',self.session.content_key) for name in ('voice','music','hum','click')}
        mixer=Mixer(self.plan.segments,gains,getattr(self.plan,'start_duck_gain',self.prefs.get('duck_gain',self.session.content_key)));mixer.cursor=milliseconds(self.session.time_ms)
        self.stream=MixStream(mixer)
        info=self.gw('register_media',{'epoch':self.session.generation,'domain_path':'mix/'+str(self.session.generation),'filename':'audio.wav','mime':'audio/wav'})
        url='http://127.0.0.1:'+str(self.gateway['port'])+info['path']
        self.session.media_pending=True
        self.media.start(url,self.session.time_ms,generation=self.session.generation)

    def close_stream(self):
        self.native_clip=None
        if self.stream:self.stream.close();self.stream=None

    def effect_options(self):
        if not self.session or not projector_applicable(self.session.kind):return {'hum':False,'click':False}
        return {'hum':bool(self.prefs.get('projector_hum',self.session.content_key)),
                'click':self.session.kind!='video' and bool(self.prefs.get('frame_click',self.session.content_key))}

    def activate_sounds(self,restart=False):
        try:self._activate_sounds(restart)
        except (TenyError,IOError,OSError,RuntimeError) as error:
            self.sound_failed(error)

    def sound_failed(self,error):
        self.error=error.as_dict() if isinstance(error,TenyError) else TenyError('audio.sfx_failed',text(error)).as_dict()
        self.session.phase='error';self.close_stream();self.media.stop()
        if self.sfx:self.sfx.close()
        if getattr(self,'music',None):self.save_music();self.music.close()

    def save_music(self):
        if getattr(self,'music',None) and hasattr(self,'prefs') and not self.db.readonly:
            state=self.music.snapshot()
            if state.get('mode') not in ('package','off'):self.prefs.set('music_state',state)

    def _activate_sounds(self,restart=False):
        if not getattr(self,'sfx',None) or not self.session or not self.plan:return
        if self.session.transport_intent!='play' or self.session.explicit_pause or self.session.modal_pause or getattr(self.session,'white_field',False):return
        if not self.session.published or not self.session.resources_ready or self.session.media_pending:return
        effects=getattr(self.plan,'effects',{})
        self.sfx.effects(effects.get('hum'),effects.get('click'))
        layers=getattr(self.plan,'kodi_layers',[])
        if layers and (restart or self.sfx_epoch!=self.session.generation or not self.sfx.layers):
            self.sfx.start_layers(layers,self.session.time_ms);self.sfx_epoch=self.session.generation
        if self.pending_click:
            self.sfx.frame_changed(self.pending_click);self.pending_click=None
        if getattr(self,'music',None):self.music.activate(self.sfx,getattr(self.plan,'music_serial',None))

    def queue_render(self,force=False):
        if not self.prepared or not self.session or self.session.phase in ('closed','error'):return
        value=min(self.session.time_ms,self.session.action_ms) if getattr(self.prepared,'animated',True) else 0
        if self.rendering or not force and value==self.render_time:return
        self.rendering=True;self.sequence+=1
        generation,index,sequence=self.session.generation,self.session.index,self.sequence
        target=os.path.join(self.profile,'render',str(generation),str(sequence)+'.png')
        prepared,light,view=self.prepared,self.light,self.session.view
        def render(cancel,progress):
            path=prepared.render(index,value,target,light,view,cancel)
            result={'path':path,'time_ms':value,'sequence':sequence}
            if hasattr(prepared,'bundle'):
                with prepared.bundle.lock:result['bundle_bytes']=sum(a['bytes'] for a in prepared.bundle.index['assets'].values())
            return result
        self.submit('render',render,generation)

    def worker_message(self,message):
        if message.get('type')=='system_suspend':
            self.dispatch('system.suspend',{'value':message['value']});return
        if message.get('type','').startswith('player_'):
            if message.get('generation') is not None and self.session and message['generation']!=self.session.generation:return
            if self.session and message['type']=='player_started' and self.media.owned():
                self.session.media_pending=False;self.session.last_tick=self.session.clock()
                if self.session.phase in ('closed','final','error') or self.session.transport_intent!='play':self.media.stop()
                elif self.session.explicit_pause or self.session.modal_pause or self.session.white_field or self.suspended or self.system_pause_session==self.session.session_id:self.media.pause(True)
                else:self.activate_sounds();self.record_opened()
            if self.session and message['type']=='player_paused' and self.media.owned():
                if not self.session.modal_pause and not getattr(self.session,'white_field',False) and not self.suspended and self.system_pause_session!=self.session.session_id:
                    self.session.dispatch('pause');self.process_events()
            if self.session and message['type']=='player_resumed' and self.media.owned():
                if self.suspended or self.system_pause_session==self.session.session_id or self.session.modal_pause or self.session.transport_intent!='play':self.media.pause(True)
                else:
                    if self.session.explicit_pause:self.session.dispatch('play');self.process_events()
                    self.activate_sounds(restart=True)
            if self.session and message['type']=='player_seeked' and self.media.owned() and not self.session.media_pending:
                position=self.media.time_ms()
                if position is not None:
                    self.session.time_ms=max(0,position)
                    if getattr(self,'music',None) and self.music.active:self.session.dispatch('audio_changed');self.process_events()
                    else:self.activate_sounds(restart=True)
            if self.session and self.native_clip and message['type']=='player_ended':
                self.session.time_ms=max(self.session.time_ms,self.native_clip['duration_ms']);self.session.media_pending=False;self.session.voice_done=True
            if self.session and self.session.kind=='video' and message['type']=='player_ended':
                self.session.phase,self.session.transport_intent='final','stopped';self.session.media_pending=False;self.persist()
            if self.session and message['type']=='player_stopped' and not self.session.media_pending and self.session.transport_intent=='play' and self.media.url and not self.media.owned():self.session.dispatch('ownership_lost');self.process_events()
            return
        ident=message.get('job_id')
        if ident in getattr(self,'thumbnail_steps',{}):
            if message['type']=='job_progress':return
            owner,task,public_id=self.thumbnail_steps.pop(ident);self.workers.retire(ident)
            try:accepted=owner.accept(task,message.get('value'),message.get('error'))
            except (TenyError,IOError,OSError,sqlite3.Error) as error:
                owner.state.update(phase='partial',error={'code':getattr(error,'code','storage.write_failed')});owner.active=None;owner.queue=[]
                job=self.jobs[public_id];job.update(state='failed',error=owner.state['error']);self.journal.save(job)
                return
            if accepted:
                job=self.jobs[public_id];job.update(done=owner.state['done']+owner.state['failed']);self.journal.save(job)
                self.next_thumbnail_step(public_id)
            return
        job=self.jobs.get(ident)
        if not job:return
        if message['type']=='job_progress':
            job.update(done=message['done'],total=message['total'])
            if message.get('stage'):job['stage']=message['stage']
            if message.get('bundle'):job['plan']['staging_bundle']=message['bundle']
            if self.journal and not self.db.readonly:self.journal.save(job)
            return
        cancelled=job['state']=='cancelling' or message.get('error',{}).get('code')=='job.cancelled'
        job['state']='cancelled' if cancelled else 'failed' if message['type']=='job_error' else 'ready';self.workers.retire(ident)
        if cancelled and message['type']=='job_result':
            from .jobs import dispose
            dispose(message['value'])
        if job['state'] in ('failed','cancelled'):job['error']=message.get('error',{'code':'job.cancelled','message':''})
        if self.journal and not self.db.readonly:self.journal.save(job)
        if job['kind']=='network.configure':
            if job['state']=='ready':self.resume_thumbnails()
            return
        owner=self.news_jobs.pop(ident,None)
        if owner:
            if job['state']=='ready' and owner is self.news:owner.finish(message['value']);self.home_dirty=True
            else:owner.finish(error=job.get('error',{'code':'news.stale_scope'}))
            return
        owner=self.offers_jobs.pop(ident,None)
        if owner:
            if job['state']=='ready' and owner is self.offers:owner.finish(message['value']);self.scan_installed_updates()
            else:
                owner.dispose(message.get('value',{}));owner.finish(error=job.get('error',{'code':'catalog.stale_scope'}))
            return
        if self.accept_loading(ident,job,message):return
        if ident in self.delete_jobs:
            copy_id=self.delete_jobs.pop(ident)
            with self.db.transaction() as con:
                if job['state']=='ready':con.execute('DELETE FROM copies WHERE copy_id=?',(copy_id,))
                else:con.execute("UPDATE copies SET state='delete_failed' WHERE copy_id=?",(copy_id,))
            return
        context=self.voice_jobs.pop(ident,None)
        if context:
            if job['state']=='ready' and context is self.prepared and self.session.phase!='closed' and context.bundle.index['scope_id']==self.catalog.scope:
                try:
                    self.registry.commit(context.bundle,self.policy,self.prefs,self.current.get('catalog_collection'))
                    self.save_context_voices(context)
                except TenyError as error:
                    job.update(state='failed',error=error.as_dict())
                    if self.journal and not self.db.readonly:self.journal.save(job)
            return
        owner=self.catalog_jobs.pop(ident,None)
        if owner:
            if job['state']=='ready' and owner is self.catalog_refresh:
                owner.finish(message['value'])
                if self.thumbnails:
                    try:self.start_thumbnails(revision=max(message['value'].get('revision',''),message['value'].get('current','')))
                    except (TenyError,IOError,OSError) as error:self.thumbnails.state.update(phase='partial',error={'code':getattr(error,'code','storage.write_failed')});self.thumbnails.save()
            else:
                path=message.get('value',{}).get('path')
                if path and os.path.isfile(path):os.unlink(path)
                owner.finish(error=job.get('error',{'code':'catalog.stale_scope'}))
            return
        generation=message.get('generation')
        if message.get('kind')=='render':self.rendering=False
        if generation is not None and (not self.session or generation!=self.session.generation):
            if message.get('kind')=='open' and message.get('value',{}).get('context'):message['value']['context'].close()
            if message.get('kind')=='unit' and getattr(message.get('value'),'prepared_context',None):message['value'].close()
            if message.get('kind')=='render':
                path=message.get('value',{}).get('path')
                if path and os.path.realpath(path).startswith(os.path.realpath(os.path.join(self.profile,'render'))+os.sep):
                    try:os.unlink(path)
                    except OSError:pass
                self.queue_render(force=True)
            self.jobs.pop(ident,None)
            return
        if message.get('kind') in ('text','text.document'):
            if job['state']=='ready':
                if message['kind']=='text':self.accept_text(message['value']);self.jobs.pop(ident,None)
                elif message['value']['session_id']==self.session.session_id:
                    if not hasattr(self,'text_documents'):self.text_documents={}
                    self.text_documents={ident:message['value']}
            elif job['state']=='failed':
                self.error=message['error']
                if message['kind']=='text':self.text_pending=None
            return
        if job['state']=='cancelled':
            if message['kind'].startswith('updates.'):self.update_busy=False;self.home_dirty=True
            if message['kind'].startswith('updates.'):
                self.update_handoff=None;self.update_intent=None;self.updater.record_error(job['error'])
            return
        if job['state']=='failed':
            if message['kind']=='open':self.catalog.availability(message['error'].get('detail',{}).get('unavailable_copies',[]))
            if message['kind'].startswith('updates.'):
                self.update_busy=False;self.update_handoff=None;self.update_intent=None;self.home_dirty=True
                self.updater.record_error(job['error']);return
            self.error=message['error']
            if generation is not None:self.session.phase='error';self.close_stream();self.media.stop()
            return
        kind=message['kind'];value=message['value']
        if kind=='open':
            if value.get('scope_id')!=self.catalog.scope:
                value['context'].close();self.session.phase='error';self.error=TenyError('catalog.stale_scope').as_dict();return
            if value.get('item'):
                self.current=dict(value['item']);self.selected_input_copy=self.current.get('copy_id');self.session.copy_id=self.selected_input_copy
                self.catalog.availability(value.get('unavailable_copies',[]),ready=self.selected_input_copy)
            self.prepared=value['context'];self.session.kind=self.prepared.kind
            metadata=dict(self.current or {});metadata.update(self.prepared.metadata);metadata['kind']='film' if self.prepared.kind=='video' else self.prepared.kind
            if not self.policy.allowed(metadata,self.current.get('catalog_collection')):
                self.prepared.close();self.prepared=None
                self.session.phase='error';self.error=TenyError('policy.denied').as_dict();return
            self.current.update(self.prepared.metadata)
            self.register_source(self.prepared)
            from .slide_timing import configure
            configure(self.prepared,self.prefs.get('frame_seconds',self.session.content_key))
            language=self.selected_text_language(self.session.content_key)
            if language!=self.prepared.language:self.prepared.text_language(language)
            if value['resume_choice'] is not False:
                rows=self.db.query('SELECT position_json FROM history WHERE content_key=? AND revision_key=?',(self.session.content_key,self.session.revision_key))
                if rows and value['resume_choice'] is None and self.prefs.get('resume_prompt'):
                    self.pending_resume={'saved':json.loads(rows[0]['position_json'])};return
                if rows:value['saved']=json.loads(rows[0]['position_json'])
            self.session.open(self.prepared.units,self.prefs.get('mode'),value['saved'])
            self.restore_collection(value['saved'])
            self.session.text_enabled=self.prefs.get('text_enabled',self.session.content_key)
            self.process_events()
        elif kind=='unit':
            replacement=getattr(value,'prepared_context',None)
            if replacement:
                try:self.register_source(replacement)
                except TenyError as error:
                    replacement.close();value.prepared_context=None;self.voice_error=error.as_dict()
                    if getattr(self,'pending_voice',None) and self.pending_voice[0]==value.voice_change:self.pending_voice=None
                    self.session.dispatch('repeat_unit');self.process_events();return
                if self.prepared:
                    for ident,context in list(self.voice_jobs.items()):
                        if context is self.prepared:self.workers.cancel(ident)
                    self.prepared.close()
                self.prepared=replacement;value.prepared_context=None
            if getattr(value,'voice_change',None):
                if getattr(self,'pending_voice',None) and self.pending_voice[0]==value.voice_change:self.pending_voice=None
                self.voice_error=getattr(value,'voice_failure',None)
            self.plan=value
            self.session.voice_done=self.session.voice_policy=='skip' or value.required_end<=self.session.time_ms
            unit=self.session.unit;windows=value.text_windows if hasattr(value,'text_windows') else windows_for(self.prepared,self.session.index,value)
            self.session.text_pages=windows
            self.caption_layouts={row['id']:row for row in getattr(value,'text_layouts',[])}
            saved=self.session.caption_restore;self.session.caption_restore=None
            if saved and saved.get('manual') and saved.get('unit_id')==unit.get('id') and 0<=saved.get('cue_index',-1)<len(windows):
                self.session.text_page=saved['cue_index'];self.session.caption_manual=True;self.session.caption_visual_page=saved.get('visual_page',0)
                if saved.get('source_offset') is not None:
                    cue=windows[self.session.text_page];pages=self.caption_layouts.get(cue['id'],{}).get('pages',[])
                    if pages:self.session.caption_visual_page=max([i for i,p in enumerate(pages) if p['start']<=saved['source_offset']] or [0])
            self.session.ready(generation);self.process_events()
            self.background_voices()
            if getattr(value,'text_options',None)!=self.text_options():self.queue_text()
        elif kind=='render':
            if value.get('bundle_bytes') is not None and self.session.copy_id:
                with self.db.transaction() as con:con.execute('UPDATE copies SET bytes=? WHERE copy_id=?',(value['bundle_bytes'],self.session.copy_id))
            if value['path']:
                self.frame=value['path'];self.render_time=value['time_ms'];self.frame_generation=generation;self.frame_sequence=value['sequence']
                if os.path.realpath(value['path']).startswith(os.path.realpath(os.path.join(self.profile,'render'))+os.sep):self.render_files.add(value['path'])
                self.cleanup_frames()
        elif kind.startswith('updates.'):
            self.update_busy=False;self.home_dirty=True
            if kind=='updates.check':self.updater.accept_check(value)
            else:self.updater.accept_prepare(value)
            value=self.updater.snapshot()
            with self.db.transaction() as con:
                con.execute('INSERT OR REPLACE INTO update_state VALUES(?,?,?,?,?)',('stable',str(time.time()),json.dumps(value.get('available')),json.dumps(value.get('prepared')),json.dumps({'installation':'Kodi-managed'})))
            if kind=='updates.check' and job.get('plan',{}).get('automatic') and value.get('available',{}).get('available') and self.prefs.get('update_mode')=='check_and_download':self.begin_update(True,automatic=True)
            if kind=='updates.prepare' and self.update_handoff=='preparing':self.update_handoff='ready'
        if kind in ('render','unit','open'):self.jobs.pop(ident,None)

    def open_update_manager(self):
        self.updater.publish_plan()
        import xbmc,xbmcaddon
        repo=xbmcaddon.Addon('repository.teny.svet')
        RepositoryConfigurator(self.profile,translate_path(repo.getAddonInfo('path')),self.gateway,xbmc.executebuiltin).activate()
        if self.session:self.session.dispatch('pause');self.process_events();self.persist()
        xbmc.executebuiltin('UpdateAddonRepos')
        xbmc.executebuiltin('ActivateWindow(AddonBrowser,addons://user/all/)')

    def cleanup_frames(self):
        keep=set([self.frame,self.published_frame,self.offered_frame])
        for path in list(self.render_files-keep):
            try:os.unlink(path);self.render_files.remove(path)
            except OSError:pass

    def tick(self):
        if not self.session:return
        if self.sfx:
            try:
                if getattr(self,'music',None) and self.session.phase not in ('closed','error','stopped','final','preparing') and not self.music.tick(self.sfx):
                    self.session.tick(self.media.time_ms(),transitions=False)
                    self.session.dispatch('audio_changed');self.process_events();return
                if self.session.phase in ('closed','error','stopped','final'):
                    self.sfx.close()
                    if getattr(self,'music',None) and not self.music.closed:self.save_music();self.music.close()
                else:self.sfx.tick()
            except (TenyError,IOError,OSError,RuntimeError) as error:
                self.sound_failed(error);return
        media_time=self.media.time_ms()
        self.session.tick(media_time,buffering=bool(self.stream and media_time is None))
        if self.plan:
            if self.session.time_ms>=self.plan.required_end:self.session.mark_done(self.session.generation,'voice')
            blocks=self.session.unit.get('text_blocks',[])
            end=max([p['end_ms'] for p in self.session.text_pages] or [0])
            if self.session.time_ms>=end:self.session.mark_done(self.session.generation,'text')
        if self.native_clip and self.session.time_ms>=self.native_clip['duration_ms']:self.media.stop()
        self.process_events()
        if self.session.phase=='running' and not self.session.motion_complete:self.queue_render()

    def persist(self):
        if self.session and self.session.units and self.session.content_key and self.db.query('SELECT content_key FROM works WHERE content_key=?',(self.session.content_key,)):
            self.db.save_session(self.session)

    def restore_collection(self,saved=None):
        from .collections import membership
        ident=self.current.get('collection_id') or (saved or {}).get('collection_id')
        selection=self.current.get('catalog_collection') or (saved or {}).get('catalog_collection')
        self.session.collection_id=ident if membership(self.current,ident) else None
        self.session.catalog_collection=selection if selection=='kids' else None
        self.current.update(collection_id=self.session.collection_id,catalog_collection=self.session.catalog_collection)

    def next_collection_part(self,force=False):
        cache_key=(self.session.session_id,self.catalog.scope,self.collection_epoch,self.catalog.editions.revision(),self.catalog.availability_revision,self.session.collection_id,self.session.catalog_collection)
        if not force and self.collection_next_cache and self.collection_next_cache[0]==cache_key:return self.collection_next_cache[1]
        item=self.catalog.next_part(dict(self.current or {},kind=self.session.kind,collection_id=self.session.collection_id,catalog_collection=self.session.catalog_collection))
        if item:item['catalog_collection']=self.session.catalog_collection
        self.collection_next_cache=(cache_key,item);return item

    def background_voices(self,retry=False):
        context=self.prepared
        from .voice_policy import section
        from .voice_assets import archive_selected
        kind=section(getattr(context,'kind',None))
        if not self.session or self.session.phase=='closed' or not hasattr(context,'bundle') or not kind or not (retry or self.prefs.get('auto_voice_'+kind,self.current.get('content_key'))):return
        if context in self.voice_jobs.values():return
        last=self.jobs.get(getattr(context,'voice_download_id',None))
        if last and last['state']=='failed' and not retry:return
        archive=archive_selected(context.bundle) and bool((context.bundle.index.get('original') or {}).get('archive_audio'))
        missing_archive=archive and bool(context.bundle.missing_archive_audio())
        if not missing_archive and not any(not v.get('package') for v in context.bundle.index['voices']):self.save_context_voices(context);return
        def complete(cancel,progress):
            if archive:context.acquirer.archive_downloads(context.bundle).fill(cancel,progress)
            for voice in context.bundle.index['voices']:
                if not voice.get('package'):context.acquirer._voice_package(context.bundle,voice,cancel,None if archive else progress,background=True)
            if context.bundle.index['source_type']!='original':
                context.bundle.index.update(complete=True,state='ready');context.bundle.flush()
            return True
        ident=self.submit('voice.complete',complete,plan={'scope_id':self.catalog.scope,'bundle_id':context.bundle.index['bundle_id'],'archive_audio':archive});self.voice_jobs[ident]=context;context.voice_download_id=ident
        if archive:self.jobs[ident].update(context.acquirer.archive_downloads(context.bundle).snapshot())
        return {'job_id':ident}

    def save_context_voices(self,context):
        saved=self.saved_voices();root=self.registry.root_spec('save',self.prefs)
        for voice in context.bundle.index.get('voices',[]):
            if not voice.get('package'):continue
            if context.bundle.index['mode']=='save':continue
            if any(v['id']==voice['id'] and v['version']==voice['version'] and v.get('base')==voice['base'] and v.get('ownership')=='managed-saved' and v.get('bundle',{}).get('uri')==root['uri'] for v in saved):continue
            from .voice_policy import section
            item={'bundle':context.bundle.descriptor(),'managed_voice_asset':voice['package'],'namespace':context.bundle.index['namespace'],'_voice_for_kind':section(context.kind),'_voice_for_content':context.bundle.index['content_key']}
            if any(j['kind']=='voice.import' and j['state'] in ('running','cancelling') and j['plan'].get('item')==item for j in self.jobs.values()):continue
            self.begin_voice_import('',automatic_item=item)

    def register_source(self,context):
        if hasattr(context,'bundle'):
            bundle=context.bundle;copy_id=self.registry.commit(bundle,self.policy,self.prefs,self.current.get('catalog_collection'))
            self.session.content_key,self.session.revision_key=bundle.index['content_key'],bundle.index['revision_key'];self.session.copy_id=copy_id
            self.current.update(content_key=self.session.content_key,revision_key=self.session.revision_key,copy_id=copy_id,bundle=bundle.descriptor(),offline_ready=bundle.index['complete'])
            self.prefs.bind_item(dict(context.metadata,content_key=self.session.content_key,kind=context.kind),bundle.index['namespace'])
            return
        if context.package:
            ck,rk=context.package.content_key,context.package.revision_key
        else:
            from .identity import key
            from .storage import file_digest
            ck=key('ck1','import',context.kind,context.metadata['id']);rk=key('rk1','import-revision',ck,file_digest(context.path))
        self.session.content_key,self.session.revision_key=ck,rk
        self.current.update(content_key=ck,revision_key=rk)
        self.prefs.bind_item(dict(context.metadata,content_key=ck,kind=context.kind),self.catalog.namespace())
        if self.current.get('bundled'):
            if not self.session.copy_id:
                rows=self.db.query('SELECT copy_id FROM copies WHERE release_key=? AND uri=?',(ck+'/'+rk,context.path))
                if rows:self.session.copy_id=rows[0]['copy_id']
            return
        root='user-source:'+os.path.dirname(context.path);release=ck+'/'+rk
        data=dict(context.metadata);data['path']=context.path;metadata=json_bytes(data).decode('utf8')
        with self.db.transaction() as con:
            con.execute('INSERT OR IGNORE INTO roots VALUES(?,?,?,?,?)',(root,os.path.dirname(context.path),'user-source',0,'{}'))
            con.execute('INSERT OR IGNORE INTO works VALUES(?,?,?,?,?)',(ck,context.kind,'import',data['id'],metadata))
            con.execute('INSERT OR IGNORE INTO releases VALUES(?,?,?,?,?,?,?)',(release,ck,rk,data.get('id'),data.get('version'),data.get('script_revision'),metadata))
            con.execute("DELETE FROM copies WHERE root_id=? AND uri=? AND release_key!=?",(root,context.path,release))
            con.execute('INSERT OR IGNORE INTO copies VALUES(?,?,?,?,?,?,?,?)',(uuid.uuid4().hex,release,root,context.path,'user-source','ready',os.path.getsize(context.path),'{}'))
        rows=self.db.query('SELECT copy_id FROM copies WHERE root_id=? AND uri=?',(root,context.path))
        self.session.copy_id=rows[0]['copy_id'];self.current['copy_id']=self.session.copy_id

def lifecycle_monitor(xbmc,events):
    """Standard Kodi17+ callbacks, delivered to the existing state owner."""
    class Lifecycle(xbmc.Monitor):
        def __init__(self):
            xbmc.Monitor.__init__(self);self.reasons=set();self.active=True
        def change(self,reason,value):
            if not self.active:return
            before=bool(self.reasons)
            if value:self.reasons.add(reason)
            else:self.reasons.discard(reason)
            if before!=bool(self.reasons):events.put({'type':'system_suspend','value':bool(self.reasons)})
        def onScreensaverActivated(self):self.change('screensaver',True)
        def onScreensaverDeactivated(self):self.change('screensaver',False)
        def onDPMSActivated(self):self.change('display',True)
        def onDPMSDeactivated(self):self.change('display',False)
        def onNotification(self,sender,method,data):
            if sender=='xbmc' and method in ('System.OnSleep','System.OnWake'):self.change('sleep',method=='System.OnSleep')
        def close(self):self.active=False;self.reasons.clear()
    return Lifecycle()

def adopt_gateway(profile,module_root,module_version):
    endpoint=load_json(os.path.join(profile,'gateway.json'));require(endpoint,'service.gateway_unavailable')
    snapshot=snapshot_runtime(module_root,profile,module_version)
    con=http_client.HTTPConnection('127.0.0.1',endpoint['port'],timeout=5)
    try:
        con.request('POST','/adopt/'+endpoint['token'],json_bytes({'snapshot_root':snapshot}),{'Content-Type':'application/json'})
        response=con.getresponse();result=json.loads(response.read().decode('utf8'));require(response.status==200 and result.get('result',{}).get('warm'),'service.adoption_failed')
    finally:con.close()
    return endpoint

def wait_for_installation(xbmc,monitor):
    """Kodi may auto-start a service before its requesting UI addon exists."""
    required=('script.module.teny.codecs','service.teny.gateway','service.teny.svet','script.teny.svet')
    while not monitor.abortRequested():
        if all(xbmc.getCondVisibility('System.HasAddon('+ident+')') for ident in required):return True
        if monitor.waitForAbort(0.25):return False
    return False

def run():
    import xbmc,xbmcaddon
    if not wait_for_installation(xbmc,xbmc.Monitor()):return
    module=xbmcaddon.Addon('script.module.teny.codecs');module_root=translate_path(module.getAddonInfo('path'))
    profile=translate_path('special://profile/addon_data/script.teny.svet');makedirs(profile)
    if not load_json(os.path.join(profile,'gateway.json')):
        xbmc.executebuiltin('RunScript(service.teny.gateway)')
        xbmc.Monitor().waitForAbort(0.25)
    try:adopt_gateway(profile,module_root,module.getAddonInfo('version'))
    except Exception as error:xbmc.log('Teny gateway adoption pending: '+text(error),xbmc.LOGWARNING)
    actor=Actor(module_root,profile,KodiMedia).start();actor.ready.wait(5)
    token=uuid.uuid4().hex+uuid.uuid4().hex
    class Server(ThreadingMixIn,HTTPServer):daemon_threads=True;allow_reuse_address=True
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            if self.path!='/rpc/'+token:self.send_error(403);return
            try:
                size=int(self.headers.get('Content-Length','0'));require(0<size<=1024*1024,'transport.invalid_rpc')
                request=json.loads(self.rfile.read(size).decode('utf8'));result={'result':actor.call(request['method'],request.get('params',{}))}
            except TenyError as error:result={'error':error.as_dict()}
            data=json_bytes(result);self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
        def do_GET(self):
            if actor.artwork:
                prefix='/teny-svet-covers/'+actor.artwork.namespace+'/'+token+'/'
                if self.path.startswith(prefix):
                    import select,socket
                    def disconnected():
                        try:return bool(select.select([self.connection],[],[],0)[0]) and self.connection.recv(1,socket.MSG_PEEK)==b''
                        except (IOError,OSError,ValueError):return True
                    try:
                        path,mime=actor.artwork.obtain(self.path[len(prefix):],disconnected)
                        serve_file(self,path,mime)
                    except (TenyError,IOError,OSError,ValueError):
                        try:self.send_error(404)
                        except (IOError,OSError):pass
                    return
            if not self.path.startswith('/stream/'+token+'/mix/') or not actor.session:self.send_error(404);return
            generation=int(self.path.rsplit('/',1)[-1]);stream=actor.stream
            if generation!=actor.session.generation or not stream:self.send_error(404);return
            self.send_response(200);self.send_header('Content-Type','audio/wav');self.send_header('Connection','close');self.end_headers()
            if self.command=='HEAD':return
            try:
                for block in stream.chunks():self.wfile.write(block)
            except (IOError,OSError):pass
        def do_HEAD(self):self.do_GET()
    server=Server(('127.0.0.1',0),Handler)
    save_private(os.path.join(profile,'domain.json'),{'protocol':1,'port':server.server_address[1],'token':token})
    thread=threading.Thread(target=server.serve_forever);thread.daemon=True;thread.start()
    monitor=None
    try:
        monitor=lifecycle_monitor(xbmc,actor.queue)
        while not monitor.waitForAbort(0.5):pass
    finally:
        if monitor is not None:monitor.close()
        # A failed Actor cannot answer RPC; cleanup must not depend on one.
        try:
            if actor.thread.is_alive():actor.queue.put(Request('shutdown',{}))
            actor.thread.join(3)
        finally:
            server.shutdown();server.server_close();thread.join(0.5)

if __name__=='__main__':run()
