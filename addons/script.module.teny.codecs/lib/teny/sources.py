"""Original galleries and exact, declared package fallbacks; no PDF renderer."""
from __future__ import absolute_import,division,unicode_literals
import hashlib,json,os,re
try:
    from html.parser import HTMLParser
except ImportError:
    from HTMLParser import HTMLParser
from .compat import json_bytes,text,text_type,binary_type,integer_types,urljoin,urlsplit,unquote
from .errors import require,TenyError
from .identity import archive_key,archive_revision

VIDEO_EXTENSIONS=('.mp4','.mkv','.webm','.mov','.m4v','.avi','.mpg','.mpeg','.ts','.m2ts','.ogv')
IMAGE_EXTENSIONS=('.png','.jpg','.jpeg','.webp','.gif','.bmp','.tif','.tiff')

def positive_integer(value):
    return isinstance(value,integer_types) and not isinstance(value,bool) and value>0

def remote_url(value,base=None):
    require(isinstance(value,(text_type,binary_type)) and value,'source.invalid_url')
    try:
        value=text(value)
        if isinstance(base,binary_type):base=text(base)
    except UnicodeError:raise TenyError('source.invalid_url')
    url=urljoin(base,value) if base else value;p=urlsplit(url)
    require(p.scheme in ('http','https') and p.hostname and not p.username and not p.password,'source.invalid_url')
    return url

def binding(value):
    require(isinstance(value,dict),'voice.base')
    result={k:value.get(k) for k in ('edition_id','copy_key','sequence_id','frame_count')}
    require(all(isinstance(result[k],text_type) and result[k] for k in ('edition_id','copy_key','sequence_id')) and positive_integer(result['frame_count']),'voice.base')
    return result

def site_package(item,base):
    media=(item.get('playback') or {}).get('site_media')
    if not media:return None
    require(isinstance(media,dict),'source.site_media')
    path=media.get('package');require(isinstance(path,text_type) and path.startswith('/films/packs/') and not path.startswith('//'),'source.site_media')
    decoded=unquote(urlsplit(path).path);require(not any(p in ('.','..') for p in decoded.split('/')) and '\\' not in decoded and not urlsplit(path).scheme and not urlsplit(path).netloc,'source.site_media')
    require(positive_integer(media.get('size_bytes')) and positive_integer(media.get('revision')),'source.site_media')
    return dict(media,url=remote_url(path,base))

def pdf_only(item):
    """Use the same declared alternatives as resolve, without network probing."""
    def pdf(value):return unquote(urlsplit(text(value or '')).path).lower().endswith('.pdf')
    # A validated saved/bundled package is usable even when its provenance
    # refers to a PDF original. Do not hide its prepared local images.
    for name in ('managed_uri','path','download_url'):
        if item.get(name):return pdf(item[name])
    playback=item.get('playback') or {}
    url=item.get('url') or '';path=unquote(urlsplit(url).path).lower()
    if path.endswith(('.cbz','.zip')+VIDEO_EXTENSIONS):return False
    frames=playback.get('frames') or playback.get('voice_frames') or []
    movie=playback.get('video')
    if frames and not any(pdf(frame) for frame in frames):return False
    if movie and not pdf(movie):return False
    if item.get('source')!='rgdb' and not pdf(url) and not (frames and any(pdf(frame) for frame in frames)) and not (movie and pdf(movie)):return False
    try:
        reserve=site_package(item,'https://tenireel.ru')
        return not reserve or pdf(reserve['url'])
    except TenyError:return True

