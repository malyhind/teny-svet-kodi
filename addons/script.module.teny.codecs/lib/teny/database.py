from __future__ import absolute_import, unicode_literals
import contextlib
import datetime
import json
import os
import sqlite3
import threading
from .compat import makedirs, json_bytes
from .errors import require

def utc_now(): return datetime.datetime.utcnow().isoformat() + 'Z'

class Database(object):
    def __init__(self, path, schema_file):
        makedirs(os.path.dirname(os.path.abspath(path)))
        self.path, self.owner = path, threading.current_thread().ident
        # Transactions are explicit below and in the bootstrap SQL. Python2's
        # implicit transaction mode commits before DDL/PRAGMA, breaking atomic
        # schema changes even after BEGIN IMMEDIATE.
        self.connection = sqlite3.connect(path,isolation_level=None)
        self.connection.row_factory = sqlite3.Row
        version = self.connection.execute('PRAGMA user_version').fetchone()[0]
        self.readonly = version > 1
        if version == 0:
            with open(schema_file, 'r') as stream: self.connection.executescript(stream.read())
        if self.readonly: self.connection.execute('PRAGMA query_only=ON')
        self.connection.execute('PRAGMA foreign_keys=ON')
        self.connection.execute('PRAGMA busy_timeout=5000')

    def writer(self):
        require(threading.current_thread().ident == self.owner, 'state.wrong_writer')
        require(not self.readonly, 'storage.newer_schema', 'Profile was created by a newer release')

    @contextlib.contextmanager
    def transaction(self):
        self.writer()
        self.connection.execute('BEGIN IMMEDIATE')
        try:
            yield self.connection
            self.connection.commit()
        except BaseException:
            self.connection.rollback(); raise

    def query(self, sql, args=()):
        return [dict(row) for row in self.connection.execute(sql, args)]

    def preference(self, scope, key, default=None):
        row = self.connection.execute('SELECT value_json FROM preferences WHERE scope=? AND key=?', (scope, key)).fetchone()
        return json.loads(row[0]) if row else default

    def set_preference(self, scope, key, value):
        with self.transaction() as con:
            if value is None: con.execute('DELETE FROM preferences WHERE scope=? AND key=?', (scope, key))
            else: con.execute('INSERT OR REPLACE INTO preferences(scope,key,value_json) VALUES(?,?,?)',
                              (scope, key, json_bytes(value).decode('utf-8')))

    def save_session(self, session):
        snapshot = session.snapshot()
        with self.transaction() as con:
            con.execute('INSERT OR REPLACE INTO sessions VALUES(?,?,?,?,?)',
                        (session.session_id, session.generation, 'teny', json_bytes(snapshot).decode('utf8'), utc_now()))
            if session.content_key and session.revision_key:
                con.execute('INSERT OR REPLACE INTO history VALUES(?,?,?,?,?)',
                            (session.content_key, session.revision_key, session.copy_id,
                             json_bytes(snapshot).decode('utf8'), utc_now()))

    def close(self): self.connection.close()

DEFAULTS = {'ui_language':'auto', 'theme':'auto', 'remote_keyboard_layout':'auto', 'mode':'manual', 'frame_seconds':8,
            'projector_hum':False, 'frame_click':False,
            'section_film_enabled':True, 'section_slides_enabled':True,
            'section_theatre_enabled':True, 'section_hands_enabled':True,
            'text_enabled':True, 'text_size':32, 'text_font':'package', 'text_initials':True, 'text_language':'auto', 'voice_language':None, 'voice_variant':None, 'voice_gain':1.0, 'music_gain':0.35,
            'hum_gain':0.12, 'click_gain':0.3, 'original_video_gain':1.0, 'duck_gain':0.25, 'music_source':'package',
            'music_selection':{'mode':'package'},
            'auto_voice_film':False, 'auto_voice_theatre':False, 'auto_voice_hands':False, 'auto_update_installed':False,
            'voice_mode_film':'off', 'voice_mode_theatre':'auto', 'voice_mode_hands':'auto',
            'read_folder':'', 'save_folder':'', 'network_mode':'direct', 'public_base':'https://tenireel.ru', 'online':True,
            'temp_budget':512*1024*1024, 'saved_budget':4096*1024*1024,
            'protect_favorites':True, 'resume_prompt':True, 'update_interval':'24h',
            'update_mode':'check_only', 'update_on_home':True, 'news_on_home':True, 'entry':'home', 'adult_access':False}

class Preferences(object):
    COPY_SCOPED=('voice_choice',)
    def __init__(self, database): self.db,self.aliases = database,{}
    def bind_item(self,item,namespace='teny'):
        content=item.get('content_key');edition=item.get('edition_id')
        if not content or not edition:return content
        from .identity import key
        kind='film' if item.get('kind')=='video' else item.get('kind','film');namespace=item.get('namespace') or namespace
        logical=key('prefs1','archive-edition',namespace,kind,edition);self.aliases[content]=logical
        if self.db.readonly:return logical
        if self.db.preference('_work_scopes',content)==logical:return logical
        rows=self.db.query('SELECT preferences.scope,preferences.key,preferences.value_json,works.kind,works.metadata_json FROM preferences JOIN works ON works.content_key=preferences.scope ORDER BY preferences.scope,preferences.key')
        candidates=[]
        for row in rows:
            data=json.loads(row['metadata_json']);peer_kind='film' if row['kind']=='video' else row['kind']
            if row['key'] not in self.COPY_SCOPED and data.get('edition_id')==edition and (data.get('namespace') or namespace)==namespace and peer_kind==kind:candidates.append(row)
        first=self.db.preference(logical,'_shared_scope_schema') is None
        with self.db.transaction() as con:
            if first:
                # Old conflicting per-copy values have no modification date;
                # choose a stable scope order once, then use one shared value.
                for row in candidates:con.execute('INSERT OR IGNORE INTO preferences(scope,key,value_json) VALUES(?,?,?)',(logical,row['key'],row['value_json']))
                con.execute('INSERT OR REPLACE INTO preferences(scope,key,value_json) VALUES(?,?,?)',(logical,'_shared_scope_schema','1'))
            for row in candidates:
                con.execute('DELETE FROM preferences WHERE scope=? AND key=?',(row['scope'],row['key']))
                con.execute('INSERT OR REPLACE INTO preferences(scope,key,value_json) VALUES(?,?,?)',('_work_scopes',row['scope'],json_bytes(logical).decode('utf8')))
            con.execute('INSERT OR REPLACE INTO preferences(scope,key,value_json) VALUES(?,?,?)',('_work_scopes',content,json_bytes(logical).decode('utf8')))
        for row in candidates:self.aliases[row['scope']]=logical
        return logical
    def scope(self,name,content):
        if not content or name in self.COPY_SCOPED:return content
        if content not in self.aliases:self.aliases[content]=self.db.preference('_work_scopes',content,content)
        return self.aliases[content]
    def get(self, name, content=None, author=None):
        if content:
            value = self.db.preference(self.scope(name,content), name)
            if value is None and self.db.readonly:value=self.db.preference(content,name)
            if value is not None: return value
        value = self.db.preference('global', name)
        if value is not None: return value
        return author if author is not None else DEFAULTS.get(name)
    def set(self, name, value, content=None): self.db.set_preference(self.scope(name,content) or 'global', name, value)
