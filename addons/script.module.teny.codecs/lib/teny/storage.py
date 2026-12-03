from __future__ import absolute_import, division, unicode_literals
import errno
import hashlib
import json
import os
import shutil
import stat
import uuid
from .compat import makedirs, atomic_write, json_bytes, open_vfs, text
from .database import utc_now
from .errors import TenyError, require

def safe_relative(name):
    require(isinstance(name, type(text(''))) and name and '\x00' not in name, 'format.invalid_path')
    name = name.replace('\\', '/')
    parts = name.split('/')
    require(not name.startswith('/') and not any(p in ('.','..','') for p in parts) and ':' not in parts[0],
            'format.unsafe_path', path=name)
    return '/'.join(parts)

def file_digest(path):
    value=hashlib.sha256()
    with open(path,'rb') as stream:
        while True:
            data=stream.read(1024*1024)
            if not data: break
            value.update(data)
    return text(value.hexdigest())

def disk_usage(path):
    total=0
    for directory, dirs, files in os.walk(path, followlinks=False):
        dirs[:]=[d for d in dirs if not os.path.islink(os.path.join(directory,d))]
        for name in files:
            target=os.path.join(directory,name)
            if not os.path.islink(target): total+=os.path.getsize(target)
    return total

class Root(object):
    def __init__(self, uri, root_id=None, create=False):
        self.uri, self.id = uri.rstrip('/'), root_id
        self.remote='://' in uri
        if create: self.mkdir('')
        if create and not self.exists('.teny-root.json'):
            self.id=root_id or uuid.uuid4().hex
            self.write('.teny-root.json',json_bytes({'schema':1,'root_uuid':self.id}))
        self.verify()

    def path(self, relative=''):
        if relative: relative=safe_relative(relative)
        return self.uri+('/'+relative if relative else '')

    def exists(self, relative):
        if self.remote:
            import xbmcvfs
            return xbmcvfs.exists(self.path(relative))
        return os.path.exists(self.path(relative))

    def read(self, relative):
        stream=open_vfs(self.path(relative))
        try:return stream.read()
        finally:stream.close()

    def write(self, relative, data):
        self.mkdir(os.path.dirname(relative).replace('\\','/'))
        if self.remote:
            import xbmcvfs
            handle=xbmcvfs.File(self.path(relative),'w')
            try:require(handle.write(data), 'storage.write_failed')
            finally:handle.close()
        else: atomic_write(self.path(relative),data)

    def mkdir(self, relative):
        if self.remote:
            import xbmcvfs
            require(xbmcvfs.mkdirs(self.path(relative)+'/') or xbmcvfs.exists(self.path(relative)+'/'), 'storage.permission')
        else: makedirs(self.path(relative))

    def copy_in(self,source,relative,cancel=None,progress=None):
        """Stream into a new owned generation; no rename guarantee is assumed."""
        self.verify();self.mkdir(os.path.dirname(safe_relative(relative)).replace('\\','/'))
        if self.remote:
            import xbmcvfs
            target=xbmcvfs.File(self.path(relative),'w')
        else:target=open(self.path(relative),'wb')
        received=0
        try:
            with open(source,'rb') as stream:
                while True:
                    if cancel and cancel():raise TenyError('job.cancelled')
                    data=stream.read(128*1024)
                    if not data:break
                    written=target.write(data)
                    require(not self.remote or written is True or written==len(data),'storage.write_failed')
                    received+=len(data)
                    if progress:progress(received,os.path.getsize(source))
            if not self.remote:target.flush();os.fsync(target.fileno())
        except (IOError,OSError) as error:
            raise TenyError('storage.no_space' if getattr(error,'errno',None)==errno.ENOSPC else 'storage.write_failed',text(error))
        finally:target.close()
        self.verify();return received

    def copy_out(self,relative,target,cancel=None,expected=None):
        """Hydrate a local Kodi/decoder cache from local, SMB, NFS or other VFS."""
        self.verify();source=open_vfs(self.path(relative));makedirs(os.path.dirname(target));digest=hashlib.sha256();size=0
        try:
            with open(target+'.partial','wb') as output:
                while True:
                    if cancel and cancel():raise TenyError('job.cancelled')
                    data=source.read(128*1024)
                    if not data:break
                    output.write(data);digest.update(data);size+=len(data)
                output.flush();os.fsync(output.fileno())
            if expected:
                require(size==expected['bytes'] and digest.hexdigest()==expected['sha256'],'storage.corrupt_asset')
            from .compat import replace
            replace(target+'.partial',target)
        finally:
            source.close()
            if os.path.isfile(target+'.partial'):os.unlink(target+'.partial')
        return {'bytes':size,'sha256':digest.hexdigest()}

    def verify(self):
        try: marker=json.loads(self.read('.teny-root.json').decode('utf-8'))
        except (IOError,OSError,ValueError): raise TenyError('storage.disconnected','Storage marker unavailable',{'root':self.uri})
        require(marker.get('schema')==1 and marker.get('root_uuid'), 'storage.invalid_marker')
        require(self.id is None or self.id==marker['root_uuid'], 'storage.wrong_volume')
        self.id=marker['root_uuid']
        return True

    def probe(self):
        self.verify(); relative='.probe-'+uuid.uuid4().hex
        try:
            self.write(relative,b'teny')
            require(self.read(relative)==b'teny','storage.write_failed')
        finally:
            if self.exists(relative): self.remove_file(relative)

    def remove_file(self, relative):
        if self.remote:
            import xbmcvfs
            require(xbmcvfs.delete(self.path(relative)),'storage.delete_failed')
        else: os.unlink(self.path(relative))

    def remove_tree(self, relative):
        self.verify(); safe_relative(relative)
        if self.remote:
            import xbmcvfs
            directories, files=xbmcvfs.listdir(self.path(relative))
            for name in files: self.remove_file(relative+'/'+name)
            for name in directories: self.remove_tree(relative+'/'+name)
            require(xbmcvfs.rmdir(self.path(relative)),'storage.delete_failed')
        else:
            target=self.path(relative)
            require(not os.path.islink(target) and os.path.realpath(target).startswith(os.path.realpath(self.uri)+os.sep),'storage.not_owned')
            shutil.rmtree(target)

