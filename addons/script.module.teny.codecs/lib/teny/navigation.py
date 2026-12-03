from __future__ import absolute_import,unicode_literals
import copy
from .compat import text

class Navigation(object):
    """A screen owns its query and return focus; async replies own an epoch."""
    def __init__(self):
        self.epoch=0;self.stack=[]
        self.current=self.screen('home')
    @staticmethod
    def screen(route,kind=None,query=None,base_query=None):
        return {'route':route,'kind':kind,'query':copy.deepcopy(query or {}),
                'base_query':copy.deepcopy(base_query or query or {}),
                'focus':None,'position':0,'focus_control':200}
    def renew(self):self.epoch+=1;return self.epoch
    def accepts(self,epoch):return epoch==self.epoch
    def snapshot(self):return copy.deepcopy(self.current)
    def enter(self,route,kind=None,query=None,base_query=None,push=True):
        if push:self.stack.append(self.snapshot())
        self.current=self.screen(route,kind,query,base_query);self.renew()
    def home(self):self.stack=[];self.enter('home',push=False)
    def restore(self,screen):self.current=copy.deepcopy(screen);self.renew()
    def back(self):
        if not self.stack:return False
        self.restore(self.stack.pop());return True
    def reset_filters(self):
        self.current['query']=copy.deepcopy(self.current['base_query']);self.renew()

def item_token(item):
    if item.get('content_key'):return item['content_key']
    return '|'.join(text(item.get(k) or '') for k in ('route','section','hand_type','id','path'))

def action_token(item):
    return '|'.join((item_token(item),text(item.get('revision_key') or ''),text(item.get('copy_id') or '')))

def section_kind(kind):return 'hands' if kind in ('figure','lesson') else kind

def category_query(query,category):
    current='sound' if query.get('with_sound') else 'kids' if query.get('collection')=='kids' else 'all'
    result=dict(query) if current==category else {key:query[key] for key in ('kind','hand_type','view') if key in query}
    result.pop('offset',None);result.pop('with_sound',None);result.pop('collection',None)
    if category=='sound':result['with_sound']=True
    elif category=='kids':result['collection']='kids'
    return result
