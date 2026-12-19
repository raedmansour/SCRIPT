"""Consistent, authenticated application backups. Media files are never archived."""
import base64
from contextlib import closing,contextmanager
from datetime import datetime,timedelta,timezone
from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
import os
import re
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import RLock
from uuid import uuid4
from zipfile import ZipFile,ZIP_DEFLATED

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from . import __version__
from .db import Database,MIGRATIONS,setting,save_setting,now,decode,encode
from .service import Service,fail,transition,provider_config
from .ledger import DurableLedger,CACHE_LIMIT,budget,pricing
from .contracts import Preferences,Budget
from script_engine.contracts import EngineOptions,TimingStrategy
from script_engine.storage import fingerprint

# Reserve space beyond the supported cache for catalog and processing history.
MAX_BACKUP=CACHE_LIMIT+128*1024*1024
MAX_ARCHIVE=MAX_BACKUP*4//3+2*1024*1024
MAX_LEGACY_BODY=180_000_000
BACKUP_RETRY=timedelta(hours=1)
PORTABLE=b'SCRIPT-BACKUP-1\n'
LOCAL=b'SCRIPT-LOCAL-1\n'


def password_cipher(password,salt):
    if not 8<=len(password)<=128:
        raise ValueError('Backup password must contain 8–128 characters')
    return Fernet(base64.urlsafe_b64encode(Scrypt(salt=salt,length=32,n=2**17,r=8,p=1).derive(password.encode('utf8'))))


def database_check(path):
    with closing(sqlite3.connect(path)) as c:
        version=c.execute('PRAGMA user_version').fetchone()[0]
        if not 1<=version<=len(MIGRATIONS) or c.execute('PRAGMA integrity_check').fetchall()!=[('ok',)] or c.execute('PRAGMA foreign_key_check').fetchone():
            raise ValueError('Invalid database')
        return version


def archive(db,key):
    with TemporaryDirectory(dir=db.directory) as temporary:
        snapshot=Path(temporary)/'script.sqlite3'
        db.backup(snapshot,include_credentials=True)
        version=database_check(snapshot)
        if snapshot.stat().st_size>MAX_BACKUP:
            raise ValueError('Backup exceeds size limit')
        with snapshot.open('rb') as stream:
            digest=sha256()
            while chunk:=stream.read(1024*1024):
                digest.update(chunk)
        vault=key.encode('ascii')
        manifest={'format':1,'application':__version__,'created':now(),'schema':version,
                  'checksums':{'script.sqlite3':digest.hexdigest(),'vault.key':sha256(vault).hexdigest()}}
        result=BytesIO()
        with ZipFile(result,'w',ZIP_DEFLATED) as z:
            z.write(snapshot,'script.sqlite3')
            z.writestr('vault.key',vault)
            z.writestr('manifest.json',json.dumps(manifest))
        return result.getvalue()


def unpack(data,password,destination,local_key=None):
    if len(data)>MAX_ARCHIVE:
        raise ValueError('Backup exceeds size limit')
    if data.startswith(PORTABLE):
        payload=data[len(PORTABLE):]
        clear=password_cipher(password,payload[:16]).decrypt(payload[16:])
    elif local_key and data.startswith(LOCAL):
        clear=Fernet(local_key.encode('ascii')).decrypt(data[len(LOCAL):])
    else:
        raise ValueError('Unsupported backup format')
    with ZipFile(BytesIO(clear)) as z:
        limits={'script.sqlite3':MAX_BACKUP,'vault.key':128,'manifest.json':16384}
        if set(z.namelist())!=set(limits) or len(z.infolist())!=3 or any(i.file_size>limits[i.filename] or i.is_dir() for i in z.infolist()):
            raise ValueError('Unsafe archive')
        manifest=json.loads(z.read('manifest.json'))
        if manifest['format']!=1 or set(manifest['checksums'])!={'script.sqlite3','vault.key'}:
            raise ValueError('Invalid backup manifest')
        created=datetime.fromisoformat(manifest['created'])
        if created.tzinfo is None or created>datetime.now(timezone.utc)+timedelta(minutes=5):
            raise ValueError('Invalid backup timestamp')
        key_bytes=z.read('vault.key')
        digest=sha256()
        with z.open('script.sqlite3') as source,destination.open('xb') as target:
            while chunk:=source.read(1024*1024):
                digest.update(chunk)
                target.write(chunk)
        if manifest['checksums']!={'script.sqlite3':digest.hexdigest(),'vault.key':sha256(key_bytes).hexdigest()}:
            raise ValueError('Invalid backup checksums')
        if database_check(destination)!=manifest['schema']:
            raise ValueError('Invalid schema')
        key=key_bytes.decode('ascii')
        cipher=Fernet(key.encode('ascii'))
        with closing(sqlite3.connect(destination)) as c:
            verifier=c.execute('SELECT verifier FROM vault_metadata WHERE id=1').fetchone()
            if not verifier or cipher.decrypt(verifier[0])!=b'SCRIPT vault v1':
                raise ValueError('Invalid vault verification')
        return key


