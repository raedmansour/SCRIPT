"""Configuration, provider, trusted scope and authorization services."""
from dataclasses import asdict, replace
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
import os
import re

from script_engine import ProviderConfig, ProviderKind, ProviderRegistry, Selection, EngineError, ErrorCode
from script_engine.contracts import EngineOptions, ScopeKind, TimingStrategy
from script_engine.storage import fingerprint, output_name
from script_engine.subtitles import read_srt
from script_engine.alignment import analyze, PairEvidence
from script_engine.pipeline import prepare, batches, estimate_input
from script_engine.accounting import Tokens
from .db import Database, decode, encode, now, setting, save_setting
from .files import checked_path, file_hash, verify_pair, publication_unresolved
from .ledger import DurableLedger, budget, pricing
from .security import Vault, Sessions, validate_endpoint, guarded_transport


def fail(code=ErrorCode.CONFIGURATION):
    raise EngineError(code, 'Request could not be accepted.')


def provider_config(data):
    return ProviderConfig(**{**data, 'kind': ProviderKind(data['kind']), 'accepted_resolved_models': tuple(data.get('accepted_resolved_models', []))})


def transition(connection, job_id, state, code=None, *, command=None, owner=None, receipt=None):
    stamp = now()
    connection.execute('UPDATE jobs SET state=?,error=?,command=?,owner=?,updated=?,receipt=coalesce(?,receipt) WHERE id=?',
                       (state, code, command, owner, stamp, encode(receipt) if receipt else None, job_id))
    connection.execute('INSERT INTO job_events(job_id,state,code,timestamp) VALUES (?,?,?,?)', (job_id, state, code, stamp))


def record_authorization(connection, job_id, auth, snapshot):
    evidence = {**auth,'budget':snapshot['budget'],'scope':snapshot['scope'],'pricing':snapshot['pricing'],'max_requests':snapshot['options']['max_requests']}
    connection.execute('INSERT INTO authorizations(job_id,evidence,timestamp) VALUES (?,?,?)',(job_id,encode(evidence),now()))


