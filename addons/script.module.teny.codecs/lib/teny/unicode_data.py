"""Fixed Unicode16 data, independent of Python's built-in Unicode version.

No data is fetched at runtime. All offsets exposed to layout are scalar indices;
UTF16 surrogate pairs in narrow Python2 builds are treated as one code point.
"""
from __future__ import absolute_import,division,unicode_literals
import bisect,gzip,json,os,sys
from collections import OrderedDict
from .compat import text_type,integer_types
from .errors import require

unidata_version='16.0.0'
_path=os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))),'resources','text','unicode16.json.gz')
with gzip.open(_path,'rb') as _stream:_data=json.loads(_stream.read().decode('ascii'))
_starts={key:[row[0] for row in rows] for key,rows in _data['ranges'].items()}
_cache=OrderedDict()
try:_chr=unichr
except NameError:_chr=chr

def unicode_chr(code):
    if code>0xffff and sys.maxunicode<0x10ffff:
        value=code-0x10000;return _chr(0xd800+(value>>10))+_chr(0xdc00+(value&1023))
    return _chr(code)

def codepoints(value):
    index=0
    while index<len(value):
        start=index;code=ord(value[index]);index+=1
        if 0xd800<=code<=0xdbff:
            require(index<len(value) and 0xdc00<=ord(value[index])<=0xdfff,'text.invalid_unicode')
            code=0x10000+((code-0xd800)<<10)+ord(value[index])-0xdc00;index+=1
        else:require(not 0xdc00<=code<=0xdfff,'text.invalid_unicode')
        yield code,start,index

def scalar_chars(value):return [value[start:end] for code,start,end in codepoints(value)]

def codepoint(value):
    if isinstance(value,integer_types):return value
    points=list(codepoints(value));require(len(points)==1,'text.invalid_unicode')
    return points[0][0]

def string(codes):return ''.join(unicode_chr(code) for code in codes)

def lookup(prop,code,default=None):
    code=codepoint(code);rows=_data['ranges'].get(prop,[]);index=bisect.bisect_right(_starts.get(prop,[]),code)-1
    if index>=0 and rows[index][0]<=code<=rows[index][1]:return rows[index][2]
    for start,end,value in reversed(_data['defaults'].get(prop,[])):
        if start<=code<=end:return value
    return default

def category(value):return lookup('General_Category',value,'Cn')
def combining(value):return int(lookup('Canonical_Combining_Class',value,0))
def bidirectional(value):return lookup('Bidi_Class',value,'L')
def east_asian_width(value):return lookup('East_Asian_Width',value,'N')
def mirrored(value):return str(codepoint(value)) in _data['maps']['Bidi_Mirroring_Glyph']
def mirror(value):return _data['maps']['Bidi_Mirroring_Glyph'].get(str(codepoint(value)),codepoint(value))
def bracket(value):return _data['maps']['Bidi_Bracket'].get(str(codepoint(value)))
def name(value,default=''):
    code=codepoint(value);result=_data['maps']['Name'].get(str(code))
    if result:return result
    if lookup('Script',code)=='Han':return 'CJK UNIFIED IDEOGRAPH-'+format(code,'04X')
    return default

def ucd_data(value):
    code=codepoint(value)
    if code in _cache:
        result=_cache.pop(code);_cache[code]=result;return dict(result)
    result={key:lookup(key,code) for key in _data['ranges']}
    result.update(General_Category=category(code),Canonical_Combining_Class=str(combining(code)),Script=result.get('Script') or 'Unknown',Joining_Type=result.get('Joining_Type') or ('T' if category(code) in ('Mn','Me','Cf') else 'U'),Joining_Group=result.get('Joining_Group') or 'No_Joining_Group')
    _cache[code]=result
    if len(_cache)>4096:_cache.popitem(last=False)
    return dict(result)

database={'USECategory.txt':{'data':_data['ranges']['USE_Category']}}

def _decompose(code,compat,out):
    # UAX15 algorithmic Hangul decomposition.
    syllable=code-0xac00
    if 0<=syllable<11172:
        out.extend([0x1100+syllable//588,0x1161+(syllable%588)//28])
        if syllable%28:out.append(0x11a7+syllable%28)
        return
    value=_data['maps']['Decomposition'].get(str(code),'');parts=value.split()
    if parts and parts[0].startswith('<'):
        if not compat:out.append(code);return
        parts=parts[1:]
    if not parts:out.append(code);return
    for part in parts:_decompose(int(part,16),compat,out)

def _compose(left,right):
    if 0x1100<=left<0x1113 and 0x1161<=right<0x1176:return 0xac00+(left-0x1100)*588+(right-0x1161)*28
    if 0xac00<=left<0xd7a4 and (left-0xac00)%28==0 and 0x11a8<=right<0x11c3:return left+right-0x11a7
    return _data['maps']['Composition'].get(str(left)+','+str(right))

def normalize(form,value):
    require(form in ('NFC','NFD','NFKC','NFKD'),'text.invalid_normalization')
    result=[]
    for code,start,end in codepoints(value):_decompose(code,form.startswith('NFK'),result)
    for index in range(1,len(result)):
        cc=combining(result[index]);position=index
        while cc and position and combining(result[position-1])>cc:
            result[position-1],result[position]=result[position],result[position-1];position-=1
    if form.endswith('D') or not result:return string(result)
    out=[result[0]];starter=result[0];position=0;last=combining(starter)
    for code in result[1:]:
        cc=combining(code);joined=_compose(starter,code)
        if joined is not None and (last<cc or last==0):out[position]=starter=joined
        else:
            if cc==0:position=len(out);starter=code
            out.append(code);last=cc
    return string(out)

def is_normalized(form,value):return normalize(form,value)==value
