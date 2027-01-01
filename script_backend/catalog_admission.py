"""Trusted catalog scope expansion and durable job admission."""
from pathlib import Path
from dataclasses import asdict,replace

from script_engine.errors import EngineError, ErrorCode
from script_engine.storage import fingerprint
from script_engine.contracts import EngineOptions, TimingStrategy
from script_engine.accounting import Tokens
from .db import decode,encode,now,setting
from .service import fail,plan_estimates
from .files import checked_path,verify_pair,media_signature
from .media_client import map_path
from .automation_policy import execution_options,current_price,policy_valid
from .ledger import pricing
from .monitoring import file_monitored


READY_STATES=('ready','already-enhanced','enhanced-stale','output-unverified')


def scope_items(connection,kind,works,items,season):
    if kind in ('episode','movie'):
        if season is not None or len(works)+len(items)!=1 or kind=='episode' and works:
            fail('invalid_scope')
    elif kind in ('series','season'):
        if len(works)!=1 or items or (kind=='season')!=(season is not None):
            fail('invalid_scope')
    elif kind=='collection':
        if season is not None or not (works or items):
            fail('invalid_scope')
    else:
        fail('invalid_scope')
    ids=set(items)
    for work in works:
        row=connection.execute('SELECT * FROM media_works WHERE id=?',(work,)).fetchone()
        if not row or kind in ('series','season') and row['service']!='sonarr' or kind=='movie' and row['service']!='radarr':
            fail('invalid_scope')
        ids.update(r[0] for r in connection.execute('SELECT i.id FROM media_items i WHERE i.work_id=? AND i.available=1 AND (? IS NULL OR i.season=?) AND EXISTS (SELECT 1 FROM media_links l JOIN media_files f ON f.id=l.file_id AND f.available=1 WHERE l.item_id=i.id)',(work,season,season)))
    if not ids or len(ids)>500:
        fail('invalid_scope')
    rows=[]
    for id in sorted(ids):
        row=connection.execute('SELECT m.*,w.service FROM media_items m JOIN media_works w ON w.id=m.work_id WHERE m.id=?',(id,)).fetchone()
        if not row or kind=='episode' and row['service']!='sonarr' or kind=='movie' and row['service']!='radarr':
            fail('invalid_scope')
        rows.append(row)
    return rows


def file_row(connection,file_id):
    row=connection.execute('SELECT f.*,w.service,w.available AS work_available,i.url,i.enabled,i.status AS integration_status,i.mappings FROM media_files f JOIN media_works w ON f.work_id=w.id JOIN integrations i ON i.kind=w.service WHERE f.id=?',(file_id,)).fetchone()
    if not row:
        fail('not_found')
    return row


def trusted_pair(service,row,*,newly_eligible=False):
    if not row['available'] or not row['work_available'] or not row['enabled'] or row['integration_status']!='synchronized' or row['state'] not in READY_STATES:
        fail('missing_prerequisites')
    pair=decode(row['pair'])
    if not pair:
        fail('missing_prerequisites')
    media=map_path(row['path'],decode(row['mappings']),service.config.input_roots)
    current_media=media_signature(media)
    if pair.get('media_signature')!=current_media:
        fail('source_changed')
    arabic=checked_path(media.parent/pair['arabic'],service.config.input_roots)
    english=checked_path(media.parent/pair['english'],service.config.input_roots)
    output=checked_path(media.parent,service.config.output_roots,directory=True)
    result={'arabic':str(arabic),'english':str(english),'output':str(output),'arabic_hash':pair['arabic_hash'],'english_hash':pair['english_hash'],
            'media_kind':'episode' if row['service']=='sonarr' else 'movie','identity_confirmed':True,'newly_eligible':newly_eligible,
            'media_path':str(media),'media_signature':current_media,'catalog_file_id':row['id']}
    verify_pair(service.config,result)
    return result


def admission_history(connection,id,digest,actor,result):
    connection.execute('INSERT INTO admissions VALUES (?,?,?,?,?)',(id,digest,actor,now(),encode(result)))


