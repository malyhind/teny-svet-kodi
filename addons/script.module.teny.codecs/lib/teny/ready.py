"""Playback preparation over a managed bundle, including lazy original frames."""
from __future__ import absolute_import,division,unicode_literals
import os,threading
from .engine import Prepared
from .audio import AudioPlan
from .image import Image
from .voice_assets import VoiceAssets
from .errors import require

class Ready(object):
    def __init__(self,bundle,acquirer,formats,language='ru',cancel=None,progress=None):
        self.bundle,self.acquirer,self.formats=bundle,acquirer,formats;self.language=language;self.base=None;self.lock=bundle.lock;self.pcms={}
        self.metadata=bundle.index['metadata'];self.kind=bundle.index['kind'];self.path=bundle.root.path(bundle.relative+'/bundle.json');self.source_digest=bundle.index.get('source_digest','')
        self.package=None;self.figures={};self.audio={};self.text={};self.scene=None;self.root=bundle.cache
        if bundle.index['source_type'] in ('package','image'):
            bank={}
            for value in bundle.index['packages'][1:]:
                if value['kind']=='figure':bank[(value['metadata']['id'],value['metadata']['version'])]=bundle.local(value['asset'],cancel)
            self.base=Prepared(bundle.local(bundle.index['source_name'],cancel),os.path.join(acquirer.profile,'cache','prepared'),bank,formats,language,cancel,progress,namespace=bundle.index['namespace'])
            for name in ('metadata','kind','root','package','figures','audio','text','scene','units','language'):setattr(self,name,getattr(self.base,name))
        elif bundle.index['source_type']=='original':
            self.units=[{'id':str(i+1),'duration_ms':8000,'action_ms':8000} for i in range(len(bundle.index['original']['frames']))]
        else:
            self.kind='video';duration=bundle.index.get('video_duration_ms')
            self.units=[{'id':'1','duration_ms':duration,'action_ms':duration or 0}]
            self.video_remote=bundle.index.get('video_remote')
            self.video_path=None if self.video_remote else bundle.local(bundle.index['source_name'],cancel)
            self.video_files={os.path.basename(name):bundle.local(name,cancel) for name in bundle.index['assets'] if name.startswith('video/')}
        self.voices=VoiceAssets(bundle,acquirer)
    @property
    def animated(self):return bool(self.base and self.base.animated)
    @property
    def has_text(self):return bool(self.base and self.base.has_text or getattr(getattr(self,'voices',None),'texts',{}))

    def local_video(self,cancel=None,progress=None):
        self.video_path=self.acquirer.materialize_video(self.bundle,cancel,progress);self.video_remote=None
        self.video_files={os.path.basename(name):self.bundle.local(name,cancel) for name in self.bundle.index['assets'] if name.startswith('video/')}
        return self.video_path

    def render(self,index,time_ms,target,light=None,view='shadow',cancel=None):
        if self.base:return self.base.render(index,time_ms,target,light,view,cancel)
        if self.kind=='video':
            Image.solid(1,1,(0,0,0,0)).save(target);return target
        return self.acquirer.frame(self.bundle,index,cancel)
    def audio_plan(self,index,skip=False,voice_language=None,voice_id=None,cancel=None,progress=None,scope_times=None,allow_native=False,music_override=False,allow_native_music=False):
        audio=dict(self.audio);extra,paths,selected=self.voices.for_unit(self.units[index],index,cancel,progress)
        if music_override:audio['music']=[]
        audio['resources']=list(audio.get('resources',[]))+extra['resources']
        if self.bundle.index['options'].get('voice_source')=='off':audio['voices']=[]
        elif extra['voices']:audio['voices']=extra['voices']
        if allow_native and self.kind!='video':
            native=AudioPlan.native_voice(audio,self.units[index],lambda r:paths.get(r['id']) or os.path.join(self.base.root,r['path']),selected or voice_id,voice_language or self.metadata.get('language','ru'),skip,duration=lambda path:self.formats.duration_ms(path,cancel))
            if native:return native
        if allow_native_music and self.kind!='video':
            native=AudioPlan.native_music(audio,self.units[index],lambda r:paths.get(r['id']) or os.path.join(self.base.root,r['path']),duration=lambda path:self.formats.duration_ms(path,cancel),scope_times=scope_times,voice_id=selected or voice_id,voice_language=voice_language or self.metadata.get('language','ru'),skip_voice=skip)
            if native:return native
        def load(resource):
            path=paths.get(resource['id'])
            if path:
                cache_key=(path,resource.get('bank_path'),resource.get('duration_ms'))
                if cache_key not in self.pcms:self.pcms[cache_key]=self.formats.pcm(path,resource,self.root,cancel,progress,cache=os.path.join(self.bundle.cache,'audio-pcm'))
                return self.pcms[cache_key]
            require(self.base,'audio.resource_missing');self.base.cancel,self.base.progress=cancel,progress
            return self.base.load_pcm(resource)
        return AudioPlan.for_unit(audio,self.units[index],load,selected or voice_id,voice_language or self.metadata.get('language','ru'),skip_voice=skip,scope_times=scope_times)
    def caption(self,index):
        return self.voices.texts.get(index) or (self.base.caption(index) if self.base else '')
    def text_language(self,language):
        if self.base:
            self.units=self.base.text_language(language);self.language=self.base.language
        return self.units
    def text_languages(self):return self.base.text_languages() if self.base else []
    def nominal_subtitles(self,index):return self.base.nominal_subtitles(index) if self.base else None
    def text_paragraphs(self,score=False):
        if self.base:return self.base.text_paragraphs(score)
        return [] if score else [{'id':str(index),'text':self.caption(index)} for index in range(len(self.units)) if self.caption(index)]
    def prepare_text(self,windows,options,cache,cancel=None,role='subtitle',width=1640,height=145):
        if self.base:return self.base.prepare_text(windows,options,cache,cancel,role,width,height)
        if not windows:return []
        from .text_layout import FontBook,TextLayoutPort
        book=FontBook(self.root)
        try:return TextLayoutPort(book,language=options.get('language',self.language),size=options.get('size',32),font=options.get('font','package'),initials=options.get('initials',True),appearance=options.get('appearance','dark')).materialize(windows,cache,width,height,cancel,role)
        finally:book.close()
    def close(self):
        for pcm in self.pcms.values():
            if hasattr(pcm,'close'):pcm.close()
        if self.base:self.base.close()
        self.bundle.close()
