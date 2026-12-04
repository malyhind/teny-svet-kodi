# -*- coding: utf-8 -*-
from __future__ import absolute_import, division, unicode_literals
import gzip
import json
import os
import sqlite3
import re
import uuid
import time
from .compat import text,json_bytes,atomic_write,urljoin,makedirs,replace
from .errors import require,TenyError
from .identity import archive_key,archive_revision,key
from .rubrics import item_topics,topic_id,topic_title
from .sources import pdf_only

SOUND_TYPES=('archive','authored','reviewed_synthesis','machine','unknown')

def scope_file(scope):return 'public' if scope=='public' else 'scope-'+key('catalog-file',scope).split(':')[-1]

def sound_types(item):
    result=set(item.get('sound_types',[]))
    if item.get('has_archive_audio'):result.add('archive')
    if item.get('has_authored_voice'):result.add('authored')
    if item.get('has_reviewed_synthesis'):result.add('reviewed_synthesis')
    if item.get('has_machine_voice'):result.add('machine')
    if item.get('has_voice') and not result:result.add('unknown')
    playback=item.get('playback') or {}
    if isinstance(playback,dict) and playback.get('archive_audio'):result.add('archive')
    for voice in item.get('voices',[]):
        if voice.get('method')=='recorded':result.add('authored')
        elif voice.get('method')=='synthesized':result.add('reviewed_synthesis' if voice.get('reviewed') is True else 'machine')
        else:result.add('unknown')
    return result

def matches(item,query,resources=None):
    if query.get('series'):
        from .collections import membership
        if not membership(item,query['series']):return False
        if query.get('series_namespace') and item.get('namespace','teny')!=query['series_namespace']:return False
    types=set(query.get('sound_types',[]))
    if types and not types.intersection(sound_types(item)):return False
    if query.get('with_sound') and not sound_types(item):return False
    hands_kind=item.get('hands_kind') or ('figure' if item.get('kind')=='figure' else 'lesson' if item.get('kind')=='lesson' or item.get('package_kind')=='lesson' else 'show')
    if query.get('hand_type') and hands_kind!=query['hand_type']:return False
    for name in ('kind','year','author','artist','hands_kind'):
        if name=='kind' and query.get(name)=='hands' and item.get('kind') in ('hands','figure','lesson'):continue
        if name=='kind' and query.get(name)=='film' and item.get('kind')=='video':continue
        if query.get(name) not in (None,'','all') and text(item.get(name,'')).lower()!=text(query[name]).lower():return False
    if query.get('topic'):
        if topic_id(query['topic'],resources) not in item_topics(item,resources):return False
    if query.get('source') and query['source']!=item.get('source'):return False
    initial=query.get('initial')
    if initial:
        first=item.get('initial') or item.get('title','')[:1].upper()
        if initial=='#' and not first.isdigit() or initial=='A–Z' and not ('A'<=first<='Z') or initial not in ('#','A–Z') and initial!=first:return False
    words=re.findall(r'[^\W_]+',norm(query.get('q','')),re.UNICODE)
    haystack=norm(' '.join(text(item.get(k,'')) for k in ('title','author','artist','year')))
    return all(word in haystack for word in words)

