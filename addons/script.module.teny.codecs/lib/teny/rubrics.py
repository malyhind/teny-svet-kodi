"""Catalogue IDs and membership labels come from the same rubric registry."""
from __future__ import absolute_import,unicode_literals
import json,os,re

ALIASES={'for-adults':'adults','skazki':'fairy-tales','dlya-vzroslyh':'adults'}
_PATH=os.path.join(os.path.dirname(__file__),'..','..','resources','catalog-art','index.json')
with open(_PATH,'rb') as _stream:
    INITIAL=json.loads(_stream.read().decode('utf8'))['rubrics']['items']
TOPICS={row['id']:row['titles']['ru'] for row in INITIAL}
TOPICS['for-adults']=TOPICS['adults']

def rows(resources=None):
    return (resources.rubrics.get('items') or INITIAL) if resources else INITIAL

def topic_id(value,resources=None):
    value=next((row['id'] for row in rows(resources) if row['titles']['ru']==value),value)
    return ALIASES.get(value,value)

def topic_title(value,resources=None):
    ident=topic_id(value,resources)
    return next((row['titles']['ru'] for row in rows(resources) if row['id']==ident),value)

def item_topics(item,resources=None):
    values=item.get('topics') or re.split(r';\s*',item.get('rubric',''))
    return set(topic_id(value.get('id','') if isinstance(value,dict) else value,resources) for value in values if value)

def section_topics(kind,resources=None):
    return [row['id'] for row in rows(resources) if kind in row.get('sections',[])]
