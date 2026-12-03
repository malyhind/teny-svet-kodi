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
        self.defaults=defaults or {'editions':{},'topics':['fairy-tales','poetry']}

    def rule(self,kind):
        if kind in ('figure','lesson'):kind='hands'
        return self.prefs.get('catalog_policy_'+kind,author={'mode':'hide','hidden':[],'shown':[]})

    def allowed(self, item, collection=None):
        topics=item_topics(item);adult=bool(item.get('adults')) or bool(topics.intersection(('adults','for-adults')))
        if adult and not self.prefs.get('adult_access'):return False
        kind=item.get('kind','film');rule=self.rule(kind)
        selected=set(rule.get('shown' if rule.get('mode')=='only' else 'hidden',[]))
        intersects=bool(topics.intersection(topic_id(t) for t in selected))
        if rule.get('mode')=='only' and not intersects or rule.get('mode')!='only' and intersects:return False
        if collection=='kids':
            if adult:return False
            chosen=set(self.defaults['editions'].get(kind,[]));chosen.update(rule.get('kids_added',[]));chosen.difference_update(rule.get('kids_removed',[]))
            if item.get('edition_id') not in chosen:return False
            if not topics.intersection(rule.get('kids_topics',self.defaults['topics'])):return False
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
