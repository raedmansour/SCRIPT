"""Consistent, authenticated application backups. Media files are never archived."""
import base64
from contextlib import closing
from datetime import datetime,timedelta,timezone
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import RLock
from uuid import uuid4
from zipfile import ZipFile,ZIP_DEFLATED

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from .db import Database,MIGRATIONS,setting,save_setting,now
from .service import fail,transition

MAX_BACKUP=64*1024*1024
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
        files={'script.sqlite3':snapshot.read_bytes(),'vault.key':key.encode('ascii')}
        manifest={'format':1,'application':'0.3.4','created':now(),'schema':version,
                  'checksums':{name:sha256(data).hexdigest() for name,data in files.items()}}
        result=BytesIO()
        with ZipFile(result,'w',ZIP_DEFLATED) as z:
            for name,data in files.items():
                z.writestr(name,data)
            z.writestr('manifest.json',json.dumps(manifest))
        return result.getvalue()


def unpack(data,password,destination,local_key=None):
    if len(data)>MAX_BACKUP*2:
        raise ValueError('Backup exceeds size limit')
    if data.startswith(PORTABLE):
        payload=data[len(PORTABLE):]
        clear=password_cipher(password,payload[:16]).decrypt(payload[16:])
    elif local_key and data.startswith(LOCAL):
        clear=Fernet(local_key.encode('ascii')).decrypt(data[len(LOCAL):])
    else:
        raise ValueError('Unsupported backup format')
    with ZipFile(BytesIO(clear)) as z:
        names={'script.sqlite3','vault.key','manifest.json'}
        if set(z.namelist())!=names or len(z.infolist())!=3 or any(i.file_size>MAX_BACKUP or i.is_dir() for i in z.infolist()):
            raise ValueError('Unsafe archive')
        manifest=json.loads(z.read('manifest.json'))
        files={name:z.read(name) for name in ('script.sqlite3','vault.key')}
        if manifest['format']!=1 or manifest['checksums']!={name:sha256(value).hexdigest() for name,value in files.items()}:
            raise ValueError('Invalid backup manifest')
        destination.write_bytes(files['script.sqlite3'])
        if database_check(destination)!=manifest['schema']:
            raise ValueError('Invalid schema')
        key=files['vault.key'].decode('ascii')
        cipher=Fernet(key.encode('ascii'))
        with closing(sqlite3.connect(destination)) as c:
            verifier=c.execute('SELECT verifier FROM vault_metadata WHERE id=1').fetchone()
            if not verifier or cipher.decrypt(verifier[0])!=b'SCRIPT vault v1':
                raise ValueError('Invalid vault verification')
        return key


def prepare_restore(path,old_key,new_key):
    """Move encrypted state to the destination vault and hold restored work."""
    db=Database(path.parent)
    if path!=db.path:
        raise ValueError('Invalid staging database')
    db.initialize()
    old,new=Fernet(old_key.encode('ascii')),Fernet(new_key.encode('ascii'))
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
            save_setting(c,'backup',state)
            return state

    def portable(self,password):
        with self.lock:
            salt=os.urandom(16)
            return PORTABLE+salt+password_cipher(password,salt).encrypt(archive(self.db,self.service.config.encryption_key))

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
                    unpack(temp.read_bytes(),'',Path(folder)/'snapshot.sqlite3',key)
                os.replace(temp,dest)
            finally:
                temp.unlink(missing_ok=True)
            if automatic:
                with self.db.transaction(True) as c:
                    state=setting(c,'backup');state['last_success']=now();save_setting(c,'backup',state)
                import re
                eligible=sorted((p for p in self.path.iterdir() if re.fullmatch(r'auto-\d{8}T\d{6}-[0-9a-f]{32}\.scriptbackup',p.name) and p.is_file() and not p.is_symlink()),key=lambda p:p.stat().st_mtime_ns,reverse=True)
                for old in eligible[4:]:
                    old.unlink()
            return dest

    def tick(self):
        state=self.status()
        last=state['last_success']
        if state['enabled'] and (not last or datetime.fromisoformat(last)+timedelta(days=state['interval_days'])<=datetime.now(timezone.utc)):
            self.local(automatic=True)

    def restore(self,data,password,manager,automation,background):
        with TemporaryDirectory(dir=self.db.directory) as directory:
            path=Path(directory)/'script.sqlite3'
            try:
                old_key=unpack(data,password,path,self.service.config.encryption_key)
                staged=prepare_restore(path,old_key,self.service.config.encryption_key)
            except Exception:
                fail('invalid_backup')
            manager.paused.set()
            try:
                with self.db.transaction(True) as c:
                    if c.execute("SELECT 1 FROM jobs WHERE state IN ('preparing','processing')").fetchone():
                        fail('backup_processing_active')
                automation.close()
                manager.close(release=False)
                try:
                    self.local()
                    source=staged.connect();target=self.db.connect()
                    try:
                        source.backup(target)
                    finally:
                        source.close();target.close()
                    self.service.model_drafts.clear()
                    automation.catalog.posters.clear()
                finally:
                    manager.reset_workers()
                    manager.start(background=background,acquire=False)
                    catalog=automation.catalog
                    automation.__init__(self.service,catalog,manager)
                    automation.start(background=background)
            finally:
                manager.paused.clear()
