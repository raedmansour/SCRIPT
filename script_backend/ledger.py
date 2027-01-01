"""Transactional reservation, usage and encrypted completed-batch storage."""
from dataclasses import asdict
from datetime import datetime, date, timedelta, timezone
from decimal import Decimal

from cryptography.fernet import InvalidToken
from script_engine.accounting import Money, Tokens, UsageLedger, Reservation, UsageRecord, BudgetLimits, Pricing
from script_engine.errors import EngineError, ErrorCode
from script_engine.storage import fingerprint
from .db import encode, decode, now, setting
from .automation_policy import is_dispatchable


def money(data):
    return Money(Decimal(data['amount']), data['currency']) if data is not None else None


def tokens(data):
    return Tokens(**data) if data is not None else None


def reservation(data):
    return Reservation(data['id'], data['job_id'], data['provider_id'], data['model'],
                       datetime.fromisoformat(data['timestamp']), data['metered'],
                       tokens(data['estimated_tokens']), money(data['estimated_cost']))


def record(data):
    return UsageRecord(reservation(data['reservation']), data['duration_seconds'], data['retry'],
                       tokens(data['provider_tokens']), money(data['calculated_cost']), money(data['provider_reported_cost']),
                       money(data['actual_billing']), ErrorCode(data['error']) if data['error'] else None,
                       data['resolved_model'], data['upstream'], data['billing_source'], data.get('phase'), data.get('response_detail'))


def budget(data):
    return BudgetLimits(data['currency'], *(Decimal(data[k]) if data[k] is not None else None for k in ('job', 'monthly')))


def pricing(data):
    if data is None:
        return None
    return Pricing(data['provider_id'], data['model'], data['currency'], data['source'], date.fromisoformat(data['effective_date']),
                   *(Decimal(data[k]) if data.get(k) is not None else None for k in ('input_per_million','output_per_million','cached_per_million','cache_write_per_million','off_peak_factor')),
                   tuple(data.get('peak_weekdays',())),tuple(tuple(window) for window in data.get('peak_windows_utc',())))


CACHE_LIMIT=256*1024*1024


def require_billing_continuity(connection,metered):
    if metered and setting(connection,'restore_billing_hold')==now()[:7]:
        raise EngineError(ErrorCode.UNKNOWN_SPENDING,'Metered work is held for this billing month after an unverified restoration.')


