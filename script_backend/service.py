"""Configuration, provider, trusted scope and authorization services."""
from dataclasses import asdict, replace
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
import os
import re
import secrets
import hmac
import hashlib
import base64
import time
from collections import OrderedDict
from threading import Lock

from script_engine import ProviderConfig, ProviderKind, ProviderRegistry, Selection, EngineError, ErrorCode
from script_engine.contracts import EngineOptions, ScopeKind, TimingStrategy
from script_engine.storage import fingerprint, output_name
from script_engine.subtitles import read_srt
from script_engine.alignment import analyze, PairEvidence
from script_engine.pipeline import prompt_version, prepare, batches, estimate_input, translation_dispatch_request
from script_engine.accounting import Tokens
from script_engine.providers import REASONING_LEVELS, reasoning_levels
from .db import Database, decode, encode, now, setting, save_setting
from .files import checked_path, file_hash, verify_pair, publication_unresolved
from .ledger import DurableLedger, budget, pricing
from .model_pricing import RATES, default_price
from .security import Vault, Sessions, validate_endpoint, guarded_transport
from .automation_policy import (execution_options, current_price, policy_valid, saved_efforts,
                                discovery_key, discovered_levels)


def fail(code=ErrorCode.CONFIGURATION):
    raise EngineError(code, 'Request could not be accepted.')


def provider_config(data):
    return ProviderConfig(**{**data, 'kind': ProviderKind(data['kind']), 'accepted_resolved_models': tuple(data.get('accepted_resolved_models', []))})


def transition(connection, job_id, state, code=None, *, command=None, owner=None, receipt=None):
    stamp = now()
    connection.execute('UPDATE jobs SET state=?,error=?,command=?,owner=?,updated=?,receipt=coalesce(?,receipt),retry_at=NULL WHERE id=?',
                       (state, code, command, owner, stamp, encode(receipt) if receipt else None, job_id))
    connection.execute('INSERT INTO job_events(job_id,state,code,timestamp) VALUES (?,?,?,?)', (job_id, state, code, stamp))


def record_authorization(connection, job_id, auth, snapshot):
    evidence = {**auth,'budget':snapshot['budget'],'scope':snapshot['scope'],'pricing':snapshot['pricing'],'max_requests':snapshot['options']['max_requests'],'recovery':snapshot.get('recovery')}
    connection.execute('INSERT INTO authorizations(job_id,evidence,timestamp) VALUES (?,?,?)',(job_id,encode(evidence),now()))


def plan_estimates(arabic,english,options,acknowledge_unmatched=False,provider=None):
    ar,en=read_srt(arabic),read_srt(english)
    plan=prepare(ar,en,analyze(ar,en,PairEvidence(True)),options,acknowledge_unmatched=acknowledge_unmatched)
    work=batches(plan,options,provider)
    return [Tokens(input=max(estimate_input(batch.request),estimate_input(translation_dispatch_request(batch.request))),output=batch.request.max_output_tokens) for batch in work]