def validate_application(db,cipher):
    """Validate the migrated schema and runtime contracts before replacing live state."""
    from .automation_api import AutomationSettings
    with closing(sqlite3.connect(':memory:')) as expected:
        for migration in MIGRATIONS:
            expected.executescript(migration)
        with db.transaction() as c:
            expected_objects=expected.execute("SELECT type,name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name").fetchall()
            if [tuple(r) for r in c.execute("SELECT type,name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name")]!=expected_objects:
                raise ValueError('Invalid application schema objects')
            for table, in expected.execute("SELECT name FROM sqlite_master WHERE type='table'"):
                if [tuple(r) for r in c.execute(f'PRAGMA table_info({table})')]!=expected.execute(f'PRAGMA table_info({table})').fetchall():
                    raise ValueError('Invalid application schema')
            prefs=setting(c,'preferences')
            if prefs['mode'] not in ('manual','automatic') or prefs['review'] is not False:
                raise ValueError('Invalid preferences')
            Preferences.model_validate({k:v for k,v in prefs.items() if k!='mode'},strict=False)
            Budget.model_validate(setting(c,'budget'))
            AutomationSettings.model_validate(setting(c,'automation'))
            scheduler=setting(c,'scheduler')
            for key in ('status','last_scan','last_success','next_scan','pending','progress','error'):
                scheduler[key]
            for key in ('last_scan','last_success','next_scan'):
                if scheduler[key] is not None and datetime.fromisoformat(scheduler[key]).tzinfo is None:
                    raise ValueError('Invalid scheduler timestamp')
            state=setting(c,'backup')
            if type(state['enabled']) is not bool or type(state['interval_days']) is not int or not 1<=state['interval_days']<=365:
                raise ValueError('Invalid backup schedule')
            for key in ('last_success','retry_at'):
                if state[key] is not None and datetime.fromisoformat(state[key]).tzinfo is None:
                    raise ValueError('Invalid backup timestamp')
            if type(setting(c,'mode_revision')) is not int:
                raise ValueError('Invalid mode revision')
            setting(c,'automatic')
            hold=setting(c,'restore_billing_hold')
            if hold is not None and not re.fullmatch(r'\d{4}-\d{2}',hold):
                raise ValueError('Invalid billing hold')
            active=setting(c,'active')
            providers={r['id']:provider_config(decode(r['config'])) for r in c.execute('SELECT * FROM providers')}
            if active is not None and (active['provider_id'] not in providers or not isinstance(active['model'],str)):
                raise ValueError('Invalid active provider')
            for row in c.execute('SELECT * FROM credentials'):
                if not cipher.decrypt(row['ciphertext']).decode().startswith(row['id']+':'+row['provider_id']+':'):
                    raise ValueError('Invalid provider credential')
            for row in c.execute('SELECT * FROM integrations'):
                if not isinstance(decode(row['mappings']),list):
                    raise ValueError('Invalid media mappings')
                if row['secret'] and not cipher.decrypt(row['secret']).decode().startswith(row['kind']+':'+row['url']+':'):
                    raise ValueError('Invalid integration credential')
            for row in c.execute('SELECT * FROM batches'):
                obj=decode(cipher.decrypt(row['data']))
                if obj['key']!=row['key'] or fingerprint(obj)!=row['checksum']:
                    raise ValueError('Invalid cached batch')
            for row in c.execute('SELECT * FROM jobs'):
                snap=decode(row['snapshot']);auth=decode(row['authorization'])
                provider_config(snap['provider'])
                budget(snap['budget']);pricing(snap['pricing'])
                EngineOptions(**{**snap['options'],'timing':TimingStrategy(snap['options']['timing'])})
                if auth['mode'] not in ('automatic','manual'):
                    raise ValueError('Invalid job authorization')
                for key in ('pair','scope','reprocess'):
                    snap[key]
                for key in ('progress','receipt','intent'):
                    if row[key] is not None and not isinstance(decode(row[key]),dict):
                        raise ValueError('Invalid job evidence')
            from .jobs import JobManager
            from .contracts import JobView
            for row in c.execute('SELECT * FROM jobs'):
                JobView.model_validate(JobManager.public(row,c))
            DurableLedger.load(c)
            if not c.execute('SELECT 1 FROM auth_state WHERE id=1').fetchone():
                raise ValueError('Missing authentication state')
            for table,fields in [('media_works',('metadata',)),('media_items',('metadata',)),('media_files',('metadata','pair','subtitles')),('bazarr_metadata',('metadata',)),('pairs',('data',)),('scopes',('pairs',))]:
                for row in c.execute(f"SELECT {','.join(fields)} FROM {table}"):
                    for value in row:
                        if value is not None:
                            decode(value)
            for name,value in c.execute('SELECT name,value FROM settings'):
                decode(value)


