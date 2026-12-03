"""Assigned catalogue art; permanent, source-scoped data, separate from covers."""
from __future__ import absolute_import,division,unicode_literals
import copy,hashlib,json,os,struct,threading,uuid
from .compat import atomic_write,json_bytes,makedirs,text_type,integer_types,urljoin,urlsplit,open_vfs
from .gateway import load_json
from .storage import safe_relative
from .errors import TenyError,require

SECTIONS=('film','slides','theatre','hands')
ALIASES={'for-adults':'adults','skazki':'fairy-tales','dlya-vzroslyh':'adults'}
def object_value(value):return value if isinstance(value,dict) else {}

def section(kind):return 'hands' if kind in ('hands','lesson','figure') else 'film' if kind=='video' else kind
def localized(values,language):
    values=values or {};language=language.replace('_','-').split('-')[0]
    return values.get(language) or values.get('en') or values.get('ru') or ''
def descriptor(value):
    if not isinstance(value,dict):return False
    url=value.get('url','')
    if not isinstance(url,text_type):return False
    try:parsed=urlsplit(url)
    except ValueError:return False
    return isinstance(value.get('revision'),integer_types) and not isinstance(value['revision'],bool) and value['revision']>0 and value.get('width')==512 and value.get('height')==288 and value.get('mime')=='image/webp' and isinstance(url,text_type) and not parsed.scheme and not parsed.netloc and not parsed.query and not parsed.fragment and url.startswith(('/catalog/rubrics/images/','/catalog/collections/images/')) and '..' not in url.split('/')

def validate_webp(path):
    # Container/dimension validation only; the Kodi texture decoder owns pixels.
    with open(path,'rb') as stream:data=stream.read()
    require(len(data)>=30 and data[:4]==b'RIFF' and data[8:12]==b'WEBP' and struct.unpack('<I',data[4:8])[0]+8==len(data),'artwork.invalid_image')
    offset=12;dimensions=None;frames=0
    while offset<len(data):
        require(offset+8<=len(data),'artwork.invalid_image')
        tag=data[offset:offset+4];size=struct.unpack('<I',data[offset+4:offset+8])[0];body=data[offset+8:offset+8+size]
        require(len(body)==size and tag not in (b'ANIM',b'ANMF'),'artwork.invalid_image')
        if tag==b'VP8X':
            require(size==10 and not (bytearray(body)[0]&2),'artwork.invalid_image')
            dimensions=(1+sum(bytearray(body)[4+i]<<(8*i) for i in range(3)),1+sum(bytearray(body)[7+i]<<(8*i) for i in range(3)))
        elif tag==b'VP8 ':
            require(size>=10 and body[3:6]==b'\x9d\x01\x2a','artwork.invalid_image');frames+=1
            width,height=struct.unpack('<HH',body[6:10]);dimensions=dimensions or (width&16383,height&16383)
        elif tag==b'VP8L':
            require(size>=5 and body[:1]==b'\x2f','artwork.invalid_image');frames+=1
            bits=struct.unpack('<I',body[1:5])[0];dimensions=dimensions or (1+(bits&16383),1+((bits>>14)&16383))
        offset+=8+size+(size&1)
    require(offset==len(data) and frames==1 and dimensions==(512,288),'artwork.invalid_image')

