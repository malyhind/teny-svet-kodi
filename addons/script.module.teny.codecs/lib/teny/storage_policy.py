"""One storage policy for local paths and Kodi VFS; no OS mount guessing."""
from __future__ import absolute_import,division,unicode_literals
import os,threading
from .compat import translate_path

def internal(profile,uri):
    if uri.startswith('special://'):uri=translate_path(uri)
    if '://' in uri:return False
    base=os.path.normcase(os.path.realpath(profile)).rstrip(os.sep);target=os.path.normcase(os.path.realpath(uri))
    return target==base or target.startswith(base+os.sep)

def destination(uri,current=''):
    uri=uri.rstrip('/\\')
    if uri==current.rstrip('/\\') or uri.replace('\\','/').rsplit('/',1)[-1].lower()=='teny':return uri
    return uri+'/Teny'

class SavedSpace(object):
    """One writer budget; inventory only known owned bundle indexes, never a disk scan."""
    def __init__(self,profile):
        self.profile=profile;self.writer=threading.RLock();self.config_lock=threading.RLock();self.roots={};self.baseline={};self.limit=0
    def configure(self,limit,roots,baseline):
        with self.config_lock:
            self.limit=limit
            for root in roots:
                if internal(self.profile,root['uri']):self.roots[root['uri']]=dict(root)
            self.baseline=dict(baseline)
    def allowance(self,root,bundle_id,cancel=None):
        if not internal(self.profile,root.uri):return None
        from .bundles import read_index,check_cancel
        from .storage import Root
        from .errors import TenyError
        with self.config_lock:limit=self.limit;roots=list(self.roots.values());baseline=dict(self.baseline)
        used={ident:value['bytes'] for ident,value in baseline.items()}
        # A newly selected internal root need not have a SQL row yet.
        roots.append({'uri':root.uri,'root_id':root.id});seen=set()
        for spec in roots:
            check_cancel(cancel);uri=os.path.realpath(spec['uri'])
            if uri in seen:continue
            seen.add(uri)
            try:owned=Root(spec['uri'],spec.get('root_id'))
            except TenyError:continue # Keep registered bytes for an unavailable old root.
            parent=owned.path('saved')
            names=os.listdir(parent) if os.path.isdir(parent) else []
            for ident,value in baseline.items():
                if os.path.realpath(value['uri'])==uri and ident not in names:used.pop(ident,None)
            for name in names:
                check_cancel(cancel)
                if len(name)!=32 or any(c not in '0123456789abcdef' for c in name):continue
                relative='saved/'+name
                try:index=read_index(owned,relative)
                except (TenyError,IOError,OSError,ValueError):continue
                if index.get('mode')!='save':continue
                assets=index.get('assets',{});pending=index.get('pending_assets',{})
                used[name]=sum(v['bytes'] for v in assets.values())+sum(v['bytes'] for k,v in pending.items() if k not in assets)
        used.pop(bundle_id,None)
        return max(0,limit-sum(used.values()))
