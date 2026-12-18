"""Bounded durable worker, job transitions and startup reconciliation."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path
from threading import Event, Thread
from uuid import uuid4
import os

from script_engine import SubtitleEngine, ProviderRegistry, Selection, Cancellation, EngineError, ErrorCode
from script_engine.contracts import Job, Scope, ScopeKind, Authorization, ProcessingMode, Trigger, EngineOptions, TimingStrategy
from script_engine.alignment import PairEvidence
from .db import decode, encode, now, setting
from .files import verify_pair, JournaledOutput, recover_receipt, publication_unresolved
from .ledger import budget, pricing
from .service import fail, provider_config, transition, record_authorization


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
        self.stop = Event()
        self.wake = Event()
        self.pool = None
        self.thread = None

    def start(self, *, background=True):
        self.lock.acquire()
        try:
            self.service.initialize()
            self.reconcile()
            if background:
                self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix='script-job')
                self.thread = Thread(target=self.loop, name='script-queue', daemon=True)
                self.thread.start()
        except BaseException:
            self.lock.release()
            raise

    def close(self):
        self.stop.set()
        self.wake.set()
        if self.thread:
            self.thread.join()
        if self.pool:
            self.pool.shutdown(wait=True)
        self.lock.release()

    def reconcile(self):
        with self.db.transaction(True) as connection:
            self.service.ledger.recover(connection)
            for row in connection.execute("SELECT * FROM jobs WHERE state IN ('preparing','processing','queued')").fetchall():
                automatic = decode(row['authorization'])['mode']=='automatic'
                if row['state']=='queued':
                    if automatic:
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

    def claim(self):
        with self.db.transaction(True) as connection:
            maximum = setting(connection,'preferences')['concurrency']
            running = connection.execute("SELECT count(*) FROM jobs WHERE state IN ('preparing','processing')").fetchone()[0]
            if running >= maximum or self.stop.is_set():
                return None
            row = connection.execute("SELECT id FROM jobs WHERE state='queued' ORDER BY created,id LIMIT 1").fetchone()
            if row:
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
                current = connection.execute('SELECT command,intent FROM jobs WHERE id=?',(id,)).fetchone()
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
                    elif command=='pause' or self.stop.is_set():
                        state='paused' if command=='pause' else 'interrupted'
                    elif code in ('budget','request_limit'):
                        state='blocked-budget'
                    elif code in ('configuration','missing_prerequisites','authentication','incompatible_subtitles'):
                        state='blocked-prerequisites'
                    else:
                        state='failed'
                    transition(connection,id,state,code)
        finally:
            self.wake.set()

    def list(self, offset=0, limit=50, history=False):
        with self.db.transaction() as connection:
            clause = "WHERE state IN ('completed','failed','cancelled')" if history else ''
            rows = connection.execute('SELECT * FROM jobs '+clause+' ORDER BY created DESC,id LIMIT ? OFFSET ?',(limit,offset)).fetchall()
            return [self.public(row) for row in rows]

    def get(self,id):
        with self.db.transaction() as connection:
            row = connection.execute('SELECT * FROM jobs WHERE id=?',(id,)).fetchone()
            if not row:
                fail('not_found')
            result = self.public(row)
            result['events'] = [dict(event) for event in connection.execute('SELECT state,code,timestamp FROM job_events WHERE job_id=? ORDER BY id DESC LIMIT 100',(id,))]
            result['authorizations'] = [{k:v for k,v in decode(event['evidence']).items() if k!='actor'} for event in connection.execute('SELECT evidence FROM authorizations WHERE job_id=? ORDER BY id DESC LIMIT 100',(id,))]
            return result

    @staticmethod
    def public(row):
        snap, auth = decode(row['snapshot']),decode(row['authorization'])
        receipt = decode(row['receipt']) if row['receipt'] else None
        if receipt:
            receipt['path'] = Path(receipt['path']).name
            receipt['quality_verified'] = False
        evidence = {k:v for k,v in auth.items() if k!='actor'}
        return {k:row[k] for k in ('id','pair_id','state','error','created','updated','command')} | {
            'provider_id':snap['provider']['id'],'model':snap['provider']['model'],'scope':snap['scope'],
            'authorization':evidence,'budget':snap['budget'],'options':snap['options'],
            'progress':decode(row['progress']) if row['progress'] else None,'receipt':receipt}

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
                auth = decode(row['authorization'])
                snap = decode(row['snapshot'])
                uncertain = connection.execute('SELECT 1 FROM usage WHERE job_id=? AND (uncertain=1 OR record IS NULL)',(id,)).fetchone()
                if uncertain and snap['provider']['metered'] and not allow_uncertain:
                    fail('uncertain_charge_authorization')
                # Explicit owner retry/resume authorizes the original snapshot.
                auth.update(actor=actor,authorized_at=now(),mode='manual',trigger='manual',allow_uncertain_retries=allow_uncertain)
                if refresh_budget:
                    snap['budget']=setting(connection,'budget')
                if refresh_pricing:
                    price=connection.execute('SELECT value FROM pricing WHERE provider_id=? AND model=?',(snap['provider']['id'],snap['provider']['model'])).fetchone()
                    snap['pricing']=decode(price[0]) if price else None
                if max_requests is not None:
                    if not 1<=max_requests<=5000:
                        fail()
                    snap['options']['max_requests']=max_requests
                connection.execute('UPDATE jobs SET authorization=?,snapshot=? WHERE id=?',(encode(auth),encode(snap),id))
                record_authorization(connection,id,auth,snap)
                transition(connection,id,'queued')
            else:
                fail('invalid_transition')
        self.wake.set()
        return self.get(id)

    def cache_cleanup(self):
        with self.db.transaction(True) as connection:
            if connection.execute("SELECT 1 FROM jobs WHERE state NOT IN ('completed','cancelled')").fetchone():
                fail('cache_in_use')
            count = connection.execute('DELETE FROM batches').rowcount
            return {'removed':count}
