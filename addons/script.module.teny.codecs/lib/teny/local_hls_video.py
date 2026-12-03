"""Only already hydrated local HLS assets; no network or new playback engine."""
from __future__ import absolute_import,division,unicode_literals
import os
from .compat import urlsplit,unquote,urljoin
from .errors import require,TenyError
from .hls_audio import Source,playlist,prefixed
from .transport_video import Pes,WRAP
from .mp4_video import Movie
from .storage import file_digest

class Slice(object):
    def __init__(self,path,byte_range=None):
        self.stream=open(path,'rb');self.remaining=None
        if byte_range:self.stream.seek(byte_range[0]);self.remaining=byte_range[1]-byte_range[0]+1
    def read(self,count):
        if self.remaining is not None:count=min(count,self.remaining)
        data=self.stream.read(count)
        if self.remaining is not None:self.remaining-=len(data)
        return data
    def close(self):self.stream.close()

class Local(object):
    def __init__(self,path,cancel=None):
        self.path,self.cancel=path,cancel;self.root=os.path.realpath(os.path.dirname(path));self.url='http://teny-local.invalid/'+os.path.basename(path);self.assets=set([os.path.realpath(path)])
    def fetch(self,url,byte_range=None):
        parsed=urlsplit(url);require(parsed.scheme=='http' and parsed.hostname=='teny-local.invalid' and not parsed.query and not parsed.fragment,'transport.local_auth')
        target=os.path.realpath(os.path.join(self.root,unquote(parsed.path).lstrip('/')));require(target.startswith(self.root+os.sep),'storage.unsafe_path');self.assets.add(target);return Slice(target,byte_range)
    def all(self,url):
        source=Source(url,b'',self.fetch,self.cancel);return source.all(url)
    def select(self):
        url=self.url;seen=set();audio=None
        while True:
            require(url not in seen,'source.redirect_loop');seen.add(url);model=playlist(self.all(url),url)
            if not model['variants']:require(model['end'],'source.live_not_finite');return model,audio
            variant=max(model['variants'],key=lambda item:int(item.get('BANDWIDTH',0)));choices=[r for r in model['renditions'] if r.get('GROUP-ID')==variant.get('AUDIO')]
            if choices:audio=next((r['url'] for r in choices if r.get('DEFAULT')=='YES'),choices[0]['url'])
            url=variant['url']
    def media_records(self,model,audio_only=False):
        source=Source(model['url'],b'',self.fetch,self.cancel);origin=None;elapsed=0;shift=0;reference=None;movie=None;last_init=None
        for item in model['segments']:
            initialization=item.get('init')
            if initialization!=source.map or item['discontinuity']:
                source.map=initialization;source.map_data=None
                if initialization:
                    data=source.asset(initialization,item['sequence'])
                    try:source.map_data=b''.join(data)
                    finally:
                        if hasattr(data,'close'):data.close()
            header=source.map_data
            data=source.asset(item,item['sequence']);iterator=None
            try:
                prefix=next(data,b'');require(prefix,'audio.compressed_truncated')
                reset=False
                if header is not None:
                    if movie is None or header!=last_init or item['discontinuity']:movie=Movie(header,'audio' if audio_only else 'video');last_init=header;reset=True
                    iterator=movie.frames(prefixed(prefix,data),self.cancel,(item.get('range') or (0,))[0])
                elif audio_only and prefix[:1]!=b'G':
                    from .packed_audio import frames
                    iterator=frames(prefixed(prefix,data),self.cancel)
                else:iterator=Pes().packets(prefixed(prefix,data),self.cancel)
                first=[];present=set()
                for packet in iterator:
                    if audio_only and packet['codec'] not in ('aac','mp3'):continue
                    first.append(packet);present.add(packet['codec'] in ('aac','mp3'))
                    if audio_only or header is not None or len(present)==2:break
                    # A video-only rendition needs just its first access unit.
                    if not header and not audio_only and 'AUDIO' not in model and len(first)>=2:break
                if first:
                    anchor=min(p['pts_ms'] for p in first)
                    if origin is None:origin=anchor
                    if item['discontinuity']:shift=origin+elapsed-anchor
                    elif reference is not None and header is None:shift+=round((reference-anchor-shift)*90/WRAP)*WRAP/90.
                def pending():
                    for packet in first:yield packet
                    for packet in iterator:yield packet
                for packet in pending():
                    packet=dict(packet);packet['pts_ms']+=shift
                    if reset and packet.get('video_spec'):packet['configuration_reset']=True;reset=False
                    if packet.get('dts_ms') is not None:packet['dts_ms']+=shift
                    reference=packet['pts_ms']
                    if not audio_only or packet['codec'] in ('aac','mp3'):yield packet
                elapsed+=item['duration']*1000
            finally:
                try:
                    if iterator:iterator.close()
                finally:
                    if hasattr(data,'close'):data.close()
    def records(self):
        model,audio=self.select();iterator=self.media_records(model)
        try:
            for packet in iterator:
                if packet['codec'] not in ('aac','mp3'):yield packet
        finally:iterator.close()
        if audio:
            # The audio rendition is selected by the same master GROUP-ID;
            # the already downloaded timestamps are kept in the common clock.
            model=playlist(self.all(audio),audio);require(model['end'] and not model['variants'],'source.invalid_hls')
        iterator=self.media_records(model,True)
        try:
            for packet in iterator:yield packet
        except TenyError as error:
            if audio or error.code!='audio.pcm_source_unavailable':raise
        finally:iterator.close()
    def fingerprint(self):
        return sorted((os.path.relpath(path,self.root).replace(os.sep,'/'),file_digest(path)) for path in self.assets)

def records(path,cancel=None):return Local(path,cancel).records()
