"""Per-section entry selection is independent of the access policy."""
from __future__ import absolute_import,unicode_literals
import json
from .compat import text_type
from .errors import require
from .policy import TOPICS,topic_id,kids_item_kind,kids_item_id
KINDS=('film','slides','theatre','hands')
def section(kind):
    kind='hands' if kind in ('figure','lesson') else kind
    require(kind in KINDS,'catalog.invalid_kind');return kind
def entry(value):
    require(isinstance(value,dict) and value.get('mode') in ('all','kids','topic'),'catalog.invalid_setting')
    result={'mode':value['mode']}
    if result['mode']=='topic' or result['mode']=='kids' and value.get('topic'):
        require(isinstance(value.get('topic'),text_type) and value['topic'],'catalog.invalid_setting')
        result['topic']=topic_id(value['topic'])
    if result['mode']=='all':require('topic' not in value,'catalog.invalid_setting')
    require(set(value).issubset(('mode','topic')),'catalog.invalid_setting');return result
def policy(value,current):
    require(isinstance(value,dict) and set(value).issubset(('mode','shown','hidden','kids_added','kids_removed','kids_topics')),'catalog.invalid_setting')
    result=dict(current);result.update(value)
    require(result.get('mode') in ('only','hide'),'catalog.invalid_setting')
    for key in ('shown','hidden','kids_added','kids_removed','kids_topics'):
        if key not in result:continue
        values=result[key];require(isinstance(values,list) and all(isinstance(v,text_type) and v for v in values),'catalog.invalid_setting')
        result[key]=sorted(set(topic_id(v) if key in ('shown','hidden','kids_topics') else v for v in values))
    return result
class CatalogSettings(object):
    def __init__(self,prefs,access,resources=None):self.prefs,self.access,self.resources=prefs,access,resources
    def topics(self,kind=None,collection=None):
        kinds=(section(kind),) if kind else KINDS
        result=set()
        for current in kinds:
            rule=self.access.rule(current)
            candidates=rule.get('kids_topics',self.access.defaults['topics']) if collection=='kids' else TOPICS
            if collection!='kids' and self.resources and self.resources.rubrics.get('items'):
                candidates=[row['id'] for row in self.resources.rubrics['items'] if current in row.get('sections',[])]
            chosen=set(topic_id(t) for t in rule.get('shown' if rule.get('mode')=='only' else 'hidden',[]))
            for value in candidates:
                value=topic_id(value)
                if value=='for-adults' or value=='adults' and (collection=='kids' or not self.prefs.get('adult_access')):continue
                if collection!='kids' and (rule.get('mode')=='only' and value not in chosen or rule.get('mode')!='only' and value in chosen):continue
                result.add(value)
        return sorted(result)
    def get(self,kind):
        kind=section(kind)
        return {'kind':kind,'entry':entry(self.prefs.get('catalog_entry_'+kind,author={'mode':'all'})),
                'policy':json.loads(json.dumps(self.access.rule(kind))),
                'kids_topics':self.access.rule(kind).get('kids_topics',self.access.defaults['topics']),
                'topics':[row['id'] for row in self.resources.rubrics.get('items',[]) if kind in row.get('sections',[])] if self.resources else list(TOPICS)}
    def configure(self,kind,patch):
        self.access.require_settings();kind=section(kind)
        require(isinstance(patch,dict) and set(patch) in (set(['entry']),set(['policy'])),'catalog.invalid_setting')
        key='entry' if 'entry' in patch else 'policy'
        value=entry(patch[key]) if key=='entry' else policy(patch[key],self.access.rule(kind))
        self.prefs.set('catalog_'+key+'_'+kind,value);return self.get(kind)
    def include_kids(self,item,include):
        self.access.require_settings();kind=kids_item_kind(item)
        require(kind and isinstance(include,bool),'catalog.invalid_setting')
        edition=kids_item_id(item);current=self.access.rule(kind)
        added=set(current.get('kids_added',[]));removed=set(current.get('kids_removed',[]))
        added.discard(edition);removed.discard(edition)
        if include:added.add(edition)
        else:removed.add(edition)
        updated=dict(current,kids_added=sorted(added),kids_removed=sorted(removed))
        if updated!=current:self.prefs.set('catalog_policy_'+kind,updated)
        return {'kind':kind,'item_id':edition,'included':self.access.kids_includes(item)}
    def query(self,kind):
        chosen=self.get(kind)['entry']
        if chosen['mode']=='kids':return dict({'collection':'kids'},**({'topic':chosen['topic']} if chosen.get('topic') else {}))
        if chosen['mode']=='topic':return {'topic':chosen['topic']}
        return {}
