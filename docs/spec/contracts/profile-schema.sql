PRAGMA foreign_keys=ON;
PRAGMA journal_mode=DELETE;
BEGIN IMMEDIATE;
CREATE TABLE profile_meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE roots(root_id TEXT PRIMARY KEY,uri TEXT NOT NULL,kind TEXT NOT NULL,
  writable INTEGER NOT NULL CHECK(writable IN(0,1)),capabilities_json TEXT NOT NULL);
CREATE TABLE sources(scope_id TEXT PRIMARY KEY,kind TEXT NOT NULL,base_uri TEXT,
  revision TEXT,settings_json TEXT NOT NULL);
CREATE TABLE source_snapshots(scope_id TEXT NOT NULL REFERENCES sources(scope_id),
  revision TEXT NOT NULL,uri TEXT NOT NULL,metadata_json TEXT NOT NULL,
  PRIMARY KEY(scope_id,revision));
CREATE TABLE works(content_key TEXT PRIMARY KEY,kind TEXT NOT NULL,namespace TEXT NOT NULL,
  logical_id TEXT NOT NULL,metadata_json TEXT NOT NULL);
CREATE TABLE releases(release_key TEXT PRIMARY KEY,content_key TEXT NOT NULL REFERENCES works(content_key),
  revision_key TEXT NOT NULL,package_id TEXT,version TEXT,script_revision TEXT,
  metadata_json TEXT NOT NULL,UNIQUE(content_key,revision_key));
CREATE TABLE copies(copy_id TEXT PRIMARY KEY,release_key TEXT NOT NULL REFERENCES releases(release_key),
  root_id TEXT NOT NULL REFERENCES roots(root_id),uri TEXT NOT NULL,
  ownership TEXT NOT NULL CHECK(ownership IN('user-source','managed-temp','managed-saved','bundled')),
  state TEXT NOT NULL,bytes INTEGER CHECK(bytes>=0),provenance_json TEXT NOT NULL,
  UNIQUE(root_id,uri));
CREATE TABLE dependencies(owner_release TEXT NOT NULL REFERENCES releases(release_key),
  dependency_release TEXT NOT NULL REFERENCES releases(release_key),role TEXT NOT NULL,
  PRIMARY KEY(owner_release,dependency_release,role));
CREATE TABLE history(content_key TEXT NOT NULL REFERENCES works(content_key),
  revision_key TEXT NOT NULL,copy_id TEXT REFERENCES copies(copy_id) ON DELETE SET NULL,
  position_json TEXT NOT NULL,updated_utc TEXT NOT NULL,PRIMARY KEY(content_key,revision_key));
CREATE TABLE favorites(content_key TEXT PRIMARY KEY REFERENCES works(content_key),created_utc TEXT NOT NULL);
CREATE TABLE preferences(scope TEXT NOT NULL,key TEXT NOT NULL,value_json TEXT NOT NULL,
  PRIMARY KEY(scope,key));
CREATE TABLE jobs(job_id TEXT PRIMARY KEY,kind TEXT NOT NULL,content_key TEXT,
  root_id TEXT REFERENCES roots(root_id),state TEXT NOT NULL,epoch INTEGER NOT NULL,
  received_bytes INTEGER NOT NULL DEFAULT 0 CHECK(received_bytes>=0),
  expected_bytes INTEGER CHECK(expected_bytes>=0),plan_json TEXT NOT NULL,
  progress_json TEXT NOT NULL,error_json TEXT,updated_utc TEXT NOT NULL);
CREATE TABLE commits(commit_id TEXT PRIMARY KEY,job_id TEXT NOT NULL REFERENCES jobs(job_id),
  phase TEXT NOT NULL,journal_json TEXT NOT NULL);
CREATE TABLE voice_variants(voice_key TEXT PRIMARY KEY,package_id TEXT NOT NULL,
  version TEXT NOT NULL,variant_id TEXT NOT NULL,base_json TEXT NOT NULL,metadata_json TEXT NOT NULL,
  UNIQUE(package_id,version,variant_id));
CREATE TABLE cached_voice_clips(voice_key TEXT NOT NULL REFERENCES voice_variants(voice_key),
  clip_id TEXT NOT NULL,root_id TEXT NOT NULL REFERENCES roots(root_id),uri TEXT NOT NULL,
  state TEXT NOT NULL,metadata_json TEXT NOT NULL,PRIMARY KEY(voice_key,clip_id,root_id));
CREATE TABLE seen_revisions(content_key TEXT NOT NULL,revision_key TEXT NOT NULL,
  seen_utc TEXT NOT NULL,PRIMARY KEY(content_key,revision_key));
CREATE TABLE collection_progress(collection_id TEXT PRIMARY KEY,position_json TEXT NOT NULL);
CREATE TABLE feed_state(scope_id TEXT PRIMARY KEY REFERENCES sources(scope_id),etag TEXT,
  last_modified TEXT,last_attempt_utc TEXT,last_success_utc TEXT,feed_json TEXT NOT NULL);
CREATE TABLE news_read(scope_id TEXT NOT NULL REFERENCES sources(scope_id),item_id TEXT NOT NULL,
  read_revision TEXT NOT NULL,PRIMARY KEY(scope_id,item_id));
CREATE TABLE update_state(channel TEXT PRIMARY KEY,last_attempt_utc TEXT,
  available_json TEXT,prepared_json TEXT,effective_policy_json TEXT NOT NULL);
CREATE TABLE sessions(session_id TEXT PRIMARY KEY,epoch INTEGER NOT NULL,owner TEXT NOT NULL,
  snapshot_json TEXT NOT NULL,updated_utc TEXT NOT NULL);
CREATE TABLE code_library_refs(library_key TEXT NOT NULL,owner_id TEXT NOT NULL,
  metadata_json TEXT NOT NULL,PRIMARY KEY(library_key,owner_id));
CREATE TABLE migrations(version INTEGER PRIMARY KEY,committed_utc TEXT NOT NULL);
CREATE INDEX copies_release ON copies(release_key);
CREATE INDEX jobs_state ON jobs(state);
CREATE INDEX history_recent ON history(updated_utc);
INSERT INTO profile_meta(key,value) VALUES('key_encoding','length-prefixed-utf8-v1');
PRAGMA user_version=1;
COMMIT;
