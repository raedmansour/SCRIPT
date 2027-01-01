"""Bounded durable worker, job transitions and startup reconciliation."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime,timedelta,timezone
from pathlib import Path
from threading import Event, Thread
from uuid import uuid4
import os

from script_engine import SubtitleEngine, ProviderRegistry, Selection, Cancellation, EngineError, ErrorCode
from script_engine.contracts import Job, Scope, ScopeKind, Authorization, ProcessingMode, Trigger, EngineOptions, TimingStrategy
from script_engine.alignment import PairEvidence
from .db import decode, encode, now, setting
from .files import verify_pair, JournaledOutput, recover_receipt, publication_unresolved, catalog_source_issue
from .ledger import budget, pricing
from .service import fail, provider_config, transition, record_authorization
from .automation_policy import policy_valid, current_price
from .monitoring import file_monitored
from script_engine.pipeline import prompt_version


ACTIVE = ('preparing','processing')
RECOVERABLE = ('paused','interrupted','failed','blocked-budget','blocked-prerequisites','awaiting-authorization')


class ProcessLock:
    """OS-owned exclusive lock; release occurs even on an abrupt process exit."""
    def __init__(self, directory):
        self.path = Path(directory) / 'worker.lock'
        self.file = None

    def acquire(self):
        if self.path.is_symlink():
            raise RuntimeError('Unsafe worker lock')
        self.file = self.path.open('a+b')
        try:
            self.file.seek(0,os.SEEK_END)
            if not self.file.tell():
                self.file.write(b'0')
                self.file.flush()
            self.file.seek(0)
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.file.close()
            self.file = None
            raise RuntimeError('Another backend owns this data directory') from None

    def release(self):
        if self.file:
            self.file.close()
            self.file = None


class JobManager:
    def __init__(self, service):
        self.service = service
        self.db = service.db
        self.lock = ProcessLock(self.db.directory)
        self.owner = uuid4().hex
        self.reset_workers()

    def reset_workers(self):
        self.paused = Event()
        self.stop = Event()
        self.wake = Event()
        self.pool = None
        self.thread = None

    def start(self, *, background=True, acquire=True):
        if acquire:
            self.lock.acquire()
        try:
            self.service.initialize()
            self.reconcile()
            if background:
                self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix='script-job')
                self.thread = Thread(target=self.loop, name='script-queue', daemon=True)
                self.thread.start()
        except BaseException:
            if acquire:
                self.lock.release()
            raise

    def close(self, *, release=True):
        self.stop.set()
        self.wake.set()
        if self.thread:
            self.thread.join()
        if self.pool:
            self.pool.shutdown(wait=True)
        if release:
            self.lock.release()

    def reconcile(self):
        with self.db.transaction(True) as connection:
            self.service.ledger.recover(connection)
            for row in connection.execute("SELECT * FROM jobs WHERE state IN ('preparing','processing','queued')").fetchall():
                automatic = decode(row['authorization'])['mode']=='automatic'
                if row['state']=='queued':
                    if self.legacy_incompatible(connection,row):
                        transition(connection,row['id'],'blocked-prerequisites','legacy_pipeline_retired')
                    elif automatic:
                        transition(connection,row['id'],'awaiting-authorization','restart_authorization')
                    continue
                intent = decode(row['intent']) if row['intent'] else None
                receipt = recover_receipt(self.service.config,intent)
                if receipt:
                    transition(connection,row['id'],'completed',receipt=receipt)
                elif publication_unresolved(intent):
                    transition(connection,row['id'],'blocked-prerequisites','publication_unverified')
                else:
                    command = row['command']
                    state = 'cancelled' if command=='cancel' else ('awaiting-authorization' if automatic else 'interrupted')
                    transition(connection,row['id'],state,'interrupted')
            for row in connection.execute("SELECT * FROM jobs WHERE state IN ('paused','interrupted','awaiting-authorization','blocked-budget','blocked-prerequisites')").fetchall():
                if row['error'] not in ('publication_unverified','legacy_pipeline_retired') and self.legacy_incompatible(connection,row):
                    transition(connection,row['id'],'blocked-prerequisites','legacy_pipeline_retired')

    @staticmethod
    def legacy_incompatible(connection,row):
        snap=decode(row['snapshot'])
        return snap['options'].get('review',False) or (snap.get('prompt_version')!=prompt_version(snap['options']['timing']) and connection.execute('SELECT 1 FROM usage WHERE job_id=?',(row['id'],)).fetchone() is not None)

    def claim(self):
        with self.db.transaction(True) as connection:
            maximum = setting(connection,'preferences')['concurrency']
            active=connection.execute("SELECT json_extract(snapshot,'$.provider.id') AS provider_id,count(*) AS count FROM jobs WHERE state IN ('preparing','processing') GROUP BY provider_id").fetchall()
            running={r['provider_id']:r['count'] for r in active}
            if sum(running.values()) >= maximum or self.stop.is_set() or self.paused.is_set():
                return None
            limits=setting(connection,'automation')['provider_limits']
            blocked=[provider for provider,count in running.items() if count>=limits.get(provider,maximum)]
            clause="SELECT * FROM jobs WHERE state='queued' AND (retry_at IS NULL OR retry_at<=?) AND NOT EXISTS (SELECT 1 FROM provider_cooldowns pc WHERE pc.provider_id=json_extract(jobs.snapshot,'$.provider.id') AND pc.until_at>?)"
            args=[now(),now()]
            if blocked:
                clause+=" AND json_extract(snapshot,'$.provider.id') NOT IN ("+','.join('?' for _ in blocked)+')'
                args.extend(blocked)
            rows=connection.execute(clause+' ORDER BY priority DESC,created,id LIMIT 100',args).fetchall()
            for row in rows:
                auth=decode(row['authorization'])
                snap=decode(row['snapshot'])
                if self.legacy_incompatible(connection,row):
                    transition(connection,row['id'],'blocked-prerequisites','legacy_pipeline_retired')
                    continue
                if auth['mode']=='automatic' and snap['pair'].get('catalog_file_id') and not file_monitored(connection,snap['pair']['catalog_file_id']):
                    transition(connection,row['id'],'awaiting-authorization','unmonitored')
                    continue
                if auth['mode']=='automatic' and snap['pair'].get('catalog_file_id'):
                    observed=connection.execute('SELECT state FROM media_files WHERE id=?',(snap['pair']['catalog_file_id'],)).fetchone()
                    if not observed or observed['state']!='ready':
                        transition(connection,row['id'],'awaiting-authorization','source_changed')
                        continue
                if auth['mode']=='automatic' and not policy_valid(connection,auth):
                    transition(connection,row['id'],'awaiting-authorization','automatic_policy_changed')
                    continue
                version=prompt_version(snap['options']['timing'])
                if snap.get('prompt_version')!=version:
                    snap['prompt_version']=version
                    connection.execute('UPDATE jobs SET snapshot=? WHERE id=?',(encode(snap),row['id']))
                provider=snap['provider']['id']
                if running.get(provider,0)>=limits.get(provider,maximum):
                    continue
                cooldown=connection.execute('SELECT until_at FROM provider_cooldowns WHERE provider_id=?',(provider,)).fetchone()
                if cooldown and cooldown[0]>now():
                    continue
                transition(connection,row['id'],'preparing',owner=self.owner)
                return row['id']
        return None

    def loop(self):
        while not self.stop.is_set():
            while not self.stop.is_set():
                try:
                    job = self.claim()
                except Exception:
                    break  # A bounded SQLite contention failure is retried on next tick.
                if not job:
                    break
                self.pool.submit(self.run,job)
            self.wake.wait(1.0)
            self.wake.clear()

    def run(self, id):
        cancellation = Cancellation()
        with self.db.transaction() as connection:
            row = connection.execute('SELECT * FROM jobs WHERE id=? AND owner=? AND state=?',(id,self.owner,'preparing')).fetchone()
        if not row:
            return
        snapshot, auth = decode(row['snapshot']), decode(row['authorization'])
        try:
            if not self.service.config.inference_enabled:
                fail('missing_prerequisites')
            if snapshot['pair'].get('catalog_file_id'):
                from .media_client import map_path
                with self.db.transaction() as connection:
                    catalog=connection.execute('SELECT f.path,f.pair,f.state,f.available,w.available AS work_available,i.enabled,i.status,i.mappings FROM media_files f JOIN media_works w ON w.id=f.work_id JOIN integrations i ON i.kind=w.service WHERE f.id=?',(snapshot['pair']['catalog_file_id'],)).fetchone()
                if auth['mode']=='automatic':
                    with self.db.transaction() as connection:
                        if not file_monitored(connection,snapshot['pair']['catalog_file_id']) or not policy_valid(connection,auth):
                            fail('unmonitored')
                if not catalog or not catalog['available'] or not catalog['work_available'] or not catalog['enabled'] or catalog['status'] not in ('synchronized','synchronizing') or str(map_path(catalog['path'],decode(catalog['mappings']),self.service.config.input_roots))!=snapshot['pair']['media_path']:
                    fail('missing_prerequisites')
                from .catalog import Catalog
                from .discovery import directory_entries
                from .files import media_signature
                inspection=Catalog(self.service)
                media=Path(snapshot['pair']['media_path'])
                signature=media_signature(media)
                with self.db.transaction() as connection:
                    options=inspection.discovery_options(connection)
                state,current,_=inspection.inspect_local(snapshot['pair']['catalog_file_id'],media,directory_entries(media.parent),options,offer_embedded=False)
                if media_signature(media)!=signature or auth['mode']=='automatic' and state!='ready':
                    fail('source_changed')
                issue=catalog_source_issue({'available':True,'pair':encode(current),'state':state},snapshot['pair'])
                if issue:
                    fail(issue)
            a,e,out = verify_pair(self.service.config,snapshot['pair'])
            provider = provider_config(snapshot['provider'])
            if provider.credential_ref and not self.service.vault.resolve(provider.credential_ref):
                fail('missing_prerequisites')
            registry = ProviderRegistry([provider],self.service.vault,self.service.transport_factory(provider))
            scope_data = snapshot['scope']
            scope = Scope(ScopeKind(scope_data['kind']),scope_data['reference'],tuple(scope_data['pair_ids']))
            authorization = Authorization(id,scope,provider.id,provider.model,mode=ProcessingMode(auth['mode']),
                trigger=Trigger(auth['trigger']),approved=auth['approved'],allow_paid=auth['allow_paid'],
                automatic_enabled=auth['mode']=='automatic',newly_eligible=(row['pair_id'],) if auth['mode']=='automatic' else (),
                allow_reprocess=auth['allow_reprocess'],acknowledge_unmatched=auth['acknowledge_unmatched'],
                allow_uncertain_retries=auth['allow_uncertain_retries'])
            opts = snapshot['options']
            options = EngineOptions(**{**opts,'timing':TimingStrategy(opts['timing'])})
            job = Job(id,row['pair_id'],scope,a,e,Selection(provider.id,provider.model),authorization,PairEvidence(True),
                      options,budget(snapshot['budget']),pricing(snapshot['pricing']),snapshot['reprocess'],
                      (snapshot['pair']['arabic_hash'],snapshot['pair']['english_hash']))
            output = JournaledOutput(self.service,id,snapshot['pair'])
            engine = SubtitleEngine(registry,output,cache=self.service.ledger,ledger=self.service.ledger)

            def report(progress=None):
                with self.db.transaction(True) as connection:
                    current = connection.execute('SELECT command,owner,state FROM jobs WHERE id=?',(id,)).fetchone()
                    if self.stop.is_set() or current['command'] or current['owner']!=self.owner:
                        cancellation.cancel()
                    if current['state']=='preparing':
                        transition(connection,id,'processing',command=current['command'],owner=self.owner)
                    if progress:
                        connection.execute('UPDATE jobs SET progress=?,updated=? WHERE id=?',(encode(asdict(progress)),now(),id))

            report()
            result = engine.process(job,cancellation,report)
            with self.db.transaction(True) as connection:
                receipt = asdict(result.receipt)
                receipt['quality_verified'] = result.quality_verified
                receipt['warning_count'] = len(result.warnings)
                receipt['discrepancy_count'] = len(result.discrepancies)
                receipt['cached_batches'] = result.cached_batches
                transition(connection,id,'completed',receipt=receipt)
        except Exception as exc:
            code = str(exc.code) if isinstance(exc,EngineError) else 'internal_error'
            with self.db.transaction(True) as connection:
                self.service.ledger.recover(connection,id)
                current = connection.execute('SELECT * FROM jobs WHERE id=?',(id,)).fetchone()
                intent = decode(current['intent']) if current['intent'] else None
                receipt = recover_receipt(self.service.config,intent)
                if receipt:
                    transition(connection,id,'completed',receipt=receipt)
                elif publication_unresolved(intent):
                    transition(connection,id,'blocked-prerequisites','publication_unverified')
                else:
                    command = current['command']
                    if command=='cancel':
                        state='cancelled'
                    elif command=='hold' or auth['mode']=='automatic' and not policy_valid(connection,auth):
                        state='awaiting-authorization'
                    elif command=='pause' or self.stop.is_set():
                        state='paused' if command=='pause' else 'interrupted'
                    elif code=='unmonitored' or (auth['mode']=='automatic' and snapshot['pair'].get('catalog_file_id') and not file_monitored(connection,snapshot['pair']['catalog_file_id']) and not connection.execute('SELECT 1 FROM usage WHERE job_id=? AND record IS NOT NULL',(id,)).fetchone()):
                        state='awaiting-authorization'
                    elif code in ('budget','request_limit','missing_model_pricing','pricing_currency_mismatch','unknown_spending'):
                        state='blocked-budget'
                    elif code in ('configuration','missing_prerequisites','authentication','incompatible_subtitles','invalid_subtitle','source_discrepancy','source_changed','source_file_inaccessible','media_unavailable','unsafe_media_path','path_mapping_required','media-unavailable','path-mapping-required','trusted-library-root-required','unsafe-media-path','arabic-missing','english-missing','both-missing','ambiguous','selection-invalid','embedded-selection-required','unsupported-format','incompatible','stabilizing'):
                        state='blocked-prerequisites'
                    else:
                        state='failed'
                    if state=='failed' and self.retry_later(connection,current,exc,code,snapshot):
                        pass
                    else:
                        transition(connection,id,state,code)
        finally:
            self.wake.set()

    def retry_later(self,connection,row,exc,code,snapshot):
        if not isinstance(exc,EngineError) or not exc.retryable or code not in ('rate_limit','unavailable','connection','timeout'):
            return False
        settings=snapshot.get('recovery') or setting(connection,'automation')
        count=row['retry_count']
        if count>=settings['max_retries'] or snapshot['provider']['metered'] and connection.execute('SELECT 1 FROM usage WHERE job_id=? AND (uncertain=1 OR record IS NULL)',(row['id'],)).fetchone():
            return False
        delay=max(min(settings['retry_minutes']*60*2**count,525600*60),exc.retry_after or 0)
        if delay>525600*60:
            return False
        due=(datetime.now(timezone.utc)+timedelta(seconds=delay)).isoformat()
        transition(connection,row['id'],'queued',code)
        connection.execute('UPDATE jobs SET retry_at=?,retry_count=? WHERE id=?',(due,count+1,row['id']))
        return True

    def list(self, offset=0, limit=50, history=False, queue=False):
        with self.db.transaction() as connection:
            clause = "WHERE state IN ('completed','failed','cancelled') AND history_hidden=0" if history else "WHERE state NOT IN ('completed','cancelled')" if queue else ''
            rows = connection.execute('SELECT jobs.*, (SELECT count(*) FROM usage WHERE job_id=jobs.id AND record IS NOT NULL) AS settled_requests, (SELECT count(*) FROM usage WHERE job_id=jobs.id AND json_extract(record,\'$.retry\')=1) AS request_retries FROM jobs '+clause+' ORDER BY created DESC,id LIMIT ? OFFSET ?',(limit,offset)).fetchall()
            return [self.public(row,connection) for row in rows]

    def get(self,id):
        with self.db.transaction() as connection:
            row = connection.execute("SELECT jobs.*, (SELECT count(*) FROM usage WHERE job_id=jobs.id AND record IS NOT NULL) AS settled_requests, (SELECT count(*) FROM usage WHERE job_id=jobs.id AND json_extract(record,'$.retry')=1) AS request_retries FROM jobs WHERE id=?",(id,)).fetchone()
            if not row:
                fail('not_found')
            result = self.public(row,connection)
            result['events'] = [dict(event) for event in connection.execute('SELECT state,code,timestamp FROM job_events WHERE job_id=? ORDER BY id DESC LIMIT 100',(id,))]
            result['authorizations'] = [{k:v for k,v in decode(event['evidence']).items() if k!='actor'} for event in connection.execute('SELECT evidence FROM authorizations WHERE job_id=? ORDER BY id DESC LIMIT 100',(id,))]
            return result

    def clear_history(self):
        with self.db.transaction(True) as connection:
            connection.execute("UPDATE jobs SET history_hidden=1 WHERE state IN ('completed','failed','cancelled')")

    @staticmethod
    def public(row,connection=None):
        snap, auth = decode(row['snapshot']),decode(row['authorization'])
        receipt = decode(row['receipt']) if row['receipt'] else None
        if receipt:
            receipt['path'] = Path(receipt['path']).name
            receipt['quality_verified'] = False
        evidence = {k:v for k,v in auth.items() if k!='actor'}
        progress=decode(row['progress']) if row['progress'] else None
        if progress and row['state'] in ('completed','failed','cancelled'):
            progress={**progress,'stage':row['state']}
        if progress and 'settled_requests' in row.keys():
            progress={**progress,'requests':max(progress['requests'],row['settled_requests']), 'request_retries':row['request_retries']}
        media={'filename':Path(snap['pair'].get('media_path') or snap['pair']['arabic']).name,'file_id':snap['pair'].get('catalog_file_id'),'kind':snap['pair'].get('media_kind')}
        if connection is not None and media['file_id']:
            work=connection.execute('SELECT w.id,w.metadata FROM media_files f JOIN media_works w ON w.id=f.work_id WHERE f.id=?',(media['file_id'],)).fetchone()
            if work:
                meta=decode(work['metadata']);media.update(title=meta.get('title'),work_id=work['id'],poster_id=work['id'] if meta.get('poster_available') else None)
                items=connection.execute("SELECT i.season,i.metadata FROM media_links l JOIN media_items i ON i.id=l.item_id WHERE l.file_id=? ORDER BY i.season,json_extract(i.metadata,'$.episodeNumber')",(media['file_id'],)).fetchall()
                codes=[];titles=[]
                for item in items:
                    meta=decode(item['metadata']);number=meta.get('episodeNumber')
                    if item['season'] is not None and isinstance(number,int):
                        codes.append(f"S{item['season']:02d}E{number:02d}")
                        if meta.get('title'):titles.append(meta['title'])
                media.update(episode=' / '.join(codes) or None,episode_title=' / '.join(titles) or None)
        error=row['error']
        if connection is not None and media['file_id'] and row['state']=='blocked-prerequisites' and error in ('incompatible_subtitles','source_changed','source_file_inaccessible','missing_prerequisites'):
            current=connection.execute('SELECT pair,state,available FROM media_files WHERE id=?',(media['file_id'],)).fetchone()
            issue=catalog_source_issue(current,snap['pair'])
            if issue=='source_changed' and connection.execute('SELECT 1 FROM usage WHERE job_id=?',(row['id'],)).fetchone():
                issue='source_changed_requires_cancel'
            error=issue or error
        return {k:row[k] for k in ('id','pair_id','state','created','updated','command','priority','retry_at','retry_count')} | {'error':error,
            'provider_id':snap['provider']['id'],'provider_kind':snap['provider']['kind'],'model':snap['provider']['model'],'scope':snap['scope'],
            'media':media,
            'authorization':evidence,'budget':snap['budget'],'options':snap['options'],
            'progress':progress,'receipt':receipt}

    def action(self,id,action,*,actor,approved=False,allow_uncertain=False,refresh_budget=False,refresh_pricing=False,max_requests=None):
        with self.db.transaction(True) as connection:
            row = connection.execute('SELECT * FROM jobs WHERE id=?',(id,)).fetchone()
            if not row:
                fail('not_found')
            state = row['state']
            if action in ('pause','cancel'):
                if state in ACTIVE:
                    command = 'cancel' if row['command']=='cancel' else action
                    connection.execute('UPDATE jobs SET command=?,updated=? WHERE id=?',(command,now(),id))
                elif state=='queued' or action=='cancel' and state in RECOVERABLE:
                    transition(connection,id,'paused' if action=='pause' else 'cancelled')
                else:
                    fail('invalid_transition')
            elif action in ('resume','retry'):
                if not approved or state not in (*RECOVERABLE,'cancelled') or not self.service.config.inference_enabled:
                    fail(ErrorCode.UNAUTHORIZED)
                if action=='resume' and state not in ('paused','interrupted','awaiting-authorization'):
                    fail('invalid_transition')
                if publication_unresolved(decode(row['intent']) if row['intent'] else None):
                    fail('publication_unverified')
                if connection.execute("SELECT 1 FROM jobs WHERE identity=? AND id<>? AND state NOT IN ('cancelled','failed','completed')",(row['identity'],id)).fetchone():
                    fail(ErrorCode.DUPLICATE)
                if row['output_key'] and connection.execute("SELECT 1 FROM jobs WHERE output_key=? AND id<>? AND state NOT IN ('cancelled','failed','completed')",(row['output_key'],id)).fetchone():
                    fail(ErrorCode.DUPLICATE)
                if self.legacy_incompatible(connection,row):
                    fail('legacy_pipeline_retired')
                auth = decode(row['authorization'])
                snap = decode(row['snapshot'])
                if snap['pair'].get('catalog_file_id'):
                    if connection.execute("SELECT 1 FROM jobs WHERE id<>? AND json_extract(snapshot,'$.pair.catalog_file_id')=? AND state NOT IN ('cancelled','failed','completed')",(id,snap['pair']['catalog_file_id'])).fetchone():
                        fail(ErrorCode.DUPLICATE)
                    current=connection.execute('SELECT pair,state,available FROM media_files WHERE id=?',(snap['pair']['catalog_file_id'],)).fetchone()
                    issue=catalog_source_issue(current,snap['pair'])
                    if issue=='source_changed' and connection.execute('SELECT 1 FROM usage WHERE job_id=?',(id,)).fetchone():
                        fail('source_changed_requires_cancel')
                    if issue:
                        fail(issue)
                    verify_pair(self.service.config,snap['pair'])
                from .ledger import require_billing_continuity
                require_billing_continuity(connection,snap['provider']['metered'])
                uncertain = connection.execute('SELECT 1 FROM usage WHERE job_id=? AND (uncertain=1 OR record IS NULL)',(id,)).fetchone()
                if uncertain and snap['provider']['metered'] and not allow_uncertain:
                    fail('uncertain_charge_authorization')
                # Explicit owner retry/resume authorizes the original snapshot.
                auth.update(actor=actor,authorized_at=now(),mode='manual',trigger='manual',allow_uncertain_retries=allow_uncertain)
                if refresh_budget:
                    snap['budget']=setting(connection,'budget')
                if refresh_pricing:
                    snap['pricing']=current_price(connection,snap['provider']['id'],snap['provider']['model'])
                if max_requests is not None:
                    if not 1<=max_requests<=5000:
                        fail()
                    snap['options']['max_requests']=max_requests
                settings=setting(connection,'automation')
                snap['recovery']={key:settings[key] for key in ('retry_minutes','max_retries')}
                connection.execute('UPDATE jobs SET authorization=?,snapshot=? WHERE id=?',(encode(auth),encode(snap),id))
                connection.execute('UPDATE jobs SET retry_count=0,history_hidden=0 WHERE id=?',(id,))
                record_authorization(connection,id,auth,snap)
                transition(connection,id,'queued')
            else:
                fail('invalid_transition')
        self.wake.set()
        return self.get(id)

    def prioritize(self,id,priority):
        with self.db.transaction(True) as connection:
            row=connection.execute('SELECT state FROM jobs WHERE id=?',(id,)).fetchone()
            if not row:
                fail('not_found')
            if row['state']!='queued':
                fail('invalid_transition')
            connection.execute('UPDATE jobs SET priority=?,updated=? WHERE id=?',(int(priority),now(),id))
        self.wake.set()
        return self.get(id)

    def cache_cleanup(self):
        with self.db.transaction(True) as connection:
            if connection.execute("SELECT 1 FROM jobs WHERE state NOT IN ('completed','cancelled')").fetchone():
                fail('cache_in_use')
            count = connection.execute('DELETE FROM batches').rowcount
            return {'removed':count}
