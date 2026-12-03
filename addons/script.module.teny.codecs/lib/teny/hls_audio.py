"""RFC8216 audio data preparation through an injected authenticated reader.

This module never opens an external URL. The gateway owns HTTP, credentials,
proxy and home routing. It retains a current playlist and one encoded segment,
not the history of the broadcast or decoded audio.
"""
from __future__ import absolute_import,division,unicode_literals
import binascii,math,struct,threading
from .compat import urljoin
from .errors import TenyError,require
from .video_sources import attributes
from .compressed_audio import frames as elementary_frames

def span(value,previous=None):
    pieces=value.split('@');require(1<=len(pieces)<=2,'source.invalid_hls')
    length=int(pieces[0]);start=int(pieces[1]) if len(pieces)==2 else previous
    require(length>0 and start is not None and start>=0,'source.invalid_hls')
    return start,start+length-1

def playlist(raw,url):
    try:return parse_playlist(raw,url)
    except (ValueError,UnicodeError,OverflowError):raise TenyError('source.invalid_hls')

def parse_playlist(raw,url):
    lines=[line.strip() for line in raw.decode('utf-8-sig').splitlines()]
    require(lines and lines[0]=='#EXTM3U','source.invalid_hls')
    result={'url':url,'segments':[],'variants':[],'renditions':[],'sequence':0,'target':6.,'end':False}
    keys={};initialization=None;duration=None;byte_range=None;previous=None;discontinuity=False;variant=None
    for line in lines[1:]:
        if line.startswith('#EXT-X-MEDIA-SEQUENCE:'):result['sequence']=int(line.split(':',1)[1])
        elif line.startswith('#EXT-X-TARGETDURATION:'):result['target']=float(line.split(':',1)[1]);require(result['target']>0 and not math.isinf(result['target']),'source.invalid_hls')
        elif line=='#EXT-X-ENDLIST':result['end']=True
        elif line=='#EXT-X-DISCONTINUITY':discontinuity=True
        elif line.startswith('#EXT-X-MEDIA:'):
            item=attributes(line)
            if item.get('TYPE')=='AUDIO' and item.get('URI'):result['renditions'].append(dict(item,url=urljoin(url,item['URI'])))
        elif line.startswith('#EXT-X-STREAM-INF:'):variant=attributes(line)
        elif line.startswith('#EXT-X-KEY:'):
            values=attributes(line);method=values.get('METHOD');key_format=values.get('KEYFORMAT','identity')
            if method=='NONE':keys={}
            else:
                require(values.get('URI'),'source.invalid_hls');keys[key_format]=dict(values,url=urljoin(url,values['URI']))
        elif line.startswith('#EXT-X-MAP:'):
            values=attributes(line);require(values.get('URI'),'source.invalid_hls')
            key=keys.get('identity');require(not keys or key is not None,'source.restricted')
            require(key is None or key.get('IV'),'source.invalid_hls')
            initialization={'url':urljoin(url,values['URI']),'key':key,'range':span(values['BYTERANGE'],0) if values.get('BYTERANGE') else None}
        elif line.startswith('#EXT-X-BYTERANGE:'):byte_range=line.split(':',1)[1]
        elif line.startswith('#EXTINF:'):duration=float(line.split(':',1)[1].split(',',1)[0]);require(duration>=0 and not math.isinf(duration),'source.invalid_hls')
        elif line and not line.startswith('#'):
            target=urljoin(url,line)
            if variant is not None:result['variants'].append(dict(variant,url=target));variant=None;continue
            require(duration is not None,'source.invalid_hls')
            key=keys.get('identity');require(not keys or key is not None,'source.restricted')
            previous_end=previous['range'][1]+1 if previous and previous['url']==target and previous.get('range') else None
            value={'url':target,'duration':duration,'key':key,'init':initialization,'sequence':result['sequence']+len(result['segments']),'discontinuity':discontinuity,'range':span(byte_range,previous_end) if byte_range else None}
            require(0<=value['sequence']<(1<<64),'source.invalid_hls')
            result['segments'].append(value);previous=value;duration=byte_range=None;discontinuity=False
    require(0<=result['sequence']<(1<<64),'source.invalid_hls')
    return result

def cbc(chunks,key,iv,cancel=None):
    from .vendor.pyaes import AESModeOfOperationCBC
    require(len(key)==16 and len(iv)==16,'source.invalid_hls');cipher=AESModeOfOperationCBC(key,iv)
    pending=bytearray();last=None;output=bytearray()
    try:
        for raw in chunks:
            pending.extend(raw)
            position=0
            while position+16<=len(pending):
                if cancel and cancel():raise TenyError('job.cancelled')
                block=cipher.decrypt(bytes(pending[position:position+16]));position+=16
                if last is not None:output.extend(last)
                last=block
                if len(output)>=4096:yield bytes(output);output=bytearray()
            if position:del pending[:position]
        require(not pending and last is not None,'source.invalid_hls')
        tail=bytearray(last);padding=tail[-1];require(1<=padding<=16 and tail[-padding:]==bytearray([padding])*padding,'source.invalid_hls')
        output.extend(tail[:-padding])
        if output:yield bytes(output)
    finally:
        if hasattr(chunks,'close'):chunks.close()

