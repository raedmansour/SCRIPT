"""SQLite persistence with explicit write transactions and schema versions."""
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import json
import os
import re
import sqlite3


def now():
    return datetime.now(timezone.utc).isoformat()


def encode(value):
    return json.dumps(value, default=str, ensure_ascii=False, sort_keys=True)


def decode(value):
    return json.loads(value)


def wal_supported(version=sqlite3.sqlite_version_info):
    # SQLite's WAL reset race affects concurrent writers/checkpointers before
    # 3.51.3 (with fixes backported to 3.44.6 and 3.50.7).
    return version >= (3,51,3) or version[:2] == (3,44) and version[2] >= 6 or version[:2] == (3,50) and version[2] >= 7


def ensure_local_filesystem(path):
    if os.name == 'nt':
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(path.anchor) == 4:
            raise ValueError('Remote database storage is unsupported')
    elif Path('/proc/self/mountinfo').is_file():
        matches = []
        for line in Path('/proc/self/mountinfo').read_text().splitlines():
            prefix, separator, suffix = line.partition(' - ')
            if not separator:
                continue
            fields = prefix.split()
            mount = Path(re.sub(r'\\([0-7]{3})',lambda m:chr(int(m.group(1),8)),fields[4]))
            if path.is_relative_to(mount):
                matches.append((len(mount.parts),suffix.split()[0]))
        if matches and max(matches)[1].startswith(('nfs','cifs','smb','fuse.sshfs','9p','ceph','glusterfs')):
            raise ValueError('Remote database storage is unsupported')