class DurableLedger:
    def __init__(self, database, cipher, config=None):
        self.db = database
        self.cipher = cipher
        self.config = config

    @staticmethod
    def load(connection, clause='', args=()):
        ledger = UsageLedger()
        for row in connection.execute('SELECT * FROM usage ' + clause, args):
            if row['record'] is None:
                ledger._outstanding[row['id']] = reservation(decode(row['reservation']))
            else:
                ledger._records[row['id']] = record(decode(row['record']))
        return ledger

    def reserve(self, job_id, provider_id, model, estimated_tokens, price, limits, *, metered):
        return self.reserve_for_batch(None,job_id,provider_id,model,estimated_tokens,price,limits,metered=metered)

    def reserve_for_batch(self, batch_key, job_id, provider_id, model, estimated_tokens, price, limits, *, metered):
        with self.db.transaction(True) as connection:
            job = connection.execute('SELECT id,state,command,authorization,snapshot FROM jobs WHERE id=?',(job_id,)).fetchone()
            if not job or job['state']!='processing' or not is_dispatchable(connection,job):
                raise EngineError(ErrorCode.CANCELLED,'Job is no longer dispatchable.')
            require_billing_continuity(connection,metered)
            self.check_cooldown(connection,provider_id)
            size = connection.execute('SELECT coalesce(sum(length(data)),0) FROM batches').fetchone()[0]
            if size >= CACHE_LIMIT:
                raise EngineError(ErrorCode.OUTPUT,'Private batch storage limit reached.')
            ledger = self.load(connection, 'WHERE job_id=? OR timestamp>=?', (job_id, now()[:7]))
            current = budget(setting(connection, 'budget'))
            if current.monthly is not None or current.job is not None:
                ledger.reserve(job_id, provider_id, model, estimated_tokens, price, current, metered=metered)
                ledger = self.load(connection, 'WHERE job_id=? OR timestamp>=?', (job_id, now()[:7]))
            result = ledger.reserve(job_id, provider_id, model, estimated_tokens, price, limits, metered=metered)
            connection.execute('INSERT INTO usage(id,job_id,timestamp,reservation,batch_key) VALUES (?,?,?,?,?)',
                               (result.id, job_id, result.timestamp.isoformat(), encode(asdict(result)),batch_key))
            return result

    @staticmethod
    def check_cooldown(connection,provider_id):
        row=connection.execute('SELECT until_at FROM provider_cooldowns WHERE provider_id=?',(provider_id,)).fetchone()
        if row and row[0]>now():
            remaining=(datetime.fromisoformat(row[0])-datetime.now(timezone.utc)).total_seconds()
            raise EngineError(ErrorCode.RATE_LIMIT,'Provider dispatch is temporarily deferred.',retryable=True,retry_after=max(0,remaining))

    def confirm_dispatch(self,reservation):
        with self.db.transaction(True) as connection:
            job=connection.execute('SELECT id,state,command,authorization,snapshot FROM jobs WHERE id=?',(reservation.job_id,)).fetchone()
            if not job or job['state']!='processing' or not is_dispatchable(connection,job):
                raise EngineError(ErrorCode.CANCELLED,'Job is no longer dispatchable.')
            pair=decode(job['snapshot'])['pair']
            if self.config:
                from .files import verify_pair, authorized_catalog_issue
                verify_pair(self.config,pair)
                issue=authorized_catalog_issue(connection,pair)
                if issue:
                    raise EngineError(issue,'Authorized subtitle selection changed.')
            require_billing_continuity(connection,reservation.metered)
            self.check_cooldown(connection,reservation.provider_id)

    def release_unsent(self, reservation):
        with self.db.transaction(True) as connection:
            connection.execute('DELETE FROM usage WHERE id=? AND record IS NULL', (reservation.id,))

    def settle(self, reservation, **kwargs):
        return self.settle_with_cache(reservation, None, None, uncertain=False, **kwargs)

    def settle_with_cache(self, reservation, key, entry, *, uncertain, retry_after=None, **kwargs):
        with self.db.transaction(True) as connection:
            ledger = self.load(connection, 'WHERE id=?', (reservation.id,))
            batch = connection.execute('SELECT batch_key FROM usage WHERE id=?',(reservation.id,)).fetchone()
            if batch and batch[0] and connection.execute('SELECT 1 FROM usage WHERE job_id=? AND batch_key=? AND id<>?',(reservation.job_id,batch[0],reservation.id)).fetchone():
                kwargs['retry'] = True
            result = ledger.settle(reservation, **kwargs)
            if result.error in (ErrorCode.RATE_LIMIT,ErrorCode.UNAVAILABLE):
                delay=max(1,retry_after if retry_after is not None else setting(connection,'automation')['retry_minutes']*60)
                # Keep excessively long vendor cooldowns blocked within the
                # representable datetime range rather than shorten them.
                start=datetime.now(timezone.utc)
                representable=(datetime.max.replace(tzinfo=timezone.utc)-start).total_seconds()-1
                until=(start+timedelta(seconds=min(delay,representable))).isoformat()
                connection.execute('INSERT INTO provider_cooldowns VALUES (?,?) ON CONFLICT(provider_id) DO UPDATE SET until_at=max(until_at,excluded.until_at)',(reservation.provider_id,until))
            unknown = result.calculated_cost is None and result.provider_reported_cost is None
            connection.execute('UPDATE usage SET record=?,uncertain=? WHERE id=?',
                               (encode(asdict(result)), int(uncertain and unknown), reservation.id))
            if entry is not None:
                self._put(connection, key, entry)
            return result

    def recover(self, connection, job_id=None):
        ledger = self.load(connection, 'WHERE record IS NULL AND job_id=?' if job_id else 'WHERE record IS NULL', (job_id,) if job_id else ())
        for item in ledger.outstanding():
            batch = connection.execute('SELECT batch_key FROM usage WHERE id=?',(item.id,)).fetchone()[0]
            retry = bool(batch and connection.execute('SELECT 1 FROM usage WHERE job_id=? AND batch_key=? AND id<>? AND timestamp<=?',(item.job_id,batch,item.id,item.timestamp.isoformat())).fetchone())
            result = ledger.settle(item, duration=None, retry=retry, error=ErrorCode.CONNECTION)
            connection.execute('UPDATE usage SET record=?,uncertain=1 WHERE id=?', (encode(asdict(result)), item.id))

    def records(self, job_id=None):
        with self.db.transaction() as connection:
            return self.load(connection, 'WHERE job_id=?' if job_id else '', (job_id,) if job_id else ()).records()

    def summary(self, job_id=None, since=None):
        with self.db.transaction() as connection:
            return self.load(connection,'WHERE job_id=?' if job_id else '',(job_id,) if job_id else ()).summary() if not since else self.load(connection,'WHERE timestamp>=?',(since,)).summary()

    def reconcile_billing(self, request_id, cost, source):
        with self.db.transaction(True) as connection:
            ledger = self.load(connection,'WHERE id=?',(request_id,))
            ledger.record_actual_billing(request_id,cost,source)
            result = ledger.records()[0]
            connection.execute('UPDATE usage SET record=?,uncertain=0 WHERE id=?',(encode(asdict(result)),request_id))
            return asdict(result)

    def details(self, job_id=None, since=None):
        conditions, args = [], []
        if job_id:
            conditions.append('job_id=?'); args.append(job_id)
        if since:
            conditions.append('timestamp>=?'); args.append(since)
        clause = 'WHERE ' + ' AND '.join(conditions) if conditions else ''
        with self.db.transaction() as connection:
            ledger = self.load(connection, clause, args)
            uncertain = sum(row['uncertain'] for row in connection.execute('SELECT uncertain FROM usage ' + clause, args))
            groups = {}
            for item in ledger.records():
                key = (item.reservation.provider_id,item.reservation.model)
                group = groups.setdefault(key,UsageLedger())
                group._records[item.reservation.id] = item
            breakdown = [{'provider_id':provider,'model':model,'usage':asdict(group.summary())}
                         for (provider,model),group in sorted(groups.items())[:100]]
            limits=budget(setting(connection,'budget'))
            remaining=None
            if limits.monthly is not None:
                monthly=ledger if not job_id and since==now()[:7] else self.load(connection,'WHERE timestamp>=?',(now()[:7],))
                charges=[r.guard_cost for r in monthly.records() if r.reservation.metered]
                charges.extend(r.estimated_cost for r in monthly.outstanding() if r.metered)
                if all(c is not None and c.currency==limits.currency for c in charges):
                    remaining=asdict(Money(max(Decimal(0),limits.monthly-sum((c.amount for c in charges),Decimal(0))),limits.currency))
            return {'usage': asdict(ledger.summary()), 'outstanding_count': len(ledger.outstanding()), 'uncertain_requests': uncertain,
                    'outstanding_estimates': [asdict(r.estimated_cost) if r.estimated_cost else None for r in ledger.outstanding()][:100],
                    'provider_breakdown':breakdown,'remaining_monthly':remaining}

    def completed_averages(self, since=None):
        """Calculated costs only, grouped by unique completed item and currency."""
        with self.db.transaction() as connection:
            items = {}
            for job in connection.execute("SELECT id,pair_id,snapshot FROM jobs WHERE state='completed' AND updated>=?",(since or '',)):
                key = (decode(job['snapshot'])['pair']['media_kind'],job['pair_id'])
                charges = items.setdefault(key,[])
                records = self.load(connection,'WHERE job_id=?',(job['id'],)).records()
                charges.extend(r.calculated_cost for r in records)
                if not records:
                    charges.append(None)
        groups = {}
        unknown = {'episode':0,'movie':0}
        for (kind,_),charges in items.items():
            if any(c is None for c in charges) or len({c.currency for c in charges})!=1:
                unknown[kind] += 1
                continue
            group = groups.setdefault((kind,charges[0].currency),[])
            group.append(sum(c.amount for c in charges))
        return {'calculated':[{'media_kind':kind,'currency':currency,'known_items':len(c),'average':str(sum(c)/len(c))}
                              for (kind,currency),c in groups.items()],'unknown_items':unknown}

    def get(self, key):
        with self.db.transaction() as connection:
            row = connection.execute('SELECT data,checksum FROM batches WHERE key=?', (key,)).fetchone()
        if row:
            try:
                value = decode(self.cipher.decrypt(row['data']))
                if fingerprint(value) == row['checksum'] and value.get('key') == key:
                    return value['entry']
            except (InvalidToken, ValueError, AttributeError, KeyError):
                pass
        return None

    def _put(self, connection, key, entry):
        value = {'key': key, 'entry': entry}
        encrypted = self.cipher.encrypt(encode(value).encode('utf8'))
        connection.execute('INSERT OR REPLACE INTO batches VALUES (?,?,?,?)', (key, encrypted, fingerprint(value), now()))

    def put(self, key, entry):
        with self.db.transaction(True) as connection:
            self._put(connection, key, entry)

    def cache_stats(self):
        with self.db.transaction() as connection:
            count, size = connection.execute('SELECT count(*),coalesce(sum(length(data)),0) FROM batches').fetchone()
        return {'entries': count, 'bytes': size}
