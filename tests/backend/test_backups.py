from base64 import b64encode
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from script_backend.api import create_app
from script_backend.security import Config
from script_backend.db import setting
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
                result=restore(encrypted)
                self.assertEqual(result.status_code,200,result.text)
                self.assertEqual(c.get('/api/v1/auth/account').status_code,401)
                self.assertEqual(c.post('/api/v1/auth/login',headers=HEADERS,json={'username':'backup-owner','password':PASSWORD,'remember':True}).status_code,200)
                service=c.app.state.service
                with service.db.transaction() as db:
                    self.assertEqual(setting(db,'budget')['monthly'],'2')
                    self.assertEqual(setting(db,'preferences')['mode'],'manual')
                    key=db.execute('SELECT id FROM credentials').fetchone()[0]
                self.assertEqual(service.vault.resolve(key),'synthetic-ai-key')
