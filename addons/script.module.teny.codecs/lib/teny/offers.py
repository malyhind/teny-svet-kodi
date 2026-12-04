"""Published media/voice catalogues, with the same scope/lifecycle contract."""
from __future__ import absolute_import,division,unicode_literals
import hashlib,json,os,shutil,time,uuid
from .compat import integer_types,atomic_write,json_bytes,makedirs,text,text_type,urljoin,urlsplit,replace
from .errors import require,TenyError
from .identity import package_key,package_revision,key
from .formats import FEATURES

DATASETS={
 'theatre':('/theatre/catalog.json',(1,),'teny-theatre-2-draft','theatre','download_url'),
 'hands':('/theatre/hands/catalog.json',('teny-hands-catalog-1',),'teny-hands-2','hands','package_url'),
 'bank':('/theatre/hands/bank/catalog.json',('teny-hands-bank-1',),'teny-hands-figure-1','figure','package_url'),
 'film-voices':('/film-voices/catalog.json',(1,),'teny-film-voice','film-voice','download_url')}
VIEW_DATASETS=('theatre','hands','bank')
INTERVALS=dict((name,3600 if name=='film-voices' else 86400) for name in DATASETS)

def namespace(scope):return 'teny' if scope=='public' else 'teny:'+scope

def absolute(base,value):
    require(isinstance(value,text_type) and value,'catalog.package_url')
    result=urljoin(base,value);parsed=urlsplit(result)
    require(parsed.scheme in ('http','https') and parsed.hostname and not parsed.username and not parsed.password,'catalog.package_url')
    return result

def title(row,language='ru'):
    return row.get('title') or (row.get('titles') or {}).get(language) or (row.get('titles') or {}).get('ru') or next(iter((row.get('titles') or {}).values()),row.get('id',''))

def normalize(dataset,row,base,scope):
    require(isinstance(row,dict) and isinstance(row.get('id'),text_type) and row.get('version'),'catalog.identity')
    config=DATASETS[dataset];item=json.loads(json_bytes(row).decode('utf8'));schema=item.get('package_schema') or item.get('schema') or config[2]
    for field in ('path','managed_uri','bundle','copy_id','ownership','state'):item.pop(field,None)
    require(isinstance(schema,text_type),'catalog.schema')
    item.update(schema=schema,kind=config[3],catalog_dataset=dataset,namespace=namespace(scope),scope_id=scope,catalogued=True)
    if dataset=='hands':item['hands_kind']=row.get('kind','show')
    elif dataset=='bank':item['hands_kind']='figure'
    item['standard_version']=row.get('standard_version','1.0.0' if dataset in ('bank','film-voices') else '2.0.0' if dataset=='hands' else '0.2.0')
    source=row.get(config[4]) or row.get('package_url') or row.get('url')
    item['download_url']=absolute(base,source);item['title']=title(row)
    if row.get('cover_url'):item['cover']=absolute(base,row['cover_url'])
    if isinstance(row.get('source'),dict):item['attribution']=row['source'];item['source']='site'
    item['content_key']=package_key(schema,item['namespace'],item['id']);item['revision_key']=package_revision(item)
    item['unsupported_features']=sorted(set(row.get('required_features',[]))-FEATURES)
    from .collections import validate
    validate(item)
    size=row.get('size_bytes');require(size is None or isinstance(size,integer_types) and size>0,'catalog.package_size')
    item['size_bytes']=size
    if dataset=='film-voices':
        from .sources import binding
        item['base']=binding(item.get('base'))
        require(isinstance(item.get('tracks',[]),list),'voice.identity')
        for track in item.get('tracks',[]):require(isinstance(track,dict),'voice.identity')
    for voice in item.get('voice_packs',[]):
        require(voice.get('id') and voice.get('version') and voice.get('base'),'voice.identity')
        voice['download_url']=absolute(base,voice['download_url'])
    return item

