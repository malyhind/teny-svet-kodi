"""Portable OpenType reading, shaping and outline rasterization.

Only Python source and font data are used. No host font registry, skin font
registry, executable helper or OS-specific shaping branch is involved.
"""
from __future__ import absolute_import,division,unicode_literals
import hashlib,io,math,threading
from collections import OrderedDict
from .errors import TenyError,require
from .image import Image
from . import unicode_data as ucd
from .vendor.fontTools.ttLib import TTFont
from .vendor.fontTools.pens.basePen import BasePen
from .vendor.fontFeatures.ttLib import unparse
from .vendor.fontFeatures.shaperLib.Buffer import Buffer
from .vendor.fontFeatures.shaperLib.Shaper import Shaper

def nearest(value):return int(math.floor(value+.5) if value>=0 else math.ceil(value-.5))
def q64(value):return nearest(value*64)/64.

# Fixed-position mark ordering for OpenType presentation. These are Unicode
# combining-class permutations, not host/font-specific data. UAX15 text itself
# remains unchanged. See hb-unicode.hh/SBL Hebrew and Unicode normalization FAQ.
_MARK_ORDER={10:22,11:15,12:16,13:17,14:23,15:18,16:19,17:20,18:21,19:14,20:24,21:12,22:25,23:13,24:10,25:11,33:27,27:28,28:29,29:30,30:31,31:32,32:33,84:4,91:5,103:3,130:132,132:131}

def ordered_marks(items):
    result=[]
    for item in items:
        cc=ucd.combining(item['char']);cc=_MARK_ORDER.get(cc,cc);position=len(result)
        while cc and position:
            previous=ucd.combining(result[position-1]['char']);previous=_MARK_ORDER.get(previous,previous)
            if previous<=cc:break
            position-=1
        result.insert(position,item)
    return result

class _Layer(object):
    def __init__(self,width):self.width=width

class _Font(object):
    """The small font interface needed by fontFeatures, backed by TTFont."""
    def __init__(self,font):
        self.tt=font;self.unicode_map=font.getBestCmap() or {};self.default_master=self
        self.glyphs=OrderedDict((glyph,None) for glyph in font.getGlyphOrder())
    def __contains__(self,key):return key in self.tt
    def __getitem__(self,key):return self.tt[key]
    def get_glyph_layer(self,glyph):return _Layer(self.tt['hmtx'][glyph][0])

class _Outline(BasePen):
    def __init__(self,glyphset,scale):
        BasePen.__init__(self,glyphset);self.scale=scale;self.contours=[];self.current=[]
    def _point(self,p):return p[0]*self.scale,-p[1]*self.scale
    def _moveTo(self,p):
        if self.current:self._closePath()
        self.current=[self._point(p)]
    def _lineTo(self,p):self.current.append(self._point(p))
    def _closePath(self):
        if len(self.current)>1:
            if self.current[0]!=self.current[-1]:self.current.append(self.current[0])
            self.contours.append(self.current)
        self.current=[]
    def _endPath(self):self._closePath()
    def _curve(self,p0,p1,p2,p3,depth=0):
        dx,dy=p3[0]-p0[0],p3[1]-p0[1];span=dx*dx+dy*dy
        error=max((dx*(p[1]-p0[1])-dy*(p[0]-p0[0]))**2 for p in (p1,p2))
        flat=error<=.015625*span if span else max((p[0]-p0[0])**2+(p[1]-p0[1])**2 for p in (p1,p2))<=.015625
        if flat or depth>=16:self.current.append(p3);return
        mid=lambda a,b:((a[0]+b[0])/2,(a[1]+b[1])/2)
        a,b,c=mid(p0,p1),mid(p1,p2),mid(p2,p3);d,e=mid(a,b),mid(b,c);f=mid(d,e)
        self._curve(p0,a,d,f,depth+1);self._curve(f,e,c,p3,depth+1)
    def _curveToOne(self,a,b,c):self._curve(self.current[-1],self._point(a),self._point(b),self._point(c))
    def _qCurveToOne(self,a,b):
        start=self.current[-1];control,end=self._point(a),self._point(b)
        first=(start[0]+(control[0]-start[0])*2/3,start[1]+(control[1]-start[1])*2/3)
        second=(end[0]+(control[0]-end[0])*2/3,end[1]+(control[1]-end[1])*2/3)
        self._curve(start,first,second,end)

def _bitmap(contours,cancel=None):
    points=[p for contour in contours for p in contour]
    if not points:return Image.solid(1,1,(255,255,255,0)),0,0
    left=int(math.floor(min(p[0] for p in points)));top=int(math.floor(min(p[1] for p in points)))
    right=int(math.ceil(max(p[0] for p in points)));bottom=int(math.ceil(max(p[1] for p in points)))
    width,height=max(1,right-left),max(1,bottom-top)
    require(width*height*4<=32*1024*1024,'text.font_surface_budget')
    edges=[(a,b,1 if b[1]>a[1] else -1) for contour in contours for a,b in zip(contour,contour[1:]) if a[1]!=b[1]]
    coverage=[0.]*(width*height);samples=4
    for row in range(height):
        if cancel and cancel():raise TenyError('job.cancelled')
        for sample in range(samples):
            y=top+row+(sample+.5)/samples;crossings=[]
            for a,b,winding in edges:
                if min(a[1],b[1])<=y<max(a[1],b[1]):crossings.append((a[0]+(y-a[1])*(b[0]-a[0])/(b[1]-a[1]),winding))
            crossings.sort();winding=0;start=None
            for x,delta in crossings:
                before=winding;winding+=delta
                if not before and winding:start=x
                elif before and not winding and start is not None:
                    a=max(left,start);b=min(right,x)
                    for col in range(max(0,int(math.floor(a))-left),min(width,int(math.ceil(b))-left)):
                        coverage[row*width+col]+=max(0.,min(col+left+1,b)-max(col+left,a))/samples
    pixels=bytearray(width*height*4)
    for index,value in enumerate(coverage):pixels[index*4:index*4+4]=bytearray((255,255,255,int(round(min(1.,value)*255))))
    return Image(width,height,pixels),left,top

