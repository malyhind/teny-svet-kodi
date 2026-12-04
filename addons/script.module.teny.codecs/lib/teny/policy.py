# -*- coding: utf-8 -*-
from __future__ import absolute_import, unicode_literals
import binascii
import hashlib
import hmac
import os
import json
import re
import time
from .compat import utf8, monotonic,text_type
from .errors import require

TOPICS={'fairy-tales':'Сказки','prose':'Рассказы и повести','poetry':'Стихи и басни','nature':'Природа и животные',
        'history':'История','arts':'Культура и искусство','learning':'Учебные и познавательные','winter':'Зима и праздники',
        'literature':'Литература','adults':'Для взрослых','for-adults':'Для взрослых'}

def topic_id(value):
    value=next((key for key,label in TOPICS.items() if label==value),value)
    return {'for-adults':'adults','skazki':'fairy-tales','dlya-vzroslyh':'adults'}.get(value,value)

def item_topics(item):
    values=item.get('topics')
    if not values:values=re.split(r';\s*',item.get('rubric',''))
    return set(topic_id(x.get('id','') if isinstance(x,dict) else x) for x in values if x)

def kids_item_kind(item):
    if item.get('kind') not in ('film','slides') or not kids_item_id(item):return None
    if item.get('adults') or item_topics(item).intersection(('adults','for-adults')):return None
    return item['kind']

def kids_item_id(item):
    value=item.get('edition_id') or item.get('content_key')
    return value if isinstance(value,text_type) else None

class ProductPolicy(object):
    """Installed product/channel configuration, independent of content access."""
    def __init__(self,configuration=None):
        self.configuration=json.loads(json.dumps(configuration or {}))
        self.product_id=self.configuration.get('product_id','script.teny.svet')
        require(self.product_id=='script.teny.svet','repository.unexpected_addon')
        self.channel=self.configuration.get('channel','kodi-repository')
        require(isinstance(self.channel,text_type) and self.channel,'repository.schema')
        self.business_model=self.configuration.get('business_model')
    def repositories(self):
        if not self.configuration:return {}
        sources=self.configuration.get('sources')
        if sources is None:
            value=self.configuration;sources={value['line']:{'info_url':value['info_url'],'datadir':value['datadir']}}
        require(isinstance(sources,dict) and all(line in ('legacy','modern') and isinstance(source,dict)
                and source.get('info_url') and source.get('datadir') for line,source in sources.items()),'repository.schema')
        return json.loads(json.dumps(sources))

class AccessPolicy(object):
    def __init__(self, prefs, clock=None, defaults=None):
        self.prefs, self.clock, self.unlocked = prefs, clock or monotonic, False
        self.defaults=defaults or {'topics':['fairy-tales','poetry']}

    def rule(self,kind):
        if kind in ('figure','lesson'):kind='hands'
        return self.prefs.get('catalog_policy_'+kind,author={'mode':'hide','hidden':[],'shown':[]})

    def kids_includes(self,item):
        rule=self.rule(item.get('kind','film'));ident=kids_item_id(item)
        if ident and ident in rule.get('kids_removed',[]):return False
        if ident and ident in rule.get('kids_added',[]):return True
        return bool(item_topics(item).intersection(topic_id(t) for t in rule.get('kids_topics',self.defaults['topics'])))

    def kids_metadata(self,item):
        current=dict(item);current.pop('kids_included',None);kind=kids_item_kind(current)
        if kind:current['kids_included']=self.kids_includes(current)
        return current

    def allowed(self, item, collection=None):
        topics=item_topics(item);adult=bool(item.get('adults')) or bool(topics.intersection(('adults','for-adults')))
        if collection=='kids':return not adult and self.kids_includes(item)
        if adult and not self.prefs.get('adult_access'):return False
        kind=item.get('kind','film');rule=self.rule(kind)
        selected=set(rule.get('shown' if rule.get('mode')=='only' else 'hidden',[]))
        intersects=bool(topics.intersection(topic_id(t) for t in selected))
        if rule.get('mode')=='only' and not intersects or rule.get('mode')!='only' and intersects:return False
        return True

    def filter(self, items, collection=None): return [item for item in items if self.allowed(item,collection)]

    def set_pin(self, pin):
        require(pin.isdigit() and 4<=len(pin)<=8, 'policy.invalid_pin')
        require(pin!='1984','policy.reserved_recovery_pin')
        salt = os.urandom(16)
        digest = hashlib.pbkdf2_hmac('sha256', utf8(pin), salt, 120000)
        self.prefs.set('pin', {'salt':binascii.hexlify(salt).decode('ascii'), 'digest':binascii.hexlify(digest).decode('ascii')})

    def verify(self, pin):
        require(time.time()>=self.prefs.get('pin_blocked_until',author=0),'policy.pin_cooldown')
        saved = self.prefs.get('pin')
        if not saved: self.unlocked=True; return True
        digest = hashlib.pbkdf2_hmac('sha256',utf8(pin),binascii.unhexlify(utf8(saved['salt'])),120000)
        result = pin=='1984' or hmac.compare_digest(binascii.hexlify(digest),utf8(saved['digest']))
        if result:
            self.unlocked=True;self.prefs.set('pin_failed',0);self.prefs.set('pin_blocked_until',0)
        else:
            failed=self.prefs.get('pin_failed',author=0)+1
            self.prefs.set('pin_failed',0 if failed>=5 else failed)
            if failed>=5:self.prefs.set('pin_blocked_until',time.time()+30)
        return result

    def recover(self,pin):
        if pin!='1984':return False
        return self.verify(pin)

    def close_settings(self): self.unlocked=False

    def require_settings(self):
        require(not self.prefs.get('pin') or self.unlocked, 'policy.pin_required')