MIGRATIONS = (
    """
    CREATE TABLE settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
    INSERT INTO settings VALUES ('preferences','{"mode":"manual","suffix":"NOIR","concurrency":1,"review":false,"timing":"english-authoritative","max_requests":250}');
    INSERT INTO settings VALUES ('budget','{"currency":"USD","job":null,"monthly":null}');
    INSERT INTO settings VALUES ('active','null');
    INSERT INTO settings VALUES ('automatic','null');
    CREATE TABLE providers (id TEXT PRIMARY KEY, config TEXT NOT NULL, enabled INTEGER NOT NULL CHECK(enabled IN (0,1)));
    CREATE TABLE credentials (id TEXT PRIMARY KEY, provider_id TEXT NOT NULL REFERENCES providers(id), ciphertext BLOB NOT NULL);
    CREATE TABLE pricing (provider_id TEXT NOT NULL REFERENCES providers(id), model TEXT NOT NULL, value TEXT NOT NULL, PRIMARY KEY(provider_id,model));
    CREATE TABLE pairs (id TEXT PRIMARY KEY, data TEXT NOT NULL, eligible_at TEXT NOT NULL, identity TEXT NOT NULL UNIQUE);
    CREATE TABLE scopes (id TEXT PRIMARY KEY, kind TEXT NOT NULL, pairs TEXT NOT NULL);
    CREATE TABLE jobs (id TEXT PRIMARY KEY, pair_id TEXT NOT NULL REFERENCES pairs(id), identity TEXT NOT NULL,
      state TEXT NOT NULL, snapshot TEXT NOT NULL, authorization TEXT NOT NULL, progress TEXT,
      owner TEXT, command TEXT, error TEXT, receipt TEXT, intent TEXT, created TEXT NOT NULL, updated TEXT NOT NULL);
    CREATE INDEX jobs_queue ON jobs(state,created);
    CREATE INDEX jobs_identity ON jobs(identity,state);
    CREATE TABLE usage (id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id), timestamp TEXT NOT NULL,
      reservation TEXT NOT NULL, record TEXT, uncertain INTEGER NOT NULL DEFAULT 0);
    CREATE INDEX usage_job ON usage(job_id,timestamp);
    CREATE INDEX usage_time ON usage(timestamp);
    CREATE TABLE batches (key TEXT PRIMARY KEY, data BLOB NOT NULL, checksum TEXT NOT NULL, created TEXT NOT NULL);
    CREATE TABLE sessions (digest TEXT PRIMARY KEY, expiry TEXT NOT NULL);
    """,
    """
    CREATE TABLE job_events (id INTEGER PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id), state TEXT NOT NULL,
      code TEXT, timestamp TEXT NOT NULL);
    CREATE INDEX events_job ON job_events(job_id,id);
    """,
    """
    ALTER TABLE usage ADD COLUMN batch_key TEXT;
    CREATE INDEX usage_batch ON usage(job_id,batch_key);
    """,
    """
    UPDATE settings SET value=json_set(value,'$.batch_size',8,'$.context_cues',2) WHERE name='preferences';
    """,
    """
    CREATE TABLE vault_metadata (id INTEGER PRIMARY KEY CHECK(id=1), verifier BLOB NOT NULL);
    """,
    """
    CREATE TABLE authorizations (id INTEGER PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id), evidence TEXT NOT NULL, timestamp TEXT NOT NULL);
    CREATE INDEX authorizations_job ON authorizations(job_id,id);
    INSERT INTO authorizations(job_id,evidence,timestamp) SELECT id,json_set(authorization,'$.budget',json_extract(snapshot,'$.budget'),'$.scope',json_extract(snapshot,'$.scope'),'$.max_requests',json_extract(snapshot,'$.options.max_requests')),created FROM jobs;
    ALTER TABLE jobs ADD COLUMN output_key TEXT;
    CREATE INDEX jobs_output ON jobs(output_key,state);
    """,
    """
    CREATE TABLE integrations (kind TEXT PRIMARY KEY, url TEXT NOT NULL, enabled INTEGER NOT NULL, mappings TEXT NOT NULL, secret BLOB, status TEXT NOT NULL, last_success TEXT, error TEXT, version TEXT, progress TEXT);
    CREATE TABLE media_works (id TEXT PRIMARY KEY, service TEXT NOT NULL, metadata TEXT NOT NULL, available INTEGER NOT NULL);
    CREATE TABLE media_items (id TEXT PRIMARY KEY, work_id TEXT NOT NULL REFERENCES media_works(id), season INTEGER, metadata TEXT NOT NULL, available INTEGER NOT NULL);
    CREATE INDEX media_items_work ON media_items(work_id,season);
    CREATE TABLE media_files (id TEXT PRIMARY KEY, work_id TEXT NOT NULL REFERENCES media_works(id), path TEXT NOT NULL, metadata TEXT NOT NULL, state TEXT NOT NULL, pair TEXT, subtitles TEXT NOT NULL, available INTEGER NOT NULL);
    CREATE TABLE media_links (item_id TEXT NOT NULL REFERENCES media_items(id), file_id TEXT NOT NULL REFERENCES media_files(id), PRIMARY KEY(item_id,file_id));
    CREATE TABLE bazarr_metadata (id TEXT PRIMARY KEY, metadata TEXT NOT NULL);
    """,
    """
    INSERT INTO settings VALUES ('automation','{"live_discovery":true,"periodic_enabled":true,"startup_scan":true,"scan_minutes":360,"fallback_seconds":60,"metadata_probe_minutes":15,"stable_seconds":2,"retry_minutes":5,"max_retries":2,"provider_limits":{}}');
    INSERT INTO settings VALUES ('scheduler','{"status":"idle","last_scan":null,"last_success":null,"next_scan":null,"pending":null,"progress":null,"error":null}');
    INSERT INTO settings VALUES ('mode_revision','0');
    ALTER TABLE integrations ADD COLUMN last_full_sync TEXT;
    UPDATE integrations SET last_full_sync=last_success;
    CREATE TABLE media_work_sources (work_id TEXT PRIMARY KEY REFERENCES media_works(id), path TEXT, summary TEXT NOT NULL);
    CREATE TABLE discovery_files (file_id TEXT PRIMARY KEY REFERENCES media_files(id), context TEXT, signature TEXT, state TEXT, epoch TEXT, observed_at TEXT, pending_signature TEXT, pending_at TEXT, pending_origin TEXT, pending_epoch TEXT, pending_evidence TEXT);
    CREATE TABLE discovery_seen (file_id TEXT NOT NULL, media_identity TEXT NOT NULL, first_ready TEXT NOT NULL, PRIMARY KEY(file_id,media_identity));
    CREATE TABLE subtitle_choices (file_id TEXT NOT NULL REFERENCES media_files(id), language TEXT NOT NULL, name TEXT NOT NULL, digest TEXT NOT NULL, PRIMARY KEY(file_id,language));
    CREATE TABLE media_notifications (service TEXT NOT NULL, work_id TEXT NOT NULL, received TEXT NOT NULL, due TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, event TEXT NOT NULL, event_key TEXT NOT NULL, done_at TEXT, PRIMARY KEY(service,work_id));
    CREATE TABLE automation_events (id INTEGER PRIMARY KEY, timestamp TEXT NOT NULL, kind TEXT NOT NULL, reference TEXT, code TEXT, details TEXT);
    CREATE TABLE admissions (id TEXT PRIMARY KEY, request_hash TEXT NOT NULL, actor TEXT NOT NULL, timestamp TEXT NOT NULL, result TEXT NOT NULL);
    CREATE TABLE output_suffixes (suffix TEXT PRIMARY KEY);
    INSERT INTO output_suffixes SELECT lower(json_extract(value,'$.suffix')) FROM settings WHERE name='preferences';
    INSERT OR IGNORE INTO output_suffixes VALUES ('noir');
    ALTER TABLE jobs ADD COLUMN priority INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE jobs ADD COLUMN retry_at TEXT;
    ALTER TABLE jobs ADD COLUMN retry_count INTEGER NOT NULL DEFAULT 0;
    CREATE TABLE provider_cooldowns (provider_id TEXT PRIMARY KEY, until_at TEXT NOT NULL);
    CREATE INDEX jobs_due ON jobs(state,retry_at,priority,created);
    """,
    """
    CREATE TABLE owner_account (id INTEGER PRIMARY KEY CHECK(id=1), username TEXT NOT NULL, password_hash TEXT NOT NULL);
    CREATE TABLE auth_state (id INTEGER PRIMARY KEY CHECK(id=1), legacy_required INTEGER NOT NULL CHECK(legacy_required IN (0,1)), failures INTEGER NOT NULL DEFAULT 0, window_start TEXT);
    INSERT INTO auth_state(id,legacy_required) VALUES(1,0);
    ALTER TABLE sessions ADD COLUMN kind TEXT NOT NULL DEFAULT 'legacy';
    CREATE TABLE auth_events (id INTEGER PRIMARY KEY, timestamp TEXT NOT NULL, code TEXT NOT NULL);
    """,
    """
    CREATE TABLE provider_checks (provider_id TEXT PRIMARY KEY REFERENCES providers(id), configuration TEXT NOT NULL, checked_at TEXT NOT NULL, evidence TEXT, error TEXT);
    """,
    """
    UPDATE settings SET value=json_set(value,'$.review',json('false')) WHERE name='preferences';
    INSERT INTO settings VALUES ('manual_processing_authorization','null');
    ALTER TABLE jobs ADD COLUMN history_hidden INTEGER NOT NULL DEFAULT 0;
    """,
    """
    CREATE TABLE subtitle_adoptions (file_id TEXT NOT NULL REFERENCES media_files(id), name TEXT NOT NULL, digest TEXT NOT NULL, PRIMARY KEY(file_id,digest));
    INSERT INTO settings VALUES ('backup','{"enabled":true,"interval_days":7,"last_success":null}');
    """,
    """
    INSERT INTO settings VALUES ('restore_billing_hold','null');
    UPDATE settings SET value=json_set(value,'$.last_error',null,'$.retry_at',null) WHERE name='backup';
    """,
    """
    CREATE INDEX jobs_catalog_file ON jobs(json_extract(snapshot,'$.pair.catalog_file_id'),state);
    """,
    """
    UPDATE settings SET value=json_set(value,'$.batch_size',16)
    WHERE name='preferences' AND json_extract(value,'$.batch_size')=8
          AND json_extract(value,'$.mode')='manual';
    """,
)


