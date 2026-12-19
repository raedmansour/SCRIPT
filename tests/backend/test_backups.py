from base64 import b64encode
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from script_backend.api import create_app
from script_backend.security import Config
from script_backend.db import setting,Database,now,save_setting
from script_backend.backups import Backups,MAX_BACKUP,MAX_ARCHIVE,archive,unpack
from script_backend.ledger import CACHE_LIMIT,require_billing_continuity
from script_backend.service import Service
from script_backend.jobs import JobManager
from script_backend.catalog import Catalog
from script_backend.automation import Automation
from script_engine.errors import EngineError
from unittest.mock import patch
import asyncio
import httpx
import sqlite3
from tests.backend.test_accounts import BASE,HEADERS,PASSWORD


class BackupTests(TestCase):
    def test_encrypted_roundtrip_fresh_and_retention(self):
        with TemporaryDirectory() as folder:
            root=Path(folder)
            def client(name):
                config=Config(root/name,Fernet.generate_key().decode(),allow_local_setup=True)
                return TestClient(create_app(config,background=False),base_url=BASE,client=('127.0.0.1',50000))
            def owner(c,username):
                self.assertEqual(c.post('/api/v1/auth/setup',headers=HEADERS,json={'username':username,'password':PASSWORD,'confirmation':PASSWORD}).status_code,201)
                self.assertEqual(c.post('/api/v1/auth/login',headers=HEADERS,json={'username':username,'password':PASSWORD,'remember':True}).status_code,200)
            with client('source') as c:
                owner(c,'backup-owner')
                service=c.app.state.service
                service.put_provider('fixture',{'kind':'openai','model':'fixture-model','enabled':True})
                service.credential('fixture','synthetic-ai-key')
                service.select('fixture','fixture-model')
                service.set_budget({'currency':'USD','job':None,'monthly':'2'})
                backup=c.app.state.automation.backups
                self.assertEqual(backup.status()['interval_days'],7)
                backup.tick()
                for _ in range(4):backup.local(automatic=True)
                self.assertEqual(len(list(backup.path.glob('auto-*.scriptbackup'))),4)
                result=c.post('/api/v1/backups/export',headers=HEADERS,json={'password':PASSWORD})
                self.assertEqual(result.status_code,200,result.text if result.status_code!=200 else '')
                encrypted=result.content
                self.assertNotIn(b'synthetic-ai-key',encrypted)
            with client('fresh') as c:
                owner(c,'temporary-owner')
                def restore(data,password=PASSWORD):
                    return c.post('/api/v1/backups/restore',headers=HEADERS,json={'password':password,'data':b64encode(data).decode(),'confirmed':True})
                self.assertEqual(restore(encrypted[:-5]).status_code,400)
                self.assertEqual(c.get('/api/v1/auth/account').json()['username'],'temporary-owner')
                self.assertEqual(restore(encrypted,'incorrect-password').status_code,400)
                binary_headers={**HEADERS,'X-Script-Restore-Confirmed':'1','X-Script-Backup-Password':b64encode(PASSWORD.encode()).decode(),'Content-Type':'application/octet-stream'}
                result=c.post('/api/v1/backups/restore',headers=binary_headers,content=encrypted)
                self.assertEqual(result.status_code,200,result.text)
                self.assertEqual(c.get('/api/v1/auth/account').status_code,401)
                self.assertEqual(c.post('/api/v1/auth/login',headers=HEADERS,json={'username':'backup-owner','password':PASSWORD,'remember':True}).status_code,200)
                service=c.app.state.service
                with service.db.transaction() as db:
                    self.assertEqual(setting(db,'budget')['monthly'],'2')
                    self.assertEqual(setting(db,'preferences')['mode'],'manual')
                    self.assertEqual(setting(db,'restore_billing_hold'),now()[:7])
                    with self.assertRaises(EngineError):require_billing_continuity(db,True)
                    require_billing_continuity(db,False)
                    key=db.execute('SELECT id FROM credentials').fetchone()[0]
                self.assertEqual(service.vault.resolve(key),'synthetic-ai-key')


    def test_r1_incomplete_backup_rejected_and_failed_start_rolls_back(self):
        with TemporaryDirectory() as folder:
            root=Path(folder);key=Fernet.generate_key().decode()
            source=Service(Config(root/'source',key));source.initialize()
            target=Service(Config(root/'target',key));manager=JobManager(target);manager.start(background=False)
            automation=Automation(target,Catalog(target),manager);automation.start(background=False)
            try:
                valid=Backups(source).portable(PASSWORD)
                with source.db.transaction(True) as c:
                    c.execute("DELETE FROM settings WHERE name='scheduler'")
                    self.assertEqual(c.execute('PRAGMA integrity_check').fetchone()[0],'ok')
                incomplete=Backups(source).portable(PASSWORD)
                with self.assertRaises(EngineError):
                    automation.backups.restore(incomplete,PASSWORD,manager,automation,False)
                with target.db.transaction() as c:
                    self.assertIsNotNone(setting(c,'scheduler'))
                # Fail only the first live restart after replacement; staging and
                # rollback initialization must proceed normally.
                original=automation.start
                attempts=[]
                def fail_once(instance,background=True):
                    if instance is automation and not attempts:
                        attempts.append(True)
                        raise RuntimeError('Fixture startup failure')
                    return original(background=background) if instance is automation else original.__func__(instance,background=background)
                with target.db.transaction(True) as c:
                    save_setting(c,'mode_revision',42)
                with patch.object(Automation,'start',fail_once):
                    with self.assertRaises(EngineError):
                        automation.backups.restore(valid,PASSWORD,manager,automation,False)
                with target.db.transaction() as c:
                    self.assertEqual(setting(c,'mode_revision'),42)
                    self.assertIsNotNone(setting(c,'scheduler'))
                self.assertTrue(manager.lock.file)
            finally:
                automation.close();manager.close()

    def test_s1_unauthenticated_slow_restore_never_blocks_requests(self):
        async def check():
            with TemporaryDirectory() as root:
                app=create_app(Config(Path(root)/'data',Fernet.generate_key().decode(),allow_local_setup=True),background=False)
                async with app.router.lifespan_context(app):
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url=BASE) as client:
                        body_entered=asyncio.Event()
                        release=asyncio.Event()
                        async def slow():
                            body_entered.set()
                            yield b'{'
                            await release.wait()
                            yield b'}'
                        pending=asyncio.create_task(client.post('/api/v1/backups/restore',content=slow(),headers={'Content-Type':'application/json'}))
                        result=await asyncio.wait_for(pending,2)
                        self.assertEqual(result.status_code,401)
                        self.assertFalse(body_entered.is_set())
                        self.assertEqual((await client.get('/api/v1/ready')).status_code,200)
                        release.set()
                        # A fully authenticated but still-uploading request
                        # also leaves normal application access available.
                        setup={'username':'fixture-owner','password':PASSWORD,'confirmation':PASSWORD}
                        self.assertEqual((await client.post('/api/v1/auth/setup',json=setup,headers=HEADERS)).status_code,201)
                        login={'username':'fixture-owner','password':PASSWORD,'remember':True}
                        self.assertEqual((await client.post('/api/v1/auth/login',json=login,headers=HEADERS)).status_code,200)
                        body_entered.clear();release.clear()
                        pending=asyncio.create_task(client.post('/api/v1/backups/restore',content=slow(),headers={**HEADERS,'Content-Type':'application/json'}))
                        await asyncio.wait_for(body_entered.wait(),2)
                        self.assertEqual((await client.get('/api/v1/ready')).status_code,200)
                        release.set()
                        self.assertEqual((await pending).status_code,400)
        asyncio.run(check())

    def test_b1_supported_capacity_and_bounded_backup_failure(self):
        with TemporaryDirectory() as root:
            key=Fernet.generate_key().decode()
            service=Service(Config(Path(root)/'data',key));service.initialize()
            self.assertGreater(MAX_BACKUP,CACHE_LIMIT)
            self.assertGreater(MAX_ARCHIVE,MAX_BACKUP)
            backups=Backups(service);backups.tick()
            prior=list(backups.path.glob('auto-*.scriptbackup'))
            self.assertEqual(len(prior),1)
            with service.db.transaction(True) as db:
                state=setting(db,'backup');state['last_success']=None;save_setting(db,'backup',state)
            with patch.object(backups,'local',side_effect=OSError('fixture disk failure')) as create:
                backups.tick();backups.tick()
                self.assertEqual(create.call_count,1)
            self.assertEqual(backups.status()['last_error'],'backup_failed')
            self.assertEqual(list(backups.path.glob('auto-*.scriptbackup')),prior)
            with service.db.transaction(True) as db:
                db.execute("CREATE TABLE audit_capacity_fixture(data BLOB)")
                db.execute('INSERT INTO audit_capacity_fixture VALUES (zeroblob(?))',(65*1024*1024,))
            data=backups.portable(PASSWORD)
            snap=Path(root)/'large.sqlite3'
            unpack(data,PASSWORD,snap,key)
            self.assertGreater(snap.stat().st_size,64*1024*1024)
            from contextlib import closing
            with closing(sqlite3.connect(snap)) as c:
                self.assertEqual(c.execute('PRAGMA integrity_check').fetchone()[0],'ok')
