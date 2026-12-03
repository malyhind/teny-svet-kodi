# -*- coding: utf-8 -*-
"""Shared, source-only text layout. Data/fonts never escape package ownership.

Source ranges are Unicode scalar offsets in the original text. Normalization,
ligatures, bidi presentation and illustrated initials do not edit that text.
Only final page images are materialized; the viewport of the scene is fixed.
"""
from __future__ import absolute_import,division,unicode_literals
import bisect,hashlib,json,math,os,threading
from . import unicode_data as ucd,bidi
from .compat import json_bytes,makedirs,atomic_write
from .errors import TenyError,require
from .font_face import Typeface,q64
from .image import Image
from .vendor.uniseg.graphemecluster import grapheme_cluster_boundaries
from .vendor.uniseg.linebreak import line_break_boundaries

SIZES=(24,32,40,48)
LANGUAGES={'en':'ENG ','ru':'RUS ','fr':'FRA ','de':'DEU ','es':'ESP ','it':'ITA ','pt':'PTG ','ar':'ARA ','he':'IWR ','iw':'IWR ','fa':'FAR ','ur':'URD ','tr':'TRK ','az':'AZE ','sr':'SRB ','bg':'BGR ','mk':'MKD ','uk':'UKR ','pl':'PLK ','cs':'CSY ','sk':'SKY ','ro':'ROM ','nl':'NLD ','el':'ELL ','hy':'HYE ','ka':'KAT ','hi':'HIN ','bn':'BEN ','ja':'JAN ','ko':'KOR ','zh':'ZHS '}

def opentype_language(language):
    tag=(language or '').lower()
    if tag.startswith(('zh-tw','zh-hk','zh-hant')):return 'ZHT '
    return LANGUAGES.get(tag.split('-')[0],'dflt')

def spans(chars):
    boundaries=list(grapheme_cluster_boundaries(chars))
    return list(zip(boundaries,boundaries[1:]))

def paste(target,source,x,y,color=None,scale=1.):
    """Straight-alpha compositing; raster antialias coverage remains intact."""
    x,y=int(round(x)),int(round(y));w=max(1,int(round(source.width*scale)));h=max(1,int(round(source.height*scale)))
    src=source.rgba;dst=target.rgba;unscaled=scale==1.
    for row in range(max(0,-y),min(h,target.height-y)):
        sy=row if unscaled else min(source.height-1,int((row+.5)/scale));source_row=sy*source.width*4;target_row=(row+y)*target.width*4
        for col in range(max(0,-x),min(w,target.width-x)):
            sx=col if unscaled else min(source.width-1,int((col+.5)/scale));a=source_row+sx*4;b=target_row+(col+x)*4
            alpha=src[a+3]
            if not alpha:continue
            old=dst[b+3]
            if alpha==255 or not old:
                if color:dst[b]=color[0];dst[b+1]=color[1];dst[b+2]=color[2];dst[b+3]=alpha
                else:dst[b:b+4]=src[a:a+4]
                continue
            foreground=color or src[a:a+3];out=alpha+old*(255-alpha)/255.
            for c in range(3):dst[b+c]=int(round((foreground[c]*alpha+dst[b+c]*old*(255-alpha)/255.)/out))
            dst[b+3]=int(round(out))

class FontBook(object):
    def __init__(self,root,typography=None,fallback=None):
        self.root=root;self.document=typography or {};self.fallback_path=fallback or os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))),'resources','fonts','NotoSans-Regular.ttf')
        self.faces={};self.lock=threading.RLock();self.source_key='';self.closed=False
    def face(self,path):
        with self.lock:
            require(not self.closed,'job.cancelled')
            if path not in self.faces:
                with open(path,'rb') as stream:self.faces[path]=Typeface(stream.read(),os.path.basename(path))
            return self.faces[path]
    @property
    def fallback(self):return self.face(self.fallback_path)
    def family(self,ident,language):
        family=next((v for v in self.document.get('fonts',[]) if v['id']==ident),None)
        if not family:return None
        if family.get('languages') and not any(language==v or language.split('-')[0]==v.split('-')[0] for v in family['languages']):return None
        choices=sorted(family.get('faces',[]),key=lambda v:(v.get('style','normal')!='normal',abs(v.get('weight',400)-400),v['path']))
        if not choices:return None
        path=os.path.join(self.root,*choices[0]['path'].split('/'))
        return self.face(path) if os.path.isfile(path) else None
    def select(self,language,role='subtitle',setting='package'):
        roles=self.document.get('font_roles',{});selected=roles.get(language) or roles.get(language.split('-')[0]) or {}
        return (self.family(selected.get(role),language) if setting=='package' else None) or self.fallback
    def initial(self,window,language):
        for value in self.document.get('initials',[]):
            if value.get('language')!=language or value.get('paragraph_id')!=window.get('paragraph_id'):continue
            start=value.get('start',0)-window.get('start',0);end=value.get('end',1)-window.get('start',0)
            chars=ucd.scalar_chars(window['text'])
            if 0<=start<end<=len(chars) and ''.join(chars[start:end])==value.get('grapheme'):return dict(value,local_start=start,local_end=end)
        return None
    def close(self):
        with self.lock:
            self.closed=True
            for face in self.faces.values():face.close()
            self.faces.clear()