def crc32_mpeg(data):
    value=0xffffffff
    for octet in bytearray(data):
        value^=octet<<24
        for unused in range(8):value=((value<<1)^0x04c11db7 if value&0x80000000 else value<<1)&0xffffffff
    return value

def prefixed(prefix,chunks):
    try:
        if prefix:yield prefix
        for raw in chunks:yield raw
    finally:
        if hasattr(chunks,'close'):chunks.close()

class TransportStream(object):
    def __init__(self):self.buffer=bytearray();self.sections={};self.pmt=None;self.audio=None;self.header=None;self.remaining=None;self.counters={}
    def begin(self,discontinuity=False):
        self.counters={}
        if discontinuity:self.buffer=bytearray();self.sections={};self.pmt=self.audio=self.header=self.remaining=None
    def section(self,pid,data,start):
        if start:
            require(data and 1+data[0]<=len(data),'source.invalid_hls');pointer=data[0]
            if pointer and pid in self.sections:self.sections[pid].extend(data[1:1+pointer]);self.parse_sections(pid)
            self.sections[pid]=bytearray(data[1+pointer:])
        else:self.sections.setdefault(pid,bytearray()).extend(data)
        self.parse_sections(pid)
    def parse_sections(self,pid):
        data=self.sections[pid]
        while len(data)>=3:
            if data[0]==255:data[:]=b'';return
            size=3+((data[1]&15)<<8)+data[2];require(size>=8,'source.invalid_hls')
            if len(data)<size:return
            section=data[:size];del data[:size]
            require(size<=1024 and section[1]&128 and crc32_mpeg(section)==0,'source.invalid_hls')
            if not section[5]&1:continue
            if pid==0 and section[0]==0:
                require(size>=12,'source.invalid_hls')
                for position in range(8,size-4,4):
                    require(position+4<=size-4,'source.invalid_hls')
                    if section[position] or section[position+1]:self.pmt=((section[position+2]&31)<<8)|section[position+3];break
            elif pid==self.pmt and section[0]==2:
                require(size>=16,'source.invalid_hls');position=12+((section[10]&15)<<8)+section[11];audio=[]
                while position<size-4:
                    require(position+5<=size-4,'source.invalid_hls');kind=section[position];stream=((section[position+1]&31)<<8)|section[position+2]
                    if kind in (15,3,4):audio.append((kind==15,stream))
                    position+=5+((section[position+3]&15)<<8)+section[position+4]
                    require(position<=size-4,'source.invalid_hls')
                if audio:self.audio=sorted(audio,key=lambda p:not p[0])[0][1]
    def chunks(self,chunks):
        try:
            for raw in chunks:
                self.buffer.extend(raw);position=0
                while position+188<=len(self.buffer):
                    packet=self.buffer[position:position+188];position+=188
                    require(packet[0]==0x47 and not packet[1]&0x80,'source.invalid_hls')
                    pid=((packet[1]&31)<<8)|packet[2];start=bool(packet[1]&64);mode=(packet[3]>>4)&3
                    if pid not in (0,self.pmt,self.audio) or not mode&1:continue
                    offset=4
                    if mode&2:offset+=1+packet[4]
                    require(offset<=188,'source.invalid_hls')
                    data=packet[offset:]
                    if pid in (0,self.pmt):self.section(pid,data,start);continue
                    previous=self.counters.get(pid);counter=packet[3]&15
                    if previous is not None:
                        if counter==previous[0] and bytes(packet)==previous[1]:continue
                        require(counter==(previous[0]+1)%16,'audio.live_disconnected')
                    self.counters[pid]=(counter,bytes(packet))
                    if start:self.header=bytearray();self.remaining=None
                    if self.header is not None:
                        self.header.extend(data)
                        if len(self.header)<9:continue
                        require(self.header[:3]==b'\0\0\x01','source.invalid_hls');length=(self.header[4]<<8)|self.header[5];skip=9+self.header[8]
                        if len(self.header)<skip:continue
                        require(not length or length+6>=skip,'source.invalid_hls')
                        self.remaining=length+6-skip if length else None;data=self.header[skip:];self.header=None
                    if self.remaining is not None:
                        data=data[:self.remaining];self.remaining-=len(data)
                    if data:yield bytes(data)
                if position:del self.buffer[:position]
        finally:
            if hasattr(chunks,'close'):chunks.close()

