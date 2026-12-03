"""Published iframe/feed metadata and finite HLS (RFC8216), without executing JS."""
from __future__ import absolute_import,division,unicode_literals
import hashlib,json,os,re,uuid
import xml.etree.ElementTree as ET
try:
    from html.parser import HTMLParser
    from urllib.parse import parse_qs
except ImportError:
    from HTMLParser import HTMLParser
    from urlparse import parse_qs
from .compat import atomic_write,json_bytes,urlsplit
from .errors import require,TenyError
from .sources import remote_url
from .bundles import check_cancel

class Embed(HTMLParser):
    def __init__(self):HTMLParser.__init__(self);self.urls=[]
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if attrs.get('data-config'):
            config=parse_qs(attrs['data-config']).get('config')
            if config:self.urls.append(config[0])
        if tag in ('source','video') and attrs.get('src'):self.urls.append(attrs['src'])

def attributes(text):
    return dict((m.group(1),m.group(2).strip('"')) for m in re.finditer(r'([A-Z0-9-]+)=("[^"]*"|[^,]*)',text))

def video_links(raw):
    stripped=raw.lstrip();head=raw[:128]
    if stripped.startswith(b'<') and (b'<?xml' in head or stripped.startswith((b'<feed',b'<redirect'))):
        require(b'<!DOCTYPE' not in raw.upper(),'source.invalid_xml');doc=ET.fromstring(raw)
        require(not doc.findtext('./event/encrypted') and doc.findtext('./event/free','1')!='0','source.restricted')
        candidates=[n.text.strip() for tag in ('video','track','location') for n in doc.iter(tag) if n.text and n.text.strip().startswith(('http://','https://'))]
    elif stripped.startswith((b'{',b'[')):
        value=json.loads(raw.decode('utf8'));entries=value.get('sources',[]) if isinstance(value,dict) else value
        candidates=[x.get('src') or x.get('url') for x in entries if isinstance(x,dict)]
    else:
        parser=Embed();parser.feed(raw.decode('utf8'));candidates=parser.urls
    require(candidates,'source.video_unavailable');return candidates

def resolve_video(url,fetcher,cancel=None,progress=None):
    """Resolve metadata only. Kodi/LiveRelay buffer the actual media on demand."""
    target=url;seen=set();headers={'Referer':url}
    while True:
        check_cancel(cancel);target=remote_url(target,url)
        require(target not in seen,'source.redirect_loop');seen.add(target)
        head=fetcher.prefix(target,128,cancel,headers)
        stripped=head.lstrip(b'\xef\xbb\xbf \r\n')
        if stripped.startswith((b'<',b'{',b'[')):
            raw,info=fetcher.bytes(target,cancel,progress,headers)
            target=remote_url(video_links(raw)[0],target);continue
        require(head and not head.startswith(b'%PDF-'),'source.invalid_video')
        ext=os.path.splitext(urlsplit(target).path)[1].lower()
        if stripped.startswith(b'#EXTM3U'):ext='.m3u8'
        elif head[4:8]==b'ftyp':ext='.mp4'
        elif head.startswith(b'\x1aE\xdf\xa3'):ext='.mkv'
        elif head.startswith(b'OggS'):ext='.ogv'
        return {'url':target,'source_url':url,'headers':headers,'filename':'video'+(ext if ext in ('.m3u8','.mp4','.mkv','.webm','.ts','.mov','.m4v','.avi','.mpg','.mpeg','.ogv') else '.bin')}