class Service:
    def __init__(self, config, *, transport_factory=None):
        self.config = replace(config)
        self.host_input_roots = config.input_roots
        self.host_output_roots = config.output_roots
        self.db = Database(config.directory)
        self.vault = Vault(self.db, config.encryption_key)
        self.sessions = Sessions(self.db, config.owner_token)
        self.ledger = DurableLedger(self.db, self.vault.cipher, self.config)
        self.verification_key=secrets.token_bytes(32)
        self.model_drafts=OrderedDict()
        self.model_drafts_lock=Lock()
        self.transport_factory = transport_factory or (lambda provider: guarded_transport(provider, config.allowed_endpoints))

    def initialize(self):
        self.db.initialize()
        self.apply_media_roots(self.media_roots())
        with self.db.transaction(True) as connection:
            if self.config.owner_token:
                connection.execute('UPDATE auth_state SET legacy_required=1 WHERE id=1')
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

    def media_roots(self):
        with self.db.transaction() as c:
            row=c.execute("SELECT value FROM settings WHERE name='media_roots'").fetchone()
            return decode(row[0]) if row else []

    def apply_media_roots(self, roots):
        paths=tuple(Path(root) for root in roots)
        object.__setattr__(self.config,'input_roots',tuple(dict.fromkeys((*self.host_input_roots,*paths))))
        object.__setattr__(self.config,'output_roots',tuple(dict.fromkeys((*self.host_output_roots,*paths))))

    def save_media_roots(self, roots):
        from .media_client import safe_local
        validated=[]
        for value in roots:
            path=Path(value)
            if not path.is_absolute() or path==Path(path.anchor) or '..' in path.parts:
                fail('invalid_media_folder')
            try:
                path=safe_local(path,(path,),directory=True)
            except EngineError:
                fail('invalid_media_folder')
            if path == Path(path.anchor) or path.is_relative_to(self.config.directory.resolve()) or self.config.directory.resolve().is_relative_to(path):
                fail('invalid_media_folder')
            if str(path) not in validated:
                validated.append(str(path))
        with self.db.transaction(True) as c:
            c.execute("INSERT INTO settings(name,value) VALUES ('media_roots',?) ON CONFLICT(name) DO UPDATE SET value=excluded.value",(encode(validated),))
        self.apply_media_roots(validated)
        return validated

    def settings(self):
        with self.db.transaction() as connection:
            result = {name: setting(connection, name) for name in ('preferences','budget','active','automatic')}
            result['reasoning_levels'] = REASONING_LEVELS
            result['reasoning_efforts'] = saved_efforts(connection)
            result['pricing_defaults'] = {
                kind: {model:default_price(kind,model) for model in models}
                for kind,models in RATES.items()
            }
            result['saved_prices'] = [decode(row[0]) for row in connection.execute('SELECT value FROM pricing')]
            result['pricing_date'] = now()[:10]
            return result

    def save_reasoning_effort(self, connection, provider, effort):
        levels = reasoning_levels(provider.kind, provider.model, discovered_levels(connection, asdict(provider)))
        if effort != 'default' and effort not in levels:
            fail('unsupported_reasoning_effort')
        saved = saved_efforts(connection)
        models = saved.setdefault(provider.id, {})
        if effort == 'default':
            models.pop(provider.model, None)
            if not models: saved.pop(provider.id)
        else:
            models[provider.model] = effort
        connection.execute("INSERT INTO settings(name,value) VALUES ('reasoning_efforts',?) "
                           "ON CONFLICT(name) DO UPDATE SET value=excluded.value", (encode(saved),))

    def preferences(self, data, *, connection=None):
        EngineOptions(timing=TimingStrategy(data['timing']), suffix=data['suffix'], review=False, max_requests=data['max_requests'],batch_size=data['batch_size'],context_cues=data['context_cues'])
        if not 1 <= data['concurrency'] <= 4:
            fail()
        with (self.db.transaction(True) if connection is None else nullcontext(connection)) as connection:
            old = setting(connection, 'preferences')
            save_setting(connection, 'preferences', {**data, 'review':False, 'mode': old['mode']})
            connection.execute('INSERT OR IGNORE INTO output_suffixes VALUES (?)',(data['suffix'].lower(),))

    def mode(self, mode, allow_paid=False, acknowledge_unlimited=False, *, expected_revision=None):
        if mode not in ('manual','automatic'):
            fail()
        with self.db.transaction(True) as connection:
            revision=setting(connection,'mode_revision')
            if expected_revision is not None and revision!=expected_revision:
                fail('mode_request_superseded')
            if expected_revision is None:
                save_setting(connection,'mode_revision',revision+1)
            prefs = setting(connection, 'preferences')
            prefs['mode'] = mode
            save_setting(connection, 'preferences', prefs)
            if mode == 'automatic':
                save_setting(connection,'automatic',self.automatic_configuration(connection,allow_paid,acknowledge_unlimited))
            else:
                save_setting(connection, 'automatic', None)
            # Changing the policy epoch invalidates undispatched automatic work.
            for row in connection.execute("SELECT id,state,authorization,command FROM jobs WHERE state IN ('queued','preparing','processing')").fetchall():
                if decode(row['authorization'])['mode'] == 'automatic':
                    if row['state']=='queued':
                        transition(connection,row['id'],'awaiting-authorization','mode_changed')
                    elif not row['command']:
                        connection.execute("UPDATE jobs SET command='hold',updated=? WHERE id=?",(now(),row['id']))

    def automatic_configuration(self,connection,allow_paid,acknowledge_unlimited):
        active=setting(connection,'active')
        if not active or not self.config.inference_enabled:
            fail('missing_prerequisites')
        provider=self.get_provider(connection,active['provider_id'],enabled=True)
        if provider.kind not in (ProviderKind.OLLAMA,ProviderKind.CUSTOM) and not provider.credential_ref:
            fail('missing_prerequisites')
        if provider.credential_ref and not connection.execute('SELECT 1 FROM credentials WHERE id=?',(provider.credential_ref,)).fetchone():
            fail('missing_prerequisites')
        if provider.metered and not allow_paid:
            fail(ErrorCode.UNAUTHORIZED)
        price=current_price(connection,provider.id,active['model'])
        limits=setting(connection,'budget')
        if provider.metered and not price:
            fail('automatic_pricing_required')
        if provider.metered and (limits['job'] is not None or limits['monthly'] is not None) and price['currency']!=limits['currency']:
            fail('automatic_pricing_currency')
        if provider.metered and limits['job'] is None and limits['monthly'] is None and not acknowledge_unlimited:
            fail('unlimited_spending_acknowledgement')
        return {'enabled_at':now(),'provider_id':provider.id,'model':active['model'],'allow_paid':allow_paid,
                'acknowledge_unlimited':acknowledge_unlimited,'budget':limits,'pricing':price,'options':execution_options(setting(connection,'preferences'),connection,active),'snapshot':fingerprint(asdict(provider))}

    def set_budget(self, data, *, connection=None):
        validated = budget(data)
        with (self.db.transaction(True) if connection is None else nullcontext(connection)) as connection:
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

    @staticmethod
    def model_discovery_key(config):
        return discovery_key(asdict(config))

    def cached_models(self,connection,config):
        row=connection.execute('SELECT value FROM settings WHERE name=?',('provider-models:'+config.id,)).fetchone()
        data=decode(row[0]) if row else None
        return data['models'] if data and data['configuration']==self.model_discovery_key(config) else []

    def save_discovered_models(self,connection,config,models,levels):
        data={'configuration':self.model_discovery_key(config),'models':list(models),'reasoning_levels':levels}
        connection.execute('INSERT INTO settings(name,value) VALUES (?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value',
                           ('provider-models:'+config.id,encode(data)))

    def remember_model_draft(self,proof,models,levels,expiry):
        with self.model_drafts_lock:
            self.model_drafts[proof]=(expiry,list(models),levels)
            while len(self.model_drafts)>100:
                self.model_drafts.popitem(last=False)

    def public_provider(self, connection, config, enabled):
        data = asdict(config)
        ref = data.pop('credential_ref')
        present = ref is not None and connection.execute('SELECT 1 FROM credentials WHERE id=?',(ref,)).fetchone() is not None
        result={**data, 'enabled':enabled, 'credential_present':present,'connection_status':'unverified','discovered_models':self.cached_models(connection,config)}
        result['reasoning_levels']=discovered_levels(connection,asdict(config))
        check=connection.execute('SELECT * FROM provider_checks WHERE provider_id=?',(config.id,)).fetchone()
        if enabled and check and check['configuration']==fingerprint(asdict(config)):
            result.update(connection_status='unavailable' if check['error'] else 'tested',
                          connection_checked_at=check['checked_at'],
                          connection_evidence=decode(check['evidence']) if check['evidence'] else None,
                          connection_error=check['error'])
        elif not enabled:
            result['connection_status']='disabled'
        return result

    def test_provider(self,id,cancellation):
        with self.db.transaction() as connection:
            config=self.get_provider(connection,id,enabled=True)
        adapter=ProviderRegistry([config],self.vault,self.transport_factory(config)).adapter(Selection(id))
        evidence=None
        error=None
        try:
            evidence=asdict(adapter.test_connection(cancellation))
            models=evidence.pop('discovered_models',None)
            levels=evidence.pop('reasoning_levels',{})
        except EngineError as exc:
            error=exc
        with self.db.transaction(True) as connection:
            current=self.get_provider(connection,id)
            if current==config:
                if evidence and evidence.get('discovery_available'):
                    self.save_discovered_models(connection,config,models,levels)
                connection.execute('INSERT INTO provider_checks VALUES(?,?,?,?,?) ON CONFLICT(provider_id) DO UPDATE SET configuration=excluded.configuration,checked_at=excluded.checked_at,evidence=excluded.evidence,error=excluded.error',
                                   (id,fingerprint(asdict(config)),now(),encode(evidence) if evidence else None,str(error.code) if error is not None else None))
        if error is not None:
            raise error
        return evidence

    def provider_draft(self,connection,id,values,secret):
        old_row=connection.execute('SELECT config FROM providers WHERE id=?',(id,)).fetchone()
        old=provider_config(decode(old_row[0])) if old_row else None
        config=provider_config({'id':id,**{k:v for k,v in values.items() if k!='enabled'}})
        if old and (old.kind,old.endpoint)==(config.kind,config.endpoint):
            config=replace(config,credential_ref=old.credential_ref)
        if secret is not None:
            if not 1<=len(secret)<=4000 or any(not 32<ord(c)<127 for c in secret):
                fail()
            config=replace(config,credential_ref='draft')
        validate_endpoint(config,self.config.allowed_endpoints)
        return config,old,old_row[0] if old_row else ''

    def provider_proof(self,config,secret,revision,expiry,evidence):
        return hmac.new(self.verification_key,encode([asdict(config),secret,revision,expiry,evidence]).encode(),hashlib.sha256).hexdigest()

    def test_provider_draft(self,id,values,secret,cancellation):
        with self.db.transaction() as connection:
            config,old,revision=self.provider_draft(connection,id,values,secret)
        vault=self.vault
        class DraftCredentials:
            def resolve(self,reference):
                return secret if reference=='draft' else vault.resolve(reference)
        adapter=ProviderRegistry([config],DraftCredentials(),self.transport_factory(config)).adapter(Selection(id))
        evidence=asdict(adapter.test_connection(cancellation))
        models=evidence.pop('discovered_models')
        levels=evidence.pop('reasoning_levels')
        expiry=int(time.time())+300
        payload=base64.urlsafe_b64encode(encode(evidence).encode()).decode()
        proof=self.provider_proof(config,secret,revision,expiry,payload)
        if evidence['discovery_available']:
            if old and self.model_discovery_key(config)==self.model_discovery_key(old) and secret is None:
                with self.db.transaction(True) as connection:
                    current=self.get_provider(connection,id)
                    if self.model_discovery_key(current)==self.model_discovery_key(config):
                        self.save_discovered_models(connection,current,models,levels)
            if evidence['selected_model_listed'] is not False:
                self.remember_model_draft(proof,models,levels,expiry)
        return {**evidence,'discovered_models':models,'reasoning_levels':levels,'verification':f'{expiry}.{payload}.{proof}' if evidence['selected_model_listed'] is not False else None}

    def save_provider_draft(self,id,values,secret,verification,*,connection=None):
        enabled=values['enabled']
        with (self.db.transaction(True) if connection is None else nullcontext(connection)) as connection:
            config,old,revision=self.provider_draft(connection,id,values,secret)
            evidence=None
            if verification or config!=old or secret is not None or enabled and not connection.execute('SELECT 1 FROM providers WHERE id=? AND enabled=1',(id,)).fetchone():
                try:
                    expiry,payload,signature=verification.split('.',2)
                    expiry=int(expiry)
                    valid=expiry>=time.time() and hmac.compare_digest(signature,self.provider_proof(config,secret,revision,expiry,payload))
                    if valid:
                        evidence=decode(base64.urlsafe_b64decode(payload))
                except (AttributeError,ValueError):
                    valid=False
                if not valid:
                    fail('integration_verification_required')
            if secret is not None:
                connection.execute('INSERT OR IGNORE INTO providers VALUES (?,?,?)',(id,encode(asdict(replace(config,credential_ref=None))),int(enabled)))
                config=replace(config,credential_ref=self.vault.add(connection,id,secret))
            connection.execute('INSERT INTO providers VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET config=excluded.config,enabled=excluded.enabled',(id,encode(asdict(config)),int(enabled)))
            if evidence is not None:
                with self.model_drafts_lock:
                    discovered=self.model_drafts.get(signature)
                if discovered and discovered[0]>=time.time():
                    self.save_discovered_models(connection,config,discovered[1],discovered[2])
                connection.execute('INSERT INTO provider_checks VALUES (?,?,?,?,?) ON CONFLICT(provider_id) DO UPDATE SET configuration=excluded.configuration,checked_at=excluded.checked_at,evidence=excluded.evidence,error=NULL',(id,fingerprint(asdict(config)),now(),encode(evidence),None))
            active=setting(connection,'active')
            if active and active['provider_id']==id and (not enabled or active['model']!=config.model):
                save_setting(connection,'active',None)
            return self.public_provider(connection,config,enabled)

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

    def select(self, id, model, *, require_verified_selection=False, connection=None):
        with (self.db.transaction(True) if connection is None else nullcontext(connection)) as connection:
            saved=self.get_provider(connection,id,enabled=True)
            if require_verified_selection and saved.model!=model:
                fail('integration_verification_required')
            config = replace(saved,model=model)
            adapter = ProviderRegistry([config],self.vault,self.transport_factory(config)).adapter(Selection(id))
            adapter._model()  # Stage 01 validation, no network operation.
            connection.execute('UPDATE providers SET config=? WHERE id=?',(encode(asdict(config)),id))
            active = {'provider_id':id,'model':model}
            save_setting(connection,'active',active)
            return active

    def discover_models(self,id,cancellation):
        adapter=self.adapter(id)
        values=adapter.models(cancellation)
        with self.db.transaction(True) as connection:
            current=self.get_provider(connection,id)
            if self.model_discovery_key(current)==self.model_discovery_key(adapter.config):
                self.save_discovered_models(connection,current,[model.id for model in values],
                                            {model.id:model.reasoning_levels for model in values if model.reasoning_levels})
        return values

    def adapter(self, id):
        with self.db.transaction() as connection:
            config = self.get_provider(connection,id,enabled=True)
        return ProviderRegistry([config],self.vault,self.transport_factory(config)).adapter(Selection(id))

    def set_price(self, id, model, data, *, connection=None):
        item = pricing({'provider_id':id,'model':model,**data})
        if item.effective_date > datetime.now(timezone.utc).date() or not item.input_per_million or not item.output_per_million:
            fail()
        with (self.db.transaction(True) if connection is None else nullcontext(connection)) as connection:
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
        with self.db.transaction(True) as connection:
            return self.register_pair_data(connection,id,pair)

    def register_pair_data(self,connection,id,pair):
        verify_pair(self.config,pair)
        identity = fingerprint({key:pair[key] for key in ('arabic','english','arabic_hash','english_hash')})
        old = connection.execute('SELECT * FROM pairs WHERE id=?',(id,)).fetchone()
        if old and old['identity']!=identity:
            fail('source_changed')
        old = old or connection.execute('SELECT * FROM pairs WHERE identity=?',(identity,)).fetchone()
        for row in connection.execute('SELECT receipt FROM jobs WHERE receipt IS NOT NULL'):
            if decode(row[0])['path'] in (pair['arabic'],pair['english']):
                fail('generated_subtitle_source')
        if old:
            old_pair=decode(old['data'])
            if old_pair.get('catalog_file_id') and pair.get('catalog_file_id') and old_pair['catalog_file_id']!=pair['catalog_file_id']:
                fail(ErrorCode.DUPLICATE)
            # Preserve first eligibility and reuse the canonical identity. Job snapshots
            # already authorized are independent of the current catalog association.
            current={**pair,'newly_eligible':old_pair['newly_eligible']}
            connection.execute('UPDATE pairs SET data=? WHERE id=?',(encode(current),old['id']))
            return old['id']
        connection.execute('INSERT INTO pairs VALUES (?,?,?,?)',(id,encode(pair),now(),identity))
        return id

    def register_scope(self, id, kind, pairs):
        """Only trusted integration/administrator-side code may expand media scopes."""
        with self.db.transaction(True) as connection:
            self.register_scope_data(connection,id,kind,pairs)

    def register_scope_data(self,connection,id,kind,pairs):
        kind = ScopeKind(kind)
        if not re.fullmatch(r'[A-Za-z0-9_.-]{1,120}',id) or not 1 <= len(pairs) <= 500 or len(set(pairs)) != len(pairs):
            fail()
        if kind in (ScopeKind.EPISODE,ScopeKind.MOVIE) and len(pairs)!=1:
            fail()
        for pair_id in pairs:
            row = connection.execute('SELECT data FROM pairs WHERE id=?',(pair_id,)).fetchone()
            if not row or kind != ScopeKind.COLLECTION and decode(row[0])['media_kind'] != ('movie' if kind==ScopeKind.MOVIE else 'episode'):
                fail()
        connection.execute('INSERT INTO scopes VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET kind=excluded.kind,pairs=excluded.pairs',
                           (id,kind,encode(pairs)))

    def admit(self, scope_id, *, actor, approved, allow_paid=False, reprocess=False, acknowledge_unmatched=False, automatic=False):
        with self.db.transaction(True) as connection:
            scope=connection.execute('SELECT pairs FROM scopes WHERE id=?',(scope_id,)).fetchone()
            if scope:
                for id in decode(scope[0]):
                    row=connection.execute('SELECT data FROM pairs WHERE id=?',(id,)).fetchone()
                    if row and decode(row[0]).get('catalog_file_id'):
                        fail('catalog_admission_required')
            result=self.admit_transaction(connection,scope_id,actor=actor,approved=approved,allow_paid=allow_paid,reprocess=reprocess,acknowledge_unmatched=acknowledge_unmatched,automatic=automatic)
        return [item['job_id'] for item in result['accepted']]

    def admit_transaction(self,connection,scope_id,*,actor,approved,allow_paid=False,reprocess=False,acknowledge_unmatched=False,automatic=False,partial=False,direct=False):
        if not approved:
            fail(ErrorCode.UNAUTHORIZED)
        if not self.config.inference_enabled:
            fail('inference_disabled')
        scope = connection.execute('SELECT * FROM scopes WHERE id=?',(scope_id,)).fetchone()
        active = setting(connection,'active')
        prefs = setting(connection,'preferences')
        if not scope or not active:
            fail('missing_prerequisites')
        provider = replace(self.get_provider(connection,active['provider_id'],enabled=True),model=active['model'])
        if provider.metered and not allow_paid and not direct:
            fail(ErrorCode.UNAUTHORIZED)
        if provider.kind not in (ProviderKind.OLLAMA,ProviderKind.CUSTOM) and not provider.credential_ref:
            fail('missing_prerequisites')
        from .ledger import require_billing_continuity
        require_billing_continuity(connection,provider.metered)
        current_budget = setting(connection,'budget')
        auto = setting(connection,'automatic')
        if automatic and (reprocess or not policy_valid(connection)):
            fail(ErrorCode.UNAUTHORIZED)
        price = current_price(connection,provider.id,provider.model)
        if provider.metered and not price:
            fail('missing_model_pricing')
        if provider.metered and price['currency']!=current_budget['currency'] and (current_budget['job'] is not None or current_budget['monthly'] is not None):
            fail('pricing_currency_mismatch')
        job_options = execution_options(prefs,connection,active)
        scope_data = {'kind':scope['kind'],'reference':scope_id,'pair_ids':decode(scope['pairs'])}
        result={'accepted':[],'skipped':[],'blocked':[]}
        for pair_id in scope_data['pair_ids']:
            try:
                item = connection.execute('SELECT * FROM pairs WHERE id=?',(pair_id,)).fetchone()
                pair=decode(item['data'])
                verify_pair(self.config,pair)
                if automatic and (not pair['newly_eligible'] or item['eligible_at']<=auto['enabled_at']):
                    fail(ErrorCode.UNAUTHORIZED)
                superseded=[]
                if direct and not automatic and pair.get('catalog_file_id'):
                    for previous in connection.execute("SELECT * FROM jobs WHERE state='blocked-prerequisites' AND json_extract(snapshot,'$.pair.catalog_file_id')=?",(pair['catalog_file_id'],)):
                        old_pair=decode(previous['snapshot'])['pair']
                        changed=any(old_pair.get(k)!=pair.get(k) for k in ('arabic','english','arabic_hash','english_hash','media_signature'))
                        if not changed and previous['error'] not in ('source_changed','missing_prerequisites','source_file_inaccessible','incompatible_subtitles','source_discrepancy','selection-invalid','stabilizing','ambiguous','incompatible','unsupported-format','embedded-selection-required','legacy_pipeline_retired'):
                            continue
                        if previous['intent'] or previous['receipt']:
                            fail('publication_unverified')
                        if connection.execute('SELECT 1 FROM usage WHERE job_id=?',(previous['id'],)).fetchone():
                            if changed:
                                fail('source_changed_requires_cancel')
                            continue
                        superseded.append(previous['id'])
                existing = connection.execute("SELECT state,id FROM jobs WHERE identity=? AND state<>'cancelled'",(item['identity'],)).fetchall()
                if any(r['id'] not in superseded and (r['state']!='completed' or not reprocess) for r in existing):
                    fail(ErrorCode.DUPLICATE)
                if connection.execute("SELECT 1 FROM jobs JOIN usage ON usage.job_id=jobs.id WHERE jobs.identity=? AND jobs.state='cancelled'",(item['identity'],)).fetchone():
                    fail('retry_existing_job')
                if connection.execute('SELECT 1 FROM usage JOIN jobs ON jobs.id=usage.job_id WHERE jobs.identity=? AND (usage.uncertain=1 OR usage.record IS NULL)',(item['identity'],)).fetchone():
                    fail('uncertain_charge_authorization')
                base_output = Path(pair['output']) / output_name(Path(pair['arabic']),prefs['suffix'])
                output_key = fingerprint(os.path.normcase(str(base_output)))
                catalog_id=pair.get('catalog_file_id')
                for previous in connection.execute("SELECT intent FROM jobs WHERE (identity=? OR output_key=? OR json_extract(snapshot,'$.pair.catalog_file_id')=?) AND receipt IS NULL AND intent IS NOT NULL",(item['identity'],output_key,catalog_id)):
                    if publication_unresolved(decode(previous['intent'])):
                        fail('publication_unverified')
                if os.path.lexists(base_output) and not reprocess:
                    fail(ErrorCode.DUPLICATE)
                for previous in connection.execute("SELECT id,state,snapshot FROM jobs WHERE (output_key=? OR json_extract(snapshot,'$.pair.catalog_file_id')=?) AND identity<>? AND state NOT IN ('cancelled','failed')",(output_key,catalog_id,item['identity'])):
                    if previous['id'] in superseded:
                        continue
                    previous_pair=decode(previous['snapshot'])['pair']
                    same_media=(catalog_id and catalog_id==previous_pair.get('catalog_file_id')) or (pair.get('media_path') and pair['media_path']==previous_pair.get('media_path'))
                    if not (reprocess and previous['state']=='completed' and (same_media or pair['arabic']==previous_pair['arabic'])):
                        fail(ErrorCode.DUPLICATE)
                job_id = uuid4().hex
                if partial:
                    options=EngineOptions(**{**job_options,'timing':TimingStrategy(prefs['timing'])})
                    estimates=plan_estimates(Path(pair['arabic']),Path(pair['english']),options,acknowledge_unmatched,provider)
                    if len(estimates)>options.max_requests:
                        fail(ErrorCode.REQUEST_LIMIT)
                    limits=budget(current_budget)
                    if estimates and provider.metered and (limits.job is not None or limits.monthly is not None):
                        # Admission checks the full planned translation estimate.
                        # Actual spending is reserved per dispatched batch.
                        ledger=self.ledger.load(connection,'WHERE timestamp>=?',(now()[:7],))
                        ledger.reserve(job_id,provider.id,provider.model,Tokens(sum(b.input for b in estimates),sum(b.output for b in estimates)),pricing(price),limits,metered=True)
                recovery=setting(connection,'automation')
                snapshot = {'provider':asdict(provider),'pair':pair,'scope':scope_data,'options':job_options,'budget':current_budget,'pricing':price,'reprocess':reprocess,'prompt_version':prompt_version(prefs['timing']),'direct':direct,
                            'recovery':{key:recovery[key] for key in ('retry_minutes','max_retries')}}
                auth = {'actor':actor,'authorized_at':now(),'mode':'automatic' if automatic else 'manual','trigger':'new-eligible' if automatic else 'manual','approved':True,'allow_paid':allow_paid or direct,
                        'allow_reprocess':reprocess,'acknowledge_unmatched':acknowledge_unmatched,'allow_uncertain_retries':False,'provider_id':provider.id,'model':provider.model}
                if automatic:
                    auth.update(policy_enabled_at=auto['enabled_at'],eligibility_at=item['eligible_at'])
                stamp = now()
                connection.execute('INSERT INTO jobs(id,pair_id,identity,state,snapshot,authorization,created,updated,output_key) VALUES (?,?,?,?,?,?,?,?,?)',
                                   (job_id,pair_id,item['identity'],'queued',encode(snapshot),encode(auth),stamp,stamp,output_key))
                record_authorization(connection,job_id,auth,snapshot)
                transition(connection,job_id,'queued')
                for previous_id in superseded:
                    transition(connection,previous_id,'cancelled','source_superseded')
                result['accepted'].append({'pair_id':pair_id,'job_id':job_id})
            except EngineError as exc:
                if not partial:
                    raise
                code=str(exc.code)
                result['skipped' if code=='duplicate' else 'blocked'].append({'pair_id':pair_id,'code':code})
        return result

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
            price = pricing(current_price(connection,active['provider_id'],active['model']))
            provider = replace(self.get_provider(connection,active['provider_id']),model=active['model'])
            metered = provider.metered
            pairs = [(id,decode(connection.execute('SELECT data FROM pairs WHERE id=?',(id,)).fetchone()[0])) for id in pair_ids[offset:offset+limit]]
            options = EngineOptions(**{**execution_options(prefs,connection,active),'timing':TimingStrategy(prefs['timing'])})
        result = []
        for id,pair in pairs:
            a,e,_ = verify_pair(self.config,pair)
            work=plan_estimates(a,e,options,acknowledge_unmatched,provider)
            estimated=Tokens(sum(b.input for b in work),sum(b.output for b in work))
            cost = price.reserve_estimate(estimated) if price else None
            entry={'pair_id':id,'translation_requests':len(work),'estimated_tokens':asdict(estimated),'estimated_cost':asdict(cost) if cost else None,'review_additional_requests':0}
            if metered and not price:entry['code']='missing_model_pricing'
            result.append(entry)
        return {'provider':active,'items':result,'total':len(pair_ids),'excludes_review_cost_and_retries':True}