class Gallery(HTMLParser):
    VOID=set(('area','base','br','col','embed','hr','img','input','link','meta','param','source','track','wbr'))
    def __init__(self,base):
        HTMLParser.__init__(self);self.base=base;self.stack=[];self.active=None;self.frames=[]
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs);classes=attrs.get('class','').split()
        if tag=='div' and 'cycle-slideshow' in classes:self.active=len(self.stack)
        if self.active is not None and tag=='img':
            source=attrs.get('src') or attrs.get('data-src')
            if source:
                url=remote_url(source,self.base)
                # The gallery's own ordered images, excluding page decoration.
                if url not in self.frames:self.frames.append(url)
        if tag not in self.VOID:self.stack.append(tag)
    def handle_startendtag(self,tag,attrs):self.handle_starttag(tag,attrs)
    def handle_endtag(self,tag):
        if tag in self.stack:
            index=len(self.stack)-1-self.stack[::-1].index(tag);del self.stack[index:]
            if self.active is not None and len(self.stack)<=self.active:self.active=None

def resolve(item,fetcher,base,cancel=None,video=False):
    require(not pdf_only(item),'format.pdf_not_supported')
    playback=item.get('playback') or {};require(isinstance(playback,dict),'catalog.metadata')
    url=remote_url(item['url'],base) if item.get('url') else None
    fallback=site_package(item,base)
    path=urlsplit(url).path.lower() if url else ''
    if path.endswith(('.cbz','.zip')):return {'type':'package','url':url,'fallback':fallback,'primary':True}
    frames=playback.get('frames') or playback.get('voice_frames') or []
    movie=playback.get('video') or (url if path.endswith(VIDEO_EXTENSIONS) else None)
    if movie and (video or not frames):
        return {'type':'video','url':remote_url(movie,url or base),'duration_ms':playback.get('duration_ms') or item.get('duration_ms'),'fallback':fallback}
    failure=None
    if not frames and url and not path.endswith('.pdf') and item.get('source')!='rgdb':
        try:
            raw,info=fetcher.bytes(url,cancel,headers={'Accept':'text/html'})
            require(info['status']==200,'transport.http',status=info['status'])
            require(not raw.lstrip().startswith(b'%PDF-'),'format.pdf_not_supported')
            charset=re.search(r'charset=([\w-]+)',info.get('headers',{}).get('content-type',''),re.I)
            encoding=charset.group(1) if charset else 'utf-8'
            try:html=raw.decode(encoding)
            except UnicodeError:html=raw.decode('windows-1251')
            parser=Gallery(url);parser.feed(html);frames=parser.frames
        except TenyError as error:failure=error
    if not frames:
        if fallback:return {'type':'package','url':fallback['url'],'fallback':fallback,'primary':False,'original_error':failure.as_dict() if failure else None}
        if item.get('source')=='rgdb' or path.endswith('.pdf'):raise TenyError('format.pdf_not_supported')
        if failure:raise failure
        raise TenyError('source.frames_unavailable')
    require(isinstance(frames,list) and 0<len(frames)<=300,'format.frame_count')
    frames=[remote_url(f,url or base) for f in frames];require(len(set(frames))==len(frames),'format.duplicate_frame')
    voice_base=playback.get('voice_base')
    if voice_base:
        voice_base=binding(voice_base);require(voice_base['edition_id']==item['edition_id'] and voice_base['copy_key']==item['copy_key'] and voice_base['frame_count']==len(frames),'format.voice_base_mismatch')
    else:
        sequence='original-'+hashlib.sha256(json_bytes(frames)).hexdigest()
        voice_base={'edition_id':item['edition_id'],'copy_key':item['copy_key'],'sequence_id':sequence,'frame_count':len(frames)}
    sounds=playback.get('archive_audio') or []
    if isinstance(sounds,dict):sounds=sounds.get('frames',[])
    require(not sounds or len(sounds)==len(frames),'audio.archive_sequence')
    sounds=[remote_url(v,url or base) if v else None for v in sounds]
    revision=text(fallback['revision']) if fallback else text(playback.get('revision') or hashlib.sha256(json_bytes({'frames':frames,'audio':sounds})).hexdigest())
    identity=dict(voice_base,revision=revision)
    return {'type':'original','frames':frames,'archive_audio':sounds,'voice_base':voice_base,'revision':revision,'content_key':archive_key(item.get('namespace','teny'),item.get('kind','film'),item['edition_id'],item['copy_key']),'revision_key':archive_revision(identity),'fallback':fallback,'referer':url}
