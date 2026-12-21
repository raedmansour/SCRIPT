"""Stage 05 durable account, cookie and legacy migration regression tests."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from datetime import datetime, timedelta, timezone

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from script_backend.api import create_app
from script_backend.security import Config
from script_backend.accounts import Accounts, SESSION_COOKIE, digest, REMEMBER_SECONDS
from script_backend.db import Database, MIGRATIONS
from script_backend.maintenance import recover_account

BASE='http://127.0.0.1:5151'
HEADERS={'Origin':BASE,'X-Script-Request':'1'}
PASSWORD='synthetic-password-123'
OTHER='replacement-password-456'

class AccountTests(TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.config=Config(Path(self.tmp.name)/'data',Fernet.generate_key().decode(),allow_local_setup=True)

    def client(self,config=None,remote=False,https=False):
        return TestClient(create_app(config or self.config,background=False),
                          base_url='https://script.example' if https else BASE,
                          client=('192.0.2.99' if remote else '127.0.0.1',50000))

    def setup_owner(self,c,username='owner',password=PASSWORD,headers=HEADERS):
        return c.post('/api/v1/auth/setup',headers=headers,json={'username':username,'password':password,'confirmation':password})

    def login(self,c,password=PASSWORD,remember=False,username='owner',headers=HEADERS):
        return c.post('/api/v1/auth/login',headers=headers,json={'username':username,'password':password,'remember':remember})

    def assert_login(self,c,remember=False,password=PASSWORD,username='owner',headers=HEADERS):
        r=self.login(c,password,remember,username,headers)
        self.assertEqual(r.status_code,200,r.text)
        cookie=r.headers['set-cookie']
        self.assertIn('HttpOnly',cookie)
        self.assertIn('SameSite=strict',cookie)
        self.assertEqual('Max-Age=' in cookie,remember)
        if remember:self.assertIn(f'Max-Age={REMEMBER_SECONDS}',cookie)
        self.assertNotIn('token',r.json())
        return r.cookies.get(SESSION_COOKIE)

    def test_setup_boundary_and_password_hash(self):
        with self.client(remote=True) as c:
            self.assertFalse(c.get('/api/v1/auth/status').json()['setup_available'])
            self.assertEqual(self.setup_owner(c).status_code,403)
        with self.client() as c:
            self.assertTrue(c.get('/api/v1/auth/status').json()['setup_available'])
            self.assertEqual(self.setup_owner(c,headers={}).status_code,403)
            self.assertEqual(self.setup_owner(c,username='a').status_code,400)
            self.assertEqual(self.setup_owner(c,password='').status_code,400)
            self.assertEqual(c.post('/api/v1/auth/setup',headers=HEADERS,json={'username':'owner','password':PASSWORD,'confirmation':OTHER}).status_code,400)
            self.assertEqual(self.setup_owner(c).status_code,201)
            self.assertFalse(c.get('/api/v1/auth/status').json()['setup_available'])
            self.assertNotEqual(self.setup_owner(c).status_code,201)
            self.assertEqual(c.get('/api/v1/settings').status_code,401)
            with c.app.state.service.db.transaction() as db:
                row=db.execute('SELECT * FROM owner_account').fetchone()
                self.assertTrue(row['password_hash'].startswith('$argon2id$'))
                self.assertNotIn(PASSWORD,row['password_hash'])
                self.assertEqual(row['username'],'owner')

    def test_explicit_lan_http_host(self):
        lan='http://192.168.1.10:5151'
        headers={'Origin':lan,'X-Script-Request':'1'}
        with patch.dict('os.environ',{'SCRIPT_LOCAL_HTTP_HOSTS':'192.168.1.10','SCRIPT_LOCAL_PROXY_PEERS':'172.18.0.1'}):
            with TestClient(create_app(self.config,background=False),base_url=lan,client=('172.18.0.1',50000)) as fresh:
                self.assertFalse(fresh.get('/api/v1/auth/status').json()['setup_available'])
                self.assertEqual(self.setup_owner(fresh,headers=headers).status_code,403)
        with self.client() as local:
            self.assertEqual(self.setup_owner(local).status_code,201)
        with patch.dict('os.environ',{'SCRIPT_LOCAL_HTTP_HOSTS':'192.168.1.10','SCRIPT_LOCAL_PROXY_PEERS':'172.18.0.1'}):
            with TestClient(create_app(self.config,background=False),base_url=lan,client=('172.18.0.1',50000)) as trusted:
                self.assertFalse(trusted.get('/api/v1/auth/status').json()['setup_available'])
                self.assertEqual(self.login(trusted,headers={}).status_code,403)
                self.assertEqual(self.login(trusted,headers=headers).status_code,200)
                self.assertEqual(trusted.get('/api/v1/settings').status_code,200)
                self.assertEqual(trusted.get('/api/v1/settings',headers={'Host':'192.168.1.11:5151'}).status_code,403)
                self.assertEqual(trusted.get('/api/v1/settings',headers={'X-Forwarded-For':'192.0.2.1'}).status_code,403)
            with TestClient(create_app(self.config,background=False),base_url=lan,client=('192.0.2.1',50000)) as remote:
                self.assertEqual(self.login(remote,headers=headers).status_code,403)

    def test_processing_disabled_error_and_csrf_on_localhost_and_lan(self):
        with self.client() as local:
            self.assertEqual(self.setup_owner(local).status_code,201)
        for origin,peer in ((BASE,'127.0.0.1'),('http://192.168.1.10:5151','172.18.0.1')):
            with self.subTest(origin=origin), patch.dict('os.environ',{'SCRIPT_LOCAL_HTTP_HOSTS':'192.168.1.10','SCRIPT_LOCAL_PROXY_PEERS':'172.18.0.1'}):
                app=create_app(self.config,background=False)
                with TestClient(app,base_url=origin,client=(peer,50000)) as client:
                    headers={'Origin':origin,'X-Script-Request':'1'}
                    automation=app.state.automation
                    path='/api/v1/automation/admit'
                    requests=[{'kind':'episode','item_ids':['sonarr:item:3'],'request_id':'00000000-0000-4000-8000-000000000003'},
                              {'kind':'season','work_ids':['sonarr:1'],'season':2,'request_id':'00000000-0000-4000-8000-000000000002'}]
                    self.assertEqual(client.post(path,headers=headers,json=requests[0]).status_code,401)
                    self.assertEqual(self.login(client,headers=headers).status_code,200)
                    with patch.object(automation,'scope_file_ids',return_value=[]), patch.object(automation.discovery,'reconcile'):
                        for request in requests:
                            rejected=client.post(path,headers=headers,json=request)
                            self.assertEqual(rejected.status_code,403)
                            self.assertEqual(rejected.json()['error']['code'],'inference_disabled')
                            csrf=client.post(path,headers={'Origin':'http://wrong.example','X-Script-Request':'1'},json=request)
                            self.assertEqual(csrf.status_code,403)
                            self.assertEqual(csrf.json()['error']['code'],'csrf_rejected')
                    with app.state.service.db.transaction() as db:
                        self.assertEqual(db.execute('SELECT count(*) FROM jobs').fetchone()[0],0)
                        self.assertEqual(db.execute('SELECT count(*) FROM admissions').fetchone()[0],0)

    def test_one_character_password(self):
        with self.client() as c:
            self.assertEqual(self.setup_owner(c,password='x').status_code,201)
            self.assert_login(c,password='x',remember=True)
            self.assertEqual(c.put('/api/v1/auth/account',headers=HEADERS,json={'current_password':'x','username':'different','password':'','confirmation':''}).status_code,400)
            self.assertEqual(c.put('/api/v1/auth/account',headers=HEADERS,json={'current_password':'x','password':'y','confirmation':'y'}).status_code,200)
            self.assert_login(c,password='y')
        recover_account(self.config.directory,'owner','z','z')
        with self.client() as c:
            self.assert_login(c,password='z')

    def test_concurrent_setup(self):
        with self.client() as c:
            def setup(_):
                return self.setup_owner(c).status_code
            with ThreadPoolExecutor(max_workers=2) as worker:
                results=list(worker.map(setup,range(2)))
            self.assertEqual(results.count(201),1)
            self.assertNotEqual(results[0],results[1])

    def test_session_persistence_and_expiry(self):
        with self.client() as c:
            self.assertEqual(self.setup_owner(c).status_code,201)
            ordinary=self.assert_login(c)
            persistent=self.assert_login(c,True)
            self.assertNotEqual(ordinary,persistent)
            with c.app.state.service.db.transaction() as db:
                hashes=[r[0] for r in db.execute('SELECT digest FROM sessions')]
                self.assertIn(digest(persistent),hashes)
                self.assertNotIn(persistent,hashes)
        with self.client() as c:
            c.cookies.set(SESSION_COOKIE,persistent,path='/api/v1')
            self.assertEqual(c.get('/api/v1/settings').status_code,200)
            self.assertEqual(c.put('/api/v1/budget',json={'currency':'USD','monthly':'1','job':'1'}).status_code,403)
            self.assertEqual(c.put('/api/v1/budget',headers={**HEADERS,'Origin':'https://attacker.invalid'},json={'currency':'USD','monthly':'1','job':'1'}).status_code,403)
            self.assertEqual(c.put('/api/v1/budget',headers=HEADERS,json={'currency':'USD','monthly':'1','job':'1'}).status_code,200)
            with c.app.state.service.db.transaction(True) as db:
                db.execute('UPDATE sessions SET expiry=?',((datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat(),))
            self.assertEqual(c.get('/api/v1/settings').status_code,401)
            token=self.assert_login(c)
            self.assertEqual(c.delete('/api/v1/auth/session',headers=HEADERS).status_code,200)
            c.cookies.set(SESSION_COOKIE,token,path='/api/v1')
            self.assertEqual(c.get('/api/v1/settings').status_code,401)

    def test_rate_limit_and_account_changes(self):
        with self.client() as c:
            self.assertEqual(self.setup_owner(c).status_code,201)
            for _ in range(5):
                self.assertEqual(self.login(c,password='wrong').status_code,401)
            self.assertEqual(self.login(c).status_code,429)
            with c.app.state.service.db.transaction(True) as db:
                db.execute('UPDATE auth_state SET window_start=?',((datetime.now(timezone.utc)-timedelta(minutes=6)).isoformat(),))
            first=self.assert_login(c,True)
            self.assertEqual(c.get('/api/v1/auth/account').json(),{'username':'owner'})
            self.assertEqual(c.put('/api/v1/auth/account',headers=HEADERS,json={'current_password':'wrong','username':'new-owner'}).status_code,401)
            self.assertEqual(c.put('/api/v1/auth/account',headers=HEADERS,json={'current_password':PASSWORD,'username':'new-owner','password':OTHER,'confirmation':OTHER}).status_code,200)
            c.cookies.set(SESSION_COOKIE,first,path='/api/v1')
            self.assertEqual(c.get('/api/v1/settings').status_code,401)
            self.assert_login(c,password=OTHER,username='new-owner')
            with c.app.state.service.db.transaction() as db:
                events=' '.join(r[0] for r in db.execute('SELECT code FROM auth_events'))
                self.assertIn('authentication_failed',events)
                self.assertIn('account_changed',events)
                self.assertNotIn(PASSWORD,events)
        recover_account(self.config.directory,'recovered',PASSWORD,PASSWORD)
        with self.client() as c:
            self.assert_login(c,username='recovered')

    def test_legacy_migration_and_https_cookie(self):
        legacy=replace(self.config,owner_token='legacy-'+'x'*40)
        with self.client(legacy) as c:
            self.assertFalse(c.get('/api/v1/auth/status').json()['setup_available'])
            result=c.post('/api/v1/auth/session',json={'owner_token':legacy.owner_token})
            self.assertEqual(result.status_code,200)
            token=result.json()['token']
            self.assertEqual(c.get('/api/v1/settings',headers={'Authorization':'Bearer '+token}).status_code,200)
        recover_account(self.config.directory,'owner',PASSWORD,PASSWORD)
        with self.client(legacy,https=True) as c:
            self.assertEqual(c.post('/api/v1/auth/session',json={'owner_token':legacy.owner_token}).status_code,401)
            self.assertEqual(c.get('/api/v1/settings',headers={'Authorization':'Bearer '+token}).status_code,401)
            headers={'Origin':'https://script.example','X-Script-Request':'1'}
            r=self.login(c,remember=True,headers=headers)
            self.assertEqual(r.status_code,200,r.text)
            self.assertIn('Secure',r.headers['set-cookie'])
            self.assertEqual(c.get('/api/v1/settings').status_code,200)

    def test_old_database_requires_host_migration_even_without_token(self):
        db=Database(self.config.directory)
        with db.transaction(True) as c:
            for migration in MIGRATIONS[:8]:
                for statement in migration.split(';'):
                    if statement.strip():c.execute(statement)
            c.execute('PRAGMA user_version=8')
        with self.client() as c:
            self.assertFalse(c.get('/api/v1/auth/status').json()['setup_available'])
            self.assertEqual(self.setup_owner(c).status_code,403)