class Service:
    def __init__(self, config, *, transport_factory=None):
        self.config = config
        self.db = Database(config.directory)
        self.vault = Vault(self.db, config.encryption_key)
        self.sessions = Sessions(self.db, config.owner_token)
        self.ledger = DurableLedger(self.db, self.vault.cipher)
        self.transport_factory = transport_factory or (lambda provider: guarded_transport(provider, config.allowed_endpoints))

    def initialize(self):
        self.db.initialize()
        with self.db.transaction(True) as connection:
            row = connection.execute('SELECT verifier FROM vault_metadata WHERE id=1').fetchone()
            if row:
                try:
                    matches = self.vault.cipher.decrypt(row[0]) == b'SCRIPT vault v1'
                except Exception:
                    matches = False
                if not matches:
                    raise RuntimeError('Configured vault key does not match this data directory')
            else:
                connection.execute('INSERT INTO vault_metadata VALUES (1,?)',(self.vault.cipher.encrypt(b'SCRIPT vault v1'),))
            for job in connection.execute('SELECT id,snapshot FROM jobs WHERE output_key IS NULL').fetchall():
                snap=decode(job['snapshot'])
                path=Path(snap['pair']['output']) / output_name(Path(snap['pair']['arabic']),snap['options']['suffix'])
                connection.execute('UPDATE jobs SET output_key=? WHERE id=?',(fingerprint(os.path.normcase(str(path))),job['id']))

    def settings(self):
        with self.db.transaction() as connection:
            return {name: setting(connection, name) for name in ('preferences','budget','active','automatic')}

    def preferences(self, data):
        EngineOptions(timing=TimingStrategy(data['timing']), suffix=data['suffix'], review=data['review'], max_requests=data['max_requests'],batch_size=data['batch_size'],context_cues=data['context_cues'])
        if not 1 <= data['concurrency'] <= 4:
            fail()
        with self.db.transaction(True) as connection:
            old = setting(connection, 'preferences')
            save_setting(connection, 'preferences', {**data, 'mode': old['mode']})

    def mode(self, mode, allow_paid=False):
        if mode not in ('manual','automatic'):
            fail()
        with self.db.transaction(True) as connection:
            prefs = setting(connection, 'preferences')
            prefs['mode'] = mode
            save_setting(connection, 'preferences', prefs)
            if mode == 'automatic':
                active = setting(connection, 'active')
                if not active:
                    fail()
                provider = self.get_provider(connection, active['provider_id'], enabled=True)
                if provider.metered and not allow_paid:
                    fail(ErrorCode.UNAUTHORIZED)
                save_setting(connection,'automatic', {'enabled_at':now(), 'provider_id':provider.id, 'model':active['model'],
                            'allow_paid':allow_paid, 'budget':setting(connection,'budget'), 'snapshot':fingerprint(asdict(provider))})
            else:
                save_setting(connection, 'automatic', None)
                for row in connection.execute("SELECT id,authorization FROM jobs WHERE state='queued'").fetchall():
                    if decode(row['authorization'])['mode'] == 'automatic':
                        transition(connection, row['id'], 'awaiting-authorization', 'mode_changed')

    def set_budget(self, data):
        validated = budget(data)
        with self.db.transaction(True) as connection:
            save_setting(connection, 'budget', asdict(validated))

    def get_provider(self, connection, id, *, enabled=False):
        row = connection.execute('SELECT * FROM providers WHERE id=?', (id,)).fetchone()
        if not row or enabled and not row['enabled']:
            fail('provider_unavailable')
        return provider_config(decode(row['config']))

    def providers(self, offset=0, limit=50):
        with self.db.transaction() as connection:
            rows = connection.execute('SELECT * FROM providers ORDER BY id LIMIT ? OFFSET ?', (limit, offset)).fetchall()
            return [self.public_provider(connection, provider_config(decode(row['config'])), bool(row['enabled'])) for row in rows]

    def public_provider(self, connection, config, enabled):
        data = asdict(config)
        ref = data.pop('credential_ref')
        present = ref is not None and connection.execute('SELECT 1 FROM credentials WHERE id=?',(ref,)).fetchone() is not None
        return {**data, 'enabled':enabled, 'credential_present':present}

    def put_provider(self, id, values):
        enabled = values.pop('enabled')
        with self.db.transaction(True) as connection:
            old_row = connection.execute('SELECT config FROM providers WHERE id=?', (id,)).fetchone()
            old = provider_config(decode(old_row[0])) if old_row else None
            config = provider_config({'id':id, **values})
            if old and (old.kind,old.endpoint) == (config.kind,config.endpoint):
                config = replace(config,credential_ref=old.credential_ref)
            validate_endpoint(config,self.config.allowed_endpoints)
            connection.execute('INSERT INTO providers VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET config=excluded.config,enabled=excluded.enabled',
                               (id,encode(asdict(config)),int(enabled)))
            active = setting(connection,'active')
            if active and active['provider_id'] == id and (not enabled or active['model'] != config.model):
                save_setting(connection,'active',None)
            return self.public_provider(connection,config,enabled)

    def credential(self, id, secret):
        with self.db.transaction(True) as connection:
            config = self.get_provider(connection,id)
            if secret is None:
                connection.execute('DELETE FROM credentials WHERE provider_id=?',(id,))
                ref = None
            else:
                ref = self.vault.add(connection,id,secret)
            config = replace(config,credential_ref=ref)
            validate_endpoint(config,self.config.allowed_endpoints)
            connection.execute('UPDATE providers SET config=? WHERE id=?',(encode(asdict(config)),id))
            return {'credential_present':ref is not None}

    def select(self, id, model):
        with self.db.transaction(True) as connection:
            config = replace(self.get_provider(connection,id,enabled=True),model=model)
            adapter = ProviderRegistry([config],self.vault,self.transport_factory(config)).adapter(Selection(id))
            adapter._model()  # Stage 01 validation, no network operation.
            connection.execute('UPDATE providers SET config=? WHERE id=?',(encode(asdict(config)),id))
            active = {'provider_id':id,'model':model}
            save_setting(connection,'active',active)
            return active

    def adapter(self, id):
        with self.db.transaction() as connection:
            config = self.get_provider(connection,id,enabled=True)
        return ProviderRegistry([config],self.vault,self.transport_factory(config)).adapter(Selection(id))

    def set_price(self, id, model, data):
        item = pricing({'provider_id':id,'model':model,**data})
        if item.effective_date > datetime.now(timezone.utc).date():
            fail()
        with self.db.transaction(True) as connection:
            self.get_provider(connection,id)
            connection.execute('INSERT INTO pricing VALUES (?,?,?) ON CONFLICT(provider_id,model) DO UPDATE SET value=excluded.value',
                               (id,model,encode(asdict(item))))
        return asdict(item)

    def register_pair(self, id, arabic, english, output, *, identity_confirmed, media_kind='episode', newly_eligible=False):
        """Trusted integration boundary. No HTTP route accepts paths or eligibility claims."""
        if not identity_confirmed or media_kind not in ('episode','movie') or not re.fullmatch(r'[A-Za-z0-9_.-]{1,120}',id):
            fail()
        a = checked_path(arabic,self.config.input_roots)
        e = checked_path(english,self.config.input_roots)
        out = checked_path(output,self.config.output_roots,directory=True)
        if a == e:
            fail()
        pair = {'arabic':str(a),'english':str(e),'output':str(out),'arabic_hash':file_hash(a),'english_hash':file_hash(e),
                'media_kind':media_kind,'identity_confirmed':True,'newly_eligible':newly_eligible}
        identity = fingerprint({k:v for k,v in pair.items() if k not in ('newly_eligible','output','media_kind','identity_confirmed')})
        with self.db.transaction(True) as connection:
            old = connection.execute('SELECT identity FROM pairs WHERE id=?',(id,)).fetchone()
            if old:
                if old[0] != identity:
                    fail('source_changed')
                return id
            for row in connection.execute('SELECT receipt FROM jobs WHERE receipt IS NOT NULL'):
                if Path(decode(row[0])['path']) in (a,e):
                    fail('generated_subtitle_source')
            connection.execute('INSERT INTO pairs VALUES (?,?,?,?)',(id,encode(pair),now(),identity))
        return id

    def register_scope(self, id, kind, pairs):
        """Only trusted integration/administrator-side code may expand media scopes."""
        kind = ScopeKind(kind)
        if not re.fullmatch(r'[A-Za-z0-9_.-]{1,120}',id) or not 1 <= len(pairs) <= 500 or len(set(pairs)) != len(pairs):
            fail()
        if kind in (ScopeKind.EPISODE,ScopeKind.MOVIE) and len(pairs)!=1:
            fail()
        with self.db.transaction(True) as connection:
            for pair_id in pairs:
                row = connection.execute('SELECT data FROM pairs WHERE id=?',(pair_id,)).fetchone()
                if not row or kind != ScopeKind.COLLECTION and decode(row[0])['media_kind'] != ('movie' if kind==ScopeKind.MOVIE else 'episode'):
                    fail()
            connection.execute('INSERT INTO scopes VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET kind=excluded.kind,pairs=excluded.pairs',
                               (id,kind,encode(pairs)))

    def admit(self, scope_id, *, actor, approved, allow_paid=False, reprocess=False, acknowledge_unmatched=False, automatic=False):
        if not approved or not self.config.inference_enabled:
            fail(ErrorCode.UNAUTHORIZED)
        ids = []
        with self.db.transaction(True) as connection:
            scope = connection.execute('SELECT * FROM scopes WHERE id=?',(scope_id,)).fetchone()
            active = setting(connection,'active')
            prefs = setting(connection,'preferences')
            if not scope or not active:
                fail('missing_prerequisites')
            pair_ids = decode(scope['pairs'])
            provider = replace(self.get_provider(connection,active['provider_id'],enabled=True),model=active['model'])
            if provider.metered and not allow_paid:
                fail(ErrorCode.UNAUTHORIZED)
            if provider.kind not in (ProviderKind.OLLAMA,ProviderKind.CUSTOM) and not provider.credential_ref:
                fail('missing_prerequisites')
            current_budget = setting(connection,'budget')
            auto = setting(connection,'automatic')
            if automatic and (prefs['mode']!='automatic' or not auto or auto['provider_id']!=provider.id or auto['model']!=provider.model or auto['snapshot']!=fingerprint(asdict(provider)) or auto['budget']!=current_budget or reprocess or provider.metered and not auto['allow_paid']):
                fail(ErrorCode.UNAUTHORIZED)
            price_row = connection.execute('SELECT value FROM pricing WHERE provider_id=? AND model=?',(provider.id,provider.model)).fetchone()
            scope_data = {'kind':scope['kind'],'reference':scope_id,'pair_ids':pair_ids}
            for pair_id in pair_ids:
                item = connection.execute('SELECT * FROM pairs WHERE id=?',(pair_id,)).fetchone()
                pair = decode(item['data'])
                verify_pair(self.config,pair)
                if automatic and (not pair['newly_eligible'] or item['eligible_at']<=auto['enabled_at']):
                    fail(ErrorCode.UNAUTHORIZED)
                existing = connection.execute("SELECT state FROM jobs WHERE identity=? AND state NOT IN ('cancelled','failed')",(item['identity'],)).fetchall()
                if any(r['state']!='completed' or not reprocess for r in existing):
                    fail(ErrorCode.DUPLICATE)
                if not reprocess and connection.execute("SELECT 1 FROM jobs WHERE identity=? AND state='failed'",(item['identity'],)).fetchone():
                    fail(ErrorCode.DUPLICATE)
                if connection.execute('SELECT 1 FROM usage JOIN jobs ON jobs.id=usage.job_id WHERE jobs.identity=? AND (usage.uncertain=1 OR usage.record IS NULL)',(item['identity'],)).fetchone():
                    fail('uncertain_charge_authorization')
                base_output = Path(pair['output']) / output_name(Path(pair['arabic']),prefs['suffix'])
                output_key = fingerprint(os.path.normcase(str(base_output)))
                for previous in connection.execute('SELECT intent FROM jobs WHERE (identity=? OR output_key=?) AND receipt IS NULL AND intent IS NOT NULL',(item['identity'],output_key)):
                    if publication_unresolved(decode(previous['intent'])):
                        fail('publication_unverified')
                if os.path.lexists(base_output) and not reprocess:
                    fail(ErrorCode.DUPLICATE)
                if connection.execute("SELECT 1 FROM jobs WHERE output_key=? AND identity<>? AND state NOT IN ('cancelled','failed')",(output_key,item['identity'])).fetchone():
                    fail(ErrorCode.DUPLICATE)
                job_id = uuid4().hex
                options = {key:prefs[key] for key in ('suffix','timing','review','max_requests','batch_size','context_cues')}
                snapshot = {'provider':asdict(provider),'pair':pair,'scope':scope_data,'options':options,'budget':current_budget,'pricing':decode(price_row[0]) if price_row else None,'reprocess':reprocess}
                auth = {'actor':actor,'authorized_at':now(),'mode':'automatic' if automatic else 'manual','trigger':'new-eligible' if automatic else 'manual','approved':True,'allow_paid':allow_paid,
                        'allow_reprocess':reprocess,'acknowledge_unmatched':acknowledge_unmatched,'allow_uncertain_retries':False,'provider_id':provider.id,'model':provider.model}
                if automatic:
                    auth.update(policy_enabled_at=auto['enabled_at'],eligibility_at=item['eligible_at'])
                stamp = now()
                connection.execute('INSERT INTO jobs(id,pair_id,identity,state,snapshot,authorization,created,updated,output_key) VALUES (?,?,?,?,?,?,?,?,?)',
                                   (job_id,pair_id,item['identity'],'queued',encode(snapshot),encode(auth),stamp,stamp,output_key))
                record_authorization(connection,job_id,auth,snapshot)
                transition(connection,job_id,'queued')
                ids.append(job_id)
        return ids

    def admit_automatic(self, scope_id):
        with self.db.transaction() as connection:
            auto = setting(connection,'automatic')
        if not auto:
            fail(ErrorCode.UNAUTHORIZED)
        return self.admit(scope_id, actor='automatic-policy', approved=True, allow_paid=auto['allow_paid'], automatic=True)

    def preflight(self, scope_id, acknowledge_unmatched=False, offset=0, limit=20):
        with self.db.transaction() as connection:
            scope = connection.execute('SELECT pairs FROM scopes WHERE id=?',(scope_id,)).fetchone()
            active = setting(connection,'active')
            prefs = setting(connection,'preferences')
            if not scope or not active:
                fail('missing_prerequisites')
            pair_ids = decode(scope[0])
            row = connection.execute('SELECT value FROM pricing WHERE provider_id=? AND model=?',(active['provider_id'],active['model'])).fetchone()
            price = pricing(decode(row[0])) if row else None
            pairs = [(id,decode(connection.execute('SELECT data FROM pairs WHERE id=?',(id,)).fetchone()[0])) for id in pair_ids[offset:offset+limit]]
        options = EngineOptions(suffix=prefs['suffix'], timing=TimingStrategy(prefs['timing']), review=prefs['review'], max_requests=prefs['max_requests'],batch_size=prefs['batch_size'],context_cues=prefs['context_cues'])
        result = []
        for id,pair in pairs:
            a,e,_ = verify_pair(self.config,pair)
            ar,en = read_srt(a),read_srt(e)
            alignment = analyze(ar,en,PairEvidence(True))
            work = batches(prepare(ar,en,alignment,options,acknowledge_unmatched=acknowledge_unmatched),options)
            estimated = Tokens(sum(estimate_input(b.request) for b in work),sum(b.request.max_output_tokens for b in work))
            cost = price.reserve_estimate(estimated) if price else None
            result.append({'pair_id':id,'translation_requests':len(work),'estimated_tokens':asdict(estimated),'estimated_cost':asdict(cost) if cost else None,'review_additional_requests':len(work) if options.review else 0})
        return {'provider':active,'items':result,'total':len(pair_ids),'excludes_review_cost_and_retries':True}
