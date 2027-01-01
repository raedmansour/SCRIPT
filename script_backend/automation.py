"""Single-owner discovery scheduler and explicit automation service."""
from datetime import datetime,timedelta,timezone
from threading import Event,Thread,RLock
from pathlib import Path
from time import monotonic
import hmac

from script_engine.errors import Cancellation,EngineError
from script_engine.storage import fingerprint
from .db import now,setting,save_setting,decode,encode
from .service import fail
from .catalog_admission import CatalogAdmission,scope_items
from .discovery import Discovery,event_log,epoch_seconds,normalized,timestamp,directory_entries
from .watcher import ChangeBuffer,NativeWatcher
from .media_client import mapped_candidate
from .automation_policy import policy_valid


NEW_EVENTS={'Download','Import','ImportComplete','SeriesAdd','MovieAdded','MovieAdd'}
MEDIA_EVENTS=NEW_EVENTS|{'Rename','SeriesDelete','MovieDelete','EpisodeFileDelete','MovieFileDelete','EpisodeFileDeleteForUpgrade','MovieFileDeleteForUpgrade','Upgrade'}


class Automation:
    def __init__(self,service,catalog,manager,clock=timestamp):
        self.service,self.catalog,self.manager=service,catalog,manager
        self.db=service.db
        self.clock=clock
        self.admission=CatalogAdmission(service,catalog)
        self.discovery=Discovery(service,catalog,self.admission,clock)
        self.lock=RLock()
        self.wake=Event()
        self.stopping=Event()
        self.discovery.stopping=self.stopping
        self.cancellation=Cancellation()
        self.buffer=ChangeBuffer(self.wake)
        self.watcher=NativeWatcher(service.config.input_roots,self.buffer)
        self.thread=None
        self.startup_pending=True
        self.next_fallback=0.
        self.next_metadata_probe=0.
        self.next_watcher_retry=0.
        self.started_at=self.iso()
        from .backups import Backups
        self.backups=Backups(service)

    def iso(self):
        return self.clock().isoformat()

    def later(self,seconds):
        return (self.clock()+timedelta(seconds=seconds)).isoformat()

    def start(self,background=True):
        self.started_at=self.iso()
        self.watcher.roots=self.service.config.input_roots
        with self.db.transaction(True) as c:
            config=setting(c,'automation')
            runtime=setting(c,'scheduler')
            if runtime['status']=='running':
                runtime.update(status='interrupted',error='scan_interrupted',pending='startup')
            elif config['startup_scan'] and runtime['pending'] is None:
                runtime['pending']='startup'
            if config['periodic_enabled']:
                if not runtime['next_scan']:
                    runtime['next_scan']=self.later(config['scan_minutes']*60)
            else:
                runtime['next_scan']=None
            save_setting(c,'scheduler',runtime)
            # Native events and unstable observations from a previous process
            # cannot confer new automatic authorization after restart.
            c.execute("UPDATE discovery_files SET pending_origin='startup' WHERE pending_signature IS NOT NULL")
        self.discovery.refresh_index()
        self.next_metadata_probe=monotonic()+config['metadata_probe_minutes']*60
        if background:
            self.thread=Thread(target=self.loop,name='script-discovery',daemon=True)
            self.thread.start()

    def close(self):
        self.stopping.set()
        self.cancellation.cancel()
        self.wake.set()
        if self.thread:
            self.thread.join()
        self.watcher.close()

    def configuration(self):
        with self.db.transaction() as c:
            return setting(c,'automation')

    def configure(self,values,preferences=None):
        with self.db.transaction(True) as c:
            if preferences is not None:
                current=setting(c,'preferences')
                self.service.preferences({**current,**preferences},connection=c)
            previous=setting(c,'automation')
            save_setting(c,'automation',values)
            runtime=setting(c,'scheduler')
            if not values['periodic_enabled']:
                runtime['next_scan']=None
            elif not runtime['next_scan'] or values['scan_minutes']!=previous['scan_minutes']:
                runtime['next_scan']=self.later(values['scan_minutes']*60)
            save_setting(c,'scheduler',runtime)
            event_log(c,'configuration',code='automation_updated')
        if values['metadata_probe_minutes']!=previous['metadata_probe_minutes']:
            self.next_metadata_probe=monotonic()+values['metadata_probe_minutes']*60
        self.wake.set()
        self.manager.wake.set()
        return values

    def mode(self,mode,allow_paid,acknowledge_unlimited=False):
        if mode=='manual':
            # Do not wait for a potentially slow catalog reconciliation.
            self.service.mode('manual')
        else:
            # A newer manual request must win even if this earlier enablement
            # is still collecting its non-inference baseline.
            with self.db.transaction(True) as c:
                self.service.automatic_configuration(c,allow_paid,acknowledge_unlimited)
                revision=setting(c,'mode_revision')+1
                save_setting(c,'mode_revision',revision)
            with self.lock:
                with self.db.transaction() as c:
                    if setting(c,'mode_revision')!=revision:
                        fail('mode_request_superseded')
                    incomplete=[r[0] for r in c.execute("SELECT kind FROM integrations WHERE enabled=1 AND kind IN ('sonarr','radarr') AND (last_full_sync IS NULL OR status<>'synchronized')")]
                # Establish a catalog baseline first if a previously enabled
                # integration lacks a complete, current read-only snapshot.
                for kind in incomplete:
                    self.catalog.sync(kind,scan_subtitles=False,cancellation=self.cancellation)
                self.discovery.refresh_index()
                self.discovery.reconcile(origin='baseline',force=True)
                self.service.mode(mode,allow_paid,acknowledge_unlimited,expected_revision=revision)
                with self.db.transaction(True) as c:
                    if setting(c,'mode_revision')!=revision or not setting(c,'automatic'):
                        fail('mode_request_superseded')
                    epoch=setting(c,'automatic')['enabled_at']
                    c.execute("UPDATE discovery_files SET epoch=?,pending_epoch=?,pending_origin=CASE WHEN pending_signature IS NOT NULL THEN 'baseline' ELSE pending_origin END",(epoch,epoch))
                    event_log(c,'mode',code='automatic_baseline_established')
        self.wake.set()
        self.manager.wake.set()
        return self.service.settings()

    def request_scan(self):
        with self.db.transaction(True) as c:
            runtime=setting(c,'scheduler')
            coalesced=runtime['status']=='running' or runtime['pending'] is not None
            if runtime['status']!='running':
                runtime['pending']='manual'
                save_setting(c,'scheduler',runtime)
            event_log(c,'scan-request',code='coalesced' if coalesced else 'queued')
        self.wake.set()
        return {'queued':True,'coalesced':coalesced}

    def enabled_services(self):
        with self.db.transaction() as c:
            return [r[0] for r in c.execute('SELECT kind FROM integrations WHERE enabled=1 ORDER BY CASE kind WHEN \'sonarr\' THEN 1 WHEN \'radarr\' THEN 2 ELSE 3 END')]

    def update_runtime(self,**data):
        with self.db.transaction(True) as c:
            runtime=setting(c,'scheduler')
            runtime.update(data)
            save_setting(c,'scheduler',runtime)

    def scan(self,origin):
        with self.lock:
            kinds=self.enabled_services()
            self.update_runtime(status='running',pending=None,progress={'completed':0,'total':len(kinds)},error=None)
            failures=[]
            for done,kind in enumerate(kinds,1):
                if self.stopping.is_set():
                    break
                try:
                    self.catalog.sync(kind,scan_subtitles=False,cancellation=self.cancellation)
                except EngineError as exc:
                    failures.append({'kind':kind,'code':str(exc.code)})
                self.update_runtime(progress={'completed':done,'total':len(kinds)})
            if self.stopping.is_set():
                self.update_runtime(status='interrupted',pending='startup',error='scan_interrupted')
                return
            self.discovery.refresh_index()
            self.discovery.reconcile(origin=origin,force=origin in ('manual','startup'))
            if self.stopping.is_set():
                self.update_runtime(status='interrupted',pending='startup',error='scan_interrupted')
                return
            settings=self.configuration()
            result={'status':'error' if failures else 'idle','last_scan':self.iso(),'error':failures or None,
                    'next_scan':self.later(settings['scan_minutes']*60) if settings['periodic_enabled'] else None}
            if not failures:
                result['last_success']=self.iso()
            self.update_runtime(**result)
            with self.db.transaction(True) as c:
                event_log(c,'scan',code='partial_failure' if failures else 'completed',details={'origin':origin,'failures':failures})
            self.manager.wake.set()

    def refresh_library(self):
        if not self.lock.acquire(blocking=False):
            fail('synchronization_busy')
        try:
            if not self.enabled_services():
                fail('integration_missing_prerequisites')
            self.scan('manual')
            with self.db.transaction() as c:
                runtime=setting(c,'scheduler')
            return {'status':runtime['status'],'failures':runtime['error'] or [],'last_success':runtime['last_success'],'catalog':self.catalog.overview()}
        finally:
            self.lock.release()

    def integration_sync(self,kind,target=None):
        if not self.lock.acquire(blocking=False):
            fail('synchronization_busy')
        try:
            result=self.catalog.sync(kind,target=target,scan_subtitles=False,cancellation=self.cancellation)
            self.discovery.refresh_index()
            if kind!='bazarr':
                with self.db.transaction() as c:
                    ids=[r[0] for r in c.execute('SELECT f.id FROM media_files f JOIN media_works w ON w.id=f.work_id WHERE w.service=? AND f.available=1 AND (? IS NULL OR w.id=?)',(kind,target,f'{kind}:{target}'))]
                self.discovery.reconcile(ids,origin='manual',force=True)
            self.wake.set()
            return result
        finally:
            self.lock.release()

    def notification(self,service,work_id,event,*,internal=False,identity=None):
        with self.db.transaction(True) as c:
            config=setting(c,'automation')
            if not config['live_discovery']:
                return {'accepted':False,'reason':'live_discovery_disabled'}
            row=c.execute('SELECT enabled FROM integrations WHERE kind=?',(service,)).fetchone()
            if not row or not row['enabled']:
                return {'accepted':False,'reason':'integration_disabled'}
            id=str(work_id)
            event_key=fingerprint({'service':service,'work':id,'event':event,'identity':identity})
            previous=c.execute('SELECT * FROM media_notifications WHERE service=? AND work_id=?',(service,id)).fetchone()
            if previous and (previous['done_at'] is None or not internal and self.clock().timestamp()-epoch_seconds(previous['done_at'])<30 and previous['event_key']==event_key):
                if previous['done_at'] is None and previous['event_key']!=event_key:
                    c.execute('UPDATE media_notifications SET event=?,event_key=?,received=?,attempts=0 WHERE service=? AND work_id=?',(event,event_key,self.iso(),service,id))
                return {'accepted':True,'coalesced':True}
            c.execute('DELETE FROM media_notifications WHERE done_at IS NOT NULL AND done_at<?',(self.later(-86400),))
            if previous is None and c.execute('SELECT count(*) FROM media_notifications').fetchone()[0]>=1000:
                runtime=setting(c,'scheduler')
                if runtime['status']!='running' and not runtime['pending']:
                    runtime['pending']='fallback'
                    save_setting(c,'scheduler',runtime)
                self.wake.set()
                return {'accepted':True,'coalesced':True}
            due=self.later(config['stable_seconds'])
            if internal and previous and previous['done_at']:
                due=max(due,(datetime.fromisoformat(previous['done_at'])+timedelta(seconds=max(15,min(config['fallback_seconds'],60)))).isoformat())
            c.execute('INSERT INTO media_notifications(service,work_id,received,due,event,event_key) VALUES (?,?,?,?,?,?) ON CONFLICT(service,work_id) DO UPDATE SET received=excluded.received,due=excluded.due,event=excluded.event,event_key=excluded.event_key,attempts=0,done_at=NULL',
                      (service,id,self.iso(),due,event,event_key))
            event_log(c,'media-event',service+':'+id,event)
        self.wake.set()
        return {'accepted':True,'coalesced':False}

    def authenticate_webhook(self,service,token):
        expected=getattr(self.service.config,service+'_webhook_token',None)
        if not expected or not token or len(token)>256 or not hmac.compare_digest(token.encode(),expected.encode()):
            fail('authentication_required')

    def handle_webhook(self,service,work_id,event,token,identity=None):
        self.authenticate_webhook(service,token)
        if event=='Test':
            return {'accepted':True,'test':True}
        if event not in MEDIA_EVENTS:
            return {'accepted':False,'reason':'unsupported_event'}
        if type(work_id)!=int or work_id<=0:
            fail('invalid_media_event')
        return self.notification(service,work_id,event,identity=identity)

    def unknown_directories(self,paths):
        if not paths:
            return
        with self.db.transaction() as c:
            services=[(r['kind'],decode(r['mappings'])) for r in c.execute("SELECT kind,mappings FROM integrations WHERE enabled=1 AND kind IN ('sonarr','radarr')")]
            works=c.execute('SELECT w.id,w.service,s.path,i.mappings FROM media_work_sources s JOIN media_works w ON w.id=s.work_id JOIN integrations i ON i.kind=w.service WHERE w.available=1 AND i.enabled=1').fetchall()
            targets={}
            for path in paths:
                for file_id in self.discovery.index.get(path,()):
                    row=c.execute('SELECT work_id FROM media_files WHERE id=?',(file_id,)).fetchone()
                    if row:targets.setdefault(path,set()).add(row[0])
                for work in works:
                    if not work['path']:
                        continue
                    try:
                        mapped=mapped_candidate(work['path'],decode(work['mappings']))
                        if Path(path).is_relative_to(mapped):
                            targets.setdefault(path,set()).add(work['id'])
                    except EngineError:
                        continue
        for kind,mappings in services:
            for path in paths:
                scoped=[int(id.split(':')[1]) for id in targets.get(path,set()) if id.startswith(kind+':')]
                if scoped:
                    for id in scoped:
                        self.notification(kind,id,'Filesystem',internal=True)
                elif any(Path(path).is_relative_to(Path(m['destination']).absolute()) for m in mappings):
                    self.notification(kind,'*','Filesystem',internal=True)

    def metadata_probe(self):
        for kind in self.enabled_services():
            if kind=='bazarr' or self.stopping.is_set():
                continue
            try:
                with self.lock:
                    changed=self.catalog.probe(kind,self.cancellation)
                for id in changed:
                    self.notification(kind,id,'MetadataProbe',internal=True)
            except EngineError as exc:
                with self.db.transaction(True) as c:
                    event_log(c,'metadata-probe',kind,str(exc.code))

    def run_notifications(self):
        with self.db.transaction() as c:
            pending=c.execute('SELECT * FROM media_notifications WHERE done_at IS NULL AND due<=? ORDER BY due LIMIT 10',(self.iso(),)).fetchall()
        for event in pending:
            if self.stopping.is_set():
                return
            key=(event['service'],event['work_id'],event['event_key'],event['received'])
            try:
                with self.lock:
                    target=None if event['work_id']=='*' else int(event['work_id'])
                    if target is None:
                        for id in self.catalog.probe(event['service'],self.cancellation):
                            self.notification(event['service'],id,'Filesystem',internal=True)
                    else:
                        self.catalog.sync(event['service'],target=target,scan_subtitles=False,cancellation=self.cancellation)
                        self.discovery.refresh_index()
                        with self.db.transaction() as c:
                            rows=c.execute('SELECT f.id FROM media_files f WHERE f.work_id=? AND f.available=1',(event['service']+':'+str(target),)).fetchall()
                            auto=setting(c,'automatic')
                        origin='filesystem-new' if event['event']=='Filesystem' else 'fallback' if event['event']=='MetadataProbe' else 'webhook-new' if event['event'] in NEW_EVENTS else 'webhook'
                        if not auto or event['received']<=max(auto['enabled_at'],self.started_at):
                            origin='baseline'
                        hints=self.buffer.evidence()
                        # New imports have post-policy media and subtitle timestamp proof;
                        # the event payload itself never supplies file or source identity.
                        self.discovery.reconcile([r[0] for r in rows],origin=origin,evidence=hints)
                with self.db.transaction(True) as c:
                    c.execute('UPDATE media_notifications SET done_at=? WHERE service=? AND work_id=? AND event_key=? AND received=?',(self.iso(),*key))
            except EngineError as exc:
                with self.db.transaction(True) as c:
                    count=event['attempts']+1
                    code=str(exc.code)
                    safe=code in ('connection','timeout','integration_http_error','integration_unavailable','synchronization_busy')
                    if safe and count<3:
                        c.execute('UPDATE media_notifications SET attempts=?,due=? WHERE service=? AND work_id=? AND event_key=? AND received=?',(count,self.later(60*2**(count-1)),*key))
                    else:
                        c.execute('UPDATE media_notifications SET attempts=?,done_at=? WHERE service=? AND work_id=? AND event_key=? AND received=?',(count,self.iso(),*key))
                    event_log(c,'media-event',event['service']+':'+event['work_id'],code)
        self.manager.wake.set()

    def tick(self):
        try:
            self.backups.tick()
        except (OSError,ValueError):
            pass
        config=self.configuration()
        if self.startup_pending:
            with self.lock:
                self.discovery.refresh_index()
                self.discovery.reconcile(origin='startup',force=True)
            self.startup_pending=False
        if config['live_discovery']:
            if self.thread and not self.watcher.healthy() and monotonic()>=self.next_watcher_retry:
                with self.lock:
                    self.watcher.close()
                    self.discovery.reconcile(origin='baseline',force=False)
                    self.watcher.start()
                self.next_watcher_retry=monotonic()+config['fallback_seconds']
            changes,overflow=self.buffer.drain(config['stable_seconds'])
            if changes or overflow:
                with self.lock:
                    ids=self.discovery.ids_for_directories(changes)
                    for path,event in changes.items():
                        if event['directory']:
                            ids.update(set().union(*(v for k,v in self.discovery.index.items() if Path(k).is_relative_to(Path(path)))))
                    if overflow:
                        self.discovery.reconcile(origin='fallback',evidence=changes)
                    elif ids:
                        self.discovery.reconcile(ids,origin='event',evidence=changes)
                    unknown=set()
                    for path,event in changes.items():
                        names=self.discovery.names.get(path,set())
                        stems={Path(name).stem for name in names}
                        if path not in self.discovery.index or event['directory'] or any(name.casefold() not in names and (Path(name).suffix.lower()!='.srt' or not any(Path(name).stem.casefold().startswith(stem+'.') for stem in stems)) for name in event['names']):
                            unknown.add(path)
                    self.unknown_directories(unknown)
            if monotonic()>=self.next_fallback:
                with self.lock:
                    self.discovery.refresh_index()
                    self.discovery.reconcile(origin='fallback')
                self.next_fallback=monotonic()+config['fallback_seconds']
            if monotonic()>=self.next_metadata_probe:
                self.metadata_probe()
                self.next_metadata_probe=monotonic()+config['metadata_probe_minutes']*60
            self.run_notifications()
        elif self.watcher.observer:
            self.watcher.close()
            self.buffer.drain(0,force=True)
        due=self.discovery.due()
        if due:
            with self.lock:
                # Only a live or periodic discovery policy may continue automatic
                # admissions. Manual/baseline observations stay non-authorizing.
                origin='fallback' if config['live_discovery'] or config['periodic_enabled'] else 'manual'
                self.discovery.reconcile(due,origin=origin)
        with self.db.transaction() as c:
            runtime=setting(c,'scheduler')
        origin=runtime['pending']
        if not origin and config['periodic_enabled'] and runtime['next_scan'] and runtime['next_scan']<=self.iso():
            origin='periodic'
        if origin and not self.stopping.is_set():
            self.scan(origin)
        self.manager.wake.set()

    def next_delay(self):
        config=self.configuration()
        delays=[60.]
        if config['live_discovery']:
            delays.extend((max(0,self.next_fallback-monotonic()),self.buffer.next_delay(config['stable_seconds']),max(0,self.next_metadata_probe-monotonic())))
            if not self.watcher.healthy():
                delays.append(max(0,self.next_watcher_retry-monotonic()))
        with self.db.transaction() as c:
            runtime=setting(c,'scheduler')
            if runtime['pending']:
                return .1
            if config['periodic_enabled'] and runtime['next_scan']:
                delays.append(max(0,epoch_seconds(runtime['next_scan'])-self.clock().timestamp()))
            values=c.execute('SELECT min(pending_at) FROM discovery_files WHERE pending_signature IS NOT NULL').fetchone()
            if values[0]:
                delays.append(max(0,epoch_seconds(values[0])+config['stable_seconds']-self.clock().timestamp()))
            if config['live_discovery']:
                due=c.execute('SELECT min(due) FROM media_notifications WHERE done_at IS NULL').fetchone()[0]
                if due:
                    delays.append(max(0,epoch_seconds(due)-self.clock().timestamp()))
        return max(.1,min(delays))

    def loop(self):
        while not self.stopping.is_set():
            self.wake.clear()
            try:
                self.tick()
                delay=self.next_delay()
            except Exception:
                if self.stopping.is_set():
                    break
                config=self.configuration()
                self.update_runtime(status='error',error='discovery_internal_error',pending=None,
                                    next_scan=self.later(config['scan_minutes']*60) if config['periodic_enabled'] else None)
                delay=5.
            self.wake.wait(delay)

    def status(self):
        with self.db.transaction() as c:
            runtime=setting(c,'scheduler')
            mode=setting(c,'preferences')['mode']
            valid=policy_valid(c)
            pending=c.execute('SELECT count(*) FROM discovery_files WHERE pending_signature IS NOT NULL').fetchone()[0]
            notifications=c.execute('SELECT count(*) FROM media_notifications WHERE done_at IS NULL').fetchone()[0]
            active=c.execute("SELECT count(*) FROM jobs WHERE state IN ('preparing','processing')").fetchone()[0]
            waiting=c.execute("SELECT count(*) FROM jobs WHERE state IN ('queued','paused','interrupted','awaiting-authorization','blocked-budget','blocked-prerequisites')").fetchone()[0]
        return {'scheduler':runtime,'watcher':self.watcher.status,'settings':self.configuration(),
                'mode':mode,'automatic_policy_valid':valid,'queue_active':active,'queue_waiting':waiting,
                'stabilizing_files':pending,'pending_notifications':notifications,
                'metrics':{**self.buffer.stats(),**self.discovery.metrics}}

    def scope_file_ids(self,request):
        with self.db.transaction() as c:
            rows=scope_items(c,request['kind'],request['work_ids'],request['item_ids'],request['season'])
            return {r[0] for item in rows for r in c.execute('SELECT file_id FROM media_links WHERE item_id=?',(item['id'],))}

    def preview(self,request):
        with self.lock:
            self.discovery.reconcile(self.scope_file_ids(request),origin='manual')
            return self.admission.estimate(request)

    def admit(self,request,actor):
        with self.lock:
            with self.db.transaction() as c:
                old=self.admission.existing(c,'manual:'+request['request_id'],fingerprint(request))
            if old is not None:
                return old
            self.discovery.reconcile(self.scope_file_ids(request),origin='manual',force=True)
            result=self.admission.manual(request,actor)
        self.manager.wake.set()
        self.wake.set()
        return result

    def selection_media(self,file_id):
        from .catalog_admission import file_row
        from .media_client import map_path
        with self.db.transaction() as c:
            row=file_row(c,file_id)
            if not row['available'] or not row['work_available'] or not row['enabled']:
                fail('not_found')
            media=map_path(row['path'],decode(row['mappings']),self.service.config.input_roots)
            options=self.catalog.discovery_options(c)
        return media,options

    def select(self,file_id,language,name,digest):
        with self.lock:
            media,options=self.selection_media(file_id)
            if name is not None:
                _,_,candidates=self.catalog.inspect_local(file_id,media,directory_entries(media.parent),options,include_all_streams=name.startswith('embedded:'))
                if language in ('ar','en'):
                    embedded=next((r for r in candidates if r.get('extractable') and r['name']==name and r['digest']==digest and r['language']==language),None)
                    if embedded:
                        from .files import checked_path
                        from script_engine.subtitles import read_srt
                        from script_engine.alignment import analyze,PairEvidence
                        reference=next((r for r in candidates if r.get('selected') and not r['enhanced'] and r['language']!=language),None)
                        def compatible(parsed):
                            if reference:
                                other=read_srt(checked_path(media.parent/reference['name'],self.service.config.input_roots))
                                analyze(parsed if language=='ar' else other,other if language=='ar' else parsed,PairEvidence(True))
                        target,parsed,_=self.catalog.embedded.extract(media,embedded,accept=compatible)
                        name,digest=target.name,parsed.sha256
                        _,_,candidates=self.catalog.inspect_local(file_id,media,directory_entries(media.parent),options)
                matches=[r for r in candidates if r['name']==name and r['digest']==digest and r['valid'] and not r['forced']
                         and (r['language']=='ar' if language=='enhanced' else not r['enhanced'] and r['language']==language)]
                if len(matches)!=1:
                    fail('invalid_subtitle_selection')
                if language=='enhanced' and not matches[0]['enhanced']:
                    from .media_subtitles import enhanced_timing
                    from .files import checked_path
                    from script_engine.subtitles import read_srt
                    parsed={r['name']:read_srt(checked_path(media.parent/r['name'],self.service.config.input_roots)) for r in candidates if r['valid'] and not r['enhanced'] and not r['forced'] and r['language'] in ('ar','en')}
                    enhanced_timing(parsed[name],candidates,parsed,exclude=name)
            with self.db.transaction(True) as c:
                if name is None:
                    c.execute('DELETE FROM subtitle_choices WHERE file_id=? AND language=?',(file_id,language))
                else:
                    c.execute('INSERT INTO subtitle_choices VALUES (?,?,?,?) ON CONFLICT(file_id,language) DO UPDATE SET name=excluded.name,digest=excluded.digest',(file_id,language,name,digest))
                    if language=='enhanced':
                        c.execute('INSERT INTO subtitle_adoptions VALUES (?,?,?) ON CONFLICT(file_id,digest) DO UPDATE SET name=excluded.name',(file_id,name,digest))
            self.discovery.reconcile([file_id],origin='selection',force=True)
            with self.db.transaction() as c:
                row=c.execute('SELECT state,pair,subtitles FROM media_files WHERE id=?',(file_id,)).fetchone()
                return {'file_id':file_id,'state':row['state'],'pair':decode(row['pair']),'subtitles':decode(row['subtitles'])}

    def upload(self,file_id,language,filename,data):
        from .media_subtitles import associated_sidecars,enhanced_timing
        from .files import checked_path
        from script_engine.subtitles import parse_srt,validate_language,read_srt
        from script_engine.alignment import analyze,PairEvidence
        from script_engine.storage import output_name,_publish_no_replace
        import os,re,tempfile
        if not re.fullmatch(r'[^<>:"/\\|?*\x00-\x1f]{1,240}\.srt',filename,re.I):
            fail('invalid_subtitle')
        parsed=parse_srt(data)
        validate_language(parsed,'ar' if language=='enhanced' else language)
        with self.lock:
            media,options=self.selection_media(file_id)
            directory=checked_path(media.parent,self.service.config.output_roots,directory=True)
            entries=directory_entries(directory)
            if associated_sidecars(media,entries)[1]:
                fail('invalid_subtitle_selection')
            _,_,candidates=self.catalog.inspect_local(file_id,media,entries,options)
            if language=='enhanced':
                references={r['name']:read_srt(checked_path(directory/r['name'],self.service.config.input_roots)) for r in candidates if r['valid'] and not r['enhanced'] and not r['forced'] and r['language'] in ('ar','en')}
                enhanced_timing(parsed,candidates,references)
            else:
                other=next((r for r in candidates if r.get('selected') and not r['enhanced'] and r['language']!=language),None)
                if other:
                    reference=read_srt(checked_path(directory/other['name'],self.service.config.input_roots))
                    analyze(parsed if language=='ar' else reference,reference if language=='ar' else parsed,PairEvidence(True))
            temp=None
            published=None
            try:
                with tempfile.NamedTemporaryFile(dir=directory,prefix='.script-output-',delete=False) as f:
                    temp=Path(f.name);f.write(data);f.flush();os.fsync(f.fileno())
                for version in range(1,10001):
                    if language=='enhanced':
                        name=output_name(media.with_suffix('.ar.srt'),options[0],version)
                    else:
                        name=f"{media.stem}.{language}.custom"+('' if version==1 else f'.{version}')+'.srt'
                    if len(name.encode('utf8'))>255:
                        fail('invalid_subtitle_selection')
                    target=directory/name
                    matched,ambiguous=associated_sidecars(media,[*entries,target])
                    if ambiguous or target not in matched:
                        fail('invalid_subtitle_selection')
                    try:
                        identity=temp.stat()
                        _publish_no_replace(temp,target)
                        published=(target,identity.st_dev,identity.st_ino)
                        break
                    except FileExistsError:
                        continue
                else:
                    fail('output')
            finally:
                if temp:
                    temp.unlink(missing_ok=True)
            try:
                result=self.select(file_id,language,name,parsed.sha256)
                if not any(r['name']==name and r.get('manual_selected') and r['valid'] for r in result['subtitles']):
                    fail('invalid_subtitle_selection')
                return result
            except Exception:
                # Undo only the file just created, never a concurrent replacement.
                if published:
                    target,device,inode=published
                    try:
                        info=target.lstat()
                        if (info.st_dev,info.st_ino)==(device,inode):
                            target.unlink()
                    except FileNotFoundError:
                        pass
                with self.db.transaction(True) as c:
                    c.execute('DELETE FROM subtitle_choices WHERE file_id=? AND language=?',(file_id,language))
                    previous=options[2].get(file_id,{}).get(language)
                    if previous:
                        c.execute('INSERT INTO subtitle_choices VALUES (?,?,?,?)',(file_id,language,previous['name'],previous['digest']))
                    if language=='enhanced':
                        c.execute('DELETE FROM subtitle_adoptions WHERE file_id=? AND digest=?',(file_id,parsed.sha256))
                        for adoption in options[4].get(file_id,[]):
                            if adoption['digest']==parsed.sha256:
                                c.execute('INSERT INTO subtitle_adoptions VALUES (?,?,?)',(file_id,adoption['name'],adoption['digest']))
                self.discovery.reconcile([file_id],origin='selection',force=True)
                raise

    def history(self,offset,limit,admissions=False):
        with self.db.transaction() as c:
            if admissions:
                return [{'id':r['id'],'timestamp':r['timestamp'],'result':decode(r['result'])} for r in c.execute('SELECT id,timestamp,result FROM admissions ORDER BY timestamp DESC,id LIMIT ? OFFSET ?',(limit,offset))]
            return [dict(r)|{'details':decode(r['details']) if r['details'] else None} for r in c.execute('SELECT * FROM automation_events ORDER BY id DESC LIMIT ? OFFSET ?',(limit,offset))]
