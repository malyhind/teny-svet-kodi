"""Persistent release notices and chosen copies; receiving bytes is not viewing."""
from __future__ import absolute_import,division,unicode_literals
from .compat import json_bytes

def version(value):
    import re
    return tuple(int(v) if v.isdigit() else 0 for v in re.split(r'[.\-+]',value or '0'))

class EditionState(object):
    SCOPE='_edition_state'
    def __init__(self,db):self.db=db
    def state(self,content):return self.db.preference(self.SCOPE,content,{})
    def revision(self):return self.db.preference(self.SCOPE,'_revision',0)
    def save(self,content,state):
        if self.db.readonly:return
        with self.db.transaction() as con:
            con.execute('INSERT OR REPLACE INTO preferences VALUES(?,?,?)',(self.SCOPE,content,json_bytes(state).decode('utf8')))
            con.execute('INSERT OR REPLACE INTO preferences VALUES(?,?,?)',(self.SCOPE,'_revision',json_bytes(self.revision()+1).decode('utf8')))
    def selected(self,item):return self.state(item.get('content_key')).get('selected',{}).get(item.get('revision_key'))
    def opened(self,item,copy_id=None):
        content,revision=item.get('content_key'),item.get('revision_key')
        if not content or not revision:return
        state=self.state(content);before=json_bytes(state);state.setdefault('opened',{})[revision]=item.get('version')
        if copy_id:state.setdefault('selected',{})[revision]=copy_id
        pending=state.setdefault('updated',{})
        for key,value in list(pending.items()):
            if key==revision or value and item.get('version') and version(item['version'])>=version(value):pending.pop(key,None)
        if json_bytes(state)!=before:self.save(content,state)
    def installed(self,item,replacing=False):
        if not replacing or not item.get('content_key') or not item.get('revision_key'):return
        state=self.state(item['content_key']);state.setdefault('updated',{})[item['revision_key']]=item.get('version');self.save(item['content_key'],state)
    def decorate(self,item,latest=None,installed=None):
        result=dict(item);notice=latest or item;state=self.state(item.get('content_key'));revision=notice.get('revision_key');opened=state.get('opened',{})
        if not revision:return result
        if revision in state.get('updated',{}):label='updated'
        elif revision in opened or notice.get('version') and any(v and version(v)>=version(notice['version']) for v in opened.values()):label='viewed'
        elif opened or installed and notice.get('version') and version(notice['version'])>version(installed):label='new_version'
        else:label='new'
        result['novelty']=label;result['novelty_revision']=revision
        if latest and latest.get('revision_key')!=item.get('revision_key'):result['update_available']=dict(latest)
        return result