class Source(object):
    def __init__(self,url,initial,fetch,cancel=None,wait=None):
        self.url,self.initial,self.fetch,self.cancel=url,initial,fetch,cancel
        self.wait=wait or self.pause;self.key=None;self.key_data=None;self.map=None;self.map_data=None;self.ended=False
    def check(self):
        if self.cancel and self.cancel():raise TenyError('job.cancelled')
    def pause(self,seconds):
        event=getattr(self.cancel,'event',None) or threading.Event()
        while seconds>0:
            self.check();step=min(seconds,.1);event.wait(step);seconds-=step
        self.check()
    def read(self,url,byte_range=None,child=False):
        reader=None
        try:
            self.check();reader=self.fetch(url,byte_range)
            while True:
                self.check();raw=reader.read(4096)
                if not raw:return
                yield raw
        except TenyError as error:
            if child and not self.ended and error.code in ('transport.http','audio.stream_http') and (error.detail or {}).get('status') in (404,410):
                raise TenyError('audio.live_disconnected',detail={'cause':error.as_dict()})
            raise
        finally:
            if reader:reader.close()
    def all(self,url,byte_range=None,child=False):
        iterator=self.read(url,byte_range,child)
        try:return b''.join(iterator)
        finally:iterator.close()
    def asset(self,item,sequence):
        chunks=self.read(item['url'],item.get('range'),True);key=item.get('key')
        if not key:return chunks
        require(key.get('METHOD')=='AES-128','source.restricted')
        if key!=self.key:
            value=self.all(key['url'],child=True);require(len(value)==16,'source.invalid_hls');self.key,self.key_data=key,value
        value=key.get('IV')
        if value:
            value=value[2:] if value.lower().startswith('0x') else ''
            require(value and len(value)<=32 and all(c in '0123456789abcdefABCDEF' for c in value),'source.invalid_hls')
            iv=binascii.unhexlify(value.zfill(32).encode('ascii'))
        else:iv=struct.pack('>QQ',0,sequence)
        return cbc(chunks,self.key_data,iv,self.cancel)
    def segments(self):
        url=self.url;data=self.initial;seen=set();next_sequence=None
        while True:
            self.check();model=playlist(data,url)
            if model['variants']:
                require(url not in seen,'source.redirect_loop');seen.add(url)
                variant=max(model['variants'],key=lambda x:int(x.get('BANDWIDTH','0')))
                choices=[x for x in model['renditions'] if x.get('GROUP-ID')==variant.get('AUDIO')]
                target=next((x for x in choices if x.get('DEFAULT')=='YES'),choices[0] if choices else variant)
                url=target['url'];data=self.all(url);continue
            self.ended=model['end'];segments=model['segments']
            if next_sequence is None and segments:next_sequence=segments[0 if self.ended else max(0,len(segments)-3)]['sequence']
            if segments and next_sequence is not None and segments[-1]['sequence']<next_sequence-1:raise TenyError('audio.live_disconnected')
            for item in segments:
                if next_sequence is None or item['sequence']>=next_sequence:
                    next_sequence=item['sequence']+1;yield item
            if self.ended:return
            self.wait(model['target']/2);data=self.all(url)
    def pieces(self):
        iterator=self.segments()
        try:
            for item in iterator:
                initialization=item.get('init')
                if initialization!=self.map or item['discontinuity']:
                    self.map=initialization;self.map_data=None
                    if initialization:
                        data=self.asset(initialization,item['sequence'])
                        try:self.map_data=b''.join(data)
                        finally:
                            if hasattr(data,'close'):data.close()
                data=self.asset(item,item['sequence'])
                try:yield item,self.map_data,data
                finally:
                    if hasattr(data,'close'):data.close()
        finally:iterator.close()
    def frames(self):
        pieces=self.pieces();all_data=None;first_data=None
        try:
            first=next(pieces,None)
            if first is None:return
            item,initialization,first_data=first;prefix=b''
            while len(prefix)<8:
                raw=next(first_data,b'')
                if not raw:break
                prefix+=raw
            require(prefix,'audio.compressed_truncated')
            is_movie=initialization is not None and b'moov' in initialization or prefix[4:8] in (b'styp',b'moof',b'ftyp',b'sidx',b'emsg')
            def entries(first=(item,initialization,prefixed(prefix,first_data))):
                yield first
                for entry in pieces:yield entry
            all_data=entries();movie=None;last_init=None;transport=TransportStream() if prefix[:1]==b'G' else None
            if is_movie:
                from .mp4_audio import Movie
                for item,initialization,data in all_data:
                    require(initialization is not None,'source.invalid_hls')
                    if movie is None or initialization!=last_init or item['discontinuity']:movie=Movie(initialization);last_init=initialization
                    iterator=movie.frames(data,self.cancel,(item.get('range') or (0,))[0])
                    try:
                        for frame in iterator:yield frame
                    finally:iterator.close()
            else:
                discontinuities=[];elementary_offset=[0]
                def elementary():
                    for item,initialization,data in all_data:
                        if item['discontinuity']:discontinuities.append(elementary_offset[0])
                        if transport:
                            transport.begin(item['discontinuity'])
                            iterator=transport.chunks(prefixed(initialization,data))
                        else:iterator=data
                        try:
                            for raw in iterator:
                                elementary_offset[0]+=len(raw);yield raw
                        finally:
                            if hasattr(iterator,'close'):iterator.close()
                from .compressed_audio import Framer
                iterator=Framer(elementary(),self.cancel,discontinuities).frames()
                try:
                    for frame in iterator:yield frame
                finally:iterator.close()
                require(not transport or not transport.buffer,'audio.compressed_truncated')
        finally:
            try:
                if all_data:all_data.close()
            finally:
                try:pieces.close()
                finally:
                    if first_data and hasattr(first_data,'close'):first_data.close()
