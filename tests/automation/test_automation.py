"""Offline Stage 04 policy, scheduling, admission and recovery fixtures."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit,parse_qs
from unittest import TestCase
from threading import Barrier
import json
import time

from cryptography.fernet import Fernet
from script_backend.security import Config
from script_backend.service import Service
from script_backend.jobs import JobManager
from script_backend.catalog import Catalog
from script_backend.automation import Automation
from script_backend.db import setting,now
from script_engine.errors import EngineError,ErrorCode
from script_engine.transport import HttpResponse
from tests.engine.fixtures import FixtureHandler, MockTransport, srt, response


class Clock:
    def __init__(self):
        self.value=datetime.now(timezone.utc)
    def __call__(self):
        return self.value
    def advance(self,seconds=3):
        self.value+=timedelta(seconds=seconds)


class MediaTransport:
    def __init__(self):
        self.calls=[]
        self.outage=False
        self.new=False
        self.series=[{'id':1,'title':'Fixture series','tvdbId':101}]
        self.episodes=[
            {'id':10,'seriesId':1,'seasonNumber':1,'episodeNumber':1,'episodeFileId':20},
            {'id':11,'seriesId':1,'seasonNumber':1,'episodeNumber':2,'episodeFileId':20},
            {'id':12,'seriesId':1,'seasonNumber':2,'episodeNumber':1,'episodeFileId':21}]
        self.files=[{'id':20,'seriesId':1,'path':'/media/Show.mkv'},{'id':21,'seriesId':1,'path':'/media/Second.mkv'}]
    def send(self,request,cancellation):
        cancellation.check()
        url=urlsplit(request.url)
        path=url.path
        query=parse_qs(url.query)
        self.calls.append((request.method,path,query))
        if self.outage:
            return HttpResponse(503,{},b'{}')
        if path=='/api/v3/system/status':
            return response({'version':'4.0','appName':'Radarr' if 'radarr' in url.hostname else 'Sonarr'})
        if path=='/api/system/status':
            return response({'data':{'bazarr_version':'1.5'}})
        series=self.series+([{'id':2,'title':'New series'}] if self.new else [])
        if path=='/api/v3/series':
            return response(series)
        if path.startswith('/api/v3/series/'):
            id=int(path.rsplit('/',1)[1])
            rows=[r for r in series if r['id']==id]
            return response(rows[0]) if rows else response({},404)
        if path=='/api/v3/episode':
            return response(self.episodes if query['seriesId']==['1'] else [{'id':13,'seriesId':2,'seasonNumber':1,'episodeNumber':1,'episodeFileId':22}])
        if path=='/api/v3/episodefile':
            return response(self.files if query['seriesId']==['1'] else [{'id':22,'seriesId':2,'path':'/media/New.mkv'}])
        if path in ('/api/v3/movie','/api/v3/movie/1'):
            movie={'id':1,'title':'Fixture movie','hasFile':True,'movieFileId':30}
            return response([movie] if path.endswith('movie') else movie)
        if path=='/api/v3/moviefile':
            return response([{'id':30,'movieId':1,'path':'/media/Movie.mkv'}])
        if path=='/api/episodes':
            return response({'data':[]})
        if path=='/api/movies':
            return response({'data':[],'total':0})
        raise AssertionError(path)


class AutomationTests(TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.media=self.root/'media'; self.media.mkdir()
        for stem in ('Show','Second','Movie'):
            (self.media/(stem+'.mkv')).touch()
        self.clock=Clock()
        self.transport=MediaTransport()
        self.ai=MockTransport(FixtureHandler())
        self.config=Config(self.root/'data',Fernet.generate_key().decode(),'owner-'+'x'*40,(self.media,),(self.media,),(),True,
                           ('http://sonarr:8989','http://radarr:7878','http://bazarr:6767'),'sonarr-'+'s'*40,'radarr-'+'r'*40)
        self.service=Service(self.config,transport_factory=lambda _:self.ai)
        self.manager=JobManager(self.service)
        self.manager.start(background=False)
        self.catalog=Catalog(self.service,lambda _:self.transport)
        self.automation=Automation(self.service,self.catalog,self.manager,self.clock)
        self.automation.configure({**self.automation.configuration(),'startup_scan':False,'periodic_enabled':False,'stable_seconds':1,'retry_minutes':1})
        self.automation.start(background=False)
        self.addCleanup(self.close)
        for kind,url in zip(('sonarr','radarr','bazarr'),self.config.integration_endpoints):
            self.catalog.configure(kind,url,True,[{'source':'/media','destination':str(self.media)}],'synthetic-integration-key')
        self.service.put_provider('fixture',{'kind':'openai','model':'fixture-model','enabled':True})
        self.service.credential('fixture','synthetic-ai-key')
        self.service.select('fixture','fixture-model')
        self.price()
        self.automation.tick()

    def test_coverage_uses_downloaded_files_and_preserves_unavailable_inventory(self):
        self.transport.episodes.extend([
            {'id':19,'seriesId':1,'seasonNumber':0,'episodeNumber':1},
            {'id':18,'seriesId':1,'seasonNumber':9,'episodeNumber':1}])
        self.ready('Show')
        self.ready('Second')
        self.sync()
        summary=self.catalog.overview()
        self.assertEqual((summary['total'],summary['enhanced'],summary['remaining'],summary['missing']),(3,0,2,1))
        self.assertEqual(self.catalog.work('sonarr:1')['summary']['total'],2)
        self.assertEqual([s['season'] for s in self.catalog.seasons('sonarr:1')],[1,2])
        self.assertEqual(len(self.catalog.items('sonarr:1',None,0,50)),3)
        # A temporarily inaccessible file is retained as missing.
        (self.media/'Show.mkv').unlink()
        self.observe('sonarr:file:20',origin='manual')
        summary=self.catalog.overview()
        self.assertEqual((summary['total'],summary['remaining'],summary['missing']),(3,1,2))
        # A valid persisted SCRIPT output classification counts the file once.
        with self.service.db.transaction(True) as connection:
            connection.execute("UPDATE media_files SET state='already-enhanced' WHERE id='sonarr:file:21'")
        summary=self.catalog.overview()
        self.assertEqual((summary['total'],summary['enhanced'],summary['remaining'],summary['missing']),(3,1,0,2))
        self.assertEqual(self.catalog.work('sonarr:1')['summary']['enhanced'],1)

    def test_hierarchical_monitoring_coverage_preferences_and_restart(self):
        self.ready('Show');self.ready('Second');self.ready('Movie');self.sync()
        self.assertEqual(self.catalog.overview()['total'],3)
        self.catalog.monitor_item('sonarr:item:10',False)
        self.assertFalse(self.catalog.detail('sonarr:item:10')['effective_monitored'])
        self.catalog.monitor('sonarr:1',False)
        self.catalog.monitor_season('sonarr:1',2,False)
        self.catalog.monitor('radarr:1',False)
        self.assertEqual(self.catalog.overview()['total'],0)
        self.catalog.monitor('sonarr:1',True)
        self.assertEqual(self.catalog.overview()['total'],0)
        self.catalog.monitor_season('sonarr:1',2,True)
        self.assertEqual(self.catalog.overview()['total'],1)
        self.restart();self.sync()
        self.assertFalse(self.catalog.detail('sonarr:item:10')['monitored'])
        self.assertEqual(self.catalog.overview()['total'],1)
        self.catalog.monitor_item('sonarr:item:10',True)
        self.catalog.monitor('radarr:1',True)
        self.assertEqual(self.catalog.overview()['total'],3)
        self.assertEqual(self.manager.list(),[])

    def test_direct_authorization_cost_and_pending_monitor_hold(self):
        self.ready('Show');self.sync();self.price()
        self.service.set_budget({'currency':'USD','job':'2','monthly':'10'})
        scope=self.request('direct',direct=True,approved=False,allow_paid=False)
        self.assertIsNotNone(self.automation.preview(scope)['estimates'][0]['estimated_cost'])
        result=self.admit(scope)
        self.assertEqual(len(result['accepted']),1)
        job=result['accepted'][0]['job_id']
        self.assertEqual(self.manager.claim(),job)
        self.manager.run(job)
        self.assertEqual(self.manager.get(job)['state'],'completed')
        initial_receipt=self.manager.get(job)['receipt']['path']
        repeat=self.admit(self.request('explicit-reprocess',reprocess=True,approved=False,allow_paid=False))
        self.assertEqual(len(repeat['accepted']),1)
        new_id=repeat['accepted'][0]['job_id']
        duplicate=self.admit(self.request('explicit-duplicate',reprocess=True,approved=False,allow_paid=False))
        self.assertFalse(duplicate['accepted'])
        self.assertEqual(self.manager.claim(),new_id)
        self.manager.run(new_id)
        self.assertEqual(self.manager.get(new_id)['state'],'completed')
        self.assertNotEqual(self.manager.get(new_id)['receipt']['path'],initial_receipt)
        sent=len(self.ai.requests)
        self.assertGreater(sent,0)
        self.automatic()
        self.ready('Second');self.observe('sonarr:file:21')
        automatic=self.manager.list(queue=True)
        self.assertEqual(len(automatic),1)
        self.catalog.monitor_season('sonarr:1',2,False)
        self.catalog.monitor_season('sonarr:1',2,True)
        self.assertIsNone(self.manager.claim())
        self.assertEqual(self.manager.get(automatic[0]['id'])['state'],'awaiting-authorization')
        self.assertEqual(len(self.ai.requests),sent)

    def test_library_download_visibility_independent_of_monitoring(self):
        self.transport.new=True
        self.ready('Show');self.sync()
        series=self.catalog.works('sonarr',0,50)
        self.assertEqual([w['id'] for w in series],['sonarr:1'])
        self.assertEqual(len(self.catalog.works('radarr',0,50)),1)
        self.catalog.monitor('sonarr:1',False)
        self.assertEqual(len(self.catalog.works('sonarr',0,50,status='unmonitored')),1)
        self.assertEqual(len(self.catalog.works('sonarr',0,50,status='monitored')),0)
        self.assertEqual(len(self.catalog.works('sonarr',0,50,status='incomplete')),1)
        self.assertEqual(len(self.catalog.works('sonarr',0,50,status='missing')),1)
        (self.media/'Second.mkv').unlink()
        self.observe('sonarr:file:21',origin='manual')
        self.assertEqual([r['season'] for r in self.catalog.seasons('sonarr:1')],[1])
        self.assertEqual(len(self.catalog.items('sonarr:1',None,0,50)),2)
        (self.media/'New.mkv').touch()
        self.observe('sonarr:file:22',origin='manual')
        self.assertEqual(len(self.catalog.works('sonarr',0,50)),2)

    def close(self):
        self.automation.close()
        self.manager.close()

    def restart(self):
        self.close()
        self.service=Service(self.config,transport_factory=lambda _:self.ai)
        self.manager=JobManager(self.service); self.manager.start(background=False)
        self.catalog=Catalog(self.service,lambda _:self.transport)
        self.automation=Automation(self.service,self.catalog,self.manager,self.clock)
        self.automation.start(background=False)
        self.automation.tick()

    def add(self,stem,lang,alt=None):
        path=self.media/(stem+'.'+(alt or lang)+'.srt')
        text='عبارة عربية تجريبية' if lang=='ar' else 'Synthetic source'
        starts=(10000,18000,26000,40000,50000,62000)
        path.write_bytes(srt([(i+1,t,t+3000,f'{text} {i+1}') for i,t in enumerate(starts)]))
        return path

    def ready(self,stem):
        return self.add(stem,'ar'),self.add(stem,'en')

    def sync(self):
        self.clock.advance()
        self.automation.integration_sync('sonarr')
        self.automation.integration_sync('radarr')

    def price(self):
        self.service.set_price('fixture','fixture-model',{'currency':'USD','source':'test only','effective_date':datetime.now(timezone.utc).date().isoformat(),
            'input_per_million':'1','output_per_million':'1','cached_per_million':'1','cache_write_per_million':'1'})

    def automatic(self):
        self.price()
        self.service.set_budget({'currency':'USD','job':'2','monthly':'10'})
        self.automation.mode('automatic',True)

    def observe(self,id,origin='event'):
        with self.automation.lock:
            self.automation.discovery.reconcile([id],origin=origin)
            self.clock.advance()
            self.automation.discovery.reconcile([id],origin=origin)

    def state(self,id='sonarr:item:10'):
        return self.catalog.detail(id)['state']

    def request(self,id,kind='episode',items=None,works=None,season=None,**kwargs):
        return {'kind':kind,'item_ids':items if items is not None else ([] if works else ['sonarr:item:10']),
                'work_ids':works or [],'season':season,'reprocess':False,'acknowledge_unmatched':False,'request_id':id,'approved':True,'allow_paid':True,'priority':False,**kwargs}

    def admit(self,request):
        self.clock.advance()
        return self.automation.admit(request,'owner')

    def test_manual_arrivals_and_stability(self):
        self.sync()
        self.assertEqual(self.state(),'both-missing')
        self.assertEqual(self.service.settings()['preferences']['mode'],'manual')
        self.add('Show','ar')
        self.automation.discovery.reconcile(['sonarr:file:20'],origin='event')
        self.assertEqual(self.state(),'stabilizing')
        self.clock.advance()
        self.automation.discovery.reconcile(['sonarr:file:20'],origin='event')
        self.assertEqual(self.state(),'english-missing')
        path=self.media/'Show.en.srt'
        path.write_text('incomplete',encoding='utf8')
        self.observe('sonarr:file:20')
        self.assertEqual(self.state(),'english-missing')
        self.add('Show','en')
        self.observe('sonarr:file:20')
        self.assertEqual(self.state(),'ready')
        self.assertEqual(self.manager.list(),[])
        before=len(self.ai.requests)
        self.automation.discovery.reconcile(['sonarr:file:20'],origin='fallback')
        self.assertEqual(len(self.ai.requests),before)
        moved=path.with_name('Show.eng.srt'); path.rename(moved)
        self.observe('sonarr:file:20')
        self.assertEqual(self.state(),'ready')
        moved.unlink()
        self.observe('sonarr:file:20')
        self.assertEqual(self.state(),'english-missing')

    def test_monitoring_respects_authorization_without_admitting_backlog(self):
        self.sync()
        self.automatic()
        self.catalog.monitor('sonarr:1',False)
        self.ready('Show')
        self.observe('sonarr:file:20')
        self.assertEqual(self.state(),'ready')
        self.assertEqual(self.manager.list(),[])
        self.catalog.monitor('sonarr:1',True)
        self.observe('sonarr:file:20')
        self.assertEqual(self.manager.list(),[])
        self.ready('Second')
        self.observe('sonarr:file:21')
        self.assertEqual(len(self.manager.list()),1)
        self.assertEqual(self.ai.requests,[])

    def test_automatic_arrival_and_generated_output_loop(self):
        self.sync()
        self.automatic()
        ar=self.add('Show','ar')
        self.observe('sonarr:file:20')
        self.assertEqual(self.manager.list(),[])
        en=self.add('Show','en')
        originals=(ar.read_bytes(),en.read_bytes())
        self.observe('sonarr:file:20')
        jobs=self.manager.list()
        self.assertEqual(len(jobs),1,jobs)
        self.assertEqual(jobs[0]['authorization']['mode'],'automatic')
        self.assertEqual(self.manager.claim(),jobs[0]['id'])
        self.manager.run(jobs[0]['id'])
        self.assertEqual(self.manager.get(jobs[0]['id'])['state'],'completed',self.manager.get(jobs[0]['id']))
        self.assertEqual(originals,(ar.read_bytes(),en.read_bytes()))
        self.observe('sonarr:file:20')
        self.assertEqual(self.state(),'already-enhanced')
        self.assertEqual(len(self.manager.list()),1)
        self.assertEqual(len(self.ai.requests),1)

    def test_explicit_reprocess_keeps_verified_versions_and_single_file_coverage(self):
        ar,en=self.ready('Show');self.sync()
        originals=(ar.read_bytes(),en.read_bytes())
        first=self.admit(self.request('first-version'))['accepted'][0]['job_id']
        self.assertEqual(self.manager.claim(),first);self.manager.run(first)
        self.assertEqual(self.manager.get(first)['state'],'completed')
        self.observe('sonarr:file:20')
        original_output=self.media/'Show.ar.NOIR.srt'
        baseline=original_output.read_bytes()
        self.assertEqual(self.catalog.overview()['enhanced'],1)
        second=self.admit(self.request('second-version',reprocess=True))['accepted'][0]['job_id']
        self.assertEqual(self.manager.claim(),second);self.manager.run(second)
        self.assertEqual(self.manager.get(second)['state'],'completed')
        self.observe('sonarr:file:20')
        self.assertTrue((self.media/'Show.ar.NOIR.2.srt').is_file())
        self.assertEqual(original_output.read_bytes(),baseline)
        self.assertEqual((ar.read_bytes(),en.read_bytes()),originals)
        self.assertEqual(self.state(),'already-enhanced')
        self.assertEqual(self.catalog.overview()['enhanced'],1)
        self.assertEqual(self.catalog.work('sonarr:1')['summary']['enhanced'],1)

    def test_stage0603_renamed_output_and_manual_upload(self):
        ar,en=self.ready('Show');self.sync()
        file_id='sonarr:file:20'
        for index in range(2):
            job=self.admit(self.request('recovery-'+str(index),reprocess=bool(index)))['accepted'][0]['job_id']
            self.assertEqual(self.manager.claim(),job);self.manager.run(job)
            self.observe(file_id)
        with self.service.db.transaction() as c:
            history=[tuple(r) for r in c.execute('SELECT * FROM usage ORDER BY id')]
        first=self.media/'Show.ar.NOIR.srt';second=self.media/'Show.ar.NOIR.2.srt'
        remaining=second.read_bytes()
        first.unlink();second.rename(first)
        sent=len(self.ai.requests)
        self.observe(file_id)
        self.assertEqual(self.state(),'already-enhanced')
        self.assertEqual(self.catalog.overview()['enhanced'],1)
        self.assertEqual(first.read_bytes(),remaining)
        self.assertFalse(second.exists())
        self.automatic()
        self.assertEqual(len(self.manager.list()),2)
        self.automation.upload(file_id,'enhanced','outside.srt',ar.read_bytes())
        self.assertEqual(first.read_bytes(),remaining)
        self.assertTrue(second.exists())
        self.automation.upload(file_id,'ar','arabic.srt',ar.read_bytes())
        self.automation.upload(file_id,'en','english.srt',en.read_bytes())
        choices=self.catalog.detail('sonarr:item:10')['files'][0]['choices']
        self.assertEqual(set(choices),{'enhanced','ar','en'})
        self.assertEqual(choices['ar']['name'],'Show.ar.custom.srt')
        self.assertEqual(choices['en']['name'],'Show.en.custom.srt')
        self.assertEqual(choices['enhanced']['name'],second.name)
        with self.assertRaises(EngineError):
            self.automation.upload(file_id,'enhanced','bad.srt',b'bad')
        self.restart()
        self.assertEqual(self.catalog.detail('sonarr:item:10')['files'][0]['choices'],choices)
        for category in choices:
            self.automation.select(file_id,category,None,None)
        self.assertEqual(self.catalog.detail('sonarr:item:10')['files'][0]['choices'],{})
        self.assertEqual(self.state(),'already-enhanced')
        with self.service.db.transaction() as c:
            self.assertEqual(history,[tuple(r) for r in c.execute('SELECT * FROM usage ORDER BY id')])
        self.assertEqual(len(self.ai.requests),sent)

    def test_stage0603_fresh_recovery_invalid_and_adoption(self):
        self.add('Show','ar','ar.NOIR.3')
        self.add('Show','ar','ar.NOIR.4')
        self.add('Second','en','ar.NOIR')
        ar,en=self.ready('Second')
        self.sync()
        self.assertEqual(self.state(),'already-enhanced')
        self.assertEqual(self.catalog.overview()['enhanced'],1)
        self.assertEqual(self.catalog.detail('sonarr:item:12')['state'],'output-unverified')
        file=self.catalog.detail('sonarr:item:12')['files'][0]
        candidate=next(r for r in file['subtitles'] if r['name']==ar.name)
        self.automation.select(file['id'],'enhanced',candidate['name'],candidate['digest'])
        self.assertEqual(self.catalog.detail('sonarr:item:12')['state'],'already-enhanced')
        self.assertFalse(next(r for r in self.catalog.detail('sonarr:item:12')['files'][0]['subtitles'] if r['name']==ar.name).get('output_status')!='adopted')
        self.assertEqual(self.catalog.overview()['enhanced'],2)
        self.assertEqual(self.manager.list(),[])
        self.assertEqual(self.ai.requests,[])

    def test_i1_incompatible_enhanced_cannot_complete_or_upload(self):
        from tests.engine.fixtures import srt
        from script_backend.media_subtitles import discover
        self.ready('Show');self.sync()
        file_id='sonarr:file:20'
        wrong=srt([(1,3600000,3602000,'هذا ملف مختلف')])
        output=self.media/'Show.ar.NOIR.srt'
        output.write_bytes(wrong);self.observe(file_id)
        self.assertEqual(self.state(),'output-unverified')
        row=next(r for r in self.catalog.detail('sonarr:item:10')['files'][0]['subtitles'] if r['name']==output.name)
        self.assertFalse(row['valid'])
        before=set(self.media.iterdir())
        with self.assertRaises(EngineError):
            self.automation.upload(file_id,'enhanced','foreign.srt',wrong)
        self.assertEqual(before,set(self.media.iterdir()))
        output.unlink()
        self.add('Show','ar','ar.NOIR.2')
        self.observe(file_id)
        self.assertEqual(self.state(),'already-enhanced')
        self.assertEqual(self.ai.requests,[])

    def test_i2_renamed_non_noir_adoption_persists(self):
        self.ready('Show');self.sync()
        path=self.add('Show','ar','ar.owner')
        path.write_bytes(path.read_bytes().replace('عبارة'.encode(),'جملة'.encode()))
        file_id='sonarr:file:20'
        self.observe(file_id)
        from script_engine.subtitles import read_srt
        digest=read_srt(path).sha256
        self.automation.select(file_id,'enhanced',path.name,digest)
        renamed=self.media/'Show.ar.owner-renamed.srt';path.rename(renamed)
        self.observe(file_id)
        self.assertEqual(self.state(),'already-enhanced')
        self.restart()
        detail=self.catalog.detail('sonarr:item:10')['files'][0]
        self.assertEqual(detail['choices']['enhanced']['name'],renamed.name)
        self.assertTrue(next(r for r in detail['subtitles'] if r['name']==renamed.name)['enhanced'])
        with self.service.db.transaction() as db:
            self.assertEqual(db.execute('SELECT name FROM subtitle_adoptions WHERE file_id=? AND digest=?',(file_id,digest)).fetchone()[0],renamed.name)
        self.assertEqual(self.ai.requests,[])

    def test_i3_shortened_publication_upload_and_failure_cleanup(self):
        from script_engine.storage import output_name
        from script_engine.subtitles import read_srt
        from unittest.mock import patch
        ar,en=self.ready('Show');self.sync()
        stem='Z'*225
        data=ar.read_bytes()
        for old in ('Show.mkv','Show.ar.srt','Show.en.srt'):
            (self.media/old).rename(self.media/(stem+old[4:]))
        file_id='sonarr:file:20'
        with self.service.db.transaction(True) as db:
            db.execute('UPDATE media_files SET path=? WHERE id=?',('/media/'+stem+'.mkv',file_id))
        name=output_name(self.media/(stem+'.ar.srt'),'NOIR')
        result=self.automation.upload(file_id,'enhanced','external.srt',data)
        self.assertEqual(result['state'],'already-enhanced')
        self.assertTrue((self.media/name).exists())
        self.assertEqual(self.catalog.detail('sonarr:item:10')['files'][0]['choices']['enhanced']['name'],name)
        before=set(self.media.iterdir())
        with patch.object(self.automation,'select',side_effect=EngineError('invalid_subtitle_selection','Fixture failure')):
            with self.assertRaises(EngineError):
                self.automation.upload(file_id,'enhanced','external.srt',data)
        self.assertEqual(before,set(self.media.iterdir()))
        self.assertEqual(self.catalog.detail('sonarr:item:10')['files'][0]['choices']['enhanced']['name'],name)
        from script_engine.storage import OutputDirectory
        from script_engine.errors import Cancellation
        source=read_srt(self.media/(stem+'.ar.srt'))
        english=read_srt(self.media/(stem+'.en.srt'))
        receipt=OutputDirectory(self.media).publish(source.cues,source,english,'NOIR','fixture',True,Cancellation())
        self.automation.discovery.reconcile([file_id],origin='selection',force=True)
        self.assertTrue(any(r['name']==receipt.path.name and r['valid'] for r in self.catalog.detail('sonarr:item:10')['files'][0]['subtitles']))
        self.assertEqual(self.ai.requests,[])

    def test_i4_deleted_last_output_exposes_explicit_reprocess(self):
        self.ready('Show');self.sync()
        job=self.admit(self.request('i4-first'))['accepted'][0]['job_id']
        self.manager.claim();self.manager.run(job);self.observe('sonarr:file:20')
        (self.media/'Show.ar.NOIR.srt').unlink();self.observe('sonarr:file:20')
        detail=self.catalog.detail('sonarr:item:10')
        self.assertEqual(detail['state'],'ready')
        self.assertTrue(detail['files'][0]['requires_reprocess'])
        self.assertFalse(self.admit(self.request('i4-normal'))['accepted'])
        self.assertTrue(self.admit(self.request('i4-explicit',reprocess=True))['accepted'])

    def test_c1_older_backup_retains_monthly_guard_and_job_after_restart(self):
        from script_backend.ledger import DurableLedger,pricing,budget
        from script_engine.accounting import Tokens
        from script_backend.db import decode
        self.ready('Show');self.sync();self.price()
        self.service.set_budget({'currency':'USD','job':None,'monthly':'2'})
        backup=self.automation.backups
        older=backup.portable('fixture-backup-password')
        job=self.admit(self.request('c1-first'))['accepted'][0]['job_id']
        self.manager.claim();self.manager.run(job)
        with self.service.db.transaction() as db:
            cost=sum(r.guard_cost.amount for r in DurableLedger.load(db).records())
            self.assertGreater(cost,0)
        backup.restore(older,'fixture-backup-password',self.manager,self.automation,False)
        self.restart()
        with self.service.db.transaction() as db:
            ledger=DurableLedger.load(db)
            self.assertEqual(sum(r.guard_cost.amount for r in ledger.records()),cost)
            self.assertEqual(db.execute('SELECT count(*) FROM usage').fetchone()[0],1)
            self.assertEqual(db.execute('SELECT state FROM jobs WHERE id=?',(job,)).fetchone()[0],'completed')
            rate=pricing(decode(db.execute("SELECT value FROM pricing WHERE provider_id='fixture'").fetchone()[0]))
            with self.assertRaises(EngineError):
                ledger.reserve('new-fixture','fixture','fixture-model',Tokens(input=1999900,output=0),rate,budget(setting(db,'budget')),metered=True)
            self.assertEqual(setting(db,'preferences')['mode'],'manual')

    def test_backlog_mode_switch_restart_and_manual_scan(self):
        self.ready('Show')
        self.sync()
        self.automatic()
        self.assertEqual(self.manager.list(),[])
        self.ready('Second')
        self.clock.advance()
        self.automation.request_scan()
        self.automation.tick()
        self.assertEqual(self.catalog.detail('sonarr:item:12')['state'],'ready')
        self.assertEqual(self.manager.list(),[])
        self.automation.mode('manual',False)
        self.ready('Movie')
        self.observe('radarr:file:30')
        self.automation.mode('automatic',True)
        self.restart()
        self.assertEqual(self.manager.list(),[])
        result=self.admit(self.request('backlog',kind='series',works=['sonarr:1']))
        self.assertEqual(len(result['accepted']),2,result)
        self.assertEqual(result['total'],3)

    def test_trusted_scope_idempotency_and_shared_files(self):
        self.ready('Show'); self.ready('Second'); self.ready('Movie')
        self.sync()
        episode=self.request('episode')
        preview=self.automation.preview(episode)
        self.assertEqual(preview['eligible_pairs'],1)
        result=self.admit(episode)
        self.assertEqual(len(result['accepted']),1,result)
        self.assertEqual(self.admit(episode),result)
        with self.assertRaises(EngineError):
            self.admit({**episode,'reprocess':True})
        season=self.admit(self.request('season',kind='season',works=['sonarr:1'],season=1))
        self.assertEqual(len(season['skipped']),1,season)
        self.assertEqual(len(season['skipped'][0]['item_ids']),2)
        series=self.admit(self.request('series',kind='series',works=['sonarr:1']))
        self.assertEqual(len(series['accepted']),1,series)
        movie=self.admit(self.request('movie',kind='movie',works=['radarr:1']))
        self.assertEqual(len(movie['accepted']),1,movie)
        collection=self.admit(self.request('collection',kind='collection',works=['sonarr:1','radarr:1']))
        self.assertEqual(len(collection['skipped']),3,collection)
        self.assertEqual(collection['total'],4)
        self.assertEqual(len(self.manager.list()),3)
        with self.assertRaises(EngineError):
            self.admit(self.request('bad',kind='movie',items=['sonarr:item:10']))

    def test_manual_season_remaining_with_completed_and_missing_episodes(self):
        self.transport.episodes=[]
        self.transport.files=[]
        for number in range(1,14):
            stem=f'Show.S02E{number:02d}'
            file_id=100+number
            self.transport.episodes.append({'id':number,'seriesId':1,'seasonNumber':2,'episodeNumber':number,'episodeFileId':file_id})
            self.transport.files.append({'id':file_id,'path':f'/media/{stem}.mkv'})
            (self.media/(stem+'.mkv')).touch()
            self.add(stem,'ar')
            if number!=6:
                self.add(stem,'en')
        self.price()
        self.service.set_budget({'currency':'USD','job':None,'monthly':'2'})
        self.sync()
        for number in (1,2):
            request=self.request(f'completed-{number}',items=[f'sonarr:item:{number}'])
            job=self.admit(request)['accepted'][0]['job_id']
            self.assertEqual(self.manager.claim(),job)
            self.manager.run(job)
            self.assertEqual(self.manager.get(job)['state'],'completed')
            self.observe(f'sonarr:file:{100+number}')
        self.assertEqual(self.state('sonarr:item:3'),'ready')
        self.assertEqual(self.state('sonarr:item:6'),'english-missing')
        season=self.request('reference-season',kind='season',works=['sonarr:1'],season=2)
        preview=self.automation.preview(season)
        self.assertEqual(preview['eligible_pairs'],10)
        self.assertEqual(preview['counts'],{'ready':10,'already-enhanced':2,'english-missing':1})
        episode=self.request('00000000-0000-4000-8000-000000000003',items=['sonarr:item:3'])
        before=len(self.ai.requests)
        single=self.admit(episode)
        self.assertEqual(len(single['accepted']),1)
        self.assertEqual(self.admit(episode),single)
        result=self.admit(season)
        self.assertEqual({i for row in result['accepted'] for i in row['item_ids']},{f'sonarr:item:{n}' for n in range(4,14) if n!=6})
        self.assertEqual({i:row['code'] for row in result['skipped'] for i in row['item_ids']},{'sonarr:item:1':'already-enhanced','sonarr:item:2':'already-enhanced','sonarr:item:3':'duplicate'})
        self.assertEqual(result['blocked'],[{'item_ids':['sonarr:item:6'],'code':'english-missing'}])
        self.assertEqual(self.admit(season),result)
        self.assertEqual(len(self.ai.requests),before)
        expected_jobs={row['job_id'] for row in single['accepted']+result['accepted']}
        while expected_jobs:
            job=self.manager.claim()
            self.assertIn(job,expected_jobs)
            self.manager.run(job)
            self.assertEqual(self.manager.get(job)['state'],'completed')
            expected_jobs.remove(job)
        self.assertFalse((self.media/'Show.S02E06.ar.NOIR.srt').exists())
        self.assertEqual(len(list(self.media.glob('Show.S02E*.ar.NOIR.srt'))),12)
        self.assertEqual(self.service.settings()['budget']['monthly'],'2')
        self.assertEqual(self.service.settings()['preferences']['mode'],'manual')

    def assert_changed_source_recovery(self,kind):
        self.add('Show','ar'); self.ready('Second'); self.sync(); self.price()
        self.service.set_budget({'currency':'USD','job':None,'monthly':'2'})
        missing=self.admit(self.request('missing'))
        self.assertEqual(missing['blocked'],[{'item_ids':['sonarr:item:10'],'code':'english-missing'}])
        self.assertEqual(self.state(),'english-missing')
        english=self.add('Show','en'); self.sync()
        self.assertEqual(self.state(),'ready')
        other=self.admit(self.request('other',items=['sonarr:item:12']))['accepted'][0]['job_id']
        self.assertEqual(self.manager.claim(),other); self.manager.run(other); self.observe('sonarr:file:21')
        self.assertEqual(self.manager.get(other)['state'],'completed')
        cache_before=self.service.ledger.cache_stats()
        completed_before=len(self.ai.requests)
        old=self.admit(self.request('old'))['accepted'][0]['job_id']
        with self.service.db.transaction() as c:
            old_snapshot=c.execute('SELECT snapshot FROM jobs WHERE id=?',(old,)).fetchone()[0]
        english.write_bytes(english.read_bytes().replace(b'Synthetic source',b'Updated source'))
        self.sync(); self.assertEqual(self.state(),'ready')
        self.assertEqual(self.manager.claim(),old); self.manager.run(old)
        self.assertEqual(self.manager.get(old)['state'],'blocked-prerequisites')
        self.assertEqual(self.manager.get(old)['error'],'source_changed')
        self.assertEqual(len(self.ai.requests),completed_before)
        # A persisted v1.0.2 rejection must also display the precise cause.
        with self.service.db.transaction(True) as c:
            c.execute("UPDATE jobs SET error='incompatible_subtitles' WHERE id=?",(old,))
        self.assertEqual(self.manager.get(old)['error'],'source_changed')
        with self.assertRaises(EngineError) as exc:
            self.manager.action(old,'retry',actor='owner',approved=True)
        self.assertEqual(str(exc.exception.code),'source_changed')
        request=self.request('recovery',kind=kind,works=['sonarr:1'] if kind=='season' else None,season=1 if kind=='season' else None)
        self.service.set_budget({'currency':'USD','job':None,'monthly':'0'})
        rejected=self.admit({**request,'request_id':'budget-rejected'})
        self.assertEqual(rejected['blocked'][0]['code'],'budget')
        self.assertEqual(self.manager.get(old)['state'],'blocked-prerequisites')
        self.service.set_budget({'currency':'USD','job':None,'monthly':'2'})
        admitted=self.admit(request)
        self.assertEqual(len(admitted['accepted']),1,admitted)
        new=admitted['accepted'][0]['job_id']
        self.assertNotEqual(old,new)
        self.assertEqual(self.admit(request),admitted)
        self.assertEqual(self.manager.get(old)['state'],'cancelled')
        self.assertEqual(self.manager.get(old)['error'],'source_superseded')
        self.assertEqual(self.service.ledger.cache_stats(),cache_before)
        self.assertEqual(self.manager.get(other)['state'],'completed')
        with self.service.db.transaction() as c:
            self.assertEqual(c.execute('SELECT snapshot FROM jobs WHERE id=?',(old,)).fetchone()[0],old_snapshot)
            self.assertEqual(c.execute('SELECT count(*) FROM usage WHERE job_id=?',(old,)).fetchone()[0],0)
            self.assertNotEqual(c.execute('SELECT snapshot FROM jobs WHERE id=?',(new,)).fetchone()[0],old_snapshot)
        self.assertEqual(self.manager.claim(),new); self.manager.run(new)
        self.assertEqual(self.manager.get(new)['state'],'completed')
        self.observe('sonarr:file:20')
        self.assertEqual(self.state(),'already-enhanced')
        remaining=self.admit(self.request('remaining',kind='series',works=['sonarr:1']))
        self.assertFalse(remaining['accepted'])
        self.assertTrue(all(item['code']=='already-enhanced' for item in remaining['skipped']))

    def complete_current(self, request_id, *, item='sonarr:item:10'):
        from script_engine.subtitles import read_srt
        item_view=self.catalog.detail(item)
        source=item_view['files'][0]['pair']
        arabic=self.media/source['arabic']
        english=self.media/source['english']
        originals=(arabic.read_bytes(),english.read_bytes())
        result=self.automation.admit(self.request(request_id,items=[item]),'owner')
        self.assertEqual(len(result['accepted']),1,result)
        job=result['accepted'][0]['job_id']
        self.assertEqual(self.manager.claim(),job)
        self.manager.run(job)
        done=self.manager.get(job)
        self.assertEqual(done['state'],'completed',done)
        output=self.media/done['receipt']['path']
        self.assertTrue(output.is_file())
        self.assertEqual([(c.id,c.timestamp) for c in read_srt(output).cues],
                         [(c.id,c.timestamp) for c in read_srt(arabic).cues])
        self.assertEqual(originals,(arabic.read_bytes(),english.read_bytes()))
        self.assertGreater(done['receipt']['cue_count'],0)
        return job,output

    def test_stage1201_missing_english_upload_to_publication(self):
        self.add('Show','ar');self.sync();self.price()
        self.service.set_budget({'currency':'USD','job':None,'monthly':'2'})
        blocked=self.automation.admit(self.request('missing'),'owner')
        self.assertEqual(blocked['blocked'][0]['code'],'english-missing')
        source=self.add('Temporary','en').read_bytes()
        result=self.automation.upload('sonarr:file:20','en','upload.srt',source)
        self.assertEqual(result['state'],'ready')
        self.assertEqual(result['pair']['english'],'Show.en.custom.srt')
        self.assertEqual(self.ai.requests,[])
        job,output=self.complete_current('after-upload')
        self.assertEqual(output.name,'Show.ar.NOIR.srt')
        self.assertGreater(len(self.ai.requests),0)
        self.assertEqual(self.service.settings()['budget']['monthly'],'2')
        self.assertEqual(self.service.settings()['preferences']['mode'],'manual')
        self.observe('sonarr:file:20')
        self.assertEqual(self.state(),'already-enhanced')
        cache=self.service.ledger.cache_stats()
        self.restart()
        self.assertEqual(self.manager.get(job)['state'],'completed')
        self.assertEqual(self.service.ledger.cache_stats(),cache)

    def test_stage1201_identical_upload_after_authorized_source(self):
        self.add('Show','ar');english=self.add('Show','en','en.hi');self.sync()
        old=self.automation.admit(self.request('old-source'),'owner')['accepted'][0]['job_id']
        initial=self.catalog.detail('sonarr:item:10')['files'][0]['pair']['id']
        result=self.automation.upload('sonarr:file:20','en','replacement.srt',english.read_bytes())
        self.assertEqual(result['state'],'ready')
        self.assertNotEqual(result['pair']['id'],initial)
        self.assertEqual(self.manager.claim(),old);self.manager.run(old)
        self.assertEqual(self.manager.get(old)['state'],'blocked-prerequisites')
        self.assertEqual(self.manager.get(old)['error'],'source_changed')
        self.assertEqual(self.ai.requests,[])
        job,_=self.complete_current('replacement-source')
        self.assertNotEqual(job,old)
        self.assertEqual(self.manager.get(old)['error'],'source_superseded')
        self.assertEqual(self.manager.get(old)['state'],'cancelled')

    def test_stage1201_new_media_identity_same_subtitles(self):
        self.ready('Show');self.sync()
        old=self.admit(self.request('old-media'))['accepted'][0]['job_id']
        (self.media/'Show.mkv').write_bytes(b'updated-media')
        self.observe('sonarr:file:20')
        self.assertEqual(self.manager.claim(),old);self.manager.run(old)
        self.assertEqual(self.manager.get(old)['error'],'source_changed')
        self.complete_current('new-media')
        self.assertEqual(self.manager.get(old)['error'],'source_superseded')

    def test_stage1201_restore_same_authorized_source_and_admit_again(self):
        _,english=self.ready('Show');self.sync()
        original=english.read_bytes()
        old=self.admit(self.request('before-source-change'))['accepted'][0]['job_id']
        english.write_bytes(original.replace(b'Synthetic source',b'Updated source'))
        self.observe('sonarr:file:20')
        self.assertEqual(self.manager.claim(),old);self.manager.run(old)
        self.assertEqual(self.manager.get(old)['state'],'blocked-prerequisites')
        self.assertFalse(self.ai.requests)
        english.write_bytes(original);self.observe('sonarr:file:20')
        self.complete_current('restored-manual-authorization')
        self.assertEqual(self.manager.get(old)['error'],'source_superseded')

    def test_stage1201_source_change_during_worker_stops_further_dispatch(self):
        _,english=self.ready('Show');self.sync();self.price()
        prefs=self.service.settings()['preferences'];prefs.pop('mode');prefs['batch_size']=2
        self.service.preferences(prefs)
        job=self.admit(self.request('running-source'))['accepted'][0]['job_id']
        fixture=FixtureHandler()
        def replace_after_first(request,cancel):
            response=fixture(request,cancel)
            if len(self.ai.requests)==1:
                english.write_bytes(english.read_bytes().replace(b'Synthetic source',b'Updated source'))
            return response
        self.ai.handler=replace_after_first
        self.assertEqual(self.manager.claim(),job);self.manager.run(job)
        self.assertEqual(self.manager.get(job)['state'],'blocked-prerequisites')
        self.assertEqual(len(self.ai.requests),1)
        self.assertFalse((self.media/'Show.ar.NOIR.srt').exists())
        self.assertGreater(self.service.ledger.cache_stats()['entries'],0)
        self.observe('sonarr:file:20')
        self.assertEqual(self.manager.get(job)['error'],'source_changed_requires_cancel')
        result=self.admit(self.request('new-source-before-cancel'))
        self.assertEqual(result['blocked'][0]['code'],'source_changed_requires_cancel')

    def test_stage1201_different_arabic_names_share_media_authorization(self):
        self.ready('Show');self.sync()
        old=self.admit(self.request('original'))['accepted'][0]['job_id']
        ar=self.add('Show','ar','ara')
        ar.write_bytes(ar.read_bytes().replace('عبارة'.encode(),'جملة'.encode()))
        self.observe('sonarr:file:20')
        from script_backend.files import file_hash
        self.automation.select('sonarr:file:20','ar',ar.name,file_hash(ar))
        duplicate=self.admit(self.request('different-arabic-active'))
        self.assertEqual(duplicate['skipped'][0]['code'],'duplicate')
        self.assertEqual(self.manager.claim(),old);self.manager.run(old)
        self.assertEqual(self.manager.get(old)['state'],'blocked-prerequisites')
        self.assertFalse(self.ai.requests)
        self.complete_current('different-arabic-after-block')
        self.assertEqual(self.manager.get(old)['error'],'source_superseded')

    def test_stage1201_bazarr_arrival_and_rename(self):
        self.add('Show','ar');self.sync()
        self.assertEqual(self.state(),'english-missing')
        english=self.add('Show','en');self.observe('sonarr:file:20')
        self.assertEqual(self.state(),'ready')
        target=english.with_name('Show.eng.srt');english.rename(target)
        self.observe('sonarr:file:20')
        self.assertEqual(self.catalog.detail('sonarr:item:10')['files'][0]['pair']['english'],target.name)
        self.complete_current('bazarr-arrival')
        self.assertTrue(target.exists())

    def test_stage1201_manual_rename_delete_and_automatic(self):
        self.ready('Show');self.sync()
        en=self.add('Show','en','english');en.write_bytes(en.read_bytes().replace(b'Synthetic source',b'Alternative source'))
        self.observe('sonarr:file:20')
        from script_backend.files import file_hash
        self.automation.select('sonarr:file:20','en',en.name,file_hash(en))
        moved=en.with_name('Show.eng.srt');en.rename(moved)
        self.observe('sonarr:file:20')
        file=self.catalog.detail('sonarr:item:10')['files'][0]
        self.assertEqual(file['choices']['en']['name'],moved.name)
        self.assertEqual(file['pair']['english'],moved.name)
        moved.unlink();self.observe('sonarr:file:20')
        self.assertEqual(self.state(),'selection-invalid')
        self.assertEqual(self.catalog.detail('sonarr:item:10')['files'][0]['choices']['en']['name'],moved.name)
        self.automation.select('sonarr:file:20','en',None,None)
        self.assertEqual(self.state(),'ready')
        self.complete_current('automatic-restored')

    def mux_embedded(self, streams, *, container='mkv', codec=None):
        import subprocess,shutil
        if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
            self.skipTest('FFmpeg and FFprobe are required')
        command=['ffmpeg','-v','error','-y','-f','lavfi','-i','color=c=black:s=16x16:r=1:d=66']
        for number,(language,flags,text) in enumerate(streams):
            file=self.root/f'track{number}.srt'
            file.write_bytes(srt([(i+1,t,t+3000,f'{text} {i+1}') for i,t in enumerate((10000,18000,26000,40000,50000,62000))]))
            command.extend(['-i',str(file)])
        command.extend(['-map','0:v','-c:v','mpeg4' if container=='mp4' else 'ffv1','-c:s',codec or ('mov_text' if container=='mp4' else 'srt')])
        for number,(language,flags,_) in enumerate(streams):
            command.extend(['-map',f'{number+1}:s:0',f'-metadata:s:s:{number}',f'language={language}',f'-disposition:s:{number}',flags])
        target=self.media/f'Show.{container}'
        command.append(str(target))
        subprocess.run(command,check=True,timeout=30)
        if container!='mkv':
            (self.media/'Show.mkv').unlink()
            self.transport.files[0]['path']=f'/media/Show.{container}'
        return target

    def test_stage1201_real_embedded_english_and_restart(self):
        media=self.mux_embedded([('eng','forced','Forced dialogue'),('fra','default','French dialogue'),
                                ('eng','0','Synthetic source')])
        self.add('Show','ar')
        from hashlib import sha256
        original=sha256(media.read_bytes()).hexdigest()
        self.sync()
        self.assertEqual(self.state(),'ready')
        file=self.catalog.detail('sonarr:item:10',embedded=True)['files'][0]
        extracted=self.media/file['pair']['english']
        self.assertIn('script-embedded',extracted.name)
        self.assertEqual(len(list(self.media.glob('*.script-embedded-*.srt'))),1)
        self.assertTrue(any(row['forced'] and row.get('stream_index') is not None for row in file['subtitles']))
        self.assertFalse(any(row.get('language')=='fra' for row in file['subtitles']))
        original_srt=extracted.read_bytes()
        before=extracted.stat().st_mtime_ns
        self.restart();self.sync()
        self.assertEqual(self.state(),'ready')
        self.assertEqual(extracted.stat().st_mtime_ns,before)
        self.assertEqual(extracted.read_bytes(),original_srt)
        self.complete_current('embedded-english')
        self.assertEqual(sha256(media.read_bytes()).hexdigest(),original)

    def test_stage1201_real_embedded_arabic_and_mp4_conversion(self):
        self.mux_embedded([('ara','default','عبارة عربية تجريبية')],container='mp4')
        self.add('Show','en');self.sync()
        self.assertEqual(self.state(),'ready')
        selected=self.catalog.detail('sonarr:item:10')['files'][0]['pair']['arabic']
        self.assertIn('script-embedded',selected)
        _,output=self.complete_current('embedded-arabic')
        self.assertEqual(output.name,'Show.ar.NOIR.srt')

    def test_stage1201_embedded_ambiguity_explicit_stream_and_external_priority(self):
        self.mux_embedded([('eng','0','Synthetic source'),('eng','0','Alternative source')])
        self.add('Show','ar');self.sync()
        self.assertEqual(self.state(),'embedded-selection-required')
        file=self.catalog.detail('sonarr:item:10',embedded=True)['files'][0]
        self.assertEqual(len(list(self.media.glob('*.script-embedded-*.srt'))),0)
        rows=[r for r in file['subtitles'] if r.get('extractable')]
        self.assertEqual(len(rows),2)
        selected=self.automation.select('sonarr:file:20','en',rows[1]['name'],rows[1]['digest'])
        self.assertEqual(selected['state'],'ready')
        self.add('Show','en');self.observe('sonarr:file:20')
        self.assertIn('script-embedded',self.catalog.detail('sonarr:item:10')['files'][0]['pair']['english'])
        self.automation.select('sonarr:file:20','en',None,None)
        self.assertEqual(self.catalog.detail('sonarr:item:10')['files'][0]['pair']['english'],'Show.en.srt')
        self.complete_current('external-priority')

    def test_stage1201_incompatible_external_falls_back_to_actual_ass_stream(self):
        self.mux_embedded([('eng','default','Synthetic source')],codec='ass')
        self.add('Show','ar')
        english=self.media/'Show.en.srt'
        incompatible=srt([(1,500000,504000,'First line.'),(2,700000,704000,'Second line.')])
        english.write_bytes(incompatible)
        self.sync()
        self.assertEqual(self.state(),'ready')
        selected=self.catalog.detail('sonarr:item:10')['files'][0]['pair']['english']
        self.assertIn('script-embedded',selected)
        self.complete_current('fallback-ass')
        self.assertEqual(english.read_bytes(),incompatible)

    def test_stage1201_embedded_image_unsupported(self):
        import subprocess,shutil,struct
        if not shutil.which('ffmpeg'):
            self.skipTest('FFmpeg is required')
        # PGS presentation/end segments identify a real bitmap subtitle stream.
        pgs=self.root/'bitmap.sup'
        pcs=struct.pack('>HHBHB BBB',16,16,0x10,0,0x80,0,0,0)
        pgs.write_bytes(b'PG'+struct.pack('>IIBH',90000,90000,0x16,len(pcs))+pcs+
                        b'PG'+struct.pack('>IIBH',90000,90000,0x80,0))
        subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','color=s=16x16:r=1:d=3','-f','sup','-i',str(pgs),
                        '-map','0:v','-map','1:s','-c:v','ffv1','-c:s','copy','-metadata:s:s:0','language=eng',
                        str(self.media/'Show.mkv')],check=True,timeout=30)
        self.add('Show','ar');self.sync()
        self.assertEqual(self.state(),'unsupported-format')
        rows=self.catalog.detail('sonarr:item:10',embedded=True)['files'][0]['subtitles']
        bitmap=next(r for r in rows if r.get('format')=='hdmv_pgs_subtitle')
        self.assertEqual(bitmap['reason'],'embedded_image_unsupported')
        self.assertFalse(bitmap['extractable'])
        self.assertEqual(len(list(self.media.glob('*.script-embedded-*.srt'))),0)
        self.assertFalse(self.ai.requests)

    def test_individual_recovery_after_english_subtitle_replacement(self):
        self.assert_changed_source_recovery('episode')

    def test_season_recovery_after_english_subtitle_replacement(self):
        self.assert_changed_source_recovery('season')

    def test_changed_source_with_usage_requires_explicit_cancel(self):
        from tests.engine.fixtures import chat_response
        _,english=self.ready('Show'); self.sync(); self.price()
        prefs=self.service.settings()['preferences']; prefs.pop('mode'); prefs['batch_size']=2; self.service.preferences(prefs)
        old=self.admit(self.request('old-paid'))['accepted'][0]['job_id']
        fixture=FixtureHandler()
        def fail_after_first(request,cancel):
            if len(self.ai.requests)==1:
                return fixture(request,cancel)
            return chat_response('{"cues": []}')
        self.ai.handler=fail_after_first
        self.assertEqual(self.manager.claim(),old); self.manager.run(old)
        self.assertEqual(self.manager.get(old)['state'],'failed')
        self.assertGreater(len(self.service.ledger.records(old)),0)
        cache=self.service.ledger.cache_stats()
        self.assertGreater(cache['entries'],0)
        self.manager.action(old,'retry',actor='owner',approved=True)
        english.write_bytes(english.read_bytes().replace(b'Synthetic source',b'Revised source'))
        self.sync()
        self.assertEqual(self.manager.claim(),old); self.manager.run(old)
        self.assertEqual(self.manager.get(old)['state'],'blocked-prerequisites')
        self.assertEqual(self.manager.get(old)['error'],'source_changed_requires_cancel')
        new=self.admit(self.request('new-with-old-paid'))
        self.assertEqual(new['blocked'][0]['code'],'source_changed_requires_cancel')
        self.assertEqual(self.manager.get(old)['state'],'blocked-prerequisites')
        self.assertEqual(self.service.ledger.cache_stats(),cache)
        self.manager.action(old,'cancel',actor='owner')
        new=self.admit(self.request('new-after-explicit-cancel'))
        self.assertEqual(len(new['accepted']),1)
        self.assertEqual(self.service.ledger.cache_stats(),cache)

    def test_explicit_candidate_selection_persists_and_invalidates(self):
        ar,en=self.ready('Show')
        self.add('Show','ar','ara')
        self.add('Show','en','english')
        self.add('Show','en','en.forced')
        self.sync()
        self.assertEqual(self.state(),'ambiguous')
        file=self.catalog.detail('sonarr:item:10')['files'][0]
        candidates={r['name']:r for r in file['subtitles']}
        with self.assertRaises(EngineError):
            self.automation.select(file['id'],'en','Show.en.forced.srt',candidates['Show.en.forced.srt']['digest'])
        self.automation.select(file['id'],'ar',ar.name,candidates[ar.name]['digest'])
        self.automation.select(file['id'],'en',en.name,candidates[en.name]['digest'])
        self.assertEqual(self.state(),'ready')
        self.restart()
        self.assertEqual(self.state(),'ready')
        ar.write_bytes(ar.read_bytes().replace('عبارة'.encode(),'جملة'.encode()))
        self.observe(file['id'])
        self.assertEqual(self.state(),'ready')
        self.assertEqual(self.catalog.detail('sonarr:item:10')['files'][0]['choices']['ar']['name'],'Show.ara.srt')
        self.automation.select(file['id'],'ar',None,None)
        self.assertEqual(self.state(),'ambiguous')

    def test_mode_switch_during_dispatched_batch(self):
        self.sync()
        prefs=self.service.settings()['preferences']; prefs.pop('mode'); prefs['batch_size']=2
        self.service.preferences(prefs)
        self.automatic()
        self.ready('Show'); self.observe('sonarr:file:20')
        id=self.manager.list()[0]['id']
        handler=FixtureHandler()
        def switch(request,cancel):
            self.automation.mode('manual',False)
            return handler(request,cancel)
        self.ai.handler=switch
        self.assertEqual(self.manager.claim(),id)
        self.manager.run(id)
        self.assertEqual(self.manager.get(id)['state'],'awaiting-authorization')
        self.assertEqual(len(self.ai.requests),1)
        self.assertEqual(self.service.ledger.summary(id).requests,1)
        self.assertEqual(self.service.ledger.cache_stats()['entries'],1)
        self.ai.handler=handler
        self.manager.action(id,'resume',actor='owner',approved=True)
        self.assertEqual(self.manager.claim(),id)
        self.manager.run(id)
        self.assertEqual(self.manager.get(id)['state'],'completed')
        self.assertEqual(len(self.ai.requests),3)

    def test_pricing_and_policy_changes_block_automatic(self):
        self.sync()
        with self.assertRaises(EngineError):
            self.automation.mode('automatic',True)
        self.price()
        with self.assertRaises(EngineError):
            self.automation.mode('automatic',True)
        self.automation.mode('automatic',True,True)
        self.ready('Show'); self.observe('sonarr:file:20')
        self.assertEqual(len(self.manager.list()),1)
        self.service.set_budget({'currency':'USD','job':'0','monthly':'0'})
        self.assertIsNone(self.manager.claim())
        self.assertEqual(self.manager.list()[0]['state'],'awaiting-authorization')
        self.assertEqual(len(self.ai.requests),0)

    def test_targeted_webhook_new_media_and_replay(self):
        self.sync()
        self.automatic()
        self.transport.new=True
        (self.media/'New.mkv').touch()
        self.ready('New')
        token=self.config.sonarr_webhook_token
        with self.assertRaises(EngineError):
            self.automation.handle_webhook('sonarr',2,'Download','wrong')
        self.assertTrue(self.automation.handle_webhook('sonarr',2,'Download',token)['accepted'])
        self.assertTrue(self.automation.handle_webhook('sonarr',2,'Download',token)['coalesced'])
        self.clock.advance()
        self.automation.run_notifications()
        self.clock.advance()
        self.automation.discovery.reconcile(['sonarr:file:22'],origin='fallback')
        self.assertEqual(self.catalog.detail('sonarr:item:13')['state'],'ready')
        self.assertEqual(len(self.manager.list()),1,self.automation.history(0,10))
        self.assertTrue(any(path=='/api/v3/series/2' for _,path,_ in self.transport.calls))
        self.assertTrue(self.automation.handle_webhook('sonarr',2,'Download',token)['coalesced'])

    def test_periodic_missed_event_and_persisted_scheduler(self):
        self.sync()
        self.automatic()
        self.automation.configure({**self.automation.configuration(),'periodic_enabled':True,'live_discovery':False,'scan_minutes':300})
        with self.service.db.transaction() as c:
            planned=setting(c,'scheduler')['next_scan']
        self.clock.advance(301*60)
        self.ready('Show')
        self.automation.tick()
        self.clock.advance()
        self.automation.tick()
        self.assertEqual(len(self.manager.list()),1,self.automation.history(0,10))
        with self.service.db.transaction() as c:
            next_scan=setting(c,'scheduler')['next_scan']
        self.assertNotEqual(planned,next_scan)
        self.restart()
        with self.service.db.transaction() as c:
            self.assertEqual(setting(c,'scheduler')['next_scan'],next_scan)
        self.assertEqual(self.manager.list()[0]['state'],'awaiting-authorization')

    def test_rate_limit_retry_and_uncertain_charge(self):
        self.ready('Show'); self.sync()
        self.price()
        id=self.admit(self.request('rate'))['accepted'][0]['job_id']
        self.ai.handler=lambda req,cancel:response({'error':{}},429,{'retry-after':'60'})
        self.assertEqual(self.manager.claim(),id)
        self.manager.run(id)
        job=self.manager.get(id)
        self.assertEqual(job['state'],'queued',job)
        self.assertEqual(job['retry_count'],1)
        self.assertIsNotNone(job['retry_at'])
        self.assertIsNone(self.manager.claim())
        retry_time=job['retry_at']
        self.restart()
        self.assertEqual(self.manager.get(id)['retry_at'],retry_time)
        self.assertIsNone(self.manager.claim())
        with self.service.db.transaction(True) as c:
            c.execute('UPDATE jobs SET retry_at=? WHERE id=?',('2000-01-01T00:00:00+00:00',id))
            c.execute('UPDATE provider_cooldowns SET until_at=?',('2000-01-01T00:00:00+00:00',))
        self.ai.handler=FixtureHandler()
        self.assertEqual(self.manager.claim(),id)
        self.manager.run(id)
        self.assertEqual(self.manager.get(id)['state'],'completed')
        self.ready('Second')
        second_en=self.media/'Second.en.srt'
        second_en.write_bytes(second_en.read_bytes().replace(b'Synthetic source',b'Distinct second source'))
        self.observe('sonarr:file:21')
        job=self.admit(self.request('uncertain',items=['sonarr:item:12']))['accepted'][0]['job_id']
        def uncertain(req,cancel):
            raise EngineError(ErrorCode.TIMEOUT,'fixture',retryable=True,uncertain_charge=True)
        self.ai.handler=uncertain
        self.assertEqual(self.manager.claim(),job)
        self.manager.run(job)
        self.assertEqual(self.manager.get(job)['state'],'failed')
        self.assertEqual(self.service.ledger.details(job)['uncertain_requests'],1)
        with self.assertRaises(EngineError):
            self.manager.action(job,'retry',actor='owner',approved=True)

    def test_source_revision_and_concurrency_priority(self):
        self.ready('Show'); self.ready('Second'); self.ready('Movie')
        self.sync()
        prefs=self.service.settings()['preferences']; prefs.pop('mode'); prefs['concurrency']=2
        self.service.preferences(prefs)
        self.automation.configure({**self.automation.configuration(),'provider_limits':{'fixture':1}})
        ids=[r['job_id'] for r in self.admit(self.request('collection',kind='collection',works=['sonarr:1','radarr:1']))['accepted']]
        self.manager.prioritize(ids[-1],True)
        self.assertEqual(self.manager.claim(),ids[-1])
        self.assertIsNone(self.manager.claim())
        self.automation.configure({**self.automation.configuration(),'provider_limits':{'fixture':2}})
        second=self.manager.claim(); self.assertIsNotNone(second)
        self.assertIsNone(self.manager.claim())
        snapshot=self.manager.get(second)
        with self.service.db.transaction() as c:
            from script_backend.db import decode
            pair=decode(c.execute('SELECT snapshot FROM jobs WHERE id=?',(second,)).fetchone()[0])['pair']
        Path(pair['arabic']).write_bytes(b'changed')
        self.manager.run(second)
        self.assertEqual(self.manager.get(second)['state'],'blocked-prerequisites')
        self.assertEqual(len(self.ai.requests),0)

    def test_concurrent_manual_and_automatic_admission(self):
        self.sync(); self.automatic()
        self.ready('Show')
        self.clock.advance()
        barrier=Barrier(2)
        def manual():
            barrier.wait(timeout=5)
            return self.admit(self.request('racing'))
        def automatic():
            barrier.wait(timeout=5)
            self.observe('sonarr:file:20')
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures=[pool.submit(manual),pool.submit(automatic)]
            for future in futures:
                future.result(timeout=10)
        self.assertEqual(len(self.manager.list()),1)
        self.assertEqual(len(self.ai.requests),0)

    def test_actual_parallel_mock_workers(self):
        from threading import Lock
        self.ready('Show'); self.ready('Second'); self.ready('Movie')
        path=self.media/'Second.en.srt'
        path.write_bytes(path.read_bytes().replace(b'Synthetic source',b'Distinct source'))
        path=self.media/'Movie.en.srt'
        path.write_bytes(path.read_bytes().replace(b'Synthetic source',b'Movie source'))
        self.sync()
        prefs=self.service.settings()['preferences']; prefs.pop('mode'); prefs['concurrency']=2
        self.service.preferences(prefs)
        self.automation.configure({**self.automation.configuration(),'provider_limits':{'fixture':2}})
        self.admit(self.request('parallel',kind='collection',works=['sonarr:1','radarr:1']))
        claims=[self.manager.claim(),self.manager.claim()]
        self.assertTrue(all(claims))
        self.assertIsNone(self.manager.claim())
        barrier=Barrier(2); lock=Lock(); active=0; maximum=0
        handler=FixtureHandler()
        def simultaneous(req,cancel):
            nonlocal active,maximum
            with lock:
                active+=1
                maximum=max(maximum,active)
            barrier.wait(timeout=5)
            try:
                return handler(req,cancel)
            finally:
                with lock: active-=1
        self.ai.handler=simultaneous
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(self.manager.run,claims))
        self.assertEqual(maximum,2)
        self.assertEqual([self.manager.get(id)['state'] for id in claims],['completed','completed'])

    def test_completed_refresh_rejects_overlap_and_preserves_catalog(self):
        with self.automation.lock, ThreadPoolExecutor(max_workers=1) as executor:
            future=executor.submit(self.automation.refresh_library)
            with self.assertRaises(EngineError) as raised:
                future.result(timeout=3)
            self.assertEqual(str(raised.exception.code),'synchronization_busy')
        result=self.automation.refresh_library()
        self.assertEqual(result['status'],'idle')
        self.assertEqual(result['catalog']['series'],1)
        self.assertEqual(result['catalog']['movies'],1)
        self.transport.outage=True
        result=self.automation.refresh_library()
        self.assertEqual(result['status'],'error')
        self.assertEqual(result['catalog']['series'],1)
        self.assertEqual(result['catalog']['movies'],1)
        self.assertEqual(len(result['failures']),3)
        self.assertEqual(self.ai.requests,[])

    def test_scan_coalescing_and_outage_recovery(self):
        self.ready('Show'); self.sync()
        self.automatic()
        self.assertFalse(self.automation.request_scan()['coalesced'])
        self.assertTrue(self.automation.request_scan()['coalesced'])
        self.automation.tick()
        last=self.automation.status()['scheduler']['last_success']
        self.assertTrue(last)
        self.transport.outage=True
        self.automation.request_scan(); self.automation.tick()
        self.assertEqual(self.automation.status()['scheduler']['status'],'error')
        self.assertEqual(self.automation.status()['scheduler']['last_success'],last)
        self.assertEqual(len(self.catalog.works('sonarr',0,50)),1)
        self.ready('Second')
        self.transport.outage=False
        self.clock.advance()
        self.automation.request_scan(); self.automation.tick()
        self.assertEqual(self.automation.status()['scheduler']['status'],'idle')
        self.assertEqual(self.catalog.detail('sonarr:item:12')['state'],'ready')
        self.assertEqual(self.manager.list(),[])

    def test_admission_budget_dry_run_and_unknown_price(self):
        self.ready('Show'); self.sync()
        self.service.select('fixture','unpriced-model')
        self.service.set_budget({'currency':'USD','job':'0','monthly':'0'})
        result=self.admit(self.request('unknown'))
        self.assertFalse(result['accepted'])
        self.assertEqual(result['blocked'][0]['code'],'missing_model_pricing')
        self.service.select('fixture','fixture-model')
        result=self.admit(self.request('zero'))
        self.assertFalse(result['accepted'])
        self.assertEqual(result['blocked'][0]['code'],'budget')
        self.assertEqual(len(self.ai.requests),0)

    def test_native_buffer_bounds_and_rename_hints(self):
        from script_backend.watcher import ChangeBuffer,Handler
        from threading import Event
        from watchdog.events import FileMovedEvent,FileModifiedEvent
        buffer=ChangeBuffer(Event()); handler=Handler(buffer)
        handler.dispatch(FileMovedEvent(str(self.media/'Show.en.part'),str(self.media/'Show.en.srt')))
        for _ in range(25):
            handler.dispatch(FileModifiedEvent(str(self.media/'Show.en.srt')))
        output,overflow=buffer.drain(0,force=True)
        self.assertEqual(len(output),1)
        self.assertFalse(overflow)
        self.assertEqual(buffer.stats()['events_coalesced'],25)
        from script_backend.watcher import EVENT_LIMIT
        for index in range(EVENT_LIMIT+1):
            buffer.push(self.media/str(index)/'file.en.srt')
        self.assertEqual(buffer.stats()['pending_directories'],EVENT_LIMIT)
        _,overflow=buffer.drain(0,force=True)
        self.assertTrue(overflow)

    def test_metadata_probe_only_fetches_changed_work(self):
        self.sync()
        self.assertEqual(self.catalog.probe('sonarr'),[])
        self.transport.new=True
        (self.media/'New.mkv').touch()
        self.automation.metadata_probe()
        self.clock.advance()
        self.automation.run_notifications()
        self.assertEqual(self.catalog.detail('sonarr:item:13')['state'],'both-missing')
        self.assertTrue(any(p=='/api/v3/series/2' for _,p,_ in self.transport.calls))
        self.assertEqual(self.catalog.probe('sonarr'),[])
        self.assertEqual(self.manager.list(),[])

    def test_overlapping_media_stems_and_ambiguous_versions(self):
        self.ready('Show')
        (self.media/'Show.extra.mkv').touch()
        self.ready('Show.extra')
        self.sync()
        self.assertEqual(self.state(),'ready')
        (self.media/'Show.mp4').touch()
        self.observe('sonarr:file:20')
        self.assertEqual(self.state(),'ambiguous')
        self.assertEqual(self.manager.list(),[])

    def test_webhook_http_authentication_boundary(self):
        from base64 import b64encode
        from fastapi.testclient import TestClient
        from script_backend.api import create_app
        self.close()
        app=create_app(self.config,transport_factory=lambda _:self.ai,integration_transport_factory=lambda _:self.transport,background=False)
        with TestClient(app) as client:
            base='/api/v1'
            path=base+'/automation/events/sonarr'
            self.assertEqual(client.post(path,json={'eventType':'Test'}).status_code,401)
            token=self.config.sonarr_webhook_token
            self.assertEqual(client.post(path,json={'eventType':'Test'},headers={'X-Script-Webhook-Token':token}).status_code,202)
            basic=b64encode(('script:'+token).encode()).decode()
            self.assertEqual(client.post(path,json={'eventType':'Test'},headers={'Authorization':'Basic '+basic}).status_code,202)
            self.assertEqual(client.get(base+'/automation/status',headers={'X-Script-Webhook-Token':token}).status_code,401)
            self.assertEqual(client.get(base+'/jobs',headers={'Authorization':'Basic '+basic}).status_code,401)

    def test_newer_manual_mode_supersedes_inflight_enablement(self):
        from threading import Event
        from unittest.mock import patch
        self.sync()
        self.price()
        self.service.set_budget({'currency':'USD','job':'2','monthly':'10'})
        entered=Event(); release=Event()
        original=self.automation.discovery.reconcile
        def delayed(*args,**kwargs):
            if kwargs.get('origin')=='baseline':
                entered.set()
                if not release.wait(5):
                    raise AssertionError('Mode request did not release')
            return original(*args,**kwargs)
        with patch.object(self.automation.discovery,'reconcile',side_effect=delayed):
            with ThreadPoolExecutor(max_workers=1) as pool:
                future=pool.submit(self.automation.mode,'automatic',True)
                self.assertTrue(entered.wait(5))
                self.automation.mode('manual',False)
                release.set()
                with self.assertRaises(EngineError) as raised:
                    future.result(timeout=10)
                self.assertEqual(str(raised.exception.code),'mode_request_superseded')
        self.assertEqual(self.service.settings()['preferences']['mode'],'manual')
        self.assertEqual(self.manager.list(),[])
