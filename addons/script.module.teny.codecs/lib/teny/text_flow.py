"""Actor-owned typography settings and cancellable text-only preparation."""
from __future__ import absolute_import,division,unicode_literals
import copy,hashlib,os,uuid
from .compat import json_bytes
from .errors import require
from .text import nominal_windows,voice_windows,locale

TEXT_KEYS=('text_enabled','text_size','text_font','text_initials','text_language')

def validate(key,value,reset=False):
    if value is None and reset:return
    if key in ('text_enabled','text_initials'):require(isinstance(value,bool),'text.invalid_enabled')
    elif key=='text_size':
        from .text_layout import SIZES
        require(value in SIZES and not isinstance(value,bool),'text.invalid_size')
    elif key=='text_font':require(value in ('package','standard'),'text.invalid_font')
    elif key=='text_language':require(isinstance(value,type('')) and bool(value),'text.invalid_language')

def windows_for(context,index,plan):
    unit=context.units[index];blocks=unit.get('text_blocks',[])
    if blocks:
        cues=getattr(plan,'voice_windows',[]);language=getattr(plan,'voice_language',None)
        coverage=[bid for cue in cues if cue.get('required',True) for bid in cue.get('block_ids',[])]
        if context.language==language and coverage==[b['id'] for b in blocks]:return voice_windows(blocks,cues,context.language,language)
    tracks=getattr(context,'metadata',{}).get('subtitle_tracks') or context.text.get('subtitle_tracks',[])
    track=next((value for value in tracks if value.get('language','').lower()==context.language.lower() and value.get('episode_id')==unit['id']),None)
    if track:
        from .text import parse_vtt
        with open(os.path.join(context.root,*track['path'].split('/')),'rb') as stream:return parse_vtt(stream.read().decode('utf8'),blocks,unit['duration_ms'])
    captions=context.nominal_subtitles(index) if hasattr(context,'nominal_subtitles') else None
    if captions is not None:return copy.deepcopy(captions)
    if blocks:return nominal_windows(blocks)
    value=context.caption(index)
    return [{'id':unit['id']+':text','text':value,'start_ms':0,'end_ms':unit.get('duration_ms') or 1,
             'manual_reading':context.kind in ('figure','lesson') and not unit.get('duration_ms')}] if value else []

class TextFlow(object):
    def selected_text_language(self,content=None):
        value=self.prefs.get('text_language',content)
        if value!='auto':return value
        from .localization import Localizer
        host=getattr(self.media,'xbmc',None);system=host.getLanguage(host.ISO_639_1,True) if host else 'ru'
        return Localizer(self.prefs.get('ui_language'),system=system).language
    def refresh_text_language(self):
        if not self.prepared or not self.session:return
        units=self.prepared.text_language(self.selected_text_language(self.session.content_key))
        for current,localized in zip(self.session.units,units):
            for name in ('text_blocks','title','instruction','success','correction','grip','orientation'):
                if name in localized:current[name]=copy.deepcopy(localized[name])
    def text_options(self):
        from .localization import theme
        content=self.session.content_key if self.session else None
        values={key:self.prefs.get(key,content) for key in TEXT_KEYS}
        return dict(values,language=self.prepared.language if self.prepared else values['text_language'],size=values['text_size'],font=values['text_font'],initials=values['text_initials'],appearance=theme(self.prefs.get('theme')))
    def text_cache(self):
        ident=hashlib.sha256(json_bytes([self.session.content_key,self.session.revision_key])).hexdigest()
        return os.path.join(self.profile,'cache','text-layout',ident)
    def text_state(self,result):
        result['text_preferences']=self.text_options()
        result['text_preparing']=bool(getattr(self,'text_pending',None))
        if not self.session or not self.session.text_enabled or not self.session.text_pages or not result.get('caption'):return
        cue=self.session.text_pages[min(self.session.text_page,len(self.session.text_pages)-1)]
        layout=getattr(self,'caption_layouts',{}).get(cue['id'])
        if not layout or layout.get('source_text')!=cue['text'] or not layout['pages']:return
        pages=layout['pages']
        if self.session.caption_manual:
            wanted=self.session.caption_visual_page;wanted=len(pages)-1 if wanted<0 else min(wanted,len(pages)-1)
        elif cue.get('manual_reading'):wanted=0
        else:wanted=max([i for i,page in enumerate(pages) if page['start_ms']<=self.session.time_ms] or [0])
        page=pages[wanted];self.session.caption_source=page['start']
        result['caption_layout']=dict(page,key=layout['key'],page=wanted,page_count=len(pages))
        result['caption_state']['source_offset']=page['start']
    def queue_text(self,anchor=None):
        if not self.session or not self.prepared or not self.plan or self.session.phase=='closed':return
        for ident,job in list(self.jobs.items()):
            if job['kind']=='text' and job['state']=='running':self.workers.cancel(ident)
        context=self.prepared;options=self.text_options();windows=copy.deepcopy(windows_for(context,self.session.index,self.plan))
        self.session.text_pages=windows
        token=uuid.uuid4().hex;self.text_pending=token;session=self.session.session_id;cache=self.text_cache()
        def operation(cancel,progress):
            layouts=context.prepare_text(windows,options,cache,cancel) if options['text_enabled'] else []
            return {'session_id':session,'token':token,'layouts':layouts,'anchor':anchor}
        self.submit('text',operation,self.session.generation)
    def accept_text(self,value):
        if not self.session or value['session_id']!=self.session.session_id or value['token']!=getattr(self,'text_pending',None):return
        self.text_pending=None;self.caption_layouts={row['id']:row for row in value['layouts']}
        anchor=value.get('anchor')
        if anchor and self.session.caption_manual and self.session.text_pages:
            cue=self.session.text_pages[min(self.session.text_page,len(self.session.text_pages)-1)];layout=self.caption_layouts.get(cue['id'],{})
            pages=layout.get('pages',[])
            if pages:self.session.caption_visual_page=max([i for i,page in enumerate(pages) if page['start']<=anchor.get('source_offset',0)] or [0])
    def change_text(self,key=None,value=None,reset=False):
        require(self.session,'playback.no_session');anchor=self.snapshot().get('caption_state',{})
        if reset:
            for name in TEXT_KEYS:self.prefs.set(name,None,self.session.content_key)
        else:validate(key,value);self.prefs.set(key,value,self.session.content_key)
        if self.prepared and (reset or key=='text_language'):
            self.refresh_text_language()
            if key=='text_language':self.session.caption_manual=False;self.session.text_page=0
        self.session.dispatch('text_enabled',enabled=self.prefs.get('text_enabled',self.session.content_key))
        self.process_events();self.queue_text(anchor);return self.snapshot()
    def text_document(self):
        require(self.prepared and self.session,'playback.no_session')
        context=self.prepared;options=self.text_options();paragraphs=context.text_paragraphs()
        windows=[dict(p,paragraph_id=p.get('id',str(i)),id=p.get('id',str(i)),start=0,start_ms=i,end_ms=i+1) for i,p in enumerate(paragraphs)]
        cache=self.text_cache();session=self.session.session_id
        def operation(cancel,progress):
            return {'session_id':session,'layouts':context.prepare_text(windows,options,cache,cancel,role='full_text',width=1640,height=810)}
        ident=self.submit('text.document',operation,self.session.generation)
        return {'job_id':ident,'session_id':session}