class CatalogAdmission:
    def __init__(self,service,catalog):
        self.service,self.catalog=service,catalog

    def existing(self,connection,id,digest):
        row=connection.execute('SELECT request_hash,result FROM admissions WHERE id=?',(id,)).fetchone()
        if row:
            if row['request_hash']!=digest:
                fail('idempotency_conflict')
            return decode(row['result'])
        return None

    def files(self,connection,request):
        rows=scope_items(connection,request['kind'],request['work_ids'],request['item_ids'],request['season'])
        result={'accepted':[],'skipped':[],'blocked':[],'total':len(rows),'counts':{}}
        files={}
        for row in rows:
            view=self.catalog.item_view(connection,row)
            state=view['state']
            result['counts'][state]=result['counts'].get(state,0)+1
            if state not in READY_STATES or not view['files']:
                result['blocked'].append({'item_ids':[row['id']],'code':state})
            elif state!='ready' and not request['reprocess']:
                result['skipped'].append({'item_ids':[row['id']],'code':state})
            else:
                id=view['files'][0]['id']
                discovery=connection.execute('SELECT pending_signature FROM discovery_files WHERE file_id=?',(id,)).fetchone()
                if not discovery or discovery[0] is not None:
                    result['blocked'].append({'item_ids':[row['id']],'code':'stabilizing'})
                else:
                    files.setdefault(id,[]).append(row['id'])
        return files,result

    def manual(self,request,actor):
        id='manual:'+request['request_id']
        digest=fingerprint(request)
        with self.service.db.transaction(True) as connection:
            old=self.existing(connection,id,digest)
            if old is not None:
                return old
            if not self.service.config.inference_enabled:
                fail('inference_disabled')
            files,result=self.files(connection,request)
            pairs={}
            for file_id,item_ids in files.items():
                try:
                    row=file_row(connection,file_id)
                    verified=trusted_pair(self.service,row)
                    pair_id=self.service.register_pair_data(connection,decode(row['pair'])['id'],verified)
                    if pair_id in pairs:
                        pairs[pair_id]['item_ids'].extend(item_ids)
                    else:
                        pairs[pair_id]={'file_id':file_id,'item_ids':item_ids}
                except EngineError as exc:
                    result['blocked'].append({'item_ids':item_ids,'code':str(exc.code)})
            if pairs:
                scope_id='scope-'+fingerprint(id)
                self.service.register_scope_data(connection,scope_id,request['kind'],list(pairs))
                try:
                    admission=self.service.admit_transaction(connection,scope_id,actor=actor,approved=True,allow_paid=True,reprocess=request['reprocess'],acknowledge_unmatched=request['acknowledge_unmatched'] or setting(connection,'preferences')['timing']=='arabic-authoritative',partial=True,direct=True)
                    for group in ('accepted','blocked','skipped'):
                        for item in admission[group]:
                            result[group].append({**item,**pairs[item['pair_id']]})
                    if request.get('priority'):
                        connection.executemany('UPDATE jobs SET priority=1 WHERE id=?',((r['job_id'],) for r in admission['accepted']))
                except EngineError as exc:
                    result['blocked'].extend({**v,'pair_id':k,'code':str(exc.code)} for k,v in pairs.items())
            result['request_id']=request['request_id']
            admission_history(connection,id,digest,actor,result)
            return result

    def automatic(self,connection,file_id,epoch):
        row=file_row(connection,file_id)
        if row['state']!='ready' or not policy_valid(connection):
            return None
        if not file_monitored(connection,file_id):
            return None
        paired=decode(row['pair'])
        key='automatic:'+fingerprint({'file':file_id,'pair':paired['id'],'epoch':epoch})
        old=self.existing(connection,key,key)
        if old is not None:
            return old
        result={'accepted':[],'skipped':[],'blocked':[],'file_id':file_id,'request_id':key}
        policy=setting(connection,'automatic')
        try:
            if policy['enabled_at']!=epoch:
                fail('automatic_policy_changed')
            verified=trusted_pair(self.service,row,newly_eligible=True)
            pair_id=self.service.register_pair_data(connection,paired['id'],verified)
            scope='scope-'+fingerprint(key)
            self.service.register_scope_data(connection,scope,verified['media_kind'],[pair_id])
            outcome=self.service.admit_transaction(connection,scope,actor='automatic-policy',approved=True,allow_paid=policy['allow_paid'],acknowledge_unmatched=setting(connection,'preferences')['timing']=='arabic-authoritative',automatic=True,partial=True)
            for group in ('accepted','skipped','blocked'):
                result[group].extend(outcome[group])
        except EngineError as exc:
            result['blocked'].append({'code':str(exc.code)})
        admission_history(connection,key,key,'automatic-policy',result)
        return result

    def estimate(self,request,limit=20):
        with self.service.db.transaction() as connection:
            files,result=self.files(connection,request)
            active=setting(connection,'active')
            prefs=setting(connection,'preferences')
            result['pairs']=[{'file_id':id,'item_ids':item_ids,'pair_id':decode(file_row(connection,id)['pair'])['id']} for id,item_ids in list(files.items())[:100]]
            if not active:
                return {**result,'eligible_pairs':len(files),'estimates':[],'provider':None,'estimated_cost':None}
            price=pricing(current_price(connection,active['provider_id'],active['model']))
            provider=replace(self.service.get_provider(connection,active['provider_id']),model=active['model'])
            metered=provider.metered
            rows=[file_row(connection,id) for id in list(files)[:limit]]
            options=EngineOptions(**{**execution_options(prefs,connection,active),'timing':TimingStrategy(prefs['timing'])})
        estimates=[]
        for row in rows:
            try:
                pair=trusted_pair(self.service,row)
                work=plan_estimates(Path(pair['arabic']),Path(pair['english']),options,request.get('acknowledge_unmatched',False) or options.timing==TimingStrategy.ARABIC,provider)
                tokens=Tokens(sum(b.input for b in work),sum(b.output for b in work))
                money=price.reserve_estimate(tokens) if price else None
                entry={'file_id':row['id'],'translation_requests':len(work),'estimated_tokens':asdict(tokens),'estimated_cost':asdict(money) if money else None}
                if metered and not price:entry['code']='missing_model_pricing'
                estimates.append(entry)
            except (EngineError,OSError) as exc:
                estimates.append({'file_id':row['id'],'estimated_cost':None,'code':str(exc.code) if isinstance(exc,EngineError) else 'missing_prerequisites'})
        return {**result,'eligible_pairs':len(files),'estimates':estimates,'provider':active,'excludes_review_cost_and_retries':True}