class Database:
    def __init__(self, directory: Path):
        self.directory = Path(directory).absolute()
        if str(self.directory).startswith(('\\\\', '//')):
            raise ValueError('Local database directory required')
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        for component in (self.directory, *self.directory.parents):
            info = component.lstat()
            if component.is_symlink() or getattr(info, 'st_file_attributes', 0) & 0x400:
                raise ValueError('Unsafe data directory')
        ensure_local_filesystem(self.directory)
        if os.name != 'nt' and self.directory.stat().st_mode & 0o077:
            raise ValueError('Data directory must be private (0700)')
        self.path = self.directory / 'script.sqlite3'
        if self.path.is_symlink():
            raise ValueError('Database cannot be a symlink')

    def connect(self):
        connection = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute('PRAGMA foreign_keys=ON')
        connection.execute('PRAGMA busy_timeout=5000')
        connection.execute('PRAGMA synchronous=FULL')
        return connection

    @contextmanager
    def transaction(self, write=False):
        connection = self.connect()
        try:
            connection.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self):
        connection = self.connect()
        try:
            connection.execute('PRAGMA journal_mode='+('WAL' if wal_supported() else 'DELETE'))
            connection.execute('BEGIN IMMEDIATE')
            version = connection.execute('PRAGMA user_version').fetchone()[0]
            if version > len(MIGRATIONS):
                raise RuntimeError('Unsupported database version')
            for index in range(version, len(MIGRATIONS)):
                for statement in MIGRATIONS[index].split(';'):
                    if statement.strip():
                        connection.execute(statement)
                connection.execute(f'PRAGMA user_version={index+1}')
                if index == 8 and version > 0:
                    # Existing installations must migrate through the host CLI.
                    connection.execute('UPDATE auth_state SET legacy_required=1 WHERE id=1')
            connection.commit()
        finally:
            connection.close()
        if os.name != 'nt':
            self.path.chmod(0o600)

    def backup(self, destination: Path, *, include_credentials=False):
        # Exclusive destination creation prevents clobbering an old backup.
        fd = os.open(destination, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        source = self.connect()
        target = sqlite3.connect(destination)
        try:
            source.backup(target)
            target.execute('PRAGMA secure_delete=ON')
            target.execute('DELETE FROM sessions')
            if not include_credentials:
                target.execute('DELETE FROM credentials')
                target.execute('UPDATE integrations SET secret=NULL')
                target.execute('DELETE FROM batches')
                target.execute('DELETE FROM vault_metadata')
            target.commit()
            target.execute('VACUUM')
            target.execute('PRAGMA journal_mode=DELETE')
        finally:
            target.close()
            source.close()


def setting(connection, name):
    return decode(connection.execute('SELECT value FROM settings WHERE name=?', (name,)).fetchone()[0])


def save_setting(connection, name, value):
    connection.execute('UPDATE settings SET value=? WHERE name=?', (encode(value), name))
