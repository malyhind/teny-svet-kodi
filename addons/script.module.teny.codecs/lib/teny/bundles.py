"""Immutable managed generations and actor-only registration of complete bundles."""
from __future__ import absolute_import,division,unicode_literals
import hashlib,json,os,shutil,threading,uuid
from .compat import atomic_write,json_bytes,makedirs,open_vfs,text
from .errors import require,TenyError
from .storage import Root,safe_relative,file_digest

SCHEMA='teny-managed-bundle-1'
def check_cancel(cancel):
    if cancel and cancel():raise TenyError('job.cancelled')

def read_index(root,relative):
    value=json.loads(root.read(safe_relative(relative)+'/bundle.json').decode('utf8'))
    require(value.get('schema')==SCHEMA and value.get('root_id')==root.id and value.get('relative')==relative,'storage.invalid_bundle')
    return value

class PortableRoot(Root):
    """Read an existing bundle folder without changing its external marker."""
    def __init__(self,path,index):
        self.uri=path.replace('\\','/').rsplit('/',1)[0];self.remote='://' in self.uri
        self.id=index['root_id'];self.logical=safe_relative(index['relative']);self.bundle_id=index['bundle_id']
    def path(self,relative=''):
        if not relative or relative==self.logical:return self.uri
        require(relative.startswith(self.logical+'/'),'storage.invalid_bundle')
        return self.uri+'/'+safe_relative(relative[len(self.logical)+1:])
    def verify(self):
        stream=open_vfs(self.uri+'/bundle.json')
        try:value=json.loads(stream.read().decode('utf8'))
        finally:stream.close()
        require(value.get('schema')==SCHEMA and value.get('root_id')==self.id and value.get('bundle_id')==self.bundle_id,'storage.invalid_bundle')
        return True