class TextLayoutPort(object):
    def __init__(self,book,language='ru',size=32,font='package',initials=True,appearance='dark'):
        require(size in SIZES,'text.invalid_size');require(font in ('package','standard'),'text.invalid_font')
        self.book,self.language,self.size,self.font,self.initials,self.appearance=book,language,size,font,initials,appearance
        self.primary=book.select(language,setting=font);self.fallback=book.fallback
    def _clusters(self,chars,levels):
        result=[];previous='Latin'
        for start,end in spans(chars):
            original=''.join(chars[start:end]);normal=ucd.normalize('NFC',original)
            if original=='\t':normal='    '
            candidates=[(self.primary,normal),(self.primary,ucd.normalize('NFD',original)),(self.fallback,normal),(self.fallback,ucd.normalize('NFD',original))]
            chosen=next(((face,value) for face,value in candidates if face.covers(value)),None)
            require(chosen is not None,'text.missing_glyph',text=original)
            face,normal=chosen;scripts=[ucd.lookup('Script',c,'Unknown') for c in chars[start:end]]
            script=next((v for v in scripts if v not in ('Common','Inherited','Unknown')),None)
            if script:previous=script
            level=next((v for v in levels[start:end] if v is not None),None)
            result.append({'start':start,'end':end,'face':face,'normal':normal,'script':script,'level':level})
        following=None
        for cluster in reversed(result):
            if cluster['script']:following=cluster['script']
            elif following:cluster['script']=following
        previous='Latin'
        for cluster in result:
            if cluster['script']:previous=cluster['script']
            else:cluster['script']=previous
        return result
    def _shape(self,clusters,levels,hidden=None,cancel=None):
        groups=[]
        for cluster in clusters:
            if cancel and cancel():raise TenyError('job.cancelled')
            level=levels[cluster['start']]
            if level is None:continue
            if hidden and cluster['start']>=hidden[0] and cluster['end']<=hidden[1]:continue
            key=(cluster['face'],cluster['script'],level)
            if groups and groups[-1]['key']==key:groups[-1]['clusters'].append(cluster)
            else:groups.append({'key':key,'clusters':[cluster]})
        output=[]
        for group in groups:
            face,script,level=group['key'];items=[]
            for cluster in group['clusters']:
                for code,_,_ in ucd.codepoints(cluster['normal']):
                    # UAX9 L4. Mirror by Unicode before glyph substitution.
                    char=ucd.unicode_chr(ucd.mirror(code) if level%2 else code)
                    items.append({'char':char,'start':cluster['start'],'end':cluster['end']})
            glyphs=face.shape(items,direction='RTL' if level%2 else 'LTR',script=script,language=opentype_language(self.language))
            if level%2:glyphs.reverse()
            advance=0.;placed=[]
            for glyph in glyphs:
                scale=self.size/face.upem;placed.append(dict(glyph,face=face,x=q64(advance+glyph['x_offset']*scale),y=q64(-glyph['y_offset']*scale)))
                advance=q64(advance+glyph['advance']*scale)
            output.append({'level':level,'glyphs':placed,'width':advance,'start':group['clusters'][0]['start']})
        # L2 operates on runs. L3 keeps a shaped cluster's marks together.
        order=bidi.reorder([run['level'] for run in output]);x=0.;glyphs=[]
        for index in order:
            run=output[index]
            glyphs.extend(dict(glyph,x=q64(x+glyph['x'])) for glyph in run['glyphs']);x=q64(x+run['width'])
        return glyphs,x
    def _initial(self,window,height,line_height,cancel):
        value=self.book.initial(window,self.language) if self.initials else None
        if not value:return None
        target=min(height,int(round(line_height*value.get('lines',2))))
        try:
            if value['kind']=='image':
                path=value.get('on_light' if self.appearance=='light' else 'on_dark')
                if not path:return None
                with open(os.path.join(self.book.root,*path.split('/')),'rb') as stream:bitmap=Image.png(stream.read())
                scale=target/bitmap.height
            else:
                face=self.book.family(value.get('font_id'),self.language)
                if face is None or not face.covers(value['grapheme']):return None
                items=[{'char':c,'start':0,'end':1} for c in ucd.scalar_chars(ucd.normalize('NFC',value['grapheme']))]
                shaped=face.shape(items,script=next((ucd.lookup('Script',c) for c in value['grapheme'] if ucd.category(c).startswith('L')),'Latin'),language=opentype_language(self.language))
                parts=[(face.raster(g['glyph'],target,cancel),g) for g in shaped]
                xmin=min(v[0][1]+v[1]['x_offset']*target/face.upem for v in parts);ymin=min(v[0][2]-v[1]['y_offset']*target/face.upem for v in parts)
                xmax=max(v[0][1]+v[1]['x_offset']*target/face.upem+v[0][0].width for v in parts);ymax=max(v[0][2]-v[1]['y_offset']*target/face.upem+v[0][0].height for v in parts)
                bitmap=Image.solid(max(1,int(math.ceil(xmax-xmin))),max(1,int(math.ceil(ymax-ymin))),(255,255,255,0))
                for (im,left,top),glyph in parts:paste(bitmap,im,left+glyph['x_offset']*target/face.upem-xmin,top-glyph['y_offset']*target/face.upem-ymin)
                scale=target/bitmap.height
            return dict(value,bitmap=bitmap,scale=scale,width=bitmap.width*scale,height=target,gap=value.get('gap_em',0)*self.size,font_color=value['kind']=='font')
        except (IOError,OSError,TenyError):return None
    def layout(self,window,width=1640,height=145,cancel=None,role='subtitle'):
        chars=ucd.scalar_chars(window['text']);resolved=bidi.resolve(chars);clusters=self._clusters(chars,resolved['levels'])
        faces=set(c['face'] for c in clusters) or {self.primary}
        ascent=max(face.ascent*self.size/face.upem for face in faces);descent=max(face.descent*self.size/face.upem for face in faces);gap=max(max(0,face.line_gap)*self.size/face.upem for face in faces)
        line_height=q64(ascent+descent+gap);require(line_height<=height,'text.font_surface_budget')
        rows=max(1,int(height//line_height));initial=self._initial(window,height,line_height,cancel)
        if initial and (initial['width']+initial['gap']+self.size*2>width or initial['height']>rows*line_height):initial=None
        breaks=set(line_break_boundaries(chars));mandatory={i+1 for i,c in enumerate(chars) if ucd.lookup('Line_Break',c) in ('BK','CR','LF','NL') or c in ('\n','\r','\u2028','\u2029')}
        # A cmap/hmtx estimate only seeds the search. Every chosen line is
        # shaped again and checked by its actual advances at its boundaries.
        # Never pass an entire book through an incremental OTL buffer update.
        prefix=[0.]
        for c in clusters:prefix.append(prefix[-1]+sum(c['face'].tt['hmtx'][c['face'].model.unicode_map.get(ucd.codepoint(ch),c['face'].order[0])][0] for ch in ucd.scalar_chars(c['normal']))*self.size/c['face'].upem)
        lines=[];at=0
        while at<len(clusters):
            if cancel and cancel():raise TenyError('job.cancelled')
            page=len(lines)//rows;row=len(lines)%rows;start=clusters[at]['start']
            ornament=initial if initial and page==0 and row<initial.get('lines',2) else None
            hidden=(initial['local_start'],initial['local_end']) if initial else None
            available=width-(ornament['width']+ornament['gap'] if ornament else 0)
            forced=next((j+1 for j in range(at,len(clusters)) if clusters[j]['end'] in mandatory),len(clusters))
            bound=min(forced,max(at+1,bisect.bisect_right(prefix,prefix[at]+available)-1));cache={}
            def fit(end):
                if end not in cache:
                    last=clusters[end-1]['end'];levels=bidi.line_levels(resolved,start,last)
                    visible=[c for c in clusters[at:end] if not all(ch in ('\r','\n','\u2028','\u2029') for ch in chars[c['start']:c['end']])]
                    cache[end]=self._shape(visible,levels,hidden,cancel)
                return cache[end][1]<=available
            legal=[j for j in range(at+1,forced+1) if clusters[j-1]['end'] in breaks or j==forced]
            before=[j for j in legal if j<=bound];end=before[-1] if before else at
            while end>at and not fit(end):end=next((j for j in reversed(legal) if j<end),at)
            if end>at:
                for candidate in legal:
                    if candidate<=end:continue
                    if not fit(candidate):break
                    end=candidate
            else:
                # Emergency opportunities are complete graphemes only.
                lo,hi=at+1,max(at+1,bound)
                while hi<forced and fit(hi):hi=min(forced,max(hi+1,at+(hi-at)*2))
                while lo<hi:
                    mid=(lo+hi+1)//2
                    if fit(mid):lo=mid
                    else:hi=mid-1
                end=lo;require(fit(end),'text.grapheme_too_wide')
            finish=clusters[end-1]['end'];glyphs,advance=cache.get(end) or (fit(end),cache[end])[1]
            base=next((p['level'] for p in resolved['paragraphs'] if p['start']<=start<p['end']),0)
            x=(width-advance if base%2 else 0)+(ornament['width']+ornament['gap'] if ornament and not base%2 else 0)
            lines.append({'start':start,'end':finish,'glyphs':glyphs,'x':q64(x),'baseline':q64(row*line_height+ascent),'width':advance,'rtl':bool(base%2)})
            at=end
        pages=[];all_spans=spans(chars);duration=window.get('end_ms',0)-window.get('start_ms',0);time=window.get('start_ms',0)
        for number in range(0,len(lines),rows):
            selected=lines[number:number+rows];start,end=selected[0]['start'],selected[-1]['end'];count=sum(a>=start and b<=end for a,b in all_spans)
            until=time+duration*count/max(1,len(all_spans))
            pages.append({'start':start,'end':end,'text':''.join(chars[start:end]),'start_ms':time,'end_ms':until,'lines':selected,'initial':initial if number==0 else None,'width':width,'height':height,'line_height':line_height,'font_keys':sorted(face.key for face in faces)})
            time=until
        return pages
    def render(self,page,cancel=None):
        bitmap=Image.solid(page['width'],page['height'],(0,0,0,0));color=(30,36,42) if self.appearance=='light' else (244,243,238)
        for line in page['lines']:
            for glyph in line['glyphs']:
                image,left,top=glyph['face'].raster(glyph['glyph'],self.size,cancel)
                paste(bitmap,image,line['x']+glyph['x']+left,line['baseline']+glyph['y']+top,color)
        initial=page.get('initial')
        if initial:
            rtl=page['lines'][0]['rtl'];x=page['width']-initial['width'] if rtl else 0
            paste(bitmap,initial['bitmap'],x,0,color if initial['font_color'] else None,initial['scale'])
        return bitmap
    def materialize(self,windows,root,width=1640,height=145,cancel=None,role='subtitle'):
        if role!='subtitle':self.primary=self.book.select(self.language,role,self.font)
        output=[]
        for window in windows:
            identity={'revision':3,'source':self.book.source_key,'language':self.language,'size':self.size,'font':self.font,'appearance':self.appearance,'window':window,'typography':self.book.document,'fonts':[self.primary.key,self.fallback.key],'initials':self.initials,'width':width,'height':height,'role':role}
            key=hashlib.sha256(json_bytes(identity)).hexdigest();folder=os.path.join(root,key);makedirs(folder)
            marker=os.path.join(folder,'pages.json')
            if os.path.isfile(marker):
                try:
                    with open(marker,'rb') as stream:cached=json.loads(stream.read().decode('utf8'))
                    records=cached['pages']
                    if cached.get('key')==key and all(page['path']==os.path.join(folder,str(i)+'.png') and os.path.isfile(page['path']) for i,page in enumerate(records)):
                        output.append(cached);continue
                except (ValueError,KeyError,IOError,OSError):pass
            pages=self.layout(window,width,height,cancel,role);records=[]
            for index,page in enumerate(pages):
                if cancel and cancel():raise TenyError('job.cancelled')
                path=os.path.join(folder,str(index)+'.png')
                if not os.path.isfile(path):self.render(page,cancel).save(path)
                records.append({k:page[k] for k in ('start','end','text','start_ms','end_ms')});records[-1]['path']=path
            result={'id':window['id'],'source_text':window['text'],'key':key,'pages':records}
            if cancel and cancel():raise TenyError('job.cancelled')
            atomic_write(marker,json_bytes(result));output.append(result)
        return output
