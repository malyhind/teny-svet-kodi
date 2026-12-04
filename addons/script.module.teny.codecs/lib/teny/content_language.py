"""BCP 47 selection and text-only overlays for hand-shadow package documents."""
from __future__ import absolute_import,unicode_literals
import copy,re
from .compat import text_type
from .errors import require

FIELDS={'lesson':('title','instruction','success','correction'),
        'score':('title','instruction','line','operator_note','success','correction'),
        'figure':('grip','orientation')}
COLLECTION={'lesson':'steps','score':'cues','figure':'poses'}
TOP_FIELDS={'lesson':('objective','equipment'),'score':('setup',),'figure':()}

def select_language(available,requested,author='ru'):
    keys={value.lower():value for value in available}
    wanted=(requested or author).lower();base=wanted.split('-')[0]
    if wanted in keys:return keys[wanted]
    if base in keys:return keys[base]
    regional=sorted(key for key in keys if key.split('-')[0]==base)
    return keys[regional[0]] if regional else keys.get(author.lower(),author)

def languages(author,*documents):
    values={author.lower():author}
    for document in documents:
        for language in document.get('locales',{}):values.setdefault(language.lower(),language)
    return sorted(values.values(),key=lambda value:value.lower())

def validate(document,kind):
    require(isinstance(document,dict),'format.invalid_locales')
    if 'locales' not in document:return
    values=document['locales'];require(isinstance(values,dict),'format.invalid_locales')
    require(all(isinstance(tag,text_type) and re.match(r'^[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*\Z',tag) for tag in values),'format.invalid_locales')
    require(len(set(tag.lower() for tag in values))==len(values),'format.invalid_locales')
    collection=COLLECTION[kind];source=document.get(collection,[])
    require(isinstance(source,list) and all(isinstance(row,dict) and isinstance(row.get('id'),text_type) and row['id'] for row in source),'format.invalid_locales')
    ids=set(row['id'] for row in source);require(len(ids)==len(source),'format.invalid_locales')
    allowed=set((collection,)+TOP_FIELDS[kind])
    for value in values.values():
        require(isinstance(value,dict) and set(value).issubset(allowed),'format.invalid_locales')
        for field in ('objective','setup'):
            if field in value:require(isinstance(value[field],text_type),'format.invalid_locales')
        if 'equipment' in value:require(isinstance(value['equipment'],list) and all(isinstance(item,text_type) for item in value['equipment']),'format.invalid_locales')
        translated=value.get(collection,{});require(isinstance(translated,dict) and set(translated).issubset(ids),'format.invalid_locales')
        for fields in translated.values():
            require(isinstance(fields,dict) and set(fields).issubset(FIELDS[kind]) and all(isinstance(text,text_type) for text in fields.values()),'format.invalid_locales')

def localize(document,kind,language,author='ru'):
    result=copy.deepcopy(document);result.pop('locales',None)
    values=document.get('locales',{});selected=select_language(values,language,author)
    overlay=next((value for tag,value in values.items() if tag.lower()==selected.lower()),{})
    collection=COLLECTION[kind]
    for field in TOP_FIELDS[kind]:
        if field in overlay:result[field]=copy.deepcopy(overlay[field])
    for row in result.get(collection,[]):row.update(overlay.get(collection,{}).get(row['id'],{}))
    return result

def metadata_text(item,language):
    result=dict(item);author=item.get('language','ru')
    for field,translations in (('title','titles'),('description','descriptions')):
        values=item.get(translations)
        if not isinstance(values,dict):continue
        selected=select_language(values,language,author)
        translated=next((value for tag,value in values.items() if tag.lower()==selected.lower()),None)
        if isinstance(translated,text_type):result[field]=translated
    return result

def figure_poses(metadata,language):
    author=metadata.get('language','ru')
    poses=localize(metadata,'figure',language,author).get('poses',[])
    for pose in poses:
        pose['title']=metadata_text(dict(pose,language=author),language).get('title',pose['id'])
    return poses

def document_paragraphs(document,kind):
    output=[]
    def add(ident,value):
        if value:output.append({'id':ident,'text':value})
    if kind=='lesson':
        add('lesson:objective',document.get('objective',''));add('lesson:equipment','\n'.join(document.get('equipment',[])))
    else:add('score:setup',document.get('setup',''))
    for row in document.get(COLLECTION[kind],[]):
        add(kind+':'+row['id'],'\n\n'.join(row.get(field,'') for field in FIELDS[kind] if row.get(field)))
    return output
