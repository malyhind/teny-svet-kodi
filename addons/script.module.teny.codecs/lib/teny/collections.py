"""Package-standard section 11: metadata-only collections and exact successors."""
from __future__ import absolute_import,unicode_literals
from .compat import integer_types,text,text_type
from .errors import require

def validate(item):
    values=item.get('collections',[]);require(isinstance(values,list),'format.invalid_collection');seen={}
    for part in values:
        require(isinstance(part,dict) and isinstance(part.get('id'),text_type) and part['id'],'format.invalid_collection')
        titles=part.get('titles');require(isinstance(titles,dict) and titles and all(isinstance(k,text_type) and k and isinstance(v,text_type) and v.strip() for k,v in titles.items()),'format.invalid_collection')
        language=item.get('language')
        if language:require(any(k.replace('_','-').split('-')[0].lower()==language.replace('_','-').split('-')[0].lower() for k in titles),'format.invalid_collection')
        require(part.get('mode') in ('ordered','unordered'),'format.invalid_collection')
        if part['mode']=='ordered':require(positive(part.get('part_number')) and ('part_count' not in part or positive(part['part_count'])>=part['part_number']),'format.invalid_collection')
        else:require('part_number' not in part and 'part_count' not in part,'format.invalid_collection')
        require(part['id'] not in seen or seen[part['id']]==part,'format.invalid_collection');seen[part['id']]=part
    if 'next_package_id' in item:require(isinstance(item['next_package_id'],text_type) and item['next_package_id'] and item['next_package_id']!=item.get('id'),'format.invalid_collection')

def membership(item,ident):
    return next((m for m in item.get('collections',[]) if isinstance(m,dict) and m.get('id')==ident),None) if ident else None

def positive(value):return value if isinstance(value,integer_types) and not isinstance(value,bool) and value>0 else 0

def title(group,language='en'):
    values=group.get('titles') or {};tag=language.replace('_','-')
    return values.get(tag) or values.get(tag.split('-')[0]) or next(iter(values.values()),group['id'])

def local_ready(item):return item.get('source_available') is not False and bool(item.get('bundled') or item.get('path') or item.get('managed_uri') and item.get('state')=='ready')

def index(works,language='en'):
    groups={}
    for item in works:
        seen={}
        for part in item.get('collections',[]):
            if not isinstance(part,dict) or not part.get('id'):continue
            ident=part['id'];namespace=item.get('namespace','teny');group=groups.setdefault((namespace,ident),{'id':ident,'namespace':namespace,'mode':part.get('mode'),'titles':dict(part.get('titles') or {}),'declared':0,'available':0,'ready':0,'conflict':False,'positions':set(),'kind':item.get('schema') or item.get('kind')})
            if ident in seen:
                if seen[ident]!=part:group['conflict']=True
                continue
            seen[ident]=part;group['available']+=1;group['ready']+=int(local_ready(item));count=positive(part.get('part_count'));number=positive(part.get('part_number'))
            if part.get('mode') not in ('ordered','unordered') or part.get('mode')!=group['mode'] or (item.get('schema') or item.get('kind'))!=group['kind']:group['conflict']=True
            if group['declared'] and count and group['declared']!=count:group['conflict']=True
            if part.get('mode')=='ordered':
                if not number or number in group['positions'] or count and count<number or part.get('part_count') is not None and not count:group['conflict']=True
                group['positions'].add(number)
            elif 'part_number' in part or 'part_count' in part:group['conflict']=True
            for language_key,value in (part.get('titles') or {}).items():
                if language_key in group['titles'] and group['titles'][language_key]!=value:group['conflict']=True
                else:group['titles'][language_key]=value
            group['declared']=max(count,group['declared'])
    result=[]
    for group in groups.values():
        group.pop('positions');group['title']=title(group,language);group['declared']=group['declared'] or None;result.append(group)
    return sorted(result,key=lambda g:(text(g['title']).lower(),g['id'],g['namespace']))

def next_part(current,works,ident=None):
    works=[w for w in works if w.get('namespace','teny')==current.get('namespace','teny')]
    ident=ident or current.get('collection_id');part=membership(current,ident)
    if ident:
        if not part:return None
        if part.get('mode')=='ordered':
            included=list(works)
            if any(w.get('content_key')==current.get('content_key') and membership(w,ident)!=part for w in included):return None
            if not any(w.get('content_key')==current.get('content_key') for w in included):included.append(current)
            group=next((g for g in index(included) if g['id']==ident),None);number=positive(part.get('part_number'))
            if not group or group['conflict'] or not number or group['declared'] and number>=group['declared']:return None
            target=next((w for w in works if w.get('content_key')!=current.get('content_key') and positive((membership(w,ident) or {}).get('part_number'))==number+1),None)
            return dict(target,collection_id=ident) if target else None
    # A direct continuation is meaningful only in the same package namespace
    # and type. Never cross into a private catalogue with a matching title/ID.
    eligible=[w for w in works if w.get('namespace')==current.get('namespace') and (w.get('schema') or w.get('kind'))==(current.get('schema') or current.get('kind'))]
    by_id={w.get('id'):w for w in eligible};link=current.get('next_package_id');target=by_id.get(link);seen=set([current.get('id')])
    while link:
        if link in seen:return None
        seen.add(link);row=by_id.get(link);link=row.get('next_package_id') if row else None
    return dict(target) if target else None
