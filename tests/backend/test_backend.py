"""Offline backend tests using the Stage 01 synthetic fixtures only."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from datetime import datetime, timezone
import sqlite3
import subprocess
import sys
import os

sys.path.insert(0,str(Path(__file__).parents[1]/'engine'))
from fixtures import FixtureProject, FixtureHandler, MockTransport, response, chat_response
import json
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from script_engine import EngineError, ErrorCode, ProviderConfig, ProviderKind
from script_engine.accounting import Tokens, Pricing, BudgetLimits, Money
from script_backend.api import create_app
from script_backend.db import Database, MIGRATIONS, setting, wal_supported
from script_backend.security import Config, validate_endpoint, guarded_transport
from script_backend.service import Service, transition
from script_backend.jobs import JobManager
from script_backend.files import checked_path


class BackendTests(TestCase):
    def setUp(self):
        self.project = FixtureProject().__enter__()
        self.addCleanup(self.project.__exit__,None,None,None)
        self.secret = 'synthetic-only-credential-1234'
        self.key = Fernet.generate_key().decode()
        self.config = Config(self.project.root/'data',self.key,'owner-token-'+'x'*40,(self.project.root,),(self.project.out,),(),True)
        self.transport = MockTransport(FixtureHandler())
        self.service = Service(self.config,transport_factory=lambda _:self.transport)
        self.restart()

    def restart(self):
        if hasattr(self,'manager'):
            self.manager.close()
        self.manager = JobManager(self.service)
        self.manager.start(background=False)
        self.addCleanup(self.manager.close)

    def provider(self):
        self.service.put_provider('fixture',{'kind':'openai','model':'fixture-model','enabled':True})
        self.service.credential('fixture',self.secret)
        self.service.select('fixture','fixture-model')
        self.service.set_price('fixture','fixture-model',{'currency':'USD','source':'fixture','effective_date':datetime.now(timezone.utc).date().isoformat(),'input_per_million':'1','output_per_million':'1'})

    def pair(self):
        self.service.register_pair('pair',self.project.a,self.project.e,self.project.out,identity_confirmed=True)
        self.service.register_scope('scope','episode',['pair'])

    def authorize(self):
        self.provider(); self.pair()
        return self.service.admit('scope',actor='owner',approved=True,allow_paid=True)[0]

    def process(self,id):
        self.assertEqual(self.manager.claim(),id)
        self.manager.run(id)
        return self.manager.get(id)

    def test_database_migrations_persistence_backup_rollback(self):
        self.assertFalse(wal_supported((3,49,1)))
        self.assertTrue(wal_supported((3,51,3)))
        self.assertTrue(wal_supported((3,50,7)))
        with TemporaryDirectory() as root:
            db = Database(Path(root))
            conn = db.connect()
            conn.executescript(MIGRATIONS[0])
            conn.execute('PRAGMA user_version=1')
            conn.close()
            db.initialize()
            with db.transaction() as conn:
                self.assertEqual(conn.execute('PRAGMA user_version').fetchone()[0],len(MIGRATIONS))
                self.assertEqual(conn.execute('PRAGMA foreign_keys').fetchone()[0],1)
                self.assertEqual(setting(conn,'preferences')['batch_size'],8)
                self.assertEqual(conn.execute('PRAGMA journal_mode').fetchone()[0],'wal' if wal_supported() else 'delete')
            with self.assertRaises(RuntimeError):
                with db.transaction(True) as conn:
                    conn.execute("UPDATE settings SET value='null' WHERE name='preferences'")
                    raise RuntimeError()
            db.initialize()
            with db.transaction() as conn:
                self.assertEqual(setting(conn,'preferences')['mode'],'manual')
        self.provider()
        backup = self.project.root/'backup.sqlite3'
        self.service.db.backup(backup)
        conn=sqlite3.connect(backup)
        self.assertEqual(conn.execute('SELECT count(*) FROM credentials').fetchone()[0],0)
        self.assertEqual(conn.execute('PRAGMA integrity_check').fetchone()[0],'ok')
        conn.close()
        self.assertNotIn(self.secret.encode(),backup.read_bytes())

    def test_provider_vault_redaction_and_key_loss(self):
        self.provider()
        with self.service.db.transaction() as conn:
            id,cipher = conn.execute('SELECT id,ciphertext FROM credentials').fetchone()
        self.assertNotIn(self.secret.encode(),cipher)
        self.assertEqual(self.service.vault.resolve(id),self.secret)
        self.assertNotIn(self.secret,str(self.service.providers()))
        bad = Service(replace(self.config,encryption_key=Fernet.generate_key().decode()))
        with self.assertRaises(EngineError):
            bad.vault.resolve(id)
        with self.assertRaises(RuntimeError):
            bad.initialize()
        self.service.credential('fixture','replacement-secret')
        self.assertEqual(self.service.vault.resolve(id),self.secret)
        self.service.credential('fixture',None)
        self.assertIsNone(self.service.vault.resolve(id))
        self.assertFalse(self.service.providers()[0]['credential_present'])

    def test_endpoint_restrictions_and_dns_rebinding(self):
        with self.assertRaises(EngineError):
            validate_endpoint(ProviderConfig('x',ProviderKind.CUSTOM,endpoint='https://169.254.169.254/v1'),())
        with self.assertRaises(EngineError):
            validate_endpoint(ProviderConfig('x',ProviderKind.CUSTOM,endpoint='http://169.254.169.254/v1',allow_insecure_http=True),('http://169.254.169.254/v1',))
        with self.assertRaises(EngineError):
            validate_endpoint(ProviderConfig('x',ProviderKind.CUSTOM,endpoint='https://169.254.169.254/v1'),('https://169.254.169.254/v1',))
        validate_endpoint(ProviderConfig('x',ProviderKind.OLLAMA),())
        transport = guarded_transport(ProviderConfig('x',ProviderKind.OPENAI),())
        import socket
        with patch('socket.getaddrinfo',return_value=[(socket.AF_INET,socket.SOCK_STREAM,6,'',('127.0.0.1',443))]), patch('socket.socket') as sock:
            with self.assertRaises(EngineError):
                transport.connector(('api.openai.com',443),1)
            sock.assert_not_called()

    def test_paths_traversal_symlink_and_mutation(self):
        with self.assertRaises(EngineError):
            checked_path(self.project.root/'..'/'x.srt',(self.project.root,))
        link = self.project.root/'alias.srt'
        try:
            link.symlink_to(self.project.a)
        except OSError:
            try:
                os.link(self.project.a,link)
            except OSError:
                # Sandboxed Windows denies creating links. Exercise the same
                # validation branch with a deterministic reparse-attribute fixture.
                from types import SimpleNamespace
                with patch.object(Path,'lstat',return_value=SimpleNamespace(st_mode=0,st_file_attributes=0x400)):
                    with self.assertRaises(EngineError):
                        checked_path(self.project.a,(self.project.root,))
        if link.exists():
            with self.assertRaises(EngineError):
                checked_path(link,(self.project.root,))
            link.unlink()
        job = self.authorize()
        self.project.a.write_bytes(self.project.a.read_bytes()+b'\n')
        self.assertEqual(self.process(job)['state'],'blocked-prerequisites')
        self.assertEqual(len(self.transport.requests),0)

    def test_manual_auto_scope_policy(self):
        self.provider(); self.pair()
        self.assertEqual(self.service.settings()['preferences']['mode'],'manual')
        for paid,approved in ((True,False),(False,True)):
            with self.assertRaises(EngineError):
                self.service.admit('scope',actor='owner',approved=approved,allow_paid=paid)
        with self.assertRaises(EngineError):
            self.service.admit_automatic('scope')
        with self.assertRaises(EngineError):
            self.service.mode('automatic')
        with self.assertRaises(EngineError):
            self.service.mode('automatic',True)
        self.service.set_price('fixture','fixture-model',{'currency':'USD','source':'fixture','effective_date':datetime.now(timezone.utc).date().isoformat(),'input_per_million':'1','output_per_million':'1'})
        with self.assertRaises(EngineError):
            self.service.mode('automatic',True)
        self.service.mode('automatic',True,acknowledge_unlimited=True)
        with self.assertRaises(EngineError):
            self.service.admit_automatic('scope')
        with self.assertRaises(EngineError):
            self.service.register_scope('bad','movie',['pair'])
        a = self.project.root/'New.ar.srt'; e = self.project.root/'New.en.srt'
        a.write_bytes(self.project.a.read_bytes()); e.write_bytes(self.project.e.read_bytes())
        self.service.register_pair('new',a,e,self.project.out,identity_confirmed=True,newly_eligible=True)
        self.service.register_scope('new-scope','episode',['new'])
        job = self.service.admit_automatic('new-scope')[0]
        self.service.mode('manual')
        self.assertEqual(self.manager.get(job)['state'],'awaiting-authorization')
        self.assertEqual(self.manager.claim(),None)
        self.assertEqual(len(self.transport.requests),0)

    def test_claims_duplicate_and_immutable_provider_snapshot(self):
        job = self.authorize()
        with self.assertRaises(EngineError):
            self.service.admit('scope',actor='owner',approved=True,allow_paid=True)
        with self.assertRaises(RuntimeError):
            JobManager(self.service).start(background=False)
        other=subprocess.run([sys.executable,'-c','from script_backend.jobs import ProcessLock; from pathlib import Path; import sys; ProcessLock(Path(sys.argv[1])).acquire()',str(self.config.directory)],capture_output=True,timeout=10)
        self.assertNotEqual(other.returncode,0)
        self.assertIn(b'Another backend owns this data directory',other.stderr)
        with ThreadPoolExecutor(max_workers=4) as pool:
            claimed = list(pool.map(lambda _:self.manager.claim(),range(4)))
        self.assertEqual(claimed.count(job),1)
        self.service.credential('fixture','new-secret')
        self.service.select('fixture','other-model')
        self.manager.run(job)
        result = self.manager.get(job)
        self.assertEqual(result['state'],'completed',result)
        self.assertEqual(result['model'],'fixture-model')
        self.assertTrue(self.transport.requests[0].headers['Authorization'].endswith(self.secret))
        self.assertFalse(result['receipt']['quality_verified'])
        self.assertEqual(len(list(self.project.out.glob('*.srt'))),1)

    def test_lifecycle_cancel_pause_resume_and_originals(self):
        job = self.authorize()
        original = self.project.a.read_bytes(),self.project.e.read_bytes()
        self.manager.action(job,'pause',actor='owner')
        self.assertEqual(self.manager.get(job)['state'],'paused')
        with self.assertRaises(EngineError):
            self.manager.action(job,'resume',actor='owner')
        self.manager.action(job,'resume',actor='owner',approved=True)
        result = self.process(job)
        self.assertEqual(result['state'],'completed',result)
        self.assertEqual(original,(self.project.a.read_bytes(),self.project.e.read_bytes()))
        rerun = self.service.admit('scope',actor='owner',approved=True,allow_paid=True,reprocess=True)[0]
        self.manager.action(rerun,'cancel',actor='owner')
        self.assertEqual(self.manager.get(rerun)['state'],'cancelled')
        self.assertIsNone(self.manager.claim())
        self.assertGreater(self.manager.cache_cleanup()['removed'],0)
        self.assertEqual(self.service.ledger.cache_stats()['entries'],0)
        self.assertEqual(original,(self.project.a.read_bytes(),self.project.e.read_bytes()))
        self.assertEqual(len(list(self.project.out.glob('*.srt'))),1)

    def test_batch_recovery_and_usage_restart(self):
        self.provider(); self.pair()
        prefs = self.service.settings()['preferences']; prefs.pop('mode'); prefs['batch_size']=2
        self.service.preferences(prefs)
        job = self.service.admit('scope',actor='owner',approved=True,allow_paid=True)[0]
        fixture = FixtureHandler()
        def handler(request,cancel):
            if len(self.transport.requests)==2:
                raise EngineError(ErrorCode.QUOTA,'fixture failure')
            return fixture(request,cancel)
        self.transport.handler = handler
        result = self.process(job)
        self.assertEqual(result['state'],'failed',result)
        self.assertEqual(self.service.ledger.cache_stats()['entries'],1)
        self.assertEqual(len(self.service.ledger.records(job)),2)
        self.restart()
        self.transport.handler = fixture
        self.manager.action(job,'retry',actor='owner',approved=True)
        result = self.process(job)
        self.assertEqual(result['state'],'completed',result)
        self.assertEqual(len(self.transport.requests),4)
        self.assertEqual(result['receipt']['cached_batches'],1)
        self.assertGreaterEqual(self.service.ledger.summary(job).retries,1)

    def test_retired_review_legacy_job_is_held_and_never_restarted(self):
        self.provider();self.pair()
        prefs=self.service.settings()['preferences'];prefs.pop('mode');prefs.update(review=True,batch_size=2)
        self.service.preferences(prefs)
        self.assertFalse(self.service.settings()['preferences']['review'])
        job=self.service.admit('scope',actor='owner',approved=True,allow_paid=True)[0]
        with self.service.db.transaction(True) as conn:
            conn.execute("UPDATE jobs SET snapshot=json_set(snapshot,'$.options.review',json('true')) WHERE id=?",(job,))
        self.restart()
        self.assertIsNone(self.manager.claim())
        result=self.manager.get(job)
        self.assertEqual(result['state'],'blocked-prerequisites')
        self.assertEqual(result['error'],'legacy_pipeline_retired')
        self.assertTrue(result['options']['review'])
        with self.assertRaises(EngineError):
            self.manager.action(job,'retry',actor='owner',approved=True)
        self.assertEqual(len(self.transport.requests),0)

    def recovery_project(self,count):
        starts=[10000+i*6000+(i*i%11)*100 for i in range(count)]
        self.project.ar_rows=[(i+1,t,t+3000,f'عبارة عربية تجريبية {i+1}') for i,t in enumerate(starts)]
        self.project.en_rows=[(i+1,t,t+3000,f'Synthetic English source {i+1}') for i,t in enumerate(starts)]
        self.project.write()
        prefs=self.service.settings()['preferences'];prefs.pop('mode');prefs.update(batch_size=8,review=False,timing='arabic-authoritative')
        self.service.preferences(prefs)
        self.pair()

    def test_deepseek_translation_structural_retry_and_cache_recovery(self):
        from script_engine.subtitles import read_srt
        self.service.put_provider('deepseek',{'kind':'deepseek','model':'deepseek-flash','enabled':True})
        self.service.credential('deepseek',self.secret)
        self.service.select('deepseek','deepseek-flash')
        self.recovery_project(24)
        job=self.service.admit('scope',actor='owner',approved=True,allow_paid=True)[0]
        fixture=FixtureHandler();calls=[];payloads=[]
        def incorrect_count(request,cancel):
            body=json.loads(request.body)
            self.assertEqual(body['model'],'deepseek-flash')
            self.assertEqual(body['thinking'],{'type':'disabled'})
            payload=json.loads(body['messages'][1]['content'])
            self.assertNotIn('review_candidate',payload['target_cues'][0])
            ids=[int(t['id']) for t in payload['target_cues']]
            calls.append(ids);payloads.append(payload)
            if ids==list(range(9,17)):
                return chat_response('{"cues":[]}',model='deepseek-flash')
            return fixture(request,cancel)
        self.transport.handler=incorrect_count
        originals=(self.project.a.read_bytes(),self.project.e.read_bytes())
        result=self.process(job)
        self.assertEqual(result['state'],'completed',result)
        self.assertEqual(calls,[list(range(1,9)),list(range(9,17)),list(range(9,17)),list(range(9,13)),list(range(13,17)),list(range(17,25))])
        self.assertTrue(all('bilingual_context_only' in payload for payload in payloads))
        for payload,expected in ((payloads[3],'13'),(payloads[4],'12')):
            self.assertIn(expected,{c['id'] for c in payload['bilingual_context_only']['arabic']})
        records=self.service.ledger.records(job)
        self.assertEqual(len(records),6)
        self.assertEqual(sum(r.error==ErrorCode.TARGET_CUE_COUNT for r in records),2)
        self.assertTrue(all(r.phase=='translation' for r in records))
        self.assertEqual(result['progress']['completed'],result['progress']['total'])
        final=read_srt(self.project.out/result['receipt']['path'])
        self.assertEqual([(c.id,c.timestamp) for c in final.cues],[(c.id,c.timestamp) for c in read_srt(self.project.a).cues])
        self.assertEqual(originals,(self.project.a.read_bytes(),self.project.e.read_bytes()))
        with self.assertRaises(EngineError):
            self.manager.action(job,'retry',actor='owner',approved=True)
        self.assertEqual(len(self.transport.requests),6)

    def test_stage1202_interrupted_recovery_resumes_durable_parent_and_child(self):
        self.provider();self.recovery_project(24)
        job=self.service.admit('scope',actor='owner',approved=True,allow_paid=True)[0]
        fixture=FixtureHandler();calls=[]
        def interrupted(request,cancel):
            ids=[int(t['id']) for t in json.loads(json.loads(request.body)['messages'][1]['content'])['target_cues']]
            calls.append(ids)
            if ids==list(range(9,17)):
                return chat_response('{"cues":[]}')
            if ids==list(range(13,17)):
                raise EngineError(ErrorCode.QUOTA,'Synthetic interruption.')
            return fixture(request,cancel)
        self.transport.handler=interrupted
        failed=self.process(job)
        self.assertEqual(failed['state'],'failed',failed)
        self.assertEqual(failed['error'],'quota')
        self.assertEqual(calls,[list(range(1,9)),list(range(9,17)),list(range(9,17)),list(range(9,13)),list(range(13,17))])
        self.assertEqual(failed['progress']['completed'],1)
        self.assertFalse(list(self.project.out.glob('*.srt')))
        self.assertGreaterEqual(self.service.ledger.cache_stats()['entries'],3)
        # Reload the service and encrypted cache, rather than keeping a
        # reference to the original application's in-memory state.
        self.service=Service(self.config,transport_factory=lambda _:self.transport)
        self.restart()
        resumed=[]
        def success(request,cancel):
            resumed.append([int(t['id']) for t in json.loads(json.loads(request.body)['messages'][1]['content'])['target_cues']])
            return fixture(request,cancel)
        self.transport.handler=success
        self.manager.action(job,'retry',actor='owner',approved=True)
        result=self.process(job)
        self.assertEqual(result['state'],'completed',result)
        self.assertEqual(resumed,[list(range(13,17)),list(range(17,25))])
        self.assertEqual(result['receipt']['cached_batches'],2)
        self.assertEqual(len(self.service.ledger.records(job)),7)

    def test_stage1202_monthly_budget_stops_additional_recovery_requests(self):
        from script_engine import EngineOptions,TimingStrategy,PairEvidence,analyze,read_srt
        from script_engine.pipeline import prepare,batches,estimate_input,translation_dispatch_request
        self.provider();self.recovery_project(8)
        a,e=read_srt(self.project.a),read_srt(self.project.e)
        opts=EngineOptions(timing=TimingStrategy.ARABIC,batch_size=8)
        batch=batches(prepare(a,e,analyze(a,e,PairEvidence(True)),opts),opts)[0]
        root_tokens=estimate_input(translation_dispatch_request(batch.request))+batch.request.max_output_tokens
        rate=(Decimal('900000')/Decimal(root_tokens)).quantize(Decimal('.0001'))
        price={'currency':'USD','source':'synthetic recovery test','effective_date':datetime.now(timezone.utc).date().isoformat(),
               'input_per_million':str(rate),'output_per_million':str(rate),'cached_per_million':str(rate),'cache_write_per_million':str(rate)}
        self.service.set_price('fixture','fixture-model',price)
        self.service.set_budget({'currency':'USD','job':None,'monthly':'2'})
        job=self.service.admit('scope',actor='owner',approved=True,allow_paid=True)[0]
        actual_tokens=int(Decimal('850000')/rate)-1
        def invalid(request,cancel):
            self.assertEqual(len(json.loads(json.loads(request.body)['messages'][1]['content'])['target_cues']),8)
            return chat_response('{"cues":[]}',usage={'prompt_tokens':actual_tokens,'completion_tokens':0,
                         'prompt_tokens_details':{'cached_tokens':0,'cache_write_tokens':0},'completion_tokens_details':{'reasoning_tokens':0}})
        self.transport.handler=invalid
        result=self.process(job)
        self.assertEqual(result['state'],'blocked-budget',result)
        self.assertEqual(result['error'],'budget')
        self.assertEqual(len(self.transport.requests),2)
        records=self.service.ledger.records(job)
        self.assertEqual(len(records),2)
        self.assertTrue(all(r.error==ErrorCode.TARGET_CUE_COUNT for r in records))
        self.assertLess(sum(r.guard_cost.amount for r in records),Decimal('2'))
        self.assertFalse(list(self.project.out.glob('*.srt')))
        self.assertEqual(self.service.settings()['budget']['monthly'],'2')

    def test_stage1202_source_change_between_recovery_children_blocks_dispatch(self):
        self.provider();self.recovery_project(8)
        job=self.service.admit('scope',actor='owner',approved=True,allow_paid=True)[0]
        fixture=FixtureHandler();sizes=[]
        def changed(request,cancel):
            targets=json.loads(json.loads(request.body)['messages'][1]['content'])['target_cues']
            sizes.append(len(targets))
            if len(targets)==8:
                return chat_response('{"cues":[]}')
            response=fixture(request,cancel)
            self.project.e.write_bytes(self.project.e.read_bytes().replace(b'Synthetic English',b'Updated English'))
            return response
        self.transport.handler=changed
        result=self.process(job)
        self.assertEqual(result['state'],'blocked-prerequisites',result)
        self.assertEqual(result['error'],'source_changed')
        self.assertEqual(sizes,[8,8,4])
        self.assertEqual(len(self.service.ledger.records(job)),3)
        self.assertFalse(list(self.project.out.glob('*.srt')))
        self.assertGreaterEqual(self.service.ledger.cache_stats()['entries'],2)

    def test_job_api_historical_and_failed_retry_metadata(self):
        self.provider(); self.pair()
        base='/api/v1'
        historical=self.service.admit('scope',actor='owner',approved=True,allow_paid=True)[0]
        self.assertEqual(self.process(historical)['state'],'completed')
        # Simulate usage persisted before phase diagnostics were introduced.
        with self.service.db.transaction(True) as conn:
            conn.execute("UPDATE usage SET record=json_remove(record,'$.phase','$.response_detail') WHERE job_id=?",(historical,))
            conn.execute("UPDATE jobs SET snapshot=json_set(snapshot,'$.options.review',json('true')) WHERE id=?",(historical,))
        prefs=self.service.settings()['preferences'];prefs.pop('mode');prefs.update(review=True,batch_size=2)
        self.service.preferences(prefs)
        failed=self.service.admit('scope',actor='owner',approved=True,allow_paid=True,reprocess=True)[0]
        fixture=FixtureHandler()
        def invalid_review(request,cancel):
            payload=json.loads(json.loads(request.body)['messages'][1]['content'])
            if payload['target_cues'][0]['id']=='1':return fixture(request,cancel)
            return chat_response('{bad')
        self.transport.handler=invalid_review
        self.assertEqual(self.process(failed)['state'],'failed')
        self.manager.close()
        with TestClient(create_app(self.config,transport_factory=lambda _:self.transport,background=False)) as client:
            headers={'Authorization':'Bearer '+client.post(base+'/auth/session',json={'owner_token':self.config.owner_token}).json()['token']}
            def call(method,path,**kwargs):
                return client.request(method,base+path,headers=headers,**kwargs)
            for endpoint in ('/jobs?offset=0&limit=50','/history?offset=0&limit=50'):
                result=call('GET',endpoint)
                self.assertEqual(result.status_code,200,result.text)
                jobs={j['id']:j for j in result.json()}
                self.assertEqual(set(jobs),{historical,failed})
                self.assertEqual(jobs[historical]['progress']['request_retries'],0)
                self.assertTrue(jobs[historical]['options']['review'])
                self.assertEqual(jobs[failed]['progress']['stage'],'failed')
                self.assertEqual(jobs[failed]['progress']['request_retries'],1)
                self.assertEqual(jobs[failed]['progress']['requests'],3)
                self.assertEqual(jobs[failed]['retry_count'],0)
            for endpoint in (f'/jobs/{failed}',f'/jobs/{failed}/progress'):
                result=call('GET',endpoint)
                self.assertEqual(result.status_code,200,result.text)
                self.assertEqual(result.json()['progress']['request_retries'],1)
            self.assertEqual(call('GET','/usage').status_code,200)
            duplicate=call('POST','/jobs',json={'scope_id':'scope','approved':True,'allow_paid':True,'reprocess':True})
            self.assertEqual(duplicate.status_code,409,duplicate.text)
            self.assertEqual(duplicate.json()['error']['code'],'duplicate')
            before=len(self.transport.requests)
            result=call('POST',f'/jobs/{failed}/retry',json={'approved':False})
            self.assertEqual(result.status_code,200,result.text)
            self.assertEqual(result.json()['id'],failed)
            self.assertEqual(result.json()['state'],'queued')
            self.assertEqual(result.json()['progress']['request_retries'],1)
            self.assertEqual(len(self.transport.requests),before)
            prior_usage=call('GET','/usage').json()
            self.assertEqual(call('DELETE','/history').status_code,200)
            self.assertEqual(call('GET','/history').json(),[])
            self.assertEqual(call('GET',f'/jobs/{historical}').json()['state'],'completed')
            self.assertEqual(call('GET','/usage').json(),prior_usage)

    def test_uncertain_reservation_and_budget_concurrency(self):
        job = self.authorize()
        self.assertEqual(self.manager.claim(),job)
        with self.service.db.transaction(True) as conn:
            transition(conn,job,'processing',owner=self.manager.owner)
        price = Pricing('fixture','fixture-model','USD','fixture',datetime.now(timezone.utc).date(),Decimal('1000000'),Decimal('1000000'))
        limits = BudgetLimits('USD',Decimal('3'),Decimal('3'))
        def reserve(_):
            try:
                return self.service.ledger.reserve(job,'fixture','fixture-model',Tokens(1,1),price,limits,metered=True)
            except EngineError:
                return None
        with ThreadPoolExecutor(max_workers=4) as pool:
            reservations=list(pool.map(reserve,range(4)))
        self.assertEqual(sum(r is not None for r in reservations),1)
        self.restart()
        self.assertEqual(self.manager.get(job)['state'],'interrupted')
        self.assertEqual(self.service.ledger.details(job)['uncertain_requests'],1)
        with self.assertRaises(EngineError):
            self.manager.action(job,'resume',actor='owner',approved=True)
        self.manager.action(job,'resume',actor='owner',approved=True,allow_uncertain=True)
        self.manager.claim()
        with self.service.db.transaction(True) as conn:
            transition(conn,job,'processing',owner=self.manager.owner)
        for candidate in (price,None):
            with self.assertRaises(EngineError):
                self.service.ledger.reserve(job,'fixture','fixture-model',Tokens(1,1),candidate,limits,metered=True)
        record=self.service.ledger.records(job)[0]
        self.assertIsNone(record.provider_tokens)
        self.assertIsNone(record.actual_billing)
        self.service.ledger.reconcile_billing(record.reservation.id,Money(Decimal('1'),'USD'),'fixture statement')
        self.assertEqual(self.service.ledger.details(job)['uncertain_requests'],0)

    def test_crash_after_atomic_publication_recovers_receipt(self):
        job = self.authorize()
        self.assertEqual(self.manager.claim(),job)
        from script_backend import jobs
        original=jobs.transition
        def crash(conn,id,state,*a,**kw):
            if state=='completed':
                raise SystemExit('synthetic process death')
            return original(conn,id,state,*a,**kw)
        with patch('script_backend.jobs.transition',side_effect=crash):
            with self.assertRaises(SystemExit):
                self.manager.run(job)
        self.assertEqual(len(list(self.project.out.glob('*.srt'))),1)
        self.restart()
        self.assertEqual(self.manager.get(job)['state'],'completed')
        self.assertEqual(len(list(self.project.out.glob('*.srt'))),1)

    def test_unverified_publication_blocks_duplicate_retry(self):
        job=self.authorize()
        self.assertEqual(self.manager.claim(),job)
        from script_backend import jobs
        original=jobs.transition
        def crash(conn,id,state,*args,**kwargs):
            if state=='completed':
                raise SystemExit('synthetic process death')
            return original(conn,id,state,*args,**kwargs)
        with patch('script_backend.jobs.transition',side_effect=crash):
            with self.assertRaises(SystemExit):
                self.manager.run(job)
        output=next(self.project.out.glob('*.srt'))
        output.write_bytes(b'changed outside application')
        self.restart()
        self.assertEqual(self.manager.get(job)['state'],'blocked-prerequisites')
        with self.assertRaises(EngineError):
            self.manager.action(job,'retry',actor='owner',approved=True)
        self.assertEqual(len(list(self.project.out.glob('*.srt'))),1)

    def test_budget_pricing_refresh_requires_explicit_approval(self):
        self.provider(); self.pair()
        self.service.set_budget({'currency':'USD','job':'5','monthly':None})
        job=self.service.admit('scope',actor='owner',approved=True,allow_paid=True)[0]
        # Legacy queued work may have been admitted before pricing was required.
        with self.service.db.transaction(True) as connection:
            connection.execute("UPDATE jobs SET snapshot=json_set(snapshot,'$.pricing',null) WHERE id=?",(job,))
            connection.execute("UPDATE authorizations SET evidence=json_set(evidence,'$.pricing',null) WHERE job_id=?",(job,))
        self.assertEqual(self.process(job)['state'],'blocked-budget')
        self.assertEqual(self.manager.get(job)['error'],'missing_model_pricing')
        self.assertEqual(len(self.transport.requests),0)
        self.service.set_price('fixture','fixture-model',{'currency':'USD','source':'fixture price','effective_date':datetime.now(timezone.utc).date().isoformat(),'input_per_million':'1','output_per_million':'1','cached_per_million':'1','cache_write_per_million':'1'})
        with self.assertRaises(EngineError):
            self.manager.action(job,'retry',actor='owner',refresh_pricing=True)
        self.manager.action(job,'retry',actor='owner',approved=True,refresh_pricing=True)
        result=self.process(job)
        self.assertEqual(result['state'],'completed')
        self.assertEqual(len(result['authorizations']),2)
        self.assertIsNone(result['authorizations'][1]['pricing'])
        self.assertEqual(result['authorizations'][0]['pricing']['source'],'fixture price')
        self.restart()
        self.assertEqual(self.manager.get(job)['state'],'completed')
        self.assertEqual(len(list(self.project.out.glob('*.srt'))),1)

    def test_backup_restore_with_encrypted_credentials(self):
        from script_backend.maintenance import restore
        job=self.authorize()
        with self.service.db.transaction() as conn:
            reference=conn.execute('SELECT id FROM credentials').fetchone()[0]
        backup=self.project.root/'full.sqlite3'
        self.service.db.backup(backup,include_credentials=True)
        restored=restore(backup,self.project.root/'restored')
        restored_service=Service(replace(self.config,directory=restored.directory))
        restored_manager=JobManager(restored_service)
        restored_manager.start(background=False)
        self.addCleanup(restored_manager.close)
        self.assertEqual(restored_service.vault.resolve(reference),self.secret)
        self.assertEqual(restored_manager.get(job)['state'],'awaiting-authorization')
        self.assertNotIn(self.secret.encode(),backup.read_bytes())
        restored_manager.close()
        with self.assertRaises(ValueError):
            restore(backup,restored.directory)

    def test_active_pause_boundary_and_preflight(self):
        self.provider(); self.pair()
        prefs=self.service.settings()['preferences']; prefs.pop('mode'); prefs['batch_size']=2
        self.service.preferences(prefs)
        estimate=self.service.preflight('scope')
        self.assertEqual(estimate['items'][0]['translation_requests'],3)
        self.assertGreater(estimate['items'][0]['estimated_cost']['amount'],0)
        self.assertEqual(len(self.transport.requests),0)
        job=self.service.admit('scope',actor='owner',approved=True,allow_paid=True)[0]
        fixture=FixtureHandler()
        def handler(req,cancel):
            self.manager.action(job,'pause',actor='owner')
            return fixture(req,cancel)
        self.transport.handler=handler
        self.assertEqual(self.process(job)['state'],'paused')
        self.assertEqual(len(self.transport.requests),1)
        self.assertEqual(self.service.ledger.cache_stats()['entries'],1)
        self.transport.handler=fixture
        self.manager.action(job,'resume',actor='owner',approved=True)
        self.assertEqual(self.process(job)['state'],'completed')
        self.assertEqual(len(self.transport.requests),3)

    def test_automatic_restart_and_unknown_cost_monthly_guard(self):
        self.provider()
        self.service.set_price('fixture','fixture-model',{'currency':'USD','source':'fixture','effective_date':datetime.now(timezone.utc).date().isoformat(),'input_per_million':'1','output_per_million':'1'})
        self.service.mode('automatic',True,acknowledge_unlimited=True)
        a=self.project.root/'New.ar.srt'; e=self.project.root/'New.en.srt'
        a.write_bytes(self.project.a.read_bytes()); e.write_bytes(self.project.e.read_bytes())
        self.service.register_pair('new',a,e,self.project.out,identity_confirmed=True,newly_eligible=True)
        self.service.register_scope('new-scope','episode',['new'])
        auto=self.service.admit_automatic('new-scope')[0]
        self.restart()
        self.assertEqual(self.manager.get(auto)['state'],'awaiting-authorization')
        self.assertEqual(self.service.settings()['preferences']['mode'],'automatic')
        self.assertIsNone(self.manager.claim())
        self.pair()
        job=self.service.admit('scope',actor='owner',approved=True,allow_paid=True)[0]
        self.assertEqual(self.manager.claim(),job)
        with self.service.db.transaction(True) as conn:
            transition(conn,job,'processing',owner=self.manager.owner)
        reservation=self.service.ledger.reserve(job,'fixture','fixture-model',Tokens(1,1),None,BudgetLimits(),metered=True)
        self.service.ledger.settle(reservation,duration=.1,retry=False,error=ErrorCode.CONNECTION)
        self.assertIsNone(self.service.ledger.summary(job).known_calculated_cost)
        self.service.set_budget({'currency':'USD','job':None,'monthly':'100'})
        self.manager.action(auto,'resume',actor='owner',approved=True)
        with self.service.db.transaction(True) as conn:
            transition(conn,auto,'processing',owner=self.manager.owner)
        price=Pricing('fixture','fixture-model','USD','fixture',datetime.now(timezone.utc).date(),Decimal('1'),Decimal('1'))
        with self.assertRaises(EngineError):
            self.service.ledger.reserve(auto,'fixture','fixture-model',Tokens(1,1),price,BudgetLimits(),metered=True)

    def test_distinct_jobs_share_monthly_cap(self):
        self.provider(); self.pair()
        a=self.project.root/'Second.ar.srt'; e=self.project.root/'Second.en.srt'
        a.write_bytes(self.project.a.read_bytes()); e.write_bytes(self.project.e.read_bytes())
        self.service.register_pair('second',a,e,self.project.out,identity_confirmed=True)
        self.service.register_scope('second-scope','episode',['second'])
        prefs=self.service.settings()['preferences']; prefs.pop('mode'); prefs['concurrency']=2
        self.service.preferences(prefs)
        self.service.set_budget({'currency':'USD','job':None,'monthly':'3'})
        ids=[self.service.admit(scope,actor='owner',approved=True,allow_paid=True)[0] for scope in ('scope','second-scope')]
        for _ in ids:
            id=self.manager.claim()
            with self.service.db.transaction(True) as conn:
                transition(conn,id,'processing',owner=self.manager.owner)
        price=Pricing('fixture','fixture-model','USD','fixture',datetime.now(timezone.utc).date(),Decimal('1000000'),Decimal('1000000'))
        def reserve(id):
            try:
                return self.service.ledger.reserve(id,'fixture','fixture-model',Tokens(1,1),price,BudgetLimits(),metered=True)
            except EngineError:
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(reserve,ids))
        self.assertEqual(sum(r is not None for r in results),1)

    def test_session_rotation_and_active_cancel(self):
        token=self.service.sessions.create(self.config.owner_token)['token']
        self.assertTrue(self.service.sessions.check(token))
        changed=Service(replace(self.config,owner_token='different-'+'z'*40))
        with self.assertRaises(EngineError):
            changed.sessions.check(token)
        self.provider(); self.pair()
        prefs=self.service.settings()['preferences']; prefs.pop('mode'); prefs['batch_size']=2
        self.service.preferences(prefs)
        job=self.service.admit('scope',actor='owner',approved=True,allow_paid=True)[0]
        original=FixtureHandler()
        def handle(req,cancel):
            self.manager.action(job,'cancel',actor='owner')
            return original(req,cancel)
        self.transport.handler=handle
        self.assertEqual(self.process(job)['state'],'cancelled')
        self.assertEqual(len(self.transport.requests),1)
        self.assertEqual(self.service.ledger.summary(job).requests,1)
        self.assertEqual(len(list(self.project.out.glob('*.srt'))),0)

    def test_model_price_defaults_and_manual_overrides(self):
        from script_backend.model_pricing import current_price
        self.provider()
        self.pair()
        self.service.select('fixture','gpt-6.2-sol')
        self.service.set_budget({'currency':'USD','job':None,'monthly':'4'})
        with self.service.db.transaction() as c:
            price=current_price(c,'fixture','gpt-6.2-sol')
            self.assertEqual([price[k] for k in ('input_per_million','output_per_million','cached_per_million','cache_write_per_million')],['2.00','10.00','0.10','2.50'])
            self.assertIsNone(current_price(c,'fixture','deepseek-flash'))
            self.assertIsNone(current_price(c,'fixture','gpt-6.2-sol-unverified'))
            self.assertEqual(current_price(c,'fixture','fixture-model')['source'],'fixture')
        estimate=self.service.preflight('scope')['items'][0]
        self.assertGreater(estimate['estimated_cost']['amount'],0)
        job=self.service.admit('scope',actor='owner',approved=True,allow_paid=True)[0]
        self.assertFalse(self.transport.requests)
        override={'currency':'USD','effective_date':datetime.now(timezone.utc).date().isoformat(),
                  'source':'owner rate','input_per_million':'3','output_per_million':'9'}
        self.service.set_price('fixture','gpt-6.2-sol',override)
        with self.service.db.transaction() as c:
            self.assertEqual(current_price(c,'fixture','gpt-6.2-sol')['source'],'owner rate')
            snapshot=json.loads(c.execute('SELECT snapshot FROM jobs WHERE id=?',(job,)).fetchone()[0])
            self.assertEqual(snapshot['pricing'],price)
        self.service.select('fixture','unpriced-model')
        self.assertEqual(self.service.preflight('scope')['items'][0]['code'],'missing_model_pricing')
        with self.assertRaises(EngineError) as exc:
            self.service.admit('scope',actor='owner',approved=True,allow_paid=True,reprocess=True)
        self.assertEqual(exc.exception.code,'missing_model_pricing')
        with self.assertRaises(EngineError):
            self.service.set_price('fixture','unpriced-model',{**override,'input_per_million':'0'})

    def test_reasoning_effort_persistence_and_job_snapshots(self):
        self.provider()
        self.service.select('fixture','gpt-6.2-sol')
        self.pair()
        before=self.service.admit('scope',actor='owner',approved=True,allow_paid=True)[0]
        self.manager.close()
        with TestClient(create_app(self.config,transport_factory=lambda _:self.transport,background=False)) as client:
            base='/api/v1'
            token=client.post(base+'/auth/session',json={'owner_token':self.config.owner_token}).json()['token']
            headers={'Authorization':'Bearer '+token}
            settings=client.get(base+'/settings',headers=headers).json()
            self.assertEqual(settings['reasoning_levels']['openai']['gpt-6.2-sol'],['low','medium','high'])
            self.assertEqual(settings['reasoning_levels']['deepseek']['deepseek-flash'],['low','high'])
            self.assertEqual(settings['reasoning_efforts'],{})
            body={k:settings['preferences'][k] for k in ('timing','batch_size','max_requests','context_cues')}
            body.update(budget=settings['budget'],provider_id='fixture',reasoning_model='gpt-6.2-sol',reasoning_effort='high')
            saved=client.put(base+'/settings/engine',headers=headers,json=body)
            self.assertEqual(saved.status_code,200,saved.text)
            self.assertEqual(saved.json()['reasoning_efforts'],{'fixture':{'gpt-6.2-sol':'high'}})
            self.assertFalse(self.transport.requests)
            invalid={**body,'reasoning_model':'other','budget':{'monthly':'1'}}
            self.assertEqual(client.put(base+'/settings/engine',headers=headers,json=invalid).status_code,400)
            self.assertEqual(client.get(base+'/settings',headers=headers).json()['budget'],settings['budget'])
        self.service=Service(self.config,transport_factory=lambda _:self.transport)
        self.restart()
        self.assertEqual(self.service.settings()['reasoning_efforts']['fixture']['gpt-6.2-sol'],'high')
        self.service.select('fixture','gpt-4o')
        self.service.put_provider('ds',{'kind':'deepseek','model':'deepseek-flash','enabled':True})
        self.service.credential('ds',self.secret)
        self.service.select('ds','deepseek-flash')
        with self.service.db.transaction(True) as c:
            self.service.save_reasoning_effort(c,self.service.get_provider(c,'ds'),'low')
            with self.assertRaises(EngineError):
                self.service.save_reasoning_effort(c,self.service.get_provider(c,'ds'),'medium')
        self.service.select('fixture','gpt-6.2-sol')
        self.assertEqual(self.process(before)['state'],'completed')
        self.assertNotIn('reasoning_effort',json.loads(self.transport.requests[-1].body))
        after=self.service.admit('scope',actor='owner',approved=True,allow_paid=True,reprocess=True)[0]
        with self.service.db.transaction(True) as c:
            self.service.save_reasoning_effort(c,self.service.get_provider(c,'fixture'),'default')
        self.assertEqual(self.process(after)['state'],'completed')
        self.assertEqual(json.loads(self.transport.requests[-1].body)['reasoning_effort'],'high')
        self.assertEqual(self.service.ledger.summary(after).provider_tokens.reasoning,3)
        self.assertEqual(self.service.settings()['reasoning_efforts'],{'ds':{'deepseek-flash':'low'}})

    def test_unified_settings_transaction(self):
        self.manager.close()
        self.transport.handler=lambda req,cancel:response({'data':[{'id':'fixture-model'}]})
        with TestClient(create_app(self.config,transport_factory=lambda _:self.transport,background=False)) as client:
            base='/api/v1'
            token=client.post(base+'/auth/session',json={'owner_token':self.config.owner_token}).json()['token']
            headers={'Authorization':'Bearer '+token}
            def call(method,path,body=None):
                return client.request(method,base+path,headers=headers,json=body)
            settings=call('GET','/settings').json()
            automation=call('GET','/automation/settings').json()
            general={'automation':{**automation,'retry_minutes':17},'suffix':'CHECK','concurrency':3}
            self.assertEqual(call('PUT','/settings/general',general).status_code,200)
            self.assertEqual(call('GET','/settings').json()['preferences']['suffix'],'CHECK')
            self.assertEqual(call('GET','/automation/settings').json()['retry_minutes'],17)
            draft={'kind':'openai','model':'fixture-model','secret':'synthetic-engine-key'}
            engine={'budget':{'currency':'USD','monthly':'12'},'review':True,'timing':'english-authoritative','max_requests':20,'batch_size':4,'context_cues':2,'provider_id':'fixture','provider':draft,'activate':True}
            self.assertEqual(call('PUT','/settings/engine',engine).status_code,400)
            after=call('GET','/settings').json()
            self.assertEqual(after['budget'],settings['budget'])
            self.assertFalse(after['preferences']['review'])
            self.assertEqual(call('GET','/providers').json(),[])
            proof=call('POST','/providers/fixture/connection-test',draft).json()['verification']
            engine['provider']={**draft,'verification':proof}
            saved=call('PUT','/settings/engine',engine)
            self.assertEqual(saved.status_code,200,saved.text)
            self.assertEqual(saved.json()['active']['provider_id'],'fixture')
            self.assertEqual(saved.json()['preferences']['suffix'],'CHECK')
            self.assertFalse(saved.json()['preferences']['review'])
            self.assertNotIn('synthetic-engine-key',call('GET','/providers').text)
            engine.pop('provider');engine['activate']=False;engine['budget']['monthly']='13'
            self.assertEqual(call('PUT','/settings/engine',engine).status_code,200)
            self.assertEqual(len(self.transport.requests),1)

    def test_discovered_models_persist_per_provider_configuration(self):
        self.manager.close()
        self.transport.handler=lambda req,cancel:response({'data':[{'id':'fixture-model'},{'id':'other-model'}]})
        with TestClient(create_app(self.config,transport_factory=lambda _:self.transport,background=False)) as client:
            base='/api/v1'
            token=client.post(base+'/auth/session',json={'owner_token':self.config.owner_token}).json()['token']
            headers={'Authorization':'Bearer '+token}
            for id,key,models in [('first','first-key',['fixture-model','other-model']),('second','second-key',['second-model'])]:
                self.transport.handler=lambda req,cancel,models=models:response({'data':[{'id':m} for m in models]})
                draft={'kind':'openai','model':models[0],'secret':key}
                result=client.post(base+'/providers/'+id+'/connection-test',headers=headers,json=draft).json()
                self.assertEqual(client.put(base+'/providers/'+id,headers=headers,json={**draft,'verification':result['verification']}).status_code,200)
            calls=len(self.transport.requests)
            providers=client.get(base+'/providers',headers=headers).json()
            self.assertEqual([p['discovered_models'] for p in providers],[['fixture-model','other-model'],['second-model']])
            self.assertEqual(len(self.transport.requests),calls)
            # Discovery for the saved connection persists even without a save.
            self.transport.handler=lambda req,cancel:response({'data':[{'id':'refreshed-model'}]})
            client.post(base+'/providers/first/connection-test',headers=headers,json={'kind':'openai','model':'fixture-model'})
            self.assertEqual(client.get(base+'/providers',headers=headers).json()[0]['discovered_models'],['refreshed-model'])
            calls=len(self.transport.requests)
        with TestClient(create_app(self.config,transport_factory=lambda _:self.transport,background=False)) as client:
            providers=client.get(base+'/providers',headers=headers).json()
            self.assertEqual([p['discovered_models'] for p in providers],[['refreshed-model'],['second-model']])
            self.assertEqual(len(self.transport.requests),calls)
            self.assertEqual(providers[0]['model'],'fixture-model')
            client.delete(base+'/providers/first/credential',headers=headers)
            self.assertEqual(client.get(base+'/providers',headers=headers).json()[0]['discovered_models'],[])

    def test_api_auth_validation_explicit_metadata_and_redaction(self):
        self.manager.close()
        self.transport.handler=lambda req,cancel:response({'data':[{'id':'fixture-model'}]})
        app=create_app(self.config,transport_factory=lambda _:self.transport,background=False)
        with TestClient(app) as client:
            url='/api/v1'
            self.assertEqual(client.get(url+'/ready').status_code,200)
            self.assertEqual(client.get(url+'/settings').status_code,401)
            self.assertEqual(client.post(url+'/auth/session',json={'owner_token':'bad'}).status_code,401)
            token=client.post(url+'/auth/session',json={'owner_token':self.config.owner_token}).json()['token']
            headers={'Authorization':'Bearer '+token}
            def call(method,path,**kwargs):
                return client.request(method,url+path,headers=headers,**kwargs)
            self.assertEqual(call('GET','/settings').json()['active'],None)
            draft={'kind':'openai','model':'fixture-model','secret':self.secret}
            self.assertEqual(call('PUT','/providers/fixture',json=draft).status_code,400)
            proof=call('POST','/providers/fixture/connection-test',json=draft).json()['verification']
            self.assertEqual(call('GET','/providers').json(),[])
            self.assertEqual(call('PUT','/providers/fixture',json={**draft,'model':'other','verification':proof}).status_code,400)
            self.assertEqual(call('PUT','/providers/fixture',json={**draft,'verification':proof}).status_code,200)
            self.assertNotIn(self.secret,call('GET','/providers').text)
            self.assertEqual(len(self.transport.requests),1)
            self.assertEqual(call('POST','/providers/fixture/models').status_code,200)
            self.assertEqual(call('POST','/providers/fixture/connection-test').status_code,200)
            self.assertEqual(len(self.transport.requests),3)
            self.assertEqual(call('GET','/providers').json()[0]['connection_status'],'tested')
            draft['secret']='replacement-synthetic-key'
            proof=call('POST','/providers/fixture/connection-test',json=draft).json()['verification']
            self.assertEqual(call('PUT','/providers/fixture',json={**draft,'verification':proof}).status_code,200)
            self.assertEqual(call('GET','/providers').json()[0]['connection_status'],'tested')
            result=call('POST','/jobs',json={'scope_id':'x','approved':True,'arabic_path':self.secret})
            self.assertEqual(result.status_code,422)
            self.assertNotIn(self.secret,result.text)
            self.assertEqual(call('POST','/jobs',json={'scope_id':'x','approved':False}).status_code,409)
            self.assertEqual(call('DELETE','/auth/session').status_code,200)
            self.assertEqual(call('GET','/settings').status_code,401)