class Bundle(object):
    """A worker lease owns only this UUID directory. No database is reachable."""
    def __init__(self,root,relative,index,cache,fetcher=None):
        self.root,self.relative,self.index,self.cache,self.fetcher=root,relative,index,cache,fetcher
        self.lock=threading.RLock();self.asset_locks={};self.reserved={};self.kept=False;makedirs(cache)
    @classmethod
    def create(cls,root,scope,mode,cache,fetcher=None):
        root.verify();root.probe();ident=uuid.uuid4().hex;relative=('saved/' if mode=='save' else 'temp/')+ident
        root.mkdir(relative)
        value={'schema':SCHEMA,'bundle_id':ident,'root_id':root.id,'relative':relative,'scope_id':scope,'mode':mode,'complete':False,'assets':{},'packages':[],'voices':[],'bank':{},'state':'preparing'}
        lease=cls(root,relative,value,os.path.join(cache,ident),fetcher);lease.flush();return lease
    @classmethod
    def load(cls,uri,root_id,relative,cache,fetcher=None):
        root=Root(uri,root_id);value=read_index(root,relative)
        return cls(root,relative,value,os.path.join(cache,value['bundle_id']),fetcher)
    @classmethod
    def portable(cls,path,cache,fetcher=None):
        stream=open_vfs(path)
        try:value=json.loads(stream.read().decode('utf8'))
        finally:stream.close()
        require(value.get('schema')==SCHEMA,'storage.invalid_bundle');root=PortableRoot(path,value);root.verify()
        result=cls(root,value['relative'],value,os.path.join(cache,value['bundle_id']),fetcher);result.keep();result.validate(complete=bool(value.get('complete')))
        return result
    def flush(self):
        with self.lock:self.root.verify();self.root.write(self.relative+'/bundle.json',json_bytes(self.index))
    def asset_lock(self,name):
        with self.lock:return self.asset_locks.setdefault(name,threading.RLock())
    def _asset(self,name):return self.relative+'/'+safe_relative(name)
    def put(self,name,source,role,cancel=None,progress=None):
        with self.asset_lock(name):
            name=safe_relative(name);check_cancel(cancel)
            expected={'bytes':os.path.getsize(source),'sha256':file_digest(source),'role':role}
            with self.lock:
                previous=self.index['assets'].get(name)
                budget=self.index.get('budget');used=sum(v['bytes'] for k,v in self.index['assets'].items() if k!=name)
            if previous:
                require(previous['sha256']==expected['sha256'] and previous['bytes']==expected['bytes'],'format.immutable_release_conflict')
                self.local(name,cancel);return name
            with self.lock:
                reservations={key:value['bytes'] for key,value in self.index.get('pending_assets',{}).items()};reservations.update(self.reserved)
                used=sum(v['bytes'] for v in self.index['assets'].values())+sum(value for key,value in reservations.items() if key not in self.index['assets'] and key!=name)
                if budget is not None:require(used+expected['bytes']<=budget,'storage.quota')
                self.reserved[name]=expected['bytes']
                if self.index['mode']=='save':
                    self.index.setdefault('pending_assets',{})[name]=expected;self.flush()
            try:
                self.root.copy_in(source,self._asset(name),cancel,progress)
                # Verify the actual target bytes, including non-atomic VFS writes.
                verify=os.path.join(self.cache,'verify-'+uuid.uuid4().hex)
                try:self.root.copy_out(self._asset(name),verify,cancel,expected)
                finally:
                    if os.path.isfile(verify):os.unlink(verify)
                with self.lock:
                    self.index['assets'][name]=expected;self.index.get('pending_assets',{}).pop(name,None);self.flush()
                return name
            finally:
                with self.lock:self.reserved.pop(name,None)

    def put_data(self,name,data,role,cancel=None):
        path=os.path.join(self.cache,'input-'+uuid.uuid4().hex)
        try:atomic_write(path,data);return self.put(name,path,role,cancel)
        finally:
            if os.path.isfile(path):os.unlink(path)
    def local(self,name,cancel=None):
        name=safe_relative(name)
        with self.lock:expected=self.index['assets'].get(name)
        require(expected,'storage.asset_missing',asset=name)
        target=os.path.join(self.cache,*name.split('/'))+expected.get('extension','')
        if os.path.isfile(target) and os.path.getsize(target)==expected['bytes'] and file_digest(target)==expected['sha256']:return target
        self.root.copy_out(self._asset(name),target,cancel,expected);return target
    def validate(self,cancel=None,complete=True):
        self.root.verify();require(self.index.get('content_key') and self.index.get('revision_key'),'storage.incomplete_bundle')
        if complete:require(self.index.get('complete') is True,'storage.incomplete_bundle')
        if complete:require(not self.index.get('video_remote'),'storage.offline_incomplete')
        for name in list(self.index['assets']):check_cancel(cancel);self.local(name,cancel)
        original=self.index.get('original')
        if complete and original:
            if self.index.get('source_type')=='original':require(all('frames/%06d'%i in self.index['assets'] for i in range(len(original.get('frames',[])))),'storage.offline_incomplete')
            require(not self.missing_archive_audio(),'storage.offline_incomplete')
        for voice in self.index.get('voices',[]):
            if complete:require(voice.get('package') in self.index['assets'],'storage.offline_incomplete')
        return True
    def missing_archive_audio(self):
        original=self.index.get('original') or {};embedded=self.index.get('metadata',{}).get('archive_audio',[]) if self.index.get('source_type')=='package' else []
        return [i for i,url in enumerate(original.get('archive_audio',[])) if url and 'archive/%06d.mp3'%i not in self.index['assets'] and not (i<len(embedded) and embedded[i])]
    def remove_voice(self,key):
        require(any(v.get('key')==key for v in self.index['voices']),'voice.not_available')
        prefix='voices/'+safe_relative(key)+'/'
        with self.lock:
            self.index['voices']=[v for v in self.index['voices'] if v.get('key')!=key]
            self.index['packages']=[p for p in self.index['packages'] if not p.get('asset','').startswith(prefix)]
            self.index['assets']={name:value for name,value in self.index['assets'].items() if not name.startswith(prefix)}
            # Publish the dependency change before unlinking owned files.
            self.flush()
        for relative in ('voices/'+key,):
            if self.root.exists(self.relative+'/'+relative):self.root.remove_tree(self.relative+'/'+relative)
        # Mixes/PCM in this copy can contain the removed recording. Source
        # archives, other voices, bank assets and other copies remain intact.
        for relative in ('voices/'+key,'voice-runtime/'+key,'audio-layers','audio-pcm'):
            path=os.path.join(self.cache,*relative.split('/'))
            if os.path.isdir(path) and not os.path.islink(path):shutil.rmtree(path)
        return True
    def keep(self):self.kept=True
    def close(self):
        if self.kept:return
        # A lease never removes an older generation or a user's original.
        try:
            current=read_index(self.root,self.relative)
            require(current['bundle_id']==self.index['bundle_id'],'storage.not_owned')
            self.root.remove_tree(self.relative)
        except (IOError,OSError,TenyError) as error:
            self.cleanup_error=error
        finally:
            if os.path.isdir(self.cache):shutil.rmtree(self.cache)
    def descriptor(self):
        return {'uri':self.root.uri,'root_id':self.root.id,'relative':self.relative,'bundle_id':self.index['bundle_id'],'scope_id':self.index['scope_id']}