class CatalogArt(object):
    def __init__(self,module_root,profile,scope='public',base='https://tenireel.ru',fetcher=None,changed=None):
        self.bundled=os.path.join(module_root,'resources','catalog-art');self.initial=object_value(load_json(os.path.join(self.bundled,'index.json'),{}))
        self.scope,self.base,self.fetcher=scope,base,fetcher;self.lock=threading.RLock()
        self.changed=changed or (lambda:None)
        self.root=os.path.join(profile,'catalog-resources',hashlib.sha256(scope.encode('utf8')).hexdigest());makedirs(self.root)
        self.state=object_value(load_json(os.path.join(self.root,'state.json'),{}));self.bindings=object_value(self.state.get('bindings'))
        self.rubrics=object_value(self.initial.get('rubrics'));updated=object_value(self.state.get('rubrics'))
        if updated.get('schema')=='teny-rubrics-1' and updated.get('revision',0)>=self.rubrics.get('revision',0):self.rubrics=updated
        self.collections=dict(object_value(self.state.get('collections')));self.files={}
        for row in self.initial.get('files',[]):
            if not row['url'].startswith('/catalog/rubrics/images/'):continue
            path=os.path.join(self.bundled,safe_relative(row['file']))
            if os.path.isfile(path):self.files[row['url']]=path
    def save(self):
        self.state.update(rubrics=self.rubrics,collections=self.collections,bindings=self.bindings)
        atomic_write(os.path.join(self.root,'state.json'),json_bytes(self.state))
    def path(self,image):
        if not descriptor(image):return None
        url=image['url'];path=os.path.join(self.root,hashlib.sha256(url.encode('utf8')).hexdigest()+'.webp')
        return path if os.path.isfile(path) else self.files.get(url)
    def resolve(self,key,image):
        with self.lock:
            current=self.path(image)
            if current:return current
            return self.path(self.bindings.get(key))
    def rubric(self,kind,ident):
        kind=section(kind);ident=ALIASES.get(ident,ident)
        return next((row for row in self.rubrics.get('items',[]) if row.get('id')==ident and kind in row.get('sections',[])),{})
    def rubric_image(self,kind,ident):
        kind=section(kind);ident=ALIASES.get(ident,ident);row=self.rubric(kind,ident);key='rubric:'+kind+':'+ident
        image=row.get('images',{}).get(kind) or row.get('image');ready=self.resolve(key,image)
        if ready:return ready
        old=next((r for r in self.initial.get('rubrics',{}).get('items',[]) if r.get('id')==ident),{})
        return self.path(old.get('images',{}).get(kind) or (old.get('image') if kind in old.get('sections',[]) else None))
    def collection(self,kind,ident):return self.collections.get(section(kind)+':'+ident,{})
    def collection_image(self,kind,ident):
        key=section(kind)+':'+ident;image=self.collections.get(key,{}).get('image')
        return self.resolve('collection:'+key,image)
    def receive(self,key,image,cancel=None):
        if not descriptor(image):return
        with self.lock:
            if self.path(image):self.bindings[key]=image;self.save();return
        transfer=None
        try:
            transfer=self.fetcher.download(urljoin(self.base,image['url']),cancel=cancel,priority=10)
            require(transfer.get('http_status',200) in (200,206),'artwork.unavailable');validate_webp(transfer['path'])
            if cancel and cancel():raise TenyError('job.cancelled')
            with open(transfer['path'],'rb') as stream:raw=stream.read()
            with self.lock:
                path=os.path.join(self.root,hashlib.sha256(image['url'].encode('utf8')).hexdigest()+'.webp');atomic_write(path,raw)
                self.bindings[key]=image;self.save()
            self.changed()
        except (TenyError,IOError,OSError,ValueError,TypeError):
            if cancel and cancel():raise TenyError('job.cancelled')
        finally:
            if transfer:self.fetcher.discard(transfer)
    def refresh(self,manifest,cancel=None):
        metadata=object_value(manifest.get('rubrics') or object_value(manifest.get('resources')).get('rubrics'))
        if metadata.get('revision',0)>self.rubrics.get('revision',0):
            response=self.fetcher.json(urljoin(self.base,'/catalog/rubrics.json'),cancel)
            value=response.get('value') or {};items=value.get('items')
            require(value.get('schema')=='teny-rubrics-1' and isinstance(items,list) and value.get('revision',0)>=metadata['revision'] and len(set(row['id'] for row in items))==len(items),'catalog.schema')
            for row in items:require(row.get('id') and row.get('titles',{}).get('ru') and row['titles'].get('en') and row.get('sections') and set(row['sections']).issubset(SECTIONS),'catalog.schema')
            with self.lock:
                for row in self.rubrics.get('items',[]):
                    for kind,image in row.get('images',{}).items():
                        if self.path(image):self.bindings['rubric:'+kind+':'+row['id']]=image
                self.rubrics=value;self.save()
        for row in self.rubrics.get('items',[]):
            for kind in row.get('sections',[]):self.receive('rubric:'+kind+':'+row['id'],row.get('images',{}).get(kind) or row.get('image'),cancel)
    def remember(self,items,cancel=None,receive=True):
        for item in items:
            kind=section(item.get('kind'))
            if kind not in ('theatre','hands'):continue
            for row in item.get('collections',[]):
                if not row.get('id'):continue
                key=kind+':'+row['id']
                with self.lock:
                    previous=self.collections.get(key,{})
                    current=dict(previous);current.update(row)
                    if object_value(previous.get('image')).get('revision',0)>object_value(current.get('image')).get('revision',0):current['image']=previous['image']
                    self.collections[key]=current;self.save()
                if receive:self.receive('collection:'+key,current.get('image'),cancel)

    def _ready_descriptor(self,key,wanted,fallback=None):
        for image in (wanted,self.bindings.get(key),fallback):
            if self.path(image):return copy.deepcopy(image)
        return None

    def export_bundle(self,bundle,cancel=None):
        """The existing saved copy carries its art; package bytes stay exact."""
        if self.rubrics.get('schema')!='teny-rubrics-1':return
        if 'catalog-resources.json' in bundle.index['assets']:return
        snapshot=bundle.index.get('catalog_resources_snapshot')
        if not snapshot:
            with self.lock:
                rubrics=copy.deepcopy(self.rubrics);images=[]
                for row in rubrics.get('items',[]):
                    for kind in row.get('sections',[]):
                        old=next((r for r in self.initial.get('rubrics',{}).get('items',[]) if r.get('id')==row['id']),{})
                        image=self._ready_descriptor('rubric:'+kind+':'+row['id'],row.get('images',{}).get(kind) or row.get('image'),old.get('images',{}).get(kind))
                        if image:row.setdefault('images',{})[kind]=image;images.append(image)
                item=copy.deepcopy(bundle.index['metadata']);kind=section(bundle.index['kind']);groups=[]
                for part in item.get('collections',[]):
                    value=copy.deepcopy(self.collection(kind,part['id']));value.update(part)
                    image=self._ready_descriptor('collection:'+kind+':'+part['id'],self.collection(kind,part['id']).get('image'))
                    if image:value['image']=image;images.append(image)
                    groups.append(value)
                item['collections']=groups
                snapshot={'rubrics':rubrics,'kind':kind,'item':item,'images':images}
                bundle.index['catalog_resources_snapshot']=snapshot;bundle.flush()
        files=[]
        def metadata(url,name,value):
            bundle.put_data(name,json_bytes(value),'catalog-resource',cancel);files.append({'url':url,'file':name})
        metadata('/catalog/rubrics.json','resources/catalog/rubrics.json',snapshot['rubrics'])
        if snapshot['kind'] in ('theatre','hands'):
            url='/theatre/catalog.json' if snapshot['kind']=='theatre' else '/theatre/hands/catalog.json'
            metadata(url,'resources'+url,{'schema':1 if snapshot['kind']=='theatre' else 'teny-hands-catalog-1','items':[snapshot['item']]})
        seen=set()
        for image in snapshot['images']:
            if image['url'] in seen:continue
            seen.add(image['url']);source=self.path(image)
            require(source,'artwork.unavailable');name='resources/catalog-art/'+hashlib.sha256(image['url'].encode('utf8')).hexdigest()+'.webp'
            bundle.put(name,source,'catalog-resource',cancel);files.append({'url':image['url'],'file':name})
        # Publish this mapping last: every referenced file is already complete.
        bundle.put_data('catalog-resources.json',json_bytes({'schema':'teny-catalog-resources-1','files':files}),'catalog-resource',cancel)

    def import_files(self,reader,cancel=None):
        manifest=json.loads(reader('catalog-resources.json').decode('utf8'))
        require(manifest.get('schema')=='teny-catalog-resources-1' and isinstance(manifest.get('files'),list),'catalog.schema')
        files={row['url']:safe_relative(row['file']) for row in manifest['files']}
        require(len(files)==len(manifest['files']),'catalog.schema')
        def read(url):return json.loads(reader(files[url]).decode('utf8'))
        rubrics=read('/catalog/rubrics.json') if '/catalog/rubrics.json' in files else None
        if rubrics:
            require(rubrics.get('schema')=='teny-rubrics-1' and isinstance(rubrics.get('items'),list),'catalog.schema')
            require(len(set(row['id'] for row in rubrics['items']))==len(rubrics['items']),'catalog.schema')
        groups=[];assignments=[]
        for row in (rubrics or {}).get('items',[]):
            for kind in row.get('sections',[]):assignments.append(('rubric:'+kind+':'+row['id'],row.get('images',{}).get(kind) or row.get('image')))
        for url,kind in (('/theatre/catalog.json','theatre'),('/theatre/hands/catalog.json','hands')):
            if url not in files:continue
            for item in read(url).get('items',[]):
                item=dict(item,kind=kind);groups.append(item)
                for row in item.get('collections',[]):assignments.append(('collection:'+kind+':'+row['id'],row.get('image')))
        prepared=[];temporary=[]
        try:
            for key,image in assignments:
                if cancel and cancel():raise TenyError('job.cancelled')
                if not descriptor(image) or image['url'] not in files:continue
                path=os.path.join(self.root,uuid.uuid4().hex+'.import');temporary.append(path)
                atomic_write(path,reader(files[image['url']]));validate_webp(path);prepared.append((key,image,path))
            if cancel and cancel():raise TenyError('job.cancelled')
            with self.lock:
                for key,image,path in prepared:
                    with open(path,'rb') as stream:atomic_write(os.path.join(self.root,hashlib.sha256(image['url'].encode('utf8')).hexdigest()+'.webp'),stream.read())
                    self.bindings[key]=image
                if rubrics and rubrics.get('revision',0)>=self.rubrics.get('revision',0):self.rubrics=rubrics
                self.remember(groups,receive=False);self.save()
            if prepared:self.changed()
        finally:
            for path in temporary:
                if os.path.isfile(path):os.unlink(path)

    def import_bundle(self,bundle,cancel=None):
        if 'catalog-resources.json' not in bundle.index['assets']:return
        identity=hashlib.sha256(json_bytes({name:row['sha256'] for name,row in bundle.index['assets'].items() if row.get('role')=='catalog-resource'})).hexdigest()
        if identity in self.state.get('imports',[]):return
        def reader(name):
            with open(bundle.local(name,cancel),'rb') as stream:return stream.read()
        self.import_files(reader,cancel)
        with self.lock:
            self.state.setdefault('imports',[]).append(identity);self.save()

    def import_adjacent(self,path,cancel=None):
        if not path:return
        folder=path.replace('\\','/').rsplit('/',1)[0]
        def reader(name):
            stream=open_vfs(folder+'/'+safe_relative(name))
            try:return stream.read()
            finally:stream.close()
        try:
            if not reader('catalog-resources.json'):return
        except (IOError,OSError):return
        self.import_files(reader,cancel)
