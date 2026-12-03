"""One acquisition path for archives, theatre, hands, banks and ready voices."""
from __future__ import absolute_import,division,unicode_literals
import hashlib,json,os,shutil,uuid,zipfile
from .compat import atomic_write,json_bytes,makedirs,text,urlsplit,open_vfs
from .errors import require,TenyError
from .formats import Package,SCHEMAS
from .storage import Root,file_digest,safe_relative
from .bundles import Bundle,check_cancel
from .sources import resolve,binding,remote_url

VOICE_SCHEMAS=('teny-film-voice','teny-film-voice-1','teny-film-voice-2','teny-theatre-voice-1-draft','teny-voice-1','teny-voice-2','teny-hands-voice-1')

def verify_package(path,namespace='teny',cancel=None,import_id=None):
    package=Package(path,namespace=namespace,import_id=import_id)
    try:
        for name in package.names:
            check_cancel(cancel)
            with package.archive.open(name) as stream:
                while stream.read(128*1024):check_cancel(cancel)
        return {'metadata':dict(package.metadata),'kind':package.kind,'content_key':package.content_key,'revision_key':package.revision_key,'sha256':file_digest(path)}
    except (zipfile.BadZipfile,IOError,RuntimeError) as error:raise TenyError('format.corrupt',text(error))
    finally:package.close()

def film_track(package,track_id=None):
    m=package.metadata;require(m['schema'] in VOICE_SCHEMAS and 'edition_id' in m.get('base',{}),'voice.base')
    base=binding(m['base']);tracks=m.get('tracks',[]);track=next((t for t in tracks if t['id']==(track_id or m.get('default_track'))),None)
    if track is None and tracks and track_id is None:track=tracks[0]
    require(track,'voice.track_missing');value=track.get('frames');value=package.json(value) if isinstance(value,type(text(''))) else value
    frames=value.get('frames') if isinstance(value,dict) else value
    require(isinstance(frames,list) and len(frames)==base['frame_count'],'voice.sequence')
    for number,frame in enumerate(frames,1):
        require(isinstance(frame,dict) and frame.get('frame')==number,'voice.sequence')
        if frame.get('silent'):continue
        if 'audio' not in frame:
            require(isinstance(frame.get('text'),type(text(''))) and frame['text'].strip(),'voice.clip_missing')
            continue
        audio=frame.get('audio') or {};require(audio.get('path') in package.names,'voice.clip_missing')
        require(audio.get('start_ms',0)>=0 and audio.get('end_ms',0)>audio.get('start_ms',0),'voice.clip_interval')
    return track,frames

def voice_summary(package):
    """Derived local metadata; the imported source archive is never rewritten."""
    require(package.kind in ('voice','film-voice'),'voice.wrong_package');metadata=package.metadata;tracks=[]
    def mode(recorded,missing):return 'mixed' if recorded and missing else 'recorded' if recorded else 'text'
    if package.kind=='film-voice':
        binding(metadata.get('base'));require(metadata.get('tracks'),'voice.track_missing')
        for original in metadata['tracks']:
            track,frames=film_track(package,original['id']);track=dict(track,mode=mode(any(f.get('audio') for f in frames),any(not f.get('silent') and not f.get('audio') for f in frames)));tracks.append(track)
    else:
        base=metadata.get('base') or {};require(all(isinstance(base.get(key),type(text(''))) and base[key] for key in ('package_id','script_revision','language')),'voice.base')
        audio=package.optional_json('audio');resources={r['id']:r for r in audio.get('resources',[])};require(audio.get('voices'),'voice.empty')
        for voice in audio['voices']:
            cues=voice.get('cues',[])
            for cue in cues:
                if cue.get('kind')!='tts':require(cue.get('resource_id') in resources,'voice.clip_missing')
            tracks.append(dict(voice,mode=mode(any(c.get('kind')!='tts' for c in cues),any(c.get('kind')=='tts' for c in cues))))
    return {'tracks':tracks,'mode':mode(any(t['mode'] in ('recorded','mixed') for t in tracks),any(t['mode'] in ('text','mixed') for t in tracks))}