class BundleRegistry(object):
    """Actor-only SQL owner. File preparation and verification run on workers."""
    def __init__(self,db,profile):self.db,self.profile=db,profile
    def root_spec(self,mode,prefs):
        if mode=='save':
            uri=prefs.get('save_folder',author=None) or os.path.join(self.profile,'storage')
            saved=prefs.get('save_root',author={}) or {};ident=saved.get('root_id') if saved.get('uri')==uri else None
        else:uri=os.path.join(self.profile,'cache','media');ident=None
        rows=self.db.query('SELECT root_id FROM roots WHERE uri=?',(uri,))
        if ident is None and rows:ident=rows[0]['root_id']
        return {'uri':uri,'root_id':ident}
    def commit(self,bundle,policy=None,prefs=None,collection=None):
        with bundle.lock:value=json.loads(json_bytes(bundle.index).decode('utf8'))
        require(value['state'] in ('ready','viewable'),'storage.incomplete_bundle')
        require(value['mode']!='save' or value['complete'],'storage.offline_incomplete')
        bundle.root.verify();metadata=dict(value['metadata'])
        for field in ('general_card','catalog_collection','collection_id','kids_included'):metadata.pop(field,None)
        metadata['package_kind']=metadata.get('kind');metadata['kind']='film' if value['kind']=='video' else value['kind']
        if value['kind'] in ('hands','figure','lesson'):metadata['hands_kind']='figure' if value['kind']=='figure' else metadata.get('package_kind','show')
        if policy:require(policy.allowed(dict(metadata,content_key=value['content_key']),collection),'policy.denied')
        ck,rk=value['content_key'],value['revision_key'];release=ck+'/'+rk
        prior=self.db.query('SELECT metadata_json FROM releases WHERE release_key=?',(release,))
        if prior:
            digest=json.loads(prior[0]['metadata_json']).get('_source_sha256')
            require(not digest or not value.get('source_digest') or digest==value['source_digest'],'format.immutable_release_conflict')
        metadata['_source_sha256']=value.get('source_digest')
        metadata.update(_scope_id=value['scope_id'],namespace=value.get('namespace','teny'),bundle=bundle.descriptor())
        metadata['available_voices']=value.get('voices',[])
        provenance={'scope_id':value['scope_id'],'bundle':bundle.descriptor(),'source_digest':value.get('source_digest'),'complete':value['complete'],'available_voices':value.get('voices',[])}
        old=self.db.query('SELECT provenance_json FROM copies WHERE release_key=?',(release,))
        for row in old:
            prior=json.loads(row['provenance_json']);digest=prior.get('source_digest')
            require(not digest or not value.get('source_digest') or digest==value['source_digest'],'format.immutable_release_conflict')
        ident='bundle:'+value['bundle_id'];ownership='managed-saved' if value['mode']=='save' else 'managed-temp'
        with self.db.transaction() as con:
            con.execute('INSERT OR REPLACE INTO roots VALUES(?,?,?,?,?)',(bundle.root.id,bundle.root.uri,'vfs' if bundle.root.remote else 'local',1,json_bytes({'atomic_rename':False if bundle.root.remote else True}).decode('utf8')))
            con.execute('INSERT OR IGNORE INTO works VALUES(?,?,?,?,?)',(ck,metadata['kind'],value.get('namespace','teny'),metadata['id'],json_bytes(metadata).decode('utf8')))
            con.execute('INSERT OR REPLACE INTO releases VALUES(?,?,?,?,?,?,?)',(release,ck,rk,metadata.get('id'),metadata.get('version'),metadata.get('script_revision'),json_bytes(metadata).decode('utf8')))
            con.execute('INSERT OR REPLACE INTO copies VALUES(?,?,?,?,?,?,?,?)',(ident,release,bundle.root.id,bundle.root.path(bundle.relative),ownership,'ready' if value['complete'] else 'viewable',sum(a['bytes'] for a in value['assets'].values()),json_bytes(provenance).decode('utf8')))
            for dependency in value['packages'][1:]:
                d=dict(dependency['metadata']);d['_source_sha256']=dependency.get('sha256');dc,dr=dependency['content_key'],dependency['revision_key'];dep=dc+'/'+dr
                prior=con.execute('SELECT metadata_json FROM releases WHERE release_key=?',(dep,)).fetchone()
                if prior:
                    digest=json.loads(prior[0]).get('_source_sha256')
                    require(not digest or not dependency.get('sha256') or digest==dependency['sha256'],'format.immutable_release_conflict')
                con.execute('INSERT OR IGNORE INTO works VALUES(?,?,?,?,?)',(dc,dependency['kind'],value.get('namespace','teny'),d['id'],json_bytes(d).decode('utf8')))
                con.execute('INSERT OR IGNORE INTO releases VALUES(?,?,?,?,?,?,?)',(dep,dc,dr,d['id'],d.get('version'),d.get('script_revision'),json_bytes(d).decode('utf8')))
                con.execute('INSERT OR IGNORE INTO dependencies VALUES(?,?,?)',(release,dep,dependency.get('role','bank')))
            if value['complete'] and value['mode']=='save':con.execute('UPDATE history SET copy_id=? WHERE content_key=? AND revision_key=?',(ident,ck,rk))
        if prefs and value['mode']=='save':prefs.set('save_root',{'uri':bundle.root.uri,'root_id':bundle.root.id})
        bundle.keep();return ident
    def receipt(self,copy_id,scope):
        rows=self.db.query('SELECT * FROM copies WHERE copy_id=?',(copy_id,));require(rows,'storage.copy_missing');row=rows[0]
        value=json.loads(row['provenance_json']);require(value.get('scope_id',scope)==scope,'storage.wrong_scope')
        receipt=value.get('bundle')
        if receipt:
            roots=self.db.query('SELECT uri FROM roots WHERE root_id=?',(receipt['root_id'],))
            if roots:receipt=dict(receipt,uri=roots[0]['uri'])
        return receipt
    def remove(self,copy_id,scope,cache):
        receipt=self.receipt(copy_id,scope);require(receipt,'storage.not_owned')
        root=Root(receipt['uri'],receipt['root_id']);relative=safe_relative(receipt['relative'])
        require(relative in ('saved/'+receipt['bundle_id'],'temp/'+receipt['bundle_id']),'storage.not_owned')
        try:
            if root.exists(relative):root.remove_tree(relative)
        except (OSError,IOError,TenyError):
            with self.db.transaction() as con:con.execute("UPDATE copies SET state='delete_failed' WHERE copy_id=?",(copy_id,))
            raise
        local=os.path.join(cache,receipt['bundle_id'])
        if os.path.isdir(local):shutil.rmtree(local)
        with self.db.transaction() as con:con.execute('DELETE FROM copies WHERE copy_id=?',(copy_id,))
        return True
    def temporary(self,scope,protected=(),protect_favorites=True):
        result=[]
        favorites=set(r['content_key'] for r in self.db.query('SELECT content_key FROM favorites')) if protect_favorites else set()
        needed=set(r['dependency_release'] for r in self.db.query("SELECT dependencies.dependency_release FROM dependencies JOIN copies ON copies.release_key=dependencies.owner_release WHERE copies.state IN ('ready','viewable')"))
        for row in self.db.query("SELECT copies.*,releases.content_key,releases.metadata_json FROM copies JOIN releases USING(release_key) WHERE ownership='managed-temp'"):
            if row['copy_id'] in protected:continue
            if row['content_key'] in favorites or row['release_key'] in needed:continue
            info=json.loads(row['provenance_json'])
            voices=info.get('available_voices',json.loads(row['metadata_json']).get('available_voices',[]))
            if any(v.get('package') for v in voices):continue
            if info.get('scope_id')==scope:result.append(row['copy_id'])
        return result
