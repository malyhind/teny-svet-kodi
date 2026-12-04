from __future__ import absolute_import,division,unicode_literals
import hashlib
import json
import os
import threading
import uuid
from .compat import makedirs,json_bytes,atomic_write
from .formats import Package,IMAGES
from .image import Image
from .scene import Renderer,Light
from .audio import Pcm,AudioPlan
from .errors import TenyError,require
from .storage import file_digest
from .media_formats import MediaFormats

class Prepared(object):
    def __init__(self,path,cache_root,bank=None,media_formats=None,language='ru',cancel=None,progress=None,import_id=None,namespace='teny'):
        self.package=None;self.figures={};self.text={};self.lesson={};self.score={};self.lesson_view={};self.score_view={};self.typography={};self.fontbook=None;self.has_text=False;self.subtitle_windows=None
        self.namespace=namespace
        try:self._initialize(path,cache_root,bank,media_formats,language,cancel,progress,import_id)
        finally:
            # Installed package files must not remain open across a Kodi module update.
            if self.package:self.package.close()

    def _initialize(self,path,cache_root,bank=None,media_formats=None,language='ru',cancel=None,progress=None,import_id=None):
        self.path,self.formats,self.language=path,media_formats or MediaFormats(),language
        self.cancel,self.progress=cancel,progress
        self.lock=threading.RLock();self.images={};self.pcms={};self.figures={};self.bank=bank or {}
        self.scene,self.renderer,self.package,self.audio,self.metadata=None,None,None,{},{}
        self.kind='film'
        self.source_digest=file_digest(path)
        extension=os.path.splitext(path)[1].lower()
        if extension in IMAGES:
            self.metadata={'id':import_id or self.source_digest,'title':os.path.basename(path)}
            target=os.path.join(cache_root,'images',self.source_digest+extension)
            if not os.path.isfile(target):
                with open(path,'rb') as stream:atomic_write(target,stream.read())
                require(file_digest(target)==self.source_digest,'storage.source_changed')
            self.units=[{'id':'1','path':target,'duration_ms':8000,'action_ms':8000}];self.original_units=self.units;self.root=os.path.dirname(target)
            return
        require(extension!='.pdf','format.pdf_not_supported')
        package=Package(path,namespace=self.namespace,import_id=import_id);self.package=package;self.kind=package.kind;self.metadata=package.metadata
        self.root=os.path.join(cache_root,'packages',package.content_key.split(':')[-1],package.revision_key.split(':')[-1])
        marker=os.path.join(self.root,'prepared.json')
        if os.path.isfile(marker):
            with open(marker,'rb') as stream:saved=json.loads(stream.read().decode('utf8'))
            require(saved.get('sha256')==self.source_digest,'format.immutable_release_conflict')
        if not os.path.isfile(marker):
            temporary=self.root+'.'+uuid.uuid4().hex+'.pending'
            try:
                package.extract(temporary,cancel=cancel,progress=progress)
                atomic_write(os.path.join(temporary,'prepared.json'),json_bytes({'content_key':package.content_key,'revision_key':package.revision_key,'sha256':self.source_digest}))
                makedirs(os.path.dirname(self.root));os.rename(temporary,self.root)
            finally:
                if os.path.isdir(temporary):
                    import shutil;shutil.rmtree(temporary)
        self.text=package.optional_json('text');self.typography=package.optional_json('typography')
        self.lesson=package.optional_json('lesson');self.score=package.optional_json('score')
        self.original_units=package.units(self.metadata.get('language','ru'))
        self.text_language(language)
        if self.kind=='hands' and self.metadata.get('kind')=='lesson':self.kind='lesson'
        if self.kind=='figure':self.kind='figure'
        self.audio=package.optional_json('audio')
        if self.metadata.get('archive_audio'):
            resources=[];cues=[]
            for i,path in enumerate(self.metadata['archive_audio']):
                if not path:continue
                ident='archive:'+str(i);resources.append({'id':ident,'kind':'file','path':path})
                cues.append({'id':ident,'episode_id':self.units[i]['id'],'resource_id':ident,'at_ms':0,'required':True})
            self.audio=dict(self.audio,resources=list(self.audio.get('resources',[]))+resources,voices=list(self.audio.get('voices',[]))+[{'id':'archive','language':self.metadata.get('language','ru'),'cues':cues}])
        if self.metadata.get('scene'):
            self.scene=package.optional_json('scene')
            self.renderer=Renderer(self.scene,self.load_image,self.pose_image)
        for dependency in self.metadata.get('bank',[]):
            identity=(dependency['figure_id'],dependency['version'])
            require(identity in self.bank,'format.missing_dependency',figure_id=identity[0],version=identity[1])
            self.figures[identity[0]]=Prepared(self.bank[identity],cache_root,bank,self.formats,language,cancel,progress,namespace=self.namespace)

    def load_image(self,name):
        path=os.path.join(self.root,*name.split('/'))
        if path not in self.images:
            with open(path,'rb') as stream:data=stream.read()
            require(data.startswith(b'\x89PNG'),'format.scene_requires_png')
            self.images[path]=Image.png(data)
        return self.images[path]

    def pose_image(self,figure_id,pose_id,view):
        figure=self.figures[figure_id]
        pose=next((p for p in figure.metadata['poses'] if p['id']==pose_id),None)
        require(pose,'format.pose_missing',figure_id=figure_id,pose_id=pose_id)
        image=figure.load_image(pose['hands' if view=='hands' else 'shadow'])
        return image,image

    @property
    def animated(self):return self.renderer is not None

    def render(self,index,time_ms,target,light=None,view='shadow',cancel=None):
        with self.lock:
            unit=self.units[index]
            if self.renderer:
                image=self.renderer.render(unit,time_ms,640,360,light or Light(),view,cancel)
                if image is None:return None
                image.save(target);return target
            if self.kind=='figure':return os.path.join(self.root,unit['hands' if view=='hands' else 'shadow'])
            if self.kind=='lesson':
                if unit.get('figure_id'):
                    figure=self.figures[unit['figure_id']];pose=next(p for p in figure.metadata['poses'] if p['id']==unit['pose_ids'][0])
                    return os.path.join(figure.root,pose['hands' if view=='hands' else 'shadow'])
                if unit.get('diagram'):return os.path.join(self.root,unit['diagram'])
                Image.solid(32,18,(255,255,255,255)).save(target);return target
            path=unit.get('path') or unit.get('file') or unit.get('image')
            require(path,'format.frame_path')
            return path if os.path.isabs(path) else os.path.join(self.root,path)

    def load_pcm(self,resource,seen=None):
        path=os.path.join(self.root,resource['path'])
        cache_key=(path,resource.get('kind'),resource.get('bank_path'),resource.get('duration_ms'))
        if cache_key not in self.pcms:
            seen=set(seen or ());require(resource['id'] not in seen,'audio.fallback_cycle');seen.add(resource['id'])
            try:pcm=self.formats.pcm(path,resource,self.root,self.cancel,self.progress,cache=os.path.join(self.root,'audio-pcm'))
            except TenyError as error:
                fallback=resource.get('fallback_resource_id')
                if not fallback or error.code not in ('audio.pcm_source_unavailable','audio.decoder_unavailable','audio.tracker_platform'):raise
                alternate=next((r for r in self.audio.get('resources',[]) if r['id']==fallback),None)
                require(alternate,'audio.fallback_missing');pcm=self.load_pcm(alternate,seen)
            self.pcms[cache_key]=pcm
        return self.pcms[cache_key]

    def audio_plan(self,index,skip=False,voice_language=None,voice_id=None,cancel=None,progress=None,scope_times=None,allow_native=False,music_override=False,allow_native_music=False):
        with self.lock:
            for pcm in self.pcms.values():
                if hasattr(pcm,'close'):pcm.close()
            previous=self.cancel,self.progress;self.cancel,self.progress=cancel or self.cancel,progress or self.progress
            try:
                audio=dict(self.audio)
                if getattr(self,'voice_source','package')=='off':audio['voices']=[]
                if music_override:audio['music']=[]
                native=AudioPlan.native_voice(audio,self.units[index],lambda r:os.path.join(self.root,r['path']),voice_id,voice_language or self.metadata.get('language','ru'),skip,duration=lambda path:self.formats.duration_ms(path,self.cancel)) if allow_native else None
                if native:return native
                if allow_native_music:
                    native=AudioPlan.native_music(audio,self.units[index],lambda r:os.path.join(self.root,r['path']),duration=lambda path:self.formats.duration_ms(path,self.cancel),scope_times=scope_times,voice_id=voice_id,voice_language=voice_language or self.metadata.get('language','ru'),skip_voice=skip)
                    if native:return native
                return AudioPlan.for_unit(audio,self.units[index],self.load_pcm,voice_id,voice_language or self.metadata.get('language','ru'),skip_voice=skip,scope_times=scope_times)
            finally:self.cancel,self.progress=previous

    def caption(self,index):
        unit=self.units[index]
        if self.kind=='lesson':return '\n\n'.join(unit.get(k,'') for k in ('title','instruction','success','correction') if unit.get(k))
        if self.kind=='figure':return '\n\n'.join(unit.get(k,'') for k in ('grip','orientation') if unit.get(k))
        return '\n\n'.join(b['text'] for b in unit.get('text_blocks',[]))

    def text_language(self,language):
        import copy
        from .text import locale_key,localize_units
        from .content_language import select_language,localize,figure_poses
        author=self.metadata.get('language','ru')
        self.language=select_language(self.text_languages(),language,author) if self.metadata.get('schema') in ('teny-hands-2','teny-hands-figure-1') else locale_key(self.text,language,author)
        self.lesson_view=localize(self.lesson,'lesson',self.language,author)
        self.score_view=localize(self.score,'score',self.language,author)
        if self.kind=='figure':
            translated=[dict(row,duration_ms=0,action_ms=0) for row in figure_poses(self.metadata,language)]
        elif self.metadata.get('schema')=='teny-hands-2' and self.metadata.get('kind')=='lesson':
            translated=[dict(row,duration_ms=0,action_ms=0) for row in self.lesson_view.get('steps',[])]
        else:translated=localize_units(self.original_units,self.text,self.language,author)
        current=getattr(self,'units',None)
        if current:
            require([row['id'] for row in current]==[row['id'] for row in translated],'format.invalid_locales')
            result=[]
            for existing,localized in zip(current,translated):
                row=dict(existing)
                for field in ('text_blocks','title','instruction','success','correction','grip','orientation'):
                    if field in localized:row[field]=copy.deepcopy(localized[field])
                    else:row.pop(field,None)
                result.append(row)
            self.units=result
        else:self.units=translated
        for figure in self.figures.values():figure.text_language(language)
        if self.metadata.get('kind')=='lesson':
            self.has_text=any(row.get(field,'').strip() for row in self.units for field in ('title','instruction','success','correction'))
        elif self.kind=='figure':self.has_text=any(row.get(field,'').strip() for row in self.units for field in ('grip','orientation'))
        else:self.has_text=any(block.get('text','').strip() for row in self.units for block in row.get('text_blocks',[]))
        self.subtitle_windows=None
        if self.metadata.get('schema')=='teny-hands-2' and self.metadata.get('kind')=='show':
            tracks=self.metadata.get('captions',[]);selected=select_language([track['language'] for track in tracks],self.language,author)
            track=next((track for track in tracks if track['language'].lower()==selected.lower() and selected.lower().split('-')[0]==self.language.lower().split('-')[0]),None)
            if track:
                from .text import vtt_cues,project_captions
                with open(os.path.join(self.root,*track['path'].split('/')),'rb') as stream:cues=vtt_cues(stream.read().decode('utf8'),sum(unit['duration_ms'] for unit in self.units))
                self.subtitle_windows=project_captions(cues,self.units);self.has_text=self.has_text or any(cue['text'].strip() for cue in cues)
        return self.units

    def nominal_subtitles(self,index):return None if self.subtitle_windows is None else self.subtitle_windows.get(self.units[index]['id'],[])

    def text_languages(self):
        from .content_language import languages
        values=languages(self.metadata.get('language','ru'),self.text,self.lesson,self.score)
        if self.kind=='figure':
            values=languages(self.metadata.get('language','ru'),self.metadata)
            for tag in self.metadata.get('titles',{}):
                if tag.lower() not in set(value.lower() for value in values):values.append(tag)
        values+=[track['language'] for track in self.metadata.get('captions',[]) if track['language'].lower() not in set(value.lower() for value in values)]
        return sorted(values,key=lambda value:value.lower())

    def text_paragraphs(self,score=False):
        from .content_language import document_paragraphs
        from .text import locale
        if score:return document_paragraphs(self.score_view,'score')
        if self.kind=='lesson':return document_paragraphs(self.lesson_view,'lesson')
        return locale(self.text,self.language,self.metadata.get('language','ru')).get('paragraphs',[]) or [{'id':str(index),'text':self.caption(index)} for index in range(len(self.units)) if self.caption(index)]

    def prepare_text(self,windows,options,cache,cancel=None,role='subtitle',width=1640,height=145):
        if not windows:return []
        from .text_layout import FontBook,TextLayoutPort
        with self.lock:
            if self.fontbook is None:
                self.fontbook=FontBook(self.root,self.typography);self.fontbook.source_key=self.source_digest
            book=self.fontbook
        port=TextLayoutPort(book,language=options.get('language',self.language),size=options.get('size',32),font=options.get('font','package'),initials=options.get('initials',True),appearance=options.get('appearance','dark'))
        return port.materialize(windows,cache,width,height,cancel,role)

    def close(self):
        for pcm in self.pcms.values():
            if hasattr(pcm,'close'):pcm.close()
        if self.package:self.package.close()
        if self.fontbook:self.fontbook.close();self.fontbook=None
        for figure in self.figures.values():figure.close()