class Typeface(object):
    def __init__(self,data,label='',glyph_cache_budget=4*1024*1024):
        require(data[:4] in (b'\x00\x01\x00\x00',b'OTTO',b'true'),'text.font_format')
        self.key=hashlib.sha256(data).hexdigest();self.label=label;self.lock=threading.RLock()
        self.cache=OrderedDict();self.cache_bytes=0;self.cache_budget=glyph_cache_budget
        try:
            self.tt=TTFont(io.BytesIO(data),lazy=False);self.model=_Font(self.tt);self.glyphset=self.tt.getGlyphSet()
            self.order=self.tt.getGlyphOrder();self.ids={name:index for index,name in enumerate(self.order)}
            self.upem=self.tt['head'].unitsPerEm;require(16<=self.upem<=16384,'text.font_metrics')
            hhea=self.tt['hhea'];self.ascent=hhea.ascent;self.descent=-hhea.descent;self.line_gap=hhea.lineGap
            require(self.ascent+self.descent+self.line_gap>0,'text.font_metrics')
            self.features=unparse(self.tt,do_gdef=True)
            self.features._teny_language_systems={}
            for name in ('GSUB','GPOS'):
                if name in self.tt and self.tt[name].table.ScriptList:
                    self.features._teny_language_systems[name]={r.ScriptTag:([v.LangSysTag for v in r.Script.LangSysRecord]+(['dflt'] if r.Script.DefaultLangSys is not None else [])) for r in self.tt[name].table.ScriptList.ScriptRecord}
            for index,routine in enumerate(self.features.routines):routine._teny_order=index
        except TenyError:raise
        except Exception as error:raise TenyError('text.font_invalid',detail={'reason':str(error)})
    def covers(self,value):
        return all(code in self.model.unicode_map or ucd.category(code) in ('Cf','Zl','Zp') or code in (9,10,13) for code,_,_ in ucd.codepoints(value))
    def shape(self,items,direction='LTR',script='Latin',language='dflt',features=None):
        """Items are normalized scalars with immutable original source ranges."""
        with self.lock:
            items=ordered_marks(items)
            buffer=Buffer(self.model,direction=direction,script=script,language=language)
            buffer.store_unicode([item['char'] for item in items])
            for glyph,item in zip(buffer.items,items):
                glyph.source_start=item['start'];glyph.source_end=item['end'];glyph.component_starts=[item['start']]
            # Optional stylistic fractions/randomization are not defaults in
            # OpenType text shaping. The upstream debugging shaper enables them.
            options=[{'tag':tag,'value':False} for tag in ('frac','numr','dnom','rand')]
            options.extend({'tag':tag,'value':bool(value)} for tag,value in sorted((features or {}).items()))
            try:Shaper(self.features,self.model,message_function=lambda *args,**kwargs:None).execute(buffer,features=options)
            except Exception as error:raise TenyError('text.font_shape',detail={'reason':str(error)})
            result=[]
            for glyph in buffer.items:
                position=glyph.position
                result.append({'glyph':glyph.glyph,'gid':self.ids[glyph.glyph],'advance':position.xAdvance or 0,'x_offset':position.xPlacement or 0,'y_offset':position.yPlacement or 0,'start':getattr(glyph,'source_start',items[0]['start'] if items else 0),'end':getattr(glyph,'source_end',items[-1]['end'] if items else 0),'components':getattr(glyph,'component_starts',[])})
            if 'kern' in self.tt and 'kern' not in self.features.features and (features or {}).get('kern',True):
                for subtable in self.tt['kern'].kernTables:
                    if subtable.format!=0 or not subtable.coverage&1 or subtable.coverage&4:continue
                    for left,right in zip(result,result[1:]):left['advance']+=subtable.kernTable.get((left['glyph'],right['glyph']),0)
            return result
    def raster(self,glyph,size,cancel=None):
        key=(glyph,int(round(size*64)))
        with self.lock:
            if key in self.cache:
                value=self.cache.pop(key);self.cache[key]=value;return value
            try:
                pen=_Outline(self.glyphset,size/self.upem);self.glyphset[glyph].draw(pen)
                if pen.current:pen._closePath()
                value=_bitmap(pen.contours,cancel)
            except TenyError:raise
            except Exception as error:raise TenyError('text.font_raster',detail={'reason':str(error)})
            used=len(value[0].rgba)
            if used<=self.cache_budget:
                while self.cache and self.cache_bytes+used>self.cache_budget:
                    old=self.cache.popitem(last=False)[1];self.cache_bytes-=len(old[0].rgba)
                self.cache[key]=value;self.cache_bytes+=used
            return value
    def close(self):
        with self.lock:self.tt.close();self.cache.clear();self.cache_bytes=0