class Offers(object):
    def __init__(self,profile,scope,fetcher,base,clock=None):
        self.profile,self.scope,self.fetcher,self.base=profile,scope,fetcher,base;self.clock=clock or time.time
        self.folder=os.path.join(profile,'catalog','offers',key('scope',scope).split(':')[-1]);makedirs(self.folder);self.busy=False
    def _read(self,name,suffix=''):
        try:
            with open(os.path.join(self.folder,name+suffix+'.json'),'rb') as stream:return json.loads(stream.read().decode('utf8'))
        except (IOError,OSError,ValueError):return None
    def items(self,datasets=VIEW_DATASETS):
        out=[]
        for name in datasets:
            saved=self._read(name)
            if saved and saved.get('scope_id')==self.scope:out.extend(saved['items'])
        return out
    def update_snapshot(self):
        # A completed refresh can prepare updates without changing the open
        # browser's accepted catalogue. Capture all dependencies together.
        rows={}
        for name in DATASETS:
            value=self._read(name,'.pending') or self._read(name)
            rows[name]=value['items'] if value and value.get('scope_id')==self.scope else []
        return OffersSnapshot(rows,self.scope)
    def begin(self,manual=False,online=True,datasets=None,client_version=None):
        state=self._read('state') or {};now=self.clock()
        names=sorted(DATASETS if datasets is None else datasets);require(all(name in DATASETS for name in names),'catalog.schema')
        if self.busy or not online:return None
        old=state.get('last_attempt',-86400);attempts=dict((name,state.get('attempts',{}).get(name,old)) for name in DATASETS)
        clients=dict(state.get('client_versions',{}))
        due=[name for name in names if manual or client_version and clients.get(name)!=client_version or now-attempts.get(name,old)>=INTERVALS[name]]
        if not due:return None
        for name in due:
            attempts[name]=now
            if client_version:clients[name]=client_version
        self.busy=True;state.update(last_attempt=now,attempts=attempts,client_versions=clients,state='checking');atomic_write(os.path.join(self.folder,'state.json'),json_bytes(state))
        return {'scope_id':self.scope,'attempt':now,'datasets':due}
    def fetch(self,request,cancel=None,progress=None):
        require(request['scope_id']==self.scope,'catalog.stale_scope');results=[];errors=[]
        names=request.get('datasets',sorted(DATASETS));require(all(name in DATASETS for name in names),'catalog.schema')
        for index,name in enumerate(names):
            config=DATASETS[name]
            if cancel and cancel():raise TenyError('job.cancelled')
            previous=self._read(name);headers={}
            if previous:
                if previous.get('etag'):headers['If-None-Match']=previous['etag']
                elif previous.get('last_modified'):headers['If-Modified-Since']=previous['last_modified']
            try:
                response=self.fetcher.json(urljoin(self.base,config[0]),cancel,headers)
                if response['status']==304:
                    require(previous is not None,'catalog.empty_304')
                    if getattr(self,'resources',None):self.resources.remember(previous['items'],cancel)
                    continue
                value=response['value'];require(isinstance(value,dict) and value.get('schema') in config[1] and isinstance(value.get('items'),list),'catalog.schema')
                items=[normalize(name,row,self.base,self.scope) for row in value['items']]
                identities=[(i['id'],i['version']) for i in items];require(len(set(identities))==len(identities),'catalog.duplicate_version')
                if getattr(self,'resources',None):self.resources.remember(items,cancel)
                snapshot={'scope_id':self.scope,'dataset':name,'items':items,'revision':hashlib.sha256(json_bytes(value)).hexdigest(),'etag':response['headers'].get('etag'),'last_modified':response['headers'].get('last-modified')}
                staging=os.path.join(self.folder,name+'.'+uuid.uuid4().hex+'.staging');atomic_write(staging,json_bytes(snapshot));results.append({'dataset':name,'path':staging,'revision':snapshot['revision']})
            except TenyError as error:
                if error.code=='job.cancelled':self.dispose({'results':results});raise
                errors.append({'dataset':name,'error':error.as_dict()})
            except (IOError,OSError,ValueError) as error:errors.append({'dataset':name,'error':{'code':'catalog.fetch','message':text(error)}})
            if progress:progress(index+1,len(names))
        return {'scope_id':self.scope,'results':results,'errors':errors}
    def finish(self,result=None,error=None):
        self.busy=False
        if result:
            require(result['scope_id']==self.scope,'catalog.stale_scope')
            for entry in result['results']:replace(entry['path'],os.path.join(self.folder,entry['dataset']+'.pending.json'))
        state=self._read('state') or {};state.update(state='error' if error else 'pending',errors=(result or {}).get('errors',[]))
        if error:state['errors'].append(error)
        atomic_write(os.path.join(self.folder,'state.json'),json_bytes(state))
    def enter(self):
        changed=False
        for name in DATASETS:
            pending=os.path.join(self.folder,name+'.pending.json')
            if not os.path.isfile(pending):continue
            value=self._read(name,'.pending');require(value and value.get('scope_id')==self.scope,'catalog.stale_scope')
            replace(pending,os.path.join(self.folder,name+'.json'));changed=True
        return changed
    @staticmethod
    def dispose(result):
        for entry in result.get('results',[]):
            if os.path.isfile(entry['path']):os.unlink(entry['path'])
    def exact(self,ident,version=None,dataset=None):
        matches=[i for i in self.items((dataset,) if dataset else tuple(DATASETS)) if i['id']==ident and (version is None or i['version']==version)]
        if not matches:return None
        from .catalog import version_order
        return dict(max(matches,key=lambda i:version_order(i['version'])))
    def voices(self,base):
        rows=self.items(('film-voices',))
        for item in self.items(('theatre','hands')):
            for voice in item.get('voice_packs',[]):
                v=dict(voice,kind='voice',schema='teny-theatre-voice-1-draft',namespace=namespace(self.scope),scope_id=self.scope,catalog_dataset='voice',standard_version=item['standard_version'])
                v['content_key']=package_key(v['schema'],v['namespace'],v['id']);v['revision_key']=package_revision(v);rows.append(v)
        return [row for row in rows if row.get('base')==base]

class OffersSnapshot(Offers):
    def __init__(self,rows,scope):self.rows,self.scope=rows,scope
    def items(self,datasets=VIEW_DATASETS):return [dict(item) for name in datasets for item in self.rows.get(name,[])]