class ManagedStore(object):
    def __init__(self, profile, db):
        self.profile,self.db=profile,db
        makedirs(profile)
        self.roots={}
        self.register_root(Root(os.path.join(profile,'storage'),create=True))

    def register_root(self,root):
        root.verify(); self.roots[root.id]=root
        with self.db.transaction() as con:
            con.execute('INSERT OR REPLACE INTO roots VALUES(?,?,?,?,?)',
                        (root.id,root.uri,'vfs' if root.remote else 'local',1,json.dumps({'atomic_rename':not root.remote})))
        return root.id

    def stage(self, root_id, job_id):
        root=self.roots[root_id];root.verify();root.probe()
        relative='staging/'+job_id
        root.mkdir(relative)
        root.write(relative+'/journal.json',json_bytes({'job_id':job_id,'root_id':root.id,'phase':'preparing'}))
        return root,relative

    def copy_source(self, source, destination, cancel=None, progress=None):
        stream=open_vfs(source)
        makedirs(os.path.dirname(destination))
        try:
            with open(destination+'.partial','wb') as out:
                size=0
                while True:
                    if cancel and cancel(): raise TenyError('job.cancelled')
                    data=stream.read(1024*1024)
                    if not data:break
                    out.write(data);size+=len(data)
                    if progress:progress(size)
                out.flush();os.fsync(out.fileno())
            from .compat import replace
            replace(destination+'.partial',destination)
        except OSError as error:
            raise TenyError('storage.no_space' if error.errno==errno.ENOSPC else 'storage.write_failed',text(error))
        finally:stream.close()

    def register_package(self,package,root,relative,ownership='managed-saved'):
        root.verify()
        data=package.metadata; ck,rk=package.content_key,package.revision_key
        release_key=ck+'/'+rk
        digest=file_digest(package.path)
        old=self.db.query('SELECT provenance_json FROM copies WHERE release_key=?',(release_key,))
        for entry in old:
            prior=json.loads(entry['provenance_json']).get('sha256')
            require(prior is None or prior==digest,'format.immutable_release_conflict')
        copy_id=uuid.uuid4().hex
        record={'schema':1,'copy_id':copy_id,'content_key':ck,'revision_key':rk,'root_id':root.id,'sha256':digest,'phase':'validated'}
        root.write(relative+'/commit.json',json_bytes(record))
        with self.db.transaction() as con:
            con.execute('INSERT OR IGNORE INTO works VALUES(?,?,?,?,?)',(ck,package.kind,package.namespace,data['id'],json_bytes(data).decode('utf8')))
            con.execute('INSERT OR IGNORE INTO releases VALUES(?,?,?,?,?,?,?)',(release_key,ck,rk,data.get('id'),data.get('version'),data.get('script_revision'),json_bytes(data).decode('utf8')))
            con.execute('INSERT INTO copies VALUES(?,?,?,?,?,?,?,?)',(copy_id,release_key,root.id,root.path(relative),ownership,'ready',os.path.getsize(package.path),json_bytes({'sha256':digest,'source':package.path}).decode('utf8')))
        record['phase']='committed';root.write(relative+'/commit.json',json_bytes(record))
        return copy_id

    def delete_copy(self,copy_id):
        rows=self.db.query('SELECT * FROM copies WHERE copy_id=?',(copy_id,));require(rows,'storage.copy_missing')
        record=rows[0];require(record['ownership'] in ('managed-temp','managed-saved'),'storage.not_owned')
        root=self.roots.get(record['root_id']);require(root,'storage.disconnected')
        root.verify();require(record['uri'].startswith(root.uri+'/'),'storage.not_owned')
        relative=record['uri'][len(root.uri)+1:]
        require(relative.startswith(('staging/','saved/','temp/')),'storage.not_owned')
        try:root.remove_tree(relative)
        except (OSError,TenyError) as error:
            with self.db.transaction() as con:con.execute("UPDATE copies SET state='delete_failed' WHERE copy_id=?",(copy_id,))
            raise TenyError('storage.partial_delete',text(error))
        with self.db.transaction() as con:con.execute('DELETE FROM copies WHERE copy_id=?',(copy_id,))

    def cleanup_candidates(self):
        return self.db.query("""SELECT copies.* FROM copies JOIN releases USING(release_key)
          LEFT JOIN favorites USING(content_key) WHERE ownership='managed-temp'
          AND favorites.content_key IS NULL AND release_key NOT IN
          (SELECT dependency_release FROM dependencies)""")