class Catalog(object):
    def __init__(self,module_root,database,policy,profile):
        self.module_root,self.db,self.policy,self.profile=module_root,database,policy,profile
        self.bundled=[];self.offers=None;self.unavailable_copies=set();self.availability_revision=0
        self.replaced_bundled_copies=set()
        path=os.path.join(module_root,'resources/bundled/index.json')
        if os.path.isfile(path):
            with open(path,'rb') as stream:self.bundled=json.loads(stream.read().decode('utf8'))['items']
            for item in self.bundled:
                item['path']=os.path.join(module_root,'resources/bundled',item['path'])
                item.update(bundled=True,ownership='bundled',state='ready',offline_complete=True,copy_id='bundled:'+item['id']+':'+item.get('version','0'))
        self.archive_path=os.path.join(profile,'catalog','public.sqlite')
        self.bundled_archive=os.path.join(module_root,'resources/catalog/catalog.sqlite')
        self.scope='public'
        from .edition_state import EditionState
        self.editions=EditionState(database)

    def package_items(self):
        result=list(self.bundled)+(self.offers.items() if self.offers else [])
        for row in self.db.query("SELECT works.content_key,works.kind,releases.metadata_json,releases.revision_key,copies.uri,copies.copy_id,copies.ownership,copies.state,copies.root_id,copies.provenance_json FROM works JOIN releases USING(content_key) JOIN copies USING(release_key) WHERE copies.state IN ('ready','viewable') AND copies.ownership!='bundled'"):
            data=self.local_item(row)
            if data is not None:result.append(data)
        return [dict(i,source_available=False) if i.get('copy_id') in self.unavailable_copies else i for i in result if not pdf_only(i)]

    def preference(self,item):
        local=bool(item.get('managed_uri') or item.get('path') or item.get('bundled'))
        return (0 if item.get('copy_id') in self.unavailable_copies else 2) if local else 1,version_order(item.get('version','0')),bool(item.get('copy_id') and item['copy_id']==self.editions.selected(item)),item.get('ownership')=='managed-saved'

    def availability(self,missing=(),ready=None,reset=False):
        before=set(self.unavailable_copies)
        if reset:self.unavailable_copies.clear()
        self.unavailable_copies.update(missing)
        if ready:self.unavailable_copies.discard(ready)
        if before!=self.unavailable_copies:self.availability_revision+=1

    def decorate(self,item,collection=None):
        item=dict(item);item.pop('catalog_collection',None)
        if collection=='kids':item['catalog_collection']='kids'
        candidates=[i for i in (self.offers.items() if self.offers else []) if i.get('content_key')==item.get('content_key') and not i.get('unsupported_features') and not pdf_only(i) and self.policy.allowed(i,collection)]
        latest=max(candidates,key=lambda i:version_order(i.get('version'))) if candidates else None
        if latest and version_order(latest.get('version'))<=version_order(item.get('version')):latest=None
        return self.policy.kids_metadata(self.editions.decorate(item,latest,item.get('version') if item.get('managed_uri') or item.get('path') or item.get('bundled') else None))

    def collection_works(self,query=None):
        query=query or {};seen=set();result=[]
        for item in sorted(self.package_items(),key=self.preference,reverse=True):
            if item.get('content_key') in seen or item.get('kind') not in ('theatre','hands','lesson') or item.get('unsupported_features') or not self.policy.allowed(item,query.get('collection')):continue
            seen.add(item['content_key'])
            if matches(item,query,self.policy.resources):result.append(item)
        return result

    def collections(self,query=None,language='en'):
        from .collections import index
        return index(self.collection_works(query),language)

    def next_part(self,current):
        from .collections import next_part
        if not self.policy.allowed(current,current.get('catalog_collection')):return None
        item=next_part(current,self.collection_works({'collection':current.get('catalog_collection')}))
        return self.decorate(item,current.get('catalog_collection')) if item else None

    def archive(self):
        if os.path.isfile(self.archive_path):return ArchiveIndex(self.archive_path,self.namespace(),self.policy.resources)
        if self.scope=='public' and os.path.isfile(self.bundled_archive):return ArchiveIndex(self.bundled_archive,self.namespace(),self.policy.resources)
        return None

    def set_scope(self,scope):
        self.availability(reset=True);self.scope=scope;self.archive_path=os.path.join(self.profile,'catalog',scope_file(scope)+'.sqlite')

    def query(self,query,all_items=False,archive_override=None):
        from .film_voice_index import FilmVoices
        voices=FilmVoices(self.offers.items(('film-voices',)) if self.offers else [])
        shelf=query.get('view')
        require(shelf in (None,'favorites','downloaded'),'catalog.invalid_setting')
        result=self.shelf(shelf,query.get('collection')) if shelf else self.package_items()
        result=self.policy.filter([voices.decorate(i) for i in result if i.get('kind') not in ('voice','film-voice') and not i.get('unsupported_features') and not pdf_only(i)],query.get('collection'))
        # Keep the latest compatible package on a general card; exact versions remain in copies.
        result.sort(key=self.preference,reverse=True)
        seen=set();output=[]
        for item in result:
            ident=item.get('content_key') or item.get('id')
            if ident in seen:continue
            if matches(item,query,self.policy.resources):seen.add(ident);output.append(item)
        archive=archive_override or self.archive();archive_total=0
        offset=max(0,int(query.get('offset',0)));limit=2147483647 if all_items else max(1,min(500,int(query.get('limit',60))))
        if not shelf and not query.get('series') and archive and query.get('kind') in (None,'','all','film','slides'):
            remote=archive.query(dict(query,offset=0,limit=offset+limit+len(output)),self.policy,voices)
            archive_total=remote['total'];overlap=0
            for item in remote['items']:
                if item['content_key'] in seen:overlap+=1;continue
                output.append(item)
            archive_total-=len(remote['items'])
        if query.get('series'):
            from .collections import membership,positive
            output.sort(key=lambda i:(positive((membership(i,query['series']) or {}).get('part_number')),sort_key(i)))
            output=[dict(i,collection_id=query['series'],catalog_collection=query.get('collection') or 'all') for i in output]
        else:output.sort(key=lambda i:sort_key(i,query.get('sort')))
        offset=max(0,int(query.get('offset',0)));limit=2147483647 if all_items else max(1,min(500,int(query.get('limit',60))))
        return {'items':[dict(self.decorate(i,query.get('collection')),general_card=shelf!='downloaded') for i in output[offset:offset+limit]],'total':len(output)+archive_total,'offset':offset,
                'catalog_state':'ready' if archive else 'missing','scope_id':self.scope}

    def shelf(self,view,collection=None):
        if view=='favorites':rows=self.db.query('SELECT content_key FROM favorites')
        else:rows=self.db.query("SELECT releases.content_key,releases.revision_key,copies.copy_id FROM copies JOIN releases USING(release_key) WHERE copies.ownership='managed-saved' AND copies.state='ready'")
        result=[]
        for row in rows:
            try:result.append(self.find(row['content_key'],row.get('revision_key'),row.get('copy_id'),collection))
            except TenyError as error:
                if error.code not in ('storage.source_missing','catalog.item_missing','policy.denied'):raise
        return [self.editions.decorate(i) for i in result]

    def namespace(self):
        from .offers import namespace
        return namespace(self.scope)

    def local_item(self,row):
        item=json.loads(row['metadata_json']);info=json.loads(row.get('provenance_json') or '{}')
        # Navigation intent belongs to the caller, never to stored work metadata.
        for field in ('general_card','catalog_collection','collection_id','kids_included'):item.pop(field,None)
        if item.get('_scope_id') not in (None,self.scope) or info.get('scope_id') not in (None,self.scope):return None
        item.update({k:v for k,v in row.items() if k not in ('metadata_json','provenance_json')})
        # Release metadata can belong to another copy. Only this copy's
        # receipt proves that its pictures, audio and dependencies are saved.
        item.pop('offline_complete',None)
        if isinstance(info.get('complete'),bool):item['offline_complete']=info['complete'] and row.get('state')=='ready' and row.get('copy_id') not in self.unavailable_copies
        item['managed_uri']=row['uri'];item.pop('path',None)
        # A saved copy may share release metadata with an installed source file.
        # Its receipt belongs only to that copy's provenance.
        item.pop('bundle',None)
        if info.get('bundle'):item['bundle']=info['bundle']
        if 'available_voices' in info:item['available_voices']=info['available_voices']
        return None if pdf_only(item) else item

    def copies(self,content_key,edition_id=None,collection=None):
        rows=self.db.query('SELECT copies.*,releases.content_key,releases.revision_key,releases.metadata_json,releases.version,works.kind FROM copies JOIN releases USING(release_key) JOIN works USING(content_key) WHERE content_key=?',(content_key,))
        result=[]
        for row in rows:
            item=self.local_item(row)
            if item is not None and self.policy.allowed(item,collection):result.append(item)
        result.sort(key=lambda item:(version_order(item.get('version','0')),item.get('ownership')=='managed-saved'),reverse=True)
        for item in (self.offers.items() if self.offers else []):
            if item['content_key']==content_key and self.policy.allowed(item,collection):result.append(dict(item,ownership='remote',state='remote'))
        archive=self.archive()
        if archive:
            original=archive.find(content_key) if not edition_id else None
            edition_id=edition_id or (original or {}).get('edition_id')
            if edition_id:
                for item in self.policy.filter(archive.copies(edition_id),collection):
                    item.update(ownership='remote',state='remote');result.append(item)
        for item in self.bundled:
            if item.get('content_key')==content_key and self.policy.allowed(item,collection) and not any(i.get('copy_id')==item.get('copy_id') for i in result):result.append(dict(item,state='ready',ownership='bundled'))
        return [dict(self.decorate(i,collection),general_card=False) for i in result if not pdf_only(i)]

    def find(self,content_key,revision_key=None,copy_id=None,collection=None,for_settings=False):
        choices=[]
        for row in self.db.query("SELECT copies.*,works.kind,releases.metadata_json,releases.content_key,releases.revision_key FROM copies JOIN releases USING(release_key) JOIN works USING(content_key) WHERE works.content_key=? AND copies.state IN ('ready','viewable')",(content_key,)):
            item=self.local_item(row)
            if item is not None:choices.append(item)
        choices.extend(dict(item) for item in self.bundled if item.get('content_key')==content_key)
        if not copy_id:
            choices.extend(dict(item) for item in (self.offers.items() if self.offers else []) if item['content_key']==content_key)
            archive=self.archive();item=archive.find(content_key) if archive else None
            if item:choices.append(item)
        choices=[i for i in choices if not pdf_only(i) and (not copy_id or i.get('copy_id')==copy_id) and (not revision_key or i.get('revision_key')==revision_key)]
        if choices:
            if copy_id or revision_key:
                item=sorted(choices,key=self.preference,reverse=True)[0];require(for_settings or self.policy.allowed(item,collection),'policy.denied')
            else:
                choices=[i for i in choices if not i.get('unsupported_features') and (for_settings or self.policy.allowed(i,collection))];require(choices,'policy.denied');item=sorted(choices,key=self.preference,reverse=True)[0]
            return dict(self.decorate(item,collection),general_card=not (copy_id or revision_key))
        raise TenyError('storage.source_missing' if copy_id or revision_key else 'catalog.item_missing')

    def register_bundled(self):
        root_id='bundled:'+self.module_root
        with self.db.transaction() as con:
            con.execute('INSERT OR IGNORE INTO roots VALUES(?,?,?,?,?)',(root_id,self.module_root,'bundled',0,'{}'))
            for item in self.bundled:
                ck,rk=item['content_key'],item['revision_key'];release=ck+'/'+rk
                data=json_bytes(item).decode('utf8')
                con.execute('INSERT OR IGNORE INTO works VALUES(?,?,?,?,?)',(ck,item['kind'],'teny',item['id'],data))
                con.execute('INSERT OR IGNORE INTO releases VALUES(?,?,?,?,?,?,?)',(release,ck,rk,item['id'],item.get('version'),item.get('script_revision'),data))
                con.execute('INSERT OR IGNORE INTO copies VALUES(?,?,?,?,?,?,?,?)',('bundled:'+item['id']+':'+item.get('version','0'),release,root_id,item['path'],'bundled','ready',item.get('size_bytes',0),json.dumps({'sha256':item.get('sha256')})))
        self.restore_bundled_history()
        with self.db.transaction() as con:
            for item in self.bundled:
                for version in item.get('previous_bundled_versions',[]):
                    con.execute("UPDATE copies SET state='missing' WHERE copy_id=? AND ownership='bundled'",('bundled:'+item['id']+':'+version,))

    def restore_bundled_history(self):
        # A data update can replace an app-owned source path. Only explicit
        # predecessors with verified stable unit IDs may inherit its position.
        # Saved/user copies and the old history records remain independent.
        from .formats import Package
        for item in self.bundled:
            versions=item.get('previous_bundled_versions',[])
            if not versions:continue
            rows=self.db.query("SELECT h.*,r.version FROM history h JOIN releases r ON r.content_key=h.content_key AND r.revision_key=h.revision_key JOIN copies c ON c.copy_id=h.copy_id WHERE h.content_key=? AND c.ownership='bundled'",(item['content_key'],))
            rows=[row for row in rows if row['version'] in versions and row['copy_id']!=item['copy_id']]
            if not rows:continue
            package=Package(item['path'])
            try:units=package.units(item.get('language','ru'))
            finally:package.close()
            ids=[unit['id'] for unit in units]
            for row in rows:
                saved=json.loads(row['position_json']);unit_id=(saved.get('caption_state') or {}).get('unit_id')
                if unit_id in ids:index=ids.index(unit_id)
                elif not unit_id and 0<=saved.get('index',-1)<len(ids):index=saved['index']
                else:continue
                saved.update(index=index,content_key=item['content_key'],revision_key=item['revision_key'],copy_id=item['copy_id'])
                duration=units[index].get('duration_ms',0)
                saved['time_ms']=min(max(0,saved.get('time_ms',0)),duration) if duration else 0
                current=self.db.query('SELECT updated_utc FROM history WHERE content_key=? AND revision_key=?',(item['content_key'],item['revision_key']))
                with self.db.transaction() as con:
                    if not current or current[0]['updated_utc']<row['updated_utc']:
                        con.execute('INSERT OR REPLACE INTO history VALUES(?,?,?,?,?)',(item['content_key'],item['revision_key'],item['copy_id'],json_bytes(saved).decode('utf8'),row['updated_utc']))
                    con.execute("UPDATE copies SET state='missing' WHERE copy_id=? AND ownership='bundled'",(row['copy_id'],))
                self.replaced_bundled_copies.add(row['copy_id'])