def copy_database(source,target):
    with closing(source.connect()) as origin,closing(target.connect()) as destination:
        origin.backup(destination)


def preserve_history(current,staged,foreign_installation):
    """Union durable job and billing evidence before restoring an older snapshot."""
    from .ledger import record,reservation
    with current.transaction() as src,staged.transaction(True) as dst:
        pair_ids={}
        for row in src.execute('SELECT * FROM pairs'):
            existing=dst.execute('SELECT id,identity FROM pairs WHERE id=? OR identity=?',(row['id'],row['identity'])).fetchall()
            if existing:
                if len(existing)!=1 or existing[0]['identity']!=row['identity']:
                    raise ValueError('Conflicting processing identity')
                pair_ids[row['id']]=existing[0]['id']
            else:
                dst.execute('INSERT INTO pairs VALUES (?,?,?,?)',tuple(row))
                pair_ids[row['id']]=row['id']
        for row in src.execute('SELECT * FROM jobs'):
            values=dict(row);values['pair_id']=pair_ids[row['pair_id']]
            existing=dst.execute('SELECT identity,updated,state FROM jobs WHERE id=?',(row['id'],)).fetchone()
            if existing and existing['identity']!=row['identity']:
                raise ValueError('Conflicting processing job')
            if not existing or row['updated']>=existing['updated'] or row['state']=='completed' and existing['state']!='completed':
                columns=list(values)
                dst.execute(f"INSERT INTO jobs ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)}) ON CONFLICT(id) DO UPDATE SET "+','.join(f'{k}=excluded.{k}' for k in columns if k!='id'),tuple(values.values()))
        for row in src.execute('SELECT * FROM usage'):
            existing=dst.execute('SELECT * FROM usage WHERE id=?',(row['id'],)).fetchone()
            if existing is None:
                dst.execute('INSERT INTO usage(id,job_id,timestamp,reservation,record,uncertain,batch_key) VALUES (?,?,?,?,?,?,?)',tuple(row[k] for k in ('id','job_id','timestamp','reservation','record','uncertain','batch_key')))
                continue
            if existing['reservation']!=row['reservation'] or existing['job_id']!=row['job_id']:
                raise ValueError('Conflicting billing identity')
            if row['record'] is not None:
                # Keep settled evidence over an older reservation. When both are
                # settled, retain the larger/unknown guard rather than reduce it.
                old=record(decode(existing['record'])).guard_cost if existing['record'] else None
                new=record(decode(row['record'])).guard_cost
                if existing['record'] is None or new is None or old is not None and (new.currency!=old.currency or new.amount>=old.amount):
                    if old is not None and new is not None and new.currency!=old.currency:
                        raise ValueError('Conflicting billing currency')
                    dst.execute('UPDATE usage SET record=?,uncertain=? WHERE id=?',(row['record'],row['uncertain'],row['id']))
                elif row['uncertain'] and existing['record']!=row['record']:
                    dst.execute('UPDATE usage SET uncertain=1 WHERE id=?',(row['id'],))
        for table,columns in [('job_events',('job_id','state','code','timestamp')),('authorizations',('job_id','evidence','timestamp'))]:
            names=','.join(columns)
            predicate=' AND '.join(f'{k} IS ?' for k in columns)
            for row in src.execute(f'SELECT {names} FROM {table}'):
                if not dst.execute(f'SELECT 1 FROM {table} WHERE {predicate}',tuple(row)).fetchone():
                    dst.execute(f'INSERT INTO {table}({names}) VALUES ({",".join("?" for _ in columns)})',tuple(row))
        for row in src.execute('SELECT * FROM batches'):
            dst.execute('INSERT OR IGNORE INTO batches VALUES (?,?,?,?)',tuple(row))
        # A restored backup must not relax the current, finite spending limit.
        source_budget,target_budget=setting(src,'budget'),setting(dst,'budget')
        if any(source_budget[k] is not None for k in ('job','monthly')):
            if source_budget['currency']!=target_budget['currency']:
                raise ValueError('Conflicting budget currency')
            for key in ('job','monthly'):
                present,restored=source_budget[key],target_budget[key]
                if present is not None and (restored is None or Decimal(present)<Decimal(restored)):
                    target_budget[key]=present
            save_setting(dst,'budget',target_budget)
        month=now()[:7]
        # A new owner setup can reuse an externally recovered vault key. The
        # key alone does not establish that this new DB contains the interval.
        current_owner=src.execute('SELECT username,password_hash FROM owner_account').fetchone()
        restored_owner=dst.execute('SELECT username,password_hash FROM owner_account').fetchone()
        missing_continuity=not src.execute('SELECT 1 FROM usage LIMIT 1').fetchone() and (
            current_owner is None or restored_owner is None or tuple(current_owner)!=tuple(restored_owner))
        if foreign_installation or missing_continuity or month in (setting(src,'restore_billing_hold'),setting(dst,'restore_billing_hold')):
            save_setting(dst,'restore_billing_hold',month)
        for row in dst.execute("SELECT id FROM jobs WHERE state IN ('queued','preparing','processing')").fetchall():
            transition(dst,row['id'],'awaiting-authorization','restored_backup')