class Acquirer(object):
    def __init__(self,profile,fetcher,offers=None,bundled=(),base='https://tenireel.ru'):
        self.profile,self.fetcher,self.offers,self.base=profile,fetcher,offers,base
        self.cache=os.path.join(profile,'cache','bundles');makedirs(self.cache);self.bundled=list(bundled)
        from .offers import DATASETS
        self.offered=offers.items(tuple(DATASETS)) if offers else []
    def create(self,item,root_spec,mode='open',options=None,cancel=None,progress=None,checkpoint=None,staging=None):
        from .sources import pdf_only
        require(not pdf_only(item),'format.pdf_not_supported')
        space=getattr(self,'saved_space',None)
        if mode=='save' and space:
            with space.writer:return self._create(item,root_spec,mode,options,cancel,progress,checkpoint,staging)
        return self._create(item,root_spec,mode,options,cancel,progress,checkpoint,staging)
    def _create(self,item,root_spec,mode='open',options=None,cancel=None,progress=None,checkpoint=None,staging=None):
        options=dict(options or {});root=Root(root_spec['uri'],root_spec.get('root_id'),create=root_spec.get('root_id') is None)
        bundle=Bundle.load(staging['uri'],staging['root_id'],staging['relative'],self.cache,self.fetcher) if staging and root.exists(staging['relative']) else Bundle.create(root,self.fetcher.scope,mode,self.cache,self.fetcher)
        try:
            require(bundle.index['scope_id']==self.fetcher.scope and bundle.index['mode']==mode,'storage.wrong_scope')
            if mode=='save' and getattr(self,'saved_space',None):options['budget']=self.saved_space.allowance(root,bundle.index['bundle_id'],cancel)
            bundle.index.update(namespace=item.get('namespace','teny'),request=dict(item),options=options,archive_enabled=options.get('archive_audio',True),budget=options.get('budget'))
            if checkpoint:checkpoint(bundle.descriptor())
            if bundle.index.get('source_type'):
                bundle.validate(cancel,False)
            elif item.get('path') or item.get('bundle'):
                self._local(bundle,item,cancel,progress)
            elif item.get('catalogued') and item.get('edition_id'):
                plan=resolve(item,self.fetcher,self.base,cancel,options.get('video',False))
                if plan['type']=='original':self._original(bundle,item,plan,cancel,progress)
                elif plan['type']=='video':self._video(bundle,item,plan,cancel,progress)
                else:self._package(bundle,item,plan['url'],cancel,progress,fallback=plan.get('fallback'))
            else:
                url=item.get('download_url') or item.get('package_url')
                require(url,'catalog.package_url');self._package(bundle,item,remote_url(url,self.base),cancel,progress)
            resources=getattr(self,'catalog_art',None)
            if resources:
                resources.import_bundle(bundle,cancel)
                if item.get('path') and os.path.basename(item['path'])!='bundle.json':resources.import_adjacent(item['path'],cancel)
            self._dependencies(bundle,cancel,progress)
            for choice in options.get('voices',[]):
                if not any(v['id']==choice['id'] and v['version']==choice['version'] for v in bundle.index['voices']):self._voice(bundle,choice,cancel,progress,full=mode=='save')
            if mode=='save':
                if resources:resources.export_bundle(bundle,cancel)
                self.complete(bundle,cancel,progress)
            else:
                bundle.index['complete']=bundle.index.get('source_type')!='original' and not bundle.index.get('video_remote') and all(v.get('package') for v in bundle.index['voices'])
                bundle.index['state']='ready' if bundle.index['complete'] else 'viewable';bundle.flush();bundle.validate(cancel,bundle.index['complete'])
            return bundle
        except TenyError as error:
            if mode=='save' and error.code!='job.cancelled' and error.code.startswith(('transport.','storage.')):
                bundle.keep()
            else:bundle.close()
            raise
        except BaseException:bundle.close();raise
    def _local(self,bundle,item,cancel,progress):
        receipt=item.get('bundle')
        portable=item.get('path') and os.path.basename(item['path'])=='bundle.json'
        if receipt or portable:
            previous=Bundle.portable(item['path'],self.cache,self.fetcher) if portable else self.reopen(receipt,cancel)
            require(previous.index['scope_id']==self.fetcher.scope,'storage.wrong_scope')
            try:
                if item.get('managed_voice_asset'):
                    source=previous.local(item['managed_voice_asset'],cancel);bundle.put('source.package',source,'source',cancel,progress);value=verify_package(source,bundle.index['namespace'],cancel)
                    require(value['kind'] in ('voice','film-voice'),'voice.wrong_package');bundle.index.update(source_type='package',source_name='source.package',metadata=value['metadata'],kind=value['kind'],content_key=value['content_key'],revision_key=value['revision_key'],source_digest=value['sha256'],packages=[dict(value,asset='source.package',role='source')]);bundle.flush();return
                # Copy already checked source/dependency bytes, without asking the origin.
                for name,asset in previous.index['assets'].items():
                    bundle.put(name,previous.local(name,cancel),asset['role'],cancel,progress)
                    if asset.get('extension'):bundle.index['assets'][name]['extension']=asset['extension']
                preserved={k:v for k,v in previous.index.items() if k not in ('bundle_id','root_id','relative','mode','options','budget','assets','state','complete','voices','archive_enabled')}
                bundle.index.update(preserved);bundle.index['voices']=[];bundle.flush();return
            finally:previous.close()
        path=item['path'];source=path;temporary=None
        if '://' in path:
            temporary=os.path.join(bundle.cache,'user-source');reader=open_vfs(path)
            try:
                with open(temporary,'wb') as output:
                    while True:
                        check_cancel(cancel);data=reader.read(128*1024)
                        if not data:break
                        output.write(data)
            finally:reader.close()
            source=temporary
        require(not path.lower().endswith('.pdf'),'format.pdf_not_supported')
        ext=os.path.splitext(path)[1].lower()
        from .formats import IMAGES
        if ext in IMAGES:
            name='source'+ext;bundle.put(name,source,'frame',cancel,progress)
            from .identity import key
            ident=text(item.get('id') or file_digest(source));ck=item.get('content_key') or key('ck1','import','film',ident);rk=key('rk1','import-revision',ck,file_digest(source))
            bundle.index.update(source_type='image',source_name=name,metadata={'id':ident,'title':item.get('title') or os.path.basename(path)},kind='film',content_key=ck,revision_key=rk,source_digest=file_digest(source));bundle.flush()
        else:
            bundle.put('source.package',source,'source',cancel,progress);value=verify_package(source,bundle.index['namespace'],cancel,item.get('import_id'))
            bundle.index.update(source_type='package',source_name='source.package',metadata=value['metadata'],kind=value['kind'],content_key=value['content_key'],revision_key=value['revision_key'],source_digest=file_digest(source),packages=[dict(value,asset='source.package',role='source')]);bundle.flush()
        if temporary and os.path.isfile(temporary):os.unlink(temporary)
    def _get(self,bundle,url,name,role,cancel=None,progress=None,size=None,headers=None,priority=None):
        if name in bundle.index['assets']:bundle.local(name,cancel);return name
        prior=sum(a['bytes'] for a in bundle.index['assets'].values())
        def received(done,total=None):
            if progress:progress(prior+done,prior+total if total is not None else None)
        result=self.fetcher.download(url,cancel,received,headers,priority=(2 if bundle.index['mode']=='save' else 0) if priority is None else priority,expected_size=size)
        try:
            asset=bundle.put(name,result['path'],role,cancel)
            if role=='frame':
                ext=self._image(result['path']);bundle.index['assets'][name]['extension']=ext;bundle.flush()
            return asset
        finally:self.fetcher.discard(result)
    def _package(self,bundle,item,url,cancel,progress,fallback=None,expected=None):
        size=fallback.get('size_bytes') if fallback else item.get('size_bytes')
        self._get(bundle,url,'source.package','source',cancel,progress,size)
        path=bundle.local('source.package',cancel);value=verify_package(path,bundle.index['namespace'],cancel);m=value['metadata']
        if item.get('edition_id'):
            require(m.get('edition_id')==item['edition_id'] and m.get('copy_key')==item['copy_key'],'format.wrong_copy')
            if fallback:require(m.get('revision')==fallback['revision'],'format.wrong_revision')
            base_expected=(item.get('playback') or {}).get('voice_base')
            if base_expected:require(binding(m.get('voice_base'))==binding(base_expected),'format.voice_base_mismatch')
        else:
            require(not item.get('catalogued') or 'id' in item and 'version' in item,'format.identity_missing')
            if 'id' in item:require(m.get('id')==item['id'],'format.wrong_revision')
            if 'version' in item:require(m.get('version')==item['version'],'format.wrong_revision')
            if item.get('script_revision'):require(m.get('script_revision')==item['script_revision'],'format.wrong_revision')
            if item.get('schema'):require(m.get('schema')==item['schema'],'format.unsupported_schema')
        if expected:require((value['content_key'],value['revision_key'])==expected,'format.wrong_revision')
        bundle.index.update(source_type='package',source_name='source.package',metadata=m,kind=value['kind'],content_key=value['content_key'],revision_key=value['revision_key'],source_digest=file_digest(path))
        bundle.index['packages']=[dict(value,asset='source.package',role='source')];bundle.flush()
    def _original(self,bundle,item,plan,cancel,progress):
        metadata={k:v for k,v in item.items() if k not in ('playback','path','managed_uri','bundle')}
        metadata.update(id=item.get('id') or item['copy_key'],voice_base=plan['voice_base'],revision=plan['revision'])
        bundle.index.update(source_type='original',original=plan,metadata=metadata,kind=item.get('kind','film'),content_key=plan['content_key'],revision_key=plan['revision_key'])
        bundle.flush()
        # Test only the current needed frame. A healthy source never fetches its CBZ reserve.
        position=min(max(0,int(bundle.index['options'].get('position',0))),len(plan['frames'])-1)
        self.frame(bundle,position,cancel,progress)
    def _video(self,bundle,item,plan,cancel,progress):
        from .video_sources import obtain_video,resolve_video
        remote=resolve_video(plan['url'],self.fetcher,cancel,progress) if bundle.index['mode']=='open' else None
        name=None if remote else obtain_video(bundle,plan['url'],self.fetcher,cancel,progress)
        metadata={k:v for k,v in item.items() if k not in ('playback','path','managed_uri')};metadata['id']=item.get('id') or item.get('copy_key')
        from .identity import archive_key,key
        ck=item.get('content_key') or archive_key(bundle.index['namespace'],'film',item['edition_id'],item['copy_key'])
        identity={'stream_source':plan['url']} if remote else sorted((v['sha256'],v['bytes']) for v in bundle.index['assets'].values() if v['role'] in ('video','video-asset'))
        digest=text(hashlib.sha256(json_bytes(identity)).hexdigest());rk=key('rk1','video-source',ck,digest)
        bundle.index.update(source_type='video',source_name=name,metadata=metadata,kind='video',content_key=ck,revision_key=rk,source_digest=digest,video_duration_ms=plan.get('duration_ms'));bundle.flush()
        if remote:bundle.index['video_remote']=remote;bundle.flush()
    def materialize_video(self,bundle,cancel=None,progress=None):
        remote=bundle.index.get('video_remote')
        if remote:
            from .video_sources import obtain_video
            name=obtain_video(bundle,remote['source_url'],self.fetcher,cancel,progress)
            with bundle.lock:
                bundle.index['source_name']=name;bundle.index.pop('video_remote',None);bundle.flush()
        return bundle.local(bundle.index['source_name'],cancel)
    def _locator(self,ident,version):
        local=next((i for i in self.bundled if i['id']==ident and i.get('version')==version),None)
        if local:return local
        remote=next((i for i in self.offered if i.get('catalog_dataset')=='bank' and i['id']==ident and i['version']==version),None)
        require(remote,'format.missing_dependency',figure_id=ident,version=version);return remote
    def _dependencies(self,bundle,cancel,progress):
        seen=set()
        def visit(metadata):
            for dep in metadata.get('bank',[]):
                pair=(dep['figure_id'],dep['version']);require(pair not in seen,'format.dependency_cycle')
                logical=pair[0]+'@'+pair[1]
                if logical in bundle.index['bank']:continue
                seen.add(pair);saved=bundle.index.setdefault('dependency_offers',{});item=saved.get(logical) or self._locator(*pair);saved[logical]=item;bundle.flush();name='bank/'+hashlib.sha256(json_bytes(pair)).hexdigest()+'.package'
                if item.get('bundle'):
                    owner=self.reopen(item['bundle'],cancel)
                    try:bundle.put(name,owner.local(owner.index['source_name'],cancel),'bank',cancel,progress)
                    finally:owner.close()
                elif item.get('path'):bundle.put(name,item['path'],'bank',cancel,progress)
                else:self._get(bundle,item['download_url'],name,'bank',cancel,progress,item.get('size_bytes'))
                data=verify_package(bundle.local(name,cancel),bundle.index['namespace'],cancel);m=data['metadata']
                require(data['kind']=='figure' and m['id']==pair[0] and m['version']==pair[1],'format.wrong_dependency')
                bundle.index['bank'][logical]=name;bundle.index['packages'].append(dict(data,asset=name,role='bank'));visit(m);seen.remove(pair)
        visit(bundle.index['metadata']);bundle.flush()
        # Validate lesson references against the exact declared figure editions.
        if bundle.index.get('source_type')=='package':
            p=Package(bundle.local(bundle.index['source_name'],cancel),namespace=bundle.index['namespace'])
            try:
                figures={d['metadata']['id']:d['metadata'] for d in bundle.index['packages'][1:] if d['kind']=='figure'}
                for step in p.optional_json('lesson').get('steps',[]):
                    if not step.get('figure_id'):continue
                    figure=figures.get(step['figure_id']);require(figure,'format.missing_dependency')
                    require(set(step.get('pose_ids',[]))<=set(v['id'] for v in figure['poses']),'format.pose_missing')
            finally:p.close()
    def _voice(self,bundle,choice,cancel,progress,full=False):
        base=bundle.index['metadata'].get('voice_base')
        if base:base=binding(base)
        else:base={'package_id':bundle.index['metadata']['id'],'script_revision':bundle.index['metadata'].get('script_revision'),'language':choice.get('base',{}).get('language',bundle.index['metadata'].get('language','ru'))}
        require(choice.get('base')==base,'voice.base_mismatch')
        selected=dict(choice);selected['track_id']=choice.get('track_id') or choice.get('default_track') or (choice.get('tracks') or [{}])[0].get('id')
        selected['key']=hashlib.sha256(json_bytes([choice['id'],choice['version'],selected['track_id']])).hexdigest()
        bundle.index['voices'].append(selected);bundle.flush()
        if full or not base.get('edition_id'):self._voice_package(bundle,selected,cancel,progress)
    def _voice_package(self,bundle,voice,cancel,progress,background=False):
        if voice.get('package'):return
        name='voices/'+voice['key']+'/source.package'
        if voice.get('bundle'):
            previous=self.reopen(voice['bundle'],cancel)
            try:bundle.put(name,previous.local(voice.get('managed_voice_asset') or previous.index['source_name'],cancel),'voice',cancel,progress)
            finally:previous.close()
        elif voice.get('path'):bundle.put(name,voice['path'],'voice',cancel,progress)
        else:self._get(bundle,voice['download_url'],name,'voice',cancel,progress,voice.get('size_bytes'),priority=2 if background else None)
        path=bundle.local(name,cancel);data=verify_package(path,bundle.index['namespace'],cancel);m=data['metadata']
        require(m.get('schema') in VOICE_SCHEMAS and m['id']==voice['id'] and m['version']==voice['version'] and m.get('base')==voice['base'],'voice.base_mismatch')
        p=Package(path,namespace=bundle.index['namespace'])
        try:
            if 'edition_id' in voice['base']:
                track,frames=film_track(p,voice['track_id']);recorded=any(f.get('audio') for f in frames);missing=any(not f.get('silent') and not f.get('audio') for f in frames)
                voice['mode']='mixed' if recorded and missing else 'recorded' if recorded else 'text'
                for entry in voice.get('tracks',[]):
                    if entry.get('id')==track['id']:entry['mode']=voice['mode']
            else:
                a=p.optional_json('audio');require(a.get('voices'),'voice.empty')
                resources={r['id'] for r in a.get('resources',[])}
                for v in a['voices']:
                    for cue in v.get('cues',[]):
                        if cue.get('kind')!='tts':require(cue.get('resource_id') in resources,'voice.clip_missing')
        finally:p.close()
        voice.update(package=name,metadata=m);bundle.index['packages'].append(dict(data,asset=name,role='voice'));bundle.flush()
    def frame(self,bundle,position,cancel=None,progress=None):
        if bundle.index.get('source_type')=='package':return self._package_frame(bundle,position,cancel)
        plan=bundle.index['original'];require(0<=position<len(plan['frames']),'playback.position');name='frames/%06d'%position
        if name in bundle.index['assets']:return bundle.local(name,cancel)
        try:
            self._get(bundle,plan['frames'][position],name,'frame',cancel,progress,headers={'Referer':plan.get('referer') or self.base})
            self._image(bundle.local(name,cancel));return bundle.local(name,cancel)
        except TenyError as error:
            if not (error.code.startswith('transport.') or error.code=='format.invalid_image') or not plan.get('fallback'):raise
            fallback=plan['fallback'];item=dict(bundle.index['request'])
            try:self._package(bundle,item,fallback['url'],cancel,progress,fallback,(plan['content_key'],plan['revision_key']))
            except TenyError:
                # A failed reserve never replaces the verified original or its cached frames.
                with bundle.lock:
                    if bundle.index.get('source_type')!='package' and 'source.package' in bundle.index['assets']:
                        bundle.root.remove_file(bundle._asset('source.package'));bundle.index['assets'].pop('source.package');bundle.flush()
                raise
            return self._package_frame(bundle,position,cancel)
    def _package_frame(self,bundle,position,cancel):
        p=Package(bundle.local(bundle.index['source_name'],cancel),namespace=bundle.index['namespace'])
        try:
            require(p.kind in ('film','slides') and 0<=position<len(p.metadata['frames']),'playback.position');name=p.metadata['frames'][position]
            target=os.path.join(bundle.cache,'frames-from-package','%06d'%position+os.path.splitext(name)[1].lower())
            if not os.path.isfile(target):atomic_write(target,p.read(name))
            self._image(target);return target
        finally:p.close()
    @staticmethod
    def _image(path):
        with open(path,'rb') as stream:head=stream.read(16)
        for magic,ext in ((b'\xff\xd8','.jpg'),(b'\x89PNG\r\n\x1a\n','.png'),(b'GIF87a','.gif'),(b'GIF89a','.gif'),(b'BM','.bmp'),(b'II*\0','.tif'),(b'MM\0*','.tif')):
            if head.startswith(magic):return ext
        if head[:4]==b'RIFF' and head[8:12]==b'WEBP':return '.webp'
        raise TenyError('format.invalid_image')
    def archive_clip(self,bundle,position,cancel=None,progress=None,complete=False):
        if bundle.index.get('source_type')=='original' and (complete or bundle.index.get('archive_enabled')):
            return self.archive_downloads(bundle).clip(position,cancel,progress)
        return self._archive_clip(bundle,position,cancel,progress,complete)
    def archive_downloads(self,bundle):
        with bundle.lock:
            if not hasattr(bundle,'archive_downloads'):
                from .archive_audio import ArchiveAudio
                bundle.archive_downloads=ArchiveAudio(self,bundle)
            return bundle.archive_downloads
    def _archive_clip(self,bundle,position,cancel=None,progress=None,complete=False,background=False):
        if bundle.index.get('source_type')=='package' and (complete or bundle.index.get('archive_enabled')):
            sounds=bundle.index['metadata'].get('archive_audio') or []
            if position<len(sounds) and sounds[position]:
                target=os.path.join(bundle.cache,'embedded-archive',sounds[position])
                if not os.path.isfile(target):
                    p=Package(bundle.local(bundle.index['source_name'],cancel),namespace=bundle.index['namespace'])
                    try:atomic_write(target,p.read(sounds[position]))
                    finally:p.close()
                return target
        original=bundle.index.get('original') or {};sounds=original.get('archive_audio') or []
        if not complete and not bundle.index.get('archive_enabled') or position>=len(sounds) or not sounds[position]:return None
        name='archive/%06d.mp3'%position
        with bundle.asset_lock(name):
            if name not in bundle.index['assets']:self._get(bundle,sounds[position],name,'archive-audio',cancel,progress,headers={'Referer':original.get('referer') or self.base},priority=2 if background else None)
            return bundle.local(name,cancel)
    def complete(self,bundle,cancel=None,progress=None):
        if bundle.index.get('video_remote'):self.materialize_video(bundle,cancel,progress)
        original=bundle.index.get('original')
        if original and bundle.index['source_type']=='original':
            for i in range(len(original['frames'])):
                self.frame(bundle,i,cancel,progress)
                if bundle.index['source_type']=='package':break
        if original:
            for i in range(len(original.get('frames',[]))):self.archive_clip(bundle,i,cancel,progress,complete=True)
        for voice in bundle.index['voices']:self._voice_package(bundle,voice,cancel,progress)
        # This path intentionally does not consult any remote source during validation.
        bundle.index.update(complete=True,state='ready',dependency_profile='all-declared-audio-1');bundle.flush();bundle.validate(cancel,True)
        if progress:
            total=sum(a['bytes'] for a in bundle.index['assets'].values());progress(total,total)
        return bundle
    def reopen(self,receipt,cancel=None):
        lease=Bundle.load(receipt['uri'],receipt['root_id'],receipt['relative'],self.cache,self.fetcher)
        require(lease.index['scope_id']==self.fetcher.scope,'storage.wrong_scope');lease.kept=True
        if lease.index.get('complete') and not lease.index.get('dependency_profile') and lease.missing_archive_audio():
            # Old versions could omit muted archive recordings. Keep valid
            # pictures usable; do not describe the incomplete copy as offline-ready.
            lease.index.update(complete=False,state='viewable')
        lease.validate(cancel,lease.index.get('complete',False));return lease