def obtain_video(bundle,url,fetcher,cancel=None,progress=None):
    visited=set();resolved={};cache={};held=[];counter=[0]
    headers={'Referer':url}
    def fetch(target,byte_range=None):
        check_cancel(cancel);target=remote_url(target,url)
        if target in cache:return cache[target]
        result=fetcher.download(target,cancel,progress,headers,byte_range,priority=2 if bundle.index['mode']=='save' else 0)
        held.append(result)
        if not byte_range or result['http_status']==200:cache[target]=result
        return result
    def asset(target,byte_range=None):
        target=remote_url(target,url);counter[0]+=1
        name='video/asset-%06d'%counter[0]+(os.path.splitext(urlsplit(target).path)[1] or '.bin')
        result=fetch(target,byte_range);source=result['path'];temporary=None
        if byte_range and result['http_status']==200:
            first,last=byte_range;temporary=os.path.join(bundle.cache,'slice-'+uuid.uuid4().hex)
            with open(source,'rb') as inp,open(temporary,'wb') as out:
                inp.seek(first);remaining=last-first+1
                while remaining:
                    check_cancel(cancel);block=inp.read(min(128*1024,remaining));require(block,'transport.truncated');out.write(block);remaining-=len(block)
            source=temporary
        if byte_range:require(os.path.getsize(source)==byte_range[1]-byte_range[0]+1,'transport.size_mismatch')
        try:bundle.put(name,source,'video-asset',cancel,progress)
        finally:
            if temporary and os.path.isfile(temporary):os.unlink(temporary)
        return name.rsplit('/',1)[-1]
    def hls(target,raw):
        require(target not in visited,'source.redirect_loop');visited.add(target)
        lines=raw.decode('utf-8-sig').splitlines();require(lines and lines[0].strip()=='#EXTM3U','source.invalid_hls')
        variants=[]
        for i,line in enumerate(lines):
            if line.startswith('#EXT-X-STREAM-INF:'):
                following=next((s.strip() for s in lines[i+1:] if s.strip() and not s.startswith('#')),None);require(following,'source.invalid_hls');variants.append((int(attributes(line).get('BANDWIDTH','0')),i,following))
        if variants:
            _,chosen,child=max(variants);selected=attributes(lines[chosen]);groups={selected.get('AUDIO'),selected.get('SUBTITLES'),selected.get('VIDEO')};output=['#EXTM3U']
            for line in lines:
                if line.startswith('#EXT-X-VERSION:'):output.append(line)
                if line.startswith('#EXT-X-MEDIA:') and attributes(line).get('GROUP-ID') in groups:
                    output.append(rewrite_uri(line,target))
            child_name=walk(remote_url(child,target)).rsplit('/',1)[-1];output.extend([lines[chosen],child_name])
        else:
            require(any(line.startswith('#EXT-X-ENDLIST') for line in lines),'source.live_not_finite')
            output=[];offsets={};pending_range=None
            for line in lines:
                line=line.strip()
                if line.startswith('#EXT-X-BYTERANGE:'):
                    pending_range=line.split(':',1)[1];continue
                if line and not line.startswith('#'):
                    source=remote_url(line,target);span=None
                    if pending_range:
                        parts=pending_range.split('@');start=int(parts[1]) if len(parts)>1 else offsets.get(source,0);length=int(parts[0]);require(length>0,'source.invalid_hls');span=(start,start+length-1);offsets[source]=start+length;pending_range=None
                    output.append(asset(source,span))
                elif 'URI=' in line:output.append(rewrite_uri(line,target))
                else:output.append(line)
        name='video/playlist-'+hashlib.sha256(target.encode('utf8')).hexdigest()+'.m3u8'
        bundle.put_data(name,('\n'.join(output)+'\n').encode('utf8'),'video-playlist',cancel);resolved[target]=name;return name
    def rewrite_uri(line,base):
        values=attributes(line);uri=values.get('URI')
        if uri is None:return line
        target=remote_url(uri,base);span=None
        if values.get('BYTERANGE'):
            parts=values['BYTERANGE'].split('@');start=int(parts[1]) if len(parts)>1 else 0;span=(start,start+int(parts[0])-1)
        if line.startswith(('#EXT-X-MEDIA:','#EXT-X-I-FRAME-STREAM-INF:')):local=walk(target).rsplit('/',1)[-1]
        else:local=asset(target,span)
        line=re.sub(r'URI="[^"]*"','URI="'+local+'"',line)
        if span is not None:line=re.sub(r',?BYTERANGE="[^"]*"','',line)
        return line
    def walk(target):
        target=remote_url(target,url)
        if target in resolved:return resolved[target]
        require(target not in visited,'source.redirect_loop');result=fetch(target)
        with open(result['path'],'rb') as inp:head=inp.read(128)
        if head.lstrip().startswith(b'#EXTM3U'):
            with open(result['path'],'rb') as inp:raw=inp.read()
            return hls(target,raw)
        if head.lstrip().startswith((b'<',b'{',b'[')):
            visited.add(target)
            with open(result['path'],'rb') as inp:raw=inp.read()
            return walk(remote_url(video_links(raw)[0],target))
        ext=os.path.splitext(urlsplit(target).path)[1].lower()
        if head[4:8]==b'ftyp':ext='.mp4'
        elif head.startswith(b'\x1aE\xdf\xa3'):ext='.mkv'
        elif head.startswith(b'OggS'):ext='.ogv'
        require(head and not head.startswith(b'%PDF-'),'source.invalid_video')
        name='video/source'+(ext if ext in ('.mp4','.mkv','.webm','.ts','.mov','.m4v','.avi','.mpg','.mpeg','.ogv') else '.bin')
        bundle.put(name,result['path'],'video',cancel,progress);return name
    try:
        return walk(url)
    finally:
        for result in held:
            try:fetcher.discard(result)
            except (IOError,OSError,TenyError):pass