def prepare_restore(path,old_key,new_key):
    """Move encrypted state to the destination vault and hold restored work."""
    db=Database(path.parent)
    if path!=db.path:
        raise ValueError('Invalid staging database')
    db.initialize()
    old,new=Fernet(old_key.encode('ascii')),Fernet(new_key.encode('ascii'))
    validate_application(db,old)
    with db.transaction(True) as c:
        for table,key,column in [('credentials','id','ciphertext'),('integrations','kind','secret'),('batches','key','data'),('vault_metadata','id','verifier')]:
            for row in c.execute(f'SELECT {key},{column} FROM {table} WHERE {column} IS NOT NULL').fetchall():
                clear=old.decrypt(row[1])
                c.execute(f'UPDATE {table} SET {column}=? WHERE {key}=?',(new.encrypt(clear),row[0]))
        c.execute('DELETE FROM sessions')
        preferences=setting(c,'preferences');preferences['mode']='manual'
        save_setting(c,'preferences',preferences)
        save_setting(c,'automatic',None)
        for row in c.execute("SELECT id FROM jobs WHERE state IN ('queued','preparing','processing')").fetchall():
            transition(c,row['id'],'awaiting-authorization','restored_backup')
        c.execute("UPDATE usage SET uncertain=1 WHERE record IS NULL")
        c.execute('UPDATE discovery_files SET context=NULL,pending_origin=NULL,pending_signature=NULL,pending_at=NULL,pending_epoch=NULL,pending_evidence=NULL')
    database_check(path)
    validate_application(db,new)
    return db


