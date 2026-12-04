from __future__ import absolute_import, division, unicode_literals
try:
    from html import unescape
except ImportError:
    from HTMLParser import HTMLParser
    unescape=HTMLParser().unescape
import re
import copy
from .errors import require

def locale(document,language,author='ru'):
    values=document.get('locales',{})
    return values.get(locale_key(document,language,author)) or {}

def locale_key(document,language,author='ru'):
    from .content_language import select_language
    return select_language(document.get('locales',{}),language,author)

def localize_units(units,document,language,author='ru'):
    from .unicode_data import scalar_chars
    result=copy.deepcopy(units);data=locale(document,language,author)
    if not document.get('locales'):return result
    paragraphs={p['id']:scalar_chars(p.get('text','')) for p in data.get('paragraphs',[])}
    episodes={e['episode_id']:e for e in data.get('episodes',[])}
    for unit in result:
        localized=episodes.get(unit['id'],{});unit['title']=localized.get('title',unit.get('title',unit['id']));blocks=[]
        for value in localized.get('blocks',[]):
            block=dict(value);chars=paragraphs.get(block.get('paragraph_id'),[])
            block.setdefault('start',0);block.setdefault('end',len(chars))
            block['text']=block.get('text',''.join(chars[block['start']:block['end']]))
            blocks.append(block)
        unit['text_blocks']=blocks
    return result

def graphemes(value):
    from .unicode_data import scalar_chars
    from .vendor.uniseg.graphemecluster import grapheme_cluster_boundaries
    chars=scalar_chars(value);boundaries=list(grapheme_cluster_boundaries(chars))
    return [''.join(chars[a:b]) for a,b in zip(boundaries,boundaries[1:])]

def nominal_windows(blocks):
    output=[];previous=0
    for block in blocks:
        start=max(previous,float(block.get('at_ms',0)));end=start+float(block.get('read_ms',0))
        output.append(dict(block,start_ms=start,end_ms=end));previous=end
    return output

def voice_windows(blocks,voice_cues,text_language,voice_language):
    ids=[b['id'] for b in blocks]
    coverage=[bid for cue in voice_cues for bid in cue.get('block_ids',[]) if cue.get('required',True)]
    if text_language!=voice_language or coverage!=ids:return nominal_windows(blocks)
    by_id={b['id']:b for b in blocks};output=[]
    for cue in voice_cues:
        if not cue.get('required',True):continue
        selected=[by_id[bid] for bid in cue['block_ids']]
        lengths=[max(1,len(graphemes(b['text']))) for b in selected];total=sum(lengths);start=cue['start_ms'];duration=cue['end_ms']-start
        for block,size in zip(selected,lengths):
            end=start+duration*size/total;output.append(dict(block,start_ms=start,end_ms=end));start=end
    return output

def wrap(value,width,measure):
    require(width>0,'text.invalid_width')
    lines=[];line='';last_break=0
    for cluster in graphemes(value):
        if cluster=='\n':lines.append(line);line='';last_break=0;continue
        candidate=line+cluster
        if measure(candidate)<=width or not line:
            line=candidate
            if cluster.isspace() or cluster in ('-','\u2010','\u2013'):last_break=len(line)
        else:
            if last_break:
                lines.append(line[:last_break].rstrip());line=line[last_break:].lstrip()+cluster
            else:lines.append(line);line=cluster
            last_break=0
    if line or not lines:lines.append(line)
    return lines

def pages(window,width,line_count,measure):
    lines=wrap(window['text'],width,measure);chunks=['\n'.join(lines[i:i+line_count]) for i in range(0,len(lines),line_count)]
    lengths=[max(1,len(graphemes(v))) for v in chunks];total=sum(lengths);start=window['start_ms'];duration=window['end_ms']-start
    output=[]
    for value,size in zip(chunks,lengths):
        end=start+duration*size/total;output.append({'id':window['id'],'text':value,'start_ms':start,'end_ms':end});start=end
    return output

def vtt_cues(value,duration_ms,require_id=False):
    value=value.lstrip('\ufeff').replace('\r\n','\n').replace('\r','\n');require(value=='WEBVTT' or value.startswith('WEBVTT\n'),'text.vtt_header')
    chunks=re.split(r'\n\s*\n',value.strip())[1:];output=[];previous=0
    def stamp(value):
        pattern=r'^(\d{2,}):(\d\d):(\d\d)\.(\d{3})$' if require_id else r'^(?:(\d{2,}):)?(\d\d):(\d\d)\.(\d{3})$'
        match=re.match(pattern,value)
        require(match,'text.vtt_timestamp');h,m,s,ms=[int(part or 0) for part in match.groups()]
        require(m<60 and s<60,'text.vtt_timestamp');return ((h*60+m)*60+s)*1000+ms
    for chunk in chunks:
        if not require_id and (chunk=='NOTE' or chunk.startswith(('NOTE ','NOTE\t','NOTE\n'))):continue
        lines=chunk.split('\n');position=1 if lines and '-->' not in lines[0] else 0
        require((position==1 or not require_id) and len(lines)>=position+2,'text.vtt_cue')
        match=re.match(r'^(\S+) --> (\S+)$',lines[position]);require(match,'text.vtt_timing')
        start,end=stamp(match.group(1)),stamp(match.group(2))
        require(previous<=start<end<=duration_ms,'text.vtt_overlap')
        content='\n'.join(lines[position+1:]);require(not re.search(r'<[^>]*>',content),'text.vtt_markup')
        content=unescape(content)
        output.append({'id':lines[0] if position else 'vtt:'+str(len(output)),'text':content,'start_ms':start,'end_ms':end});previous=end
    return output

def parse_vtt(value,blocks,duration_ms):
    output=vtt_cues(value,duration_ms,require_id=True)
    require([b['id'] for b in output]==[b['id'] for b in blocks],'text.vtt_coverage')
    require(all(' '.join(x['text'].split())==' '.join(y['text'].split()) for x,y in zip(output,blocks)),'text.vtt_words')
    return output

def project_captions(cues,units):
    """Use the existing unit clock for a whole-show caption track."""
    offset=0;output={}
    for unit in units:
        duration=unit['duration_ms'];end=offset+duration;windows=[]
        for index,cue in enumerate(cues):
            if cue['start_ms']<end and cue['end_ms']>offset:
                windows.append(dict(cue,id='caption:'+unit['id']+':'+str(index),start_ms=max(0,cue['start_ms']-offset),end_ms=min(duration,cue['end_ms']-offset)))
        output[unit['id']]=windows;offset=end
    return output