def validate_catalog(path,revision=None):
    con=sqlite3.connect(path)
    try:
        require(con.execute('PRAGMA quick_check').fetchone()[0]=='ok','catalog.corrupt')
        tables={r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')")}
        require(set(('metadata','editions','copies','all_media','films','slides','topics')).issubset(tables),'catalog.schema')
        info=dict(con.execute('SELECT name,value FROM metadata'))
        require(info.get('schema')=='teny-editions-2' and info.get('revision'),'catalog.schema')
        if revision:require(info['revision']==revision,'catalog.revision')
        required={'editions':{'id','kind','normalized'},'copies':{'key','edition_id','playback'},'all_media':{'key','copy_key','kind','normalized'}}
        for table,columns in required.items():require(columns.issubset(set(r[1] for r in con.execute('PRAGMA table_info('+table+')'))),'catalog.schema')
        return info['revision']
    finally:con.close()

def collection_next(parts,current_number):
    expected=int(current_number)+1
    return next((p for p in parts if p.get('part_number')==expected and p.get('available',True)),None)

def norm(value):return text(value or '').lower().replace('ё','е').strip()
def version_order(value):return tuple(int(v) if v.isdigit() else 0 for v in re.split(r'[.\-+]',value or '0'))
def sort_key(item,sort=None):
    title=(norm(item.get('title',item.get('id',''))),text(item.get('id','')))
    match=re.match(r'^[+-]?\d+',text(item.get('year','')).strip());year=int(match.group(0)) if match else 0
    return ((-year if sort=='year_desc' else year),)+title if sort in ('year_desc','year_asc') else title

class ArchiveIndex(object):
    COPY_FIELDS='e.id AS edition_id,c.key AS copy_key,c.source,c.id,c.url,c.thumb,c.handle,c.playback,e.title,e.year,e.author,e.artist,e.rubric,e.cover,e.cover_stamp,e.refs,e.descriptions,e.provenance,e.kind,e.normalized,e.initial'
    def __init__(self,path,namespace='teny',resources=None):self.path,self.namespace,self.resources=path,namespace,resources
    def connection(self):
        require(os.path.isfile(self.path),'catalog.missing')
        con=sqlite3.connect(self.path);con.row_factory=sqlite3.Row;con.execute('PRAGMA query_only=ON');return con
    def item(self,row):
        item=dict(row);item['edition_id']=item.get('edition_id',item.get('key'));item['namespace']=self.namespace
        item['content_key']=archive_key(self.namespace,item['kind'],item['edition_id'],item['copy_key'])
        item['catalogued']=True
        for name in ('playback','refs','descriptions','provenance'):
            value=item.get(name)
            if isinstance(value,type(text(''))):
                try:item[name]=json.loads(value)
                except ValueError:raise TenyError('catalog.metadata',name)
        playback=item.get('playback') or {};base=playback.get('voice_base');media=playback.get('site_media') or {}
        if base and media.get('revision'):item['revision_key']=archive_revision(dict(base,revision=text(media['revision'])))
        item['topics']=[topic_id(t,self.resources) for t in re.split(r';\s*',item.get('rubric','')) if t]
        return item
    def query(self,query,policy,voices=None):
        kind=query.get('kind');table='slides' if kind=='slides' else 'films' if kind=='film' else 'all_media'
        conditions=['1=1'];args=[]
        for field in ('year','author','artist'):
            if query.get(field):conditions.append(field+'=?');args.append(text(query[field]))
        if query.get('topic'):
            conditions.append('key IN(SELECT key FROM topics WHERE topic=?)');args.append(topic_title(query['topic'],self.resources))
        if query.get('source'):
            conditions.append('key IN(SELECT edition_id FROM copies WHERE source=?)');args.append(query['source'])
        for word in re.findall(r'[^\W_]+',norm(query.get('q','')),re.UNICODE):
            conditions.append("normalized LIKE ? ESCAPE '\\'");args.append('%'+word.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%')
        initial=query.get('initial')
        if initial=='#':conditions.append("initial GLOB '[0-9]'")
        elif initial=='A–Z':conditions.append("initial GLOB '[A-Z]'")
        elif initial:conditions.append('initial=?');args.append(initial)
        order='CAST(year AS INTEGER) DESC,normalized,key' if query.get('sort')=='year_desc' else 'CAST(year AS INTEGER),normalized,key' if query.get('sort')=='year_asc' else 'normalized,key'
        con=self.connection();items=[];total=0;offset=max(0,int(query.get('offset',0)));limit=max(1,int(query.get('limit',60)))
        try:
            for row in con.execute('SELECT * FROM '+table+' WHERE '+' AND '.join(conditions)+' ORDER BY '+order,args):
                item=self.item(row)
                if query.get('source') and item['source']!=query['source']:
                    selected=con.execute('SELECT '+self.COPY_FIELDS+' FROM copies c JOIN editions e ON e.id=c.edition_id WHERE e.id=? AND c.source=? ORDER BY c.position LIMIT 1',(item['edition_id'],query['source'])).fetchone()
                    if selected:item=self.item(selected)
                if pdf_only(item):
                    candidates=(self.item(candidate) for candidate in con.execute('SELECT '+self.COPY_FIELDS+' FROM copies c JOIN editions e ON e.id=c.edition_id WHERE e.id=? ORDER BY c.position',(item['edition_id'],)))
                    item=next((candidate for candidate in candidates if not pdf_only(candidate) and (not query.get('source') or candidate['source']==query['source'])),None)
                    if item is None:continue
                if voices:
                    item=voices.decorate(item)
                    sound_query={name:query[name] for name in ('with_sound','sound_types') if name in query}
                    if sound_query and not matches(item,sound_query) and item['edition_id'] in voices.editions:
                        for candidate in con.execute('SELECT '+self.COPY_FIELDS+' FROM copies c JOIN editions e ON e.id=c.edition_id WHERE e.id=? ORDER BY c.position',(item['edition_id'],)):
                            candidate=voices.decorate(self.item(candidate))
                            if pdf_only(candidate):continue
                            if query.get('source') and candidate.get('source')!=query['source']:continue
                            if policy.allowed(candidate,query.get('collection')) and matches(candidate,query,self.resources):item=candidate;break
                if not policy.allowed(item,query.get('collection')) or not matches(item,query,self.resources):continue
                if offset<=total<offset+limit:items.append(item)
                total+=1
            return {'items':items,'total':total,'offset':offset}
        finally:con.close()

    def copies(self,edition):
        con=self.connection()
        try:return [item for item in (self.item(r) for r in con.execute('SELECT '+self.COPY_FIELDS+' FROM copies c JOIN editions e ON e.id=c.edition_id WHERE e.id=? ORDER BY c.position',(edition,))) if not pdf_only(item)]
        finally:con.close()
    def find(self,content_key):
        con=self.connection();selected=None
        try:
            for row in con.execute('SELECT e.id,e.kind,c.key FROM copies c JOIN editions e ON e.id=c.edition_id'):
                if archive_key(self.namespace,row['kind'],row['id'],row['key'])==content_key:selected=row['key'];break
            if selected:
                row=con.execute('SELECT '+self.COPY_FIELDS+' FROM copies c JOIN editions e ON e.id=c.edition_id WHERE c.key=?',(selected,)).fetchone()
                item=self.item(row)
                return None if pdf_only(item) else item
        finally:con.close()

class CatalogRefresh(object):
    """Schema/revision-checked snapshots are staged, then applied at section entry."""
    def __init__(self,catalog,database,network,base,clock=None,fetcher=None):
        self.fetcher=fetcher
        self.catalog,self.db,self.network,self.base=catalog,database,network,base
        self.scope=catalog.scope;self.clock=clock or time.time;self.busy=False
        with self.db.transaction() as con:con.execute('INSERT OR IGNORE INTO sources VALUES(?,?,?,?,?)',(self.scope,'catalog',base,None,'{}'))
    def revision(self,path):return validate_catalog(path) if os.path.isfile(path) else ''
    @property
    def pending(self):return os.path.join(self.catalog.profile,'catalog',scope_file(self.scope)+'.pending.sqlite')
    def begin(self,manual=False,online=True,client_version=None):
        saved=self.db.preference('catalog-network',self.scope,{})
        now=self.clock();last=saved.get('last_attempt')
        upgraded=bool(client_version and saved.get('client_version')!=client_version)
        if self.busy or not online or not manual and not upgraded and last is not None and 0<=now-last<86400:return None
        archive=self.catalog.archive();current=self.revision(archive.path) if archive else ''
        request={'scope_id':self.scope,'base':self.base,'current':max(current,self.revision(self.pending)),'attempt':now}
        saved.update(last_attempt=now,status='checking')
        if client_version:saved['client_version']=client_version
        self.db.set_preference('catalog-network',self.scope,saved)
        self.busy=True;return request
    def fetch(self,request,cancel=None,progress=None):
        result=self.fetcher.json(urljoin(request['base'],'/catalog/version.json'),cancel) if self.fetcher else self.network('fetch_json',{'url':urljoin(request['base'],'/catalog/version.json')})
        require(result.get('status')==200,'catalog.http')
        manifest=result.get('value') or {}
        require(manifest.get('db_schema')=='teny-editions-2' and manifest.get('revision') and manifest.get('sqlite_gzip')=='/catalog/catalog.sqlite.gz','catalog.schema')
        if getattr(self,'resources',None):
            try:self.resources.refresh(manifest,cancel)
            except (TenyError,IOError,OSError,ValueError,TypeError,KeyError):
                if cancel and cancel():raise TenyError('job.cancelled')
        if manifest['revision']<=request['current']:return dict(request,revision=manifest['revision'],path=None)
        job='catalog-'+key('id',request['scope_id'],manifest['revision']).split(':')[1]
        incoming=self.fetcher.download(urljoin(request['base'],manifest['sqlite_gzip']),cancel,progress,priority=3,expected_size=manifest.get('gzip_bytes')) if self.fetcher else self.network('download',{'url':urljoin(request['base'],manifest['sqlite_gzip']),'job_id':job})
        folder=os.path.join(self.catalog.profile,'catalog');makedirs(folder)
        path=os.path.join(folder,uuid.uuid4().hex+'.staging.sqlite');total=0
        try:
            with gzip.open(incoming['path'],'rb') as source:
                with open(path,'wb') as target:
                    while True:
                        if cancel and cancel():raise TenyError('job.cancelled')
                        chunk=source.read(128*1024)
                        if not chunk:break
                        total+=len(chunk);require(total<=128*1024*1024,'catalog.size_limit')
                        target.write(chunk)
                        if progress:progress(total,manifest.get('sqlite_bytes'))
                    target.flush();os.fsync(target.fileno())
            validate_catalog(path,manifest['revision'])
            return dict(request,path=path,revision=manifest['revision'])
        except BaseException:
            if os.path.isfile(path):os.unlink(path)
            raise
        finally:
            if self.fetcher:self.fetcher.discard(incoming)
    def finish(self,result=None,error=None):
        self.busy=False
        if result:
            require(result['scope_id']==self.scope,'catalog.stale_scope')
            if result.get('path'):
                validate_catalog(result['path'],result['revision']);replace(result['path'],self.pending)
        saved=self.db.preference('catalog-network',self.scope,{})
        saved['status']='error' if error else 'pending' if result and result.get('path') else 'current'
        if error:saved['error']=error
        else:saved.pop('error',None)
        self.db.set_preference('catalog-network',self.scope,saved)
    def enter(self):
        if not os.path.isfile(self.pending):return False
        revision=validate_catalog(self.pending);active=self.catalog.archive()
        if active and revision<=validate_catalog(active.path):return False
        replace(self.pending,self.catalog.archive_path)
        with self.db.transaction() as con:
            con.execute('INSERT OR REPLACE INTO source_snapshots VALUES(?,?,?,?)',(self.scope,revision,self.catalog.archive_path,'{}'))
        return True