class Backups:
    def __init__(self,service):
        self.service=service
        self.db=service.db
        self.path=Path(os.environ.get('SCRIPT_BACKUP_DIR',str(self.db.directory/'backups')))
        self.lock=RLock()

    def status(self):
        with self.db.transaction() as c:
            return setting(c,'backup')

    def configure(self,enabled,interval_days):
        with self.lock,self.db.transaction(True) as c:
            state=setting(c,'backup')
            state.update(enabled=enabled,interval_days=interval_days)
            if enabled:
                state.update(retry_at=None,last_error=None)
            save_setting(c,'backup',state)
            return state

    def portable(self,password):
        with self.lock:
            salt=os.urandom(16)
            data=PORTABLE+salt+password_cipher(password,salt).encrypt(archive(self.db,self.service.config.encryption_key))
            if len(data)>MAX_ARCHIVE:
                raise ValueError('Backup exceeds archive size limit')
            return data

    def local(self,*,automatic=False):
        with self.lock:
            self.path.mkdir(mode=0o700,parents=True,exist_ok=True)
            if self.path.is_symlink():
                raise ValueError('Unsafe backup directory')
            key=self.service.config.encryption_key
            name=('auto-' if automatic else 'pre-restore-')+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')+'-'+uuid4().hex+'.scriptbackup'
            dest=self.path/name
            temp=self.path/('.'+name+'.tmp')
            try:
                data=LOCAL+Fernet(key.encode('ascii')).encrypt(archive(self.db,key))
                fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
                with os.fdopen(fd,'wb') as file:
                    file.write(data);file.flush();os.fsync(file.fileno())
                with TemporaryDirectory(dir=self.db.directory) as folder:
                    snapshot=Path(folder)/'script.sqlite3'
                    unpack(temp.read_bytes(),'',snapshot,key)
                    validate_application(Database(Path(folder)),Fernet(key.encode('ascii')))
                os.replace(temp,dest)
            finally:
                temp.unlink(missing_ok=True)
            if automatic:
                with self.db.transaction(True) as c:
                    state=setting(c,'backup');state.update(last_success=now(),last_error=None,retry_at=None);save_setting(c,'backup',state)
                eligible=sorted((p for p in self.path.iterdir() if re.fullmatch(r'auto-\d{8}T\d{6}-[0-9a-f]{32}\.scriptbackup',p.name) and p.is_file() and not p.is_symlink()),key=lambda p:p.stat().st_mtime_ns,reverse=True)
                for old in eligible[4:]:
                    old.unlink()
            return dest

    def tick(self):
        state=self.status()
        last=state['last_success']
        retry=state.get('retry_at')
        stamp=datetime.now(timezone.utc)
        if not state['enabled'] or retry and datetime.fromisoformat(retry)>stamp:
            return
        if not last or datetime.fromisoformat(last)+timedelta(days=state['interval_days'])<=stamp:
            try:
                self.local(automatic=True)
            except Exception:
                with self.db.transaction(True) as c:
                    state=setting(c,'backup')
                    state.update(last_error='backup_failed',retry_at=(stamp+BACKUP_RETRY).isoformat())
                    save_setting(c,'backup',state)
                    from .discovery import event_log
                    event_log(c,'backup',code='backup_failed')

    @contextmanager
    def stage(self,data,password):
        with TemporaryDirectory(dir=self.db.directory) as directory:
            path=Path(directory)/'script.sqlite3'
            try:
                old_key=unpack(data,password,path,self.service.config.encryption_key)
                staged=prepare_restore(path,old_key,self.service.config.encryption_key)
            except Exception:
                fail('invalid_backup')
            yield staged,old_key!=self.service.config.encryption_key

    def restore(self,data,password,manager,automation,background):
        with self.stage(data,password) as (staged,foreign_installation):
            self.restore_staged(staged,foreign_installation,manager,automation,background)

    def restore_staged(self,staged,foreign_installation,manager,automation,background):
        from .jobs import JobManager
        from .automation import Automation
        from .catalog import Catalog
        catalog=automation.catalog

        def start_workers():
            manager.reset_workers()
            manager.start(background=background,acquire=False)
            automation.__init__(self.service,catalog,manager)
            automation.start(background=background)

        manager.paused.set()
        try:
            with self.db.transaction(True) as c:
                if c.execute("SELECT 1 FROM jobs WHERE state IN ('preparing','processing')").fetchone():
                    fail('backup_processing_active')
            automation.close()
            manager.close(release=False)
            started=False
            try:
                with TemporaryDirectory(dir=self.db.directory) as directory:
                    rollback=Database(Path(directory))
                    copy_database(self.db,rollback)
                    replaced=False
                    try:
                        preserve_history(rollback,staged,foreign_installation)
                        validate_application(staged,self.service.vault.cipher)
                        # Exercise startup on staging with every restored job held.
                        check=Service(replace(self.service.config,directory=staged.directory))
                        test_manager=JobManager(check)
                        test_manager.start(background=False)
                        test_automation=Automation(check,Catalog(check),test_manager)
                        try:
                            test_automation.start(background=False)
                        finally:
                            test_automation.close()
                            test_manager.close()
                        database_check(staged.path)
                        if staged.path.stat().st_size>MAX_BACKUP:
                            raise ValueError('Merged restore exceeds supported database capacity')
                        self.local()
                        replaced=True
                        copy_database(staged,self.db)
                        self.service.model_drafts.clear()
                        catalog.posters.clear()
                        start_workers()
                        started=True
                    except Exception:
                        if replaced:
                            automation.close()
                            manager.close(release=False)
                            copy_database(rollback,self.db)
                        raise
            except Exception:
                fail('invalid_backup')
            finally:
                if not started:
                    start_workers()
        finally:
            manager.paused.clear()
