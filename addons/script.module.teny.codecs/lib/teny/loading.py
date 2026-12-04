"""Actor-facing loading coordinator. SQL remains on its caller's actor thread."""
from __future__ import absolute_import,division,unicode_literals
import json,os,uuid
from .acquire import Acquirer
from .bundles import BundleRegistry,Bundle
from .offers import Offers
from .transfers import Fetcher
from .ready import Ready
from .compat import text,replace,json_bytes
from .errors import require,TenyError

class Loading(object):
    def refresh_saved_space(self,spec=None):
        from .storage_policy import SavedSpace,internal
        if not hasattr(self,'saved_space'):self.saved_space=SavedSpace(self.profile)
        roots=self.db.query('SELECT root_id,uri FROM roots');baseline={}
        for row in self.db.query("SELECT bytes,provenance_json,roots.uri FROM copies JOIN roots USING(root_id) WHERE ownership='managed-saved'"):
            receipt=json.loads(row['provenance_json']).get('bundle') or {}
            if receipt.get('bundle_id') and internal(self.profile,row['uri']):baseline[receipt['bundle_id']]={'bytes':row['bytes'] or 0,'uri':row['uri']}
        if spec:roots.append(spec)
        self.saved_space.configure(self.prefs.get('saved_budget'),roots,baseline)
    def saved_allowance(self,spec):
        from .storage_policy import internal
        if not internal(self.profile,spec['uri']):return None
        used=sum(row['bytes'] or 0 for row in self.db.query("SELECT copies.bytes,roots.uri FROM copies JOIN roots USING(root_id) WHERE ownership='managed-saved'") if internal(self.profile,row['uri']))
        return max(0,self.prefs.get('saved_budget')-used)
    def select_storage(self,params):
        self.policy.require_settings();key=params['key'];require(key in ('read_folder','save_folder'),'storage.invalid_marker');require(not self.db.readonly,'storage.newer_schema')
        value=params.get('uri','');current=self.prefs.get(key);profile=self.profile
        def prepare(cancel,progress):
            from .storage import Root
            from .storage_policy import destination
            from .compat import translate_path
            import errno
            require(not cancel(),'job.cancelled')
            uri=translate_path(value) if value.startswith('special://') else value
            try:
                if key=='save_folder':
                    target=destination(uri,current) if uri else os.path.join(profile,'storage');root=Root(target,create=True);root.probe();require(not cancel(),'job.cancelled')
                    return {'key':key,'value':target if value else '','uri':root.uri,'root_id':root.id,'remote':root.remote}
                if uri:
                    if '://' in uri:
                        import xbmcvfs
                        require(xbmcvfs.exists(uri),'storage.source_missing');xbmcvfs.listdir(uri)
                    else:require(os.path.isdir(uri) and os.access(uri,os.R_OK),'storage.permission')
                require(not cancel(),'job.cancelled');return {'key':key,'value':uri}
            except (IOError,OSError) as error:raise TenyError('storage.no_space' if getattr(error,'errno',None)==errno.ENOSPC else 'storage.permission')
        ident=self.submit('storage.select',prepare,plan={'key':key,'uri':value});self.loading_jobs[ident]={'operation':'storage.select','scope_id':self.catalog.scope};return {'job_id':ident}
    def configure_loading(self):
        self.fetcher=self.fetcher_factory(self.catalog.scope) if self.fetcher_factory else Fetcher(self.gw,self.catalog.scope)
        self.offers=Offers(self.profile,self.catalog.scope,self.fetcher,self.network_config.get('public_base','https://tenireel.ru'))
        self.catalog.offers=self.offers
        self.registry=BundleRegistry(self.db,self.profile)
        self.refresh_saved_space()
    def make_acquirer(self):
        entries=list(self.catalog.bundled)
        for row in self.db.query("SELECT copies.*,works.kind,releases.content_key,releases.revision_key,releases.metadata_json FROM copies JOIN releases USING(release_key) JOIN works USING(content_key) WHERE works.kind='figure' AND copies.state='ready'"):
            item=self.catalog.local_item(row)
            if item:
                if item.get('bundle'):item['bundle']=self.registry.receipt(item['copy_id'],self.catalog.scope)
                entries.append(item)
        acquire=Acquirer(self.profile,self.fetcher,self.offers,entries,self.network_config.get('public_base','https://tenireel.ru'));acquire.saved_space=self.saved_space;acquire.catalog_art=getattr(self,'catalog_art',None);return acquire
    def resolve_loading_item(self,params):
        item=params.get('item')
        context={k:(item or params)[k] for k in ('collection_id','catalog_collection') if (item or params).get(k)}
        require(context.get('catalog_collection') in (None,'all','kids'),'catalog.invalid_setting')
        if item and item.get('ownership')=='remote' and item.get('content_key'):
            candidates=self.catalog.copies(item['content_key'],item.get('edition_id'),context.get('catalog_collection'))
            wanted=item;item=next((i for i in candidates if i.get('ownership')=='remote' and i['content_key']==wanted['content_key'] and i.get('revision_key')==wanted.get('revision_key') and i.get('copy_key')==wanted.get('copy_key')),None)
            require(item,'catalog.item_missing')
        elif item and item.get('content_key') and (item.get('catalogued') or item.get('copy_id') or item.get('revision_key')):
            item=self.catalog.find(item['content_key'],None if item.get('general_card') else item.get('revision_key'),None if item.get('general_card') else item.get('copy_id'),context.get('catalog_collection'))
        elif item:item=dict(item)
        else:item=self.catalog.find(params['content_key'],params.get('revision_key'),params.get('copy_id'),context.get('catalog_collection'))
        require(self.policy.allowed(item,context.get('catalog_collection')),'policy.denied')
        item=dict(item,**context)
        self.prefs.bind_item(item,self.catalog.namespace())
        if item.get('bundle') and item.get('copy_id'):item['bundle']=self.registry.receipt(item['copy_id'],self.catalog.scope)
        elif item.get('ownership') in ('bundled','user-source'):
            # These copy URIs name source files, not managed bundle folders.
            item['path']=item.get('managed_uri') or item.get('uri') or item.get('path')
            if item.get('ownership')=='user-source':item['import_id']=item.get('id')
        return item
    def compatible_voices(self,item=None,offers=None):
        item=item or self.current or {};metadata=item
        if self.prepared and item.get('content_key')==self.current.get('content_key') and item.get('revision_key')==self.current.get('revision_key'):metadata=self.prepared.metadata
        base=(metadata.get('playback') or {}).get('voice_base') or metadata.get('voice_base')
        if base:return self.voice_candidates(base,offers)
        if metadata.get('id') and metadata.get('script_revision'):
            out=[]
            for language in metadata.get('languages') or [metadata.get('language','ru')]:
                out.extend(self.voice_candidates({'package_id':metadata['id'],'script_revision':metadata['script_revision'],'language':language},offers))
            return out
        return []
    def saved_voices(self,base=None):
        result=[]
        for row in self.db.query("SELECT copies.*,works.kind,releases.content_key,releases.revision_key,releases.metadata_json FROM copies JOIN releases USING(release_key) JOIN works USING(content_key) WHERE copies.state IN ('ready','viewable') AND copies.ownership IN ('managed-saved','managed-temp')"):
            item=self.catalog.local_item(row)
            if item is None:continue
            receipt=self.registry.receipt(item['copy_id'],self.catalog.scope)
            if item['kind'] in ('voice','film-voice'):
                if item['state']=='ready' and (base is None or item.get('base')==base):result.append(dict(item,bundle=receipt))
            else:
                for voice in item.get('available_voices',[]):
                    if voice.get('package') and (base is None or voice.get('base')==base):
                        local=dict(voice,bundle=receipt,managed_voice_asset=voice['package'],copy_id=item['copy_id'],content_key=item['content_key'],ownership=item['ownership']);local.pop('package',None);result.append(local)
        return result
    def voice_candidates(self,base,offers=None):
        result={}
        for item in (offers or self.offers).voices(base)+self.saved_voices(base):
            ident=(item['id'],item['version']);result[ident]=dict(result.get(ident,{}),**item)
        return list(result.values())
    def begin_voice_import(self,path,retry=None,automatic_item=None):
        if automatic_item is None:self.policy.require_settings()
        require(not self.db.readonly,'storage.newer_schema')
        from .sources import remote_url
        from .compat import urlsplit
        item=dict(retry['item']) if retry else dict(automatic_item) if automatic_item is not None else ({'download_url':remote_url(path)} if urlsplit(path).scheme in ('http','https') else {'path':path})
        item.setdefault('namespace',self.catalog.namespace())
        spec=dict(retry['root']) if retry else self.registry.root_spec('save',self.prefs);scope=self.catalog.scope;acquire=self.make_acquirer()
        self.refresh_saved_space(spec)
        options={'budget':self.saved_allowance(spec),'voice_source':'package'};staging=(retry or {}).get('staging_bundle')
        def operation(cancel,progress):
            from .acquire import voice_summary
            from .formats import Package
            bundle=acquire.create(item,spec,'save',options,cancel,progress,checkpoint=lambda receipt:progress(0,None,bundle=receipt),staging=staging)
            try:
                require(bundle.index['kind'] in ('voice','film-voice'),'voice.wrong_package');package=Package(bundle.local(bundle.index['source_name'],cancel),namespace=bundle.index['namespace'])
                try:bundle.index['metadata'].update(voice_summary(package))
                finally:package.close()
                bundle.flush();return bundle
            except BaseException:bundle.close();raise
        plan={'scope_id':scope,'item':item,'root':spec,'operation':'voice.import','automatic':automatic_item is not None,'auto_kind':item.get('_voice_for_kind'),'auto_content':item.get('_voice_for_content')}
        if staging:plan['staging_bundle']=staging
        ident=self.submit('voice.import',operation,plan=plan);self.loading_jobs[ident]={'scope_id':scope,'operation':'voice.import'};return {'job_id':ident,'scheduled':True}
    def loading_options(self,item,params=None,offers=None):
        params=params or {};choice=params.get('voice')
        if choice is None:choice=self.prefs.get('voice_choice',item.get('content_key'),author={}) or {}
        from .voice_policy import section,automatic_voice
        if not choice and params.get('prefer_audio') and section(item.get('kind'))=='film':choice={'source':'auto'}
        kind=section(item.get('kind'));source=choice.get('source') or (self.prefs.get('voice_mode_'+kind) if kind else 'package')
        source=source or 'package';mode=source;voices=[]
        if choice.get('id'):
            candidates=list(item.get('available_voices',[]))+self.compatible_voices(item,offers)
            if self.prepared and hasattr(self.prepared,'bundle') and item.get('content_key')==self.current.get('content_key') and item.get('revision_key')==self.current.get('revision_key'):candidates+=self.prepared.bundle.index.get('voices',[])
            selected=next((v for v in candidates if v['id']==choice['id'] and (not choice.get('version') or v['version']==choice['version'])),None)
            require(selected,'voice.not_available');voices=[dict(selected,track_id=choice.get('track_id') or selected.get('default_track'))];source='prepared'
        elif source=='auto':
            language=self.prefs.get('voice_language',item.get('content_key')) or self.prefs.get('ui_language')
            if language=='auto':
                try:
                    import xbmc
                    language=xbmc.getLanguage(xbmc.ISO_639_1,True)
                except ImportError:language='en'
            selected=automatic_voice(self.compatible_voices(item,offers),language or 'en',film=kind=='film')
            if selected:voices=[selected];source='prepared'
            # A missing separate voice package does not silence an original
            # archive recording. Its availability may only become known when
            # the source is acquired; an explicit off choice remains off.
            else:source='archive' if kind=='film' else 'package'
        return {'voices':voices,'voice_mode':mode,'voice_source':source,'archive_audio':source!='off' and choice.get('archive_audio',True),'video':params.get('video',False),'position':params.get('position',0)}

    def delete_voice(self,params):
        self.policy.require_settings();copy_id=params['copy_id'];rows=self.db.query('SELECT copies.*,works.kind,releases.metadata_json,releases.content_key,releases.revision_key FROM copies JOIN releases USING(release_key) JOIN works USING(content_key) WHERE copy_id=?',(copy_id,))
        require(rows,'storage.copy_missing');item=self.catalog.local_item(rows[0]);require(item,'storage.wrong_scope')
        if item['kind'] in ('voice','film-voice'):return self.delete_loading_copy({'copy_id':copy_id,'content_key':item['content_key']})
        key=params.get('key');require(any(v.get('key')==key for v in item.get('available_voices',[])),'voice.not_available')
        receipt=self.registry.receipt(copy_id,self.catalog.scope);acquire=self.make_acquirer();scope=self.catalog.scope
        if self.session and self.session.copy_id==copy_id:
            self.session.dispatch('close');self.process_events()
            if self.prepared:self.prepared.close();self.prepared=None
        def remove(cancel,progress):
            bundle=acquire.reopen(receipt,cancel);bundle.keep();bundle.remove_voice(key);return bundle
        ident=self.submit('voice.remove',remove,plan={'scope_id':scope,'copy_id':copy_id,'key':key});self.loading_jobs[ident]={'scope_id':scope,'operation':'voice.remove'};return {'job_id':ident}
    def scan_installed_updates(self):
        if self.db.readonly or not self.prefs.get('auto_update_installed') or not self.network_config.get('online',True) or self.suspended:return []
        from .installed_updates import candidates
        result=[];snapshot=self.offers.update_snapshot()
        for item in candidates(self.catalog,snapshot):
            same=[j for j in self.jobs.values() if j.get('kind')=='download' and j.get('plan',{}).get('scope_id')==self.catalog.scope and j['plan'].get('item',{}).get('content_key')==item['content_key'] and j['plan']['item'].get('revision_key')==item['revision_key']]
            if any(j['state'] in ('running','cancelling') for j in same):continue
            previous=next((j for j in reversed(same) if j['plan'].get('work_update') and j['state'] in ('failed','interrupted')),None)
            try:result.append(self.begin_download({},previous.get('plan') if previous else None,automatic=True,resolved_item=item,offer_snapshot=snapshot)['job_id'])
            except TenyError as error:self.error=error.as_dict()
        return result
    def begin_work_update(self,params):
        item=self.catalog.find(params['content_key'],collection=params.get('catalog_collection'));new=item.get('update_available');require(new,'catalog.item_missing')
        new=dict(new,catalog_collection=item.get('catalog_collection'))
        return self.begin_download({'item':new},work_update=True)
    def begin_download(self,params,retry=None,automatic=False,work_update=False,resolved_item=None,offer_snapshot=None):
        require(not self.db.readonly,'storage.newer_schema')
        item=dict(retry['item']) if retry else dict(resolved_item) if resolved_item is not None else self.resolve_loading_item(params)
        require(self.policy.allowed(item,item.get('catalog_collection')),'policy.denied')
        options=self.loading_options(item,params,offer_snapshot) if automatic or not retry else dict(retry['options'])
        spec=dict(retry['root']) if retry else self.registry.root_spec('save',self.prefs)
        self.refresh_saved_space(spec)
        options['budget']=self.saved_allowance(spec)
        acquire=self.make_acquirer();scope=self.catalog.scope;staging=(retry or {}).get('staging_bundle')
        if retry and automatic:
            def selection(value):return (value.get('voice_source'),[(v['id'],v['version'],v.get('track_id') or v.get('default_track')) for v in value.get('voices',[])],value.get('archive_audio'))
            if selection(retry['options'])!=selection(options):staging=None
        if offer_snapshot is not None:
            from .offers import DATASETS
            acquire.offers=offer_snapshot;acquire.offered=offer_snapshot.items(tuple(DATASETS))
        def operation(cancel,progress):
            return acquire.create(item,spec,'save',options,cancel,progress,checkpoint=lambda receipt:progress(0,None,bundle=receipt),staging=staging)
        plan={'scope_id':scope,'item':item,'options':options,'root':spec,'operation':'download','work_update':work_update or automatic or bool((retry or {}).get('work_update')),'automatic_update':automatic}
        if staging:plan['staging_bundle']=staging
        ident=self.submit('download',operation,plan=plan);self.loading_jobs[ident]={'scope_id':scope,'operation':'download'}
        return {'job_id':ident,'scheduled':True}
    def retry_loading(self,ident,use_internal=False):
        job=self.jobs.get(ident);require(job and job['kind'] in ('download','voice.import') and job['state'] in ('failed','cancelled','interrupted'),'job.not_retryable')
        require(self.jobs.get(job['plan'].get('discard_job_id'),{}).get('state') not in ('running','cancelling'),'job.not_retryable')
        plan=dict(job['plan']);require(plan['scope_id']==self.catalog.scope,'transport.scope_changed')
        root=plan.get('root') or {};known=self.db.query('SELECT uri FROM roots WHERE root_id=?',(root.get('root_id'),))
        if known:
            plan['root']=dict(root,uri=known[0]['uri'])
            if plan.get('staging_bundle'):plan['staging_bundle']=dict(plan['staging_bundle'],uri=known[0]['uri'])
        if job['state']=='cancelled':plan.pop('staging_bundle',None)
        if use_internal:
            uri=os.path.join(self.profile,'storage');roots=self.db.query('SELECT root_id FROM roots WHERE uri=?',(uri,))
            plan['root']={'uri':uri,'root_id':roots[0]['root_id'] if roots else None};plan.pop('staging_bundle',None)
        return self.begin_voice_import('',plan) if plan.get('operation')=='voice.import' else self.begin_download({},plan)
    def discard_loading(self,ident):
        job=self.jobs.get(ident);require(job and job['kind'] in ('download','voice.import') and job['state'] in ('failed','cancelled','interrupted'),'job.not_retryable')
        if job['kind']=='voice.import':self.policy.require_settings()
        plan=job['plan'];require(plan['scope_id']==self.catalog.scope,'transport.scope_changed');receipt=dict(plan.get('staging_bundle') or {});require(receipt,'storage.copy_missing')
        require(self.jobs.get(plan.get('discard_job_id'),{}).get('state') not in ('running','cancelling'),'job.not_retryable')
        require(not self.db.query('SELECT 1 FROM copies WHERE copy_id=?',('bundle:'+receipt['bundle_id'],)),'storage.not_owned')
        require(not any(j['state'] in ('running','cancelling') and j['plan'].get('staging_bundle',{}).get('bundle_id')==receipt['bundle_id'] for j in self.jobs.values()),'storage.protected_quota')
        def remove(cancel,progress):
            from .storage import Root
            from .bundles import read_index,check_cancel
            root=Root(receipt['uri'],receipt['root_id']);relative='saved/'+receipt['bundle_id'];require(receipt['relative']==relative,'storage.not_owned');check_cancel(cancel)
            if root.exists(relative):
                index=read_index(root,relative);require(index['mode']=='save' and index['scope_id']==plan['scope_id'],'storage.not_owned');root.remove_tree(relative)
            cache=os.path.join(self.profile,'cache','bundles',receipt['bundle_id'])
            if os.path.isdir(cache):
                import shutil
                shutil.rmtree(cache)
            return True
        new=self.submit('storage.discard',remove,plan={'job_id':ident,'scope_id':plan['scope_id']});self.loading_jobs[new]={'operation':'storage.discard','job_id':ident,'scope_id':plan['scope_id']};job['plan']['discard_job_id']=new
        if self.journal:self.journal.save(job)
        return {'job_id':new}
    def accept_loading(self,ident,job,message):
        owner=self.loading_jobs.pop(ident,None)
        if not owner:return False
        if owner.get('operation')=='storage.discard':
            original=self.jobs[owner['job_id']];original['plan'].pop('discard_job_id',None)
            if message['type']=='job_result' and message.get('value'):
                original['plan'].pop('staging_bundle',None);original['discarded']=True;job['state']='ready';job['error']=None
            if self.journal:self.journal.save(original)
            if self.journal:self.journal.save(job)
            return True
        if owner.get('operation')=='storage.select':
            if job['state']=='ready':
                value=message['value']
                try:
                    with self.db.transaction() as con:
                        con.execute('INSERT OR REPLACE INTO preferences(scope,key,value_json) VALUES(?,?,?)',('global',value['key'],json_bytes(value['value']).decode('utf8')))
                        if value['key']=='save_folder':
                            con.execute('INSERT OR REPLACE INTO roots VALUES(?,?,?,?,?)',(value['root_id'],value['uri'],'vfs' if value['remote'] else 'local',1,json_bytes({'atomic_rename':not value['remote']}).decode('utf8')))
                            con.execute('INSERT OR REPLACE INTO preferences(scope,key,value_json) VALUES(?,?,?)',('global','save_root',json_bytes({'uri':value['uri'],'root_id':value['root_id']}).decode('utf8')))
                    job['result']=value
                    self.catalog.availability(reset=True)
                except Exception as error:
                    job.update(state='failed',error={'code':getattr(error,'code','storage.write_failed'),'message':text(error)})
            if self.journal:self.journal.save(job)
            return True
        if job['state']=='ready':
            bundle=message['value']
            if owner['scope_id']!=self.catalog.scope:bundle.close();job['state']='cancelled';job['error']={'code':'catalog.stale_scope','message':''}
            else:
                try:
                    if job.get('plan',{}).get('automatic_update') and not self.prefs.get('auto_update_installed'):
                        bundle.keep();job['plan']['staging_bundle']=bundle.descriptor();job.update(state='interrupted',error={'code':'catalog.update_disabled','message':''})
                        if self.journal:self.journal.save(job)
                        return True
                    metadata=dict(bundle.index['metadata'],content_key=bundle.index['content_key'],revision_key=bundle.index['revision_key'])
                    from .catalog import version_order
                    prior=[i for i in self.catalog.package_items() if i.get('content_key')==metadata['content_key'] and (i.get('bundled') or i.get('ownership') in ('managed-saved','user-source'))]
                    replacing=owner.get('operation')=='download' and bool(prior) and version_order(metadata.get('version'))>max(version_order(i.get('version')) for i in prior)
                    copy_id=self.registry.commit(bundle,None if owner.get('operation')=='voice.import' else self.policy,self.prefs,job.get('plan',{}).get('item',{}).get('catalog_collection'));job.update(copy_id=copy_id,content_key=bundle.index['content_key'],root_id=bundle.root.id)
                    self.catalog.editions.installed(metadata,replacing)
                    self.collection_epoch+=1
                    job['plan'].pop('staging_bundle',None)
                except TenyError as error:
                    job.update(state='failed',error=error.as_dict());bundle.close()
        if self.journal:self.journal.save(job)
        return True
    def delete_loading_copy(self,params):
        copy_id=params['copy_id'];rows=self.catalog.copies(params['content_key'],collection=params.get('catalog_collection'));item=next((i for i in rows if i.get('copy_id')==copy_id),None);require(item,'storage.copy_missing')
        pending=next((ident for ident,value in self.delete_jobs.items() if value==copy_id),None)
        if pending:return {'job_id':pending}
        scope=self.catalog.scope;receipt=self.registry.receipt(copy_id,scope);require(receipt,'storage.not_owned')
        if self.session and self.session.copy_id==copy_id:
            self.session.dispatch('close');self.process_events();self.session.copy_id=None
            if self.prepared:self.prepared.close();self.prepared=None
            if self.current:self.current['copy_id']=None
        with self.db.transaction() as con:con.execute("UPDATE copies SET state='deleting' WHERE copy_id=?",(copy_id,))
        text_cache=None;protected_text=self.text_cache() if self.session and self.session.phase!='closed' else None
        if item.get('revision_key'):
            import hashlib
            text_cache=os.path.join(self.profile,'cache','text-layout',hashlib.sha256(json_bytes([params['content_key'],item['revision_key']])).hexdigest())
        # Root operations can block; the actor only deletes the SQL row after the worker result.
        def remove(cancel,progress):
            from .storage import Root,safe_relative
            root=Root(receipt['uri'],receipt['root_id']);relative=safe_relative(receipt['relative']);require(relative in ('saved/'+receipt['bundle_id'],'temp/'+receipt['bundle_id']),'storage.not_owned')
            if root.exists(relative):root.remove_tree(relative)
            import shutil
            cache=os.path.join(self.profile,'cache','bundles',receipt['bundle_id'])
            if os.path.isdir(cache):shutil.rmtree(cache)
            if text_cache and text_cache!=protected_text and os.path.isdir(text_cache):shutil.rmtree(text_cache)
            return {'copy_id':copy_id,'scope_id':scope,'bundle_id':receipt['bundle_id']}
        ident=self.submit('storage.delete',remove,plan={'copy_id':copy_id,'scope_id':scope});self.delete_jobs[ident]=copy_id;return {'job_id':ident}
    def clear_loading_cache(self):
        protected=(self.session.copy_id,) if self.session and self.session.phase!='closed' else ()
        ids=self.registry.temporary(self.catalog.scope,protected,self.prefs.get('protect_favorites'));jobs=[]
        for copy_id in ids:
            row=self.db.query('SELECT content_key FROM copies JOIN releases USING(release_key) WHERE copy_id=?',(copy_id,))
            if row:jobs.append(self.delete_loading_copy({'copy_id':copy_id,'content_key':row[0]['content_key']})['job_id'])
        # Detach only generated audio, never the saved package/voice source.
        # An active plan keeps its files, including while paused or stopped.
        active=bool(self.session and self.session.phase!='closed')
        prepared=getattr(self,'prepared',None)
        protected_cache=os.path.realpath(prepared.bundle.cache) if active and hasattr(prepared,'bundle') else None
        paths=[];detached=[];base=os.path.join(self.profile,'cache','bundles');cache_base=os.path.join(self.profile,'cache')
        def children(path):
            try:return os.listdir(path)
            except OSError:
                if os.path.isdir(path):raise
                return []
        if not active:paths.extend(os.path.join(cache_base,n) for n in ('effect-waves','music-runtime','user-music'))
        text_base=os.path.join(cache_base,'text-layout');protected_text=self.text_cache() if active else None
        for name in children(text_base):
            path=os.path.join(text_base,name)
            if path!=protected_text:paths.append(path)
        if not active:
            for parent,dirs,files in os.walk(cache_base,followlinks=False):
                for name in list(dirs):
                    if name in ('audio-pcm','original-audio'):
                        paths.append(os.path.join(parent,name));dirs.remove(name)
        if os.path.isdir(cache_base):
            detached+=[os.path.join(cache_base,n) for n in children(cache_base) if n.startswith('effect-waves.') and n.endswith('.delete')]
        if os.path.isdir(base):
            for ident in children(base):
                parent=os.path.join(base,ident)
                if os.path.realpath(parent)!=protected_cache:
                    paths.extend(os.path.join(parent,name) for name in ('audio-layers','video-mix'))
                if os.path.isdir(parent) and not os.path.islink(parent):
                    detached+=[os.path.join(parent,n) for n in children(parent) if n.startswith('audio-layers.') and n.endswith('.delete')]
        for path in paths:
            if os.path.isdir(path) and not os.path.islink(path):
                target=path+'.'+uuid.uuid4().hex+'.delete'
                try:replace(path,target);detached.append(target)
                except OSError:
                    if os.path.exists(path):raise
        if detached:
            def remove_audio(cancel,progress,targets=tuple(detached)):
                import shutil
                for path in targets:
                    if os.path.isdir(path) and not os.path.islink(path):
                        try:shutil.rmtree(path)
                        except OSError:
                            if os.path.exists(path):raise
                return {'generated_audio_cache':True}
            jobs.append(self.submit('storage.audio_cache',remove_audio,plan={'generated_audio_cache':True,'paths':detached}))
        return {'jobs':jobs}
