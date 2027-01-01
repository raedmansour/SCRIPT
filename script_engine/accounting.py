"""Provider-neutral token and spending records. Unknown values are never coerced to zero."""
from __future__ import annotations
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from threading import RLock
from uuid import uuid4
import re

from .errors import EngineError, ErrorCode


def _nonnegative(value: Decimal | None) -> bool:
    return value is None or isinstance(value,Decimal) and value.is_finite() and value>=0


@dataclass(frozen=True)
class Tokens:
    input: int | None = None
    output: int | None = None  # billable output, including reasoning if reported in addition to text
    cached_input: int | None = None
    reasoning: int | None = None
    cache_write: int | None = None

    def __post_init__(self):
        if any(v is not None and (type(v) is not int or v<0) for v in (self.input,self.output,self.cached_input,self.reasoning,self.cache_write)):
            raise ValueError('Invalid token count.')
        if self.input is not None and (self.cached_input or 0)+(self.cache_write or 0)>self.input:
            raise ValueError('Cache token counts exceed input.')
        if self.output is not None and self.reasoning is not None and self.reasoning>self.output:
            raise ValueError('Reasoning token count exceeds total output.')


@dataclass(frozen=True)
class Money:
    amount: Decimal
    currency: str
    def __post_init__(self):
        if not _nonnegative(self.amount) or self.amount is None or not re.fullmatch(r'[A-Z]{3}',self.currency):
            raise ValueError('Invalid monetary value.')


@dataclass(frozen=True)
class Pricing:
    provider_id: str
    model: str
    currency: str
    source: str
    effective_date: date
    input_per_million: Decimal
    output_per_million: Decimal
    cached_per_million: Decimal | None = None
    cache_write_per_million: Decimal | None = None
    off_peak_factor: Decimal | None = None
    peak_weekdays: tuple[int,...] = ()
    peak_windows_utc: tuple[tuple[int,int],...] = ()

    def __post_init__(self):
        if not self.provider_id or not self.model or not self.source or not isinstance(self.effective_date,date) or not re.fullmatch(r'[A-Z]{3}',self.currency) or self.input_per_million is None or self.output_per_million is None or not all(_nonnegative(v) for v in (self.input_per_million,self.output_per_million,self.cached_per_million,self.cache_write_per_million)):
            raise ValueError('Invalid pricing configuration.')
        if self.off_peak_factor is not None:
            if not _nonnegative(self.off_peak_factor) or not 0<self.off_peak_factor<=1 or not self.peak_weekdays or not self.peak_windows_utc:
                raise ValueError('Invalid time-based pricing factor.')
            if any(type(day) is not int or not 0<=day<=6 for day in self.peak_weekdays) or any(type(start) is not int or type(end) is not int or not 0<=start<end<=24 for start,end in self.peak_windows_utc):
                raise ValueError('Invalid UTC peak pricing schedule.')
        elif self.peak_weekdays or self.peak_windows_utc:
            raise ValueError('A peak schedule requires an off-peak factor.')

    def calculate(self,tokens: Tokens,*,at: datetime|None=None,duration: float|None=None) -> Money | None:
        if tokens.input is None or tokens.output is None:return None
        cached,write=tokens.cached_input,tokens.cache_write
        cached_rate=self.cached_per_million;write_rate=self.cache_write_per_million
        # If a differentiated rate applies, missing breakdown is unknown, not free.
        if cached is None and cached_rate!=self.input_per_million:return None
        if write is None and write_rate!=self.input_per_million:return None
        if (cached or 0)>0 and cached_rate is None:return None
        if (write or 0)>0 and write_rate is None:return None
        cached=cached or 0;write=write or 0
        value=(Decimal(tokens.input-cached-write)*self.input_per_million+Decimal(cached)*(cached_rate or Decimal(0))+Decimal(write)*(write_rate or Decimal(0))+Decimal(tokens.output)*self.output_per_million)/Decimal(1_000_000)
        # Always reserve at peak rates. Apply an off-peak discount to calculated
        # usage only if the entire known short request lies outside peak hours.
        # Unmodelled holiday exceptions conservatively retain the peak amount.
        if self.off_peak_factor is not None and at is not None and at.tzinfo is not None and duration is not None and 0<=duration<3600:
            start=at.astimezone(timezone.utc);end=start+timedelta(seconds=duration)
            def peak(stamp):return stamp.weekday() in self.peak_weekdays and any(a<=stamp.hour<b for a,b in self.peak_windows_utc)
            if not peak(start) and not peak(end):value*=self.off_peak_factor
        return Money(value,self.currency)

    def reserve_estimate(self,tokens: Tokens) -> Money | None:
        if tokens.input is None or tokens.output is None:return None
        # Assume no cache discount and reserve the most expensive configured input class.
        rate=max(v for v in (self.input_per_million,self.cached_per_million,self.cache_write_per_million) if v is not None)
        return Money((Decimal(tokens.input)*rate+Decimal(tokens.output)*self.output_per_million)/Decimal(1_000_000),self.currency)


@dataclass(frozen=True)
class BudgetLimits:
    currency: str = 'USD'
    job: Decimal | None = None
    monthly: Decimal | None = None
    def __post_init__(self):
        if not re.fullmatch(r'[A-Z]{3}',self.currency) or not _nonnegative(self.job) or not _nonnegative(self.monthly):raise ValueError('Invalid spending limits.')


@dataclass(frozen=True)
class Reservation:
    id: str
    job_id: str
    provider_id: str
    model: str
    timestamp: datetime
    metered: bool
    estimated_tokens: Tokens
    estimated_cost: Money | None


@dataclass(frozen=True)
class UsageRecord:
    reservation: Reservation
    duration_seconds: float | None
    retry: bool
    provider_tokens: Tokens | None
    calculated_cost: Money | None
    provider_reported_cost: Money | None
    actual_billing: Money | None = None
    error: ErrorCode | None = None
    resolved_model: str | None = None
    upstream: str | None = None
    billing_source: str | None = None
    phase: str | None = None
    response_detail: str | None = None

    @property
    def guard_cost(self) -> Money | None:
        if self.actual_billing is not None:return self.actual_billing
        known=[v for v in (self.calculated_cost,self.provider_reported_cost) if v is not None]
        if not known:return self.reservation.estimated_cost
        if len({v.currency for v in known})>1:return None
        return max(known,key=lambda v:v.amount)


@dataclass(frozen=True)
class UsageSummary:
    requests: int
    retries: int
    duration_seconds: float | None
    provider_tokens: Tokens
    estimated_tokens: Tokens
    known_estimated_request_cost: Money | None
    unknown_estimate_requests: int
    known_calculated_cost: Money | None
    unknown_calculated_requests: int
    known_provider_reported_cost: Money | None
    unknown_provider_reported_requests: int
    actual_billing: Money | None
    unknown_actual_billing_requests: int


class UsageLedger:
    """Shared in-memory accounting. Future storage may implement the same reservation contract."""
    def __init__(self, clock=lambda:datetime.now(timezone.utc)):
        self._clock=clock;self._lock=RLock();self._outstanding={};self._records={}

    def reserve(self,job_id,provider_id,model,estimated_tokens,pricing,limits,*,metered):
        with self._lock:
            now=self._clock();estimate=pricing.reserve_estimate(estimated_tokens) if pricing else None
            if metered and (limits.job is not None or limits.monthly is not None):
                if estimate is None:
                    raise EngineError(ErrorCode.MISSING_MODEL_PRICING,'A spending limit requires known model pricing.')
                if estimate.currency!=limits.currency:
                    raise EngineError(ErrorCode.PRICING_CURRENCY_MISMATCH,'Model pricing must use the budget currency.')
                all_costs=[(r.reservation,r.guard_cost) for r in self._records.values()]+[(r,r.estimated_cost) for r in self._outstanding.values()]
                for limit,predicate in [(limits.job,lambda r:r.job_id==job_id),(limits.monthly,lambda r:(r.timestamp.year,r.timestamp.month)==(now.year,now.month))]:
                    if limit is None:continue
                    total=Decimal(0)
                    for r,cost in all_costs:
                        if not r.metered or not predicate(r):continue
                        if cost is None or cost.currency!=limits.currency:
                            raise EngineError(ErrorCode.UNKNOWN_SPENDING,'Outstanding or historical spending is unknown in this budget currency.')
                        total+=cost.amount
                    if total+estimate.amount>limit:
                        raise EngineError(ErrorCode.BUDGET,'Estimated request would exceed the configured spending limit.')
            reservation=Reservation(uuid4().hex,job_id,provider_id,model,now,metered,estimated_tokens,estimate)
            self._outstanding[reservation.id]=reservation
            return reservation

    def release_unsent(self,reservation):
        with self._lock:self._outstanding.pop(reservation.id,None)

    def settle(self,reservation,*,duration, retry, tokens=None, pricing=None,reported_cost=None,error=None,resolved_model=None,upstream=None,phase=None,response_detail=None):
        with self._lock:
            if self._outstanding.pop(reservation.id,None)!=reservation:raise ValueError('Unknown accounting reservation.')
            calculated=pricing.calculate(tokens,at=reservation.timestamp,duration=duration) if pricing and tokens else None
            record=UsageRecord(reservation,duration,retry,tokens,calculated,reported_cost,error=error,resolved_model=resolved_model,upstream=upstream,phase=phase,response_detail=response_detail)
            self._records[reservation.id]=record
            return record

    def record_actual_billing(self,request_id: str,cost: Money,source: str):
        """Only caller-supplied independently reconciled billing, never a provider estimate."""
        if not source.strip():raise ValueError('A billing evidence source is required.')
        with self._lock:
            if request_id not in self._records:raise ValueError('Unknown request ID.')
            self._records[request_id]=replace(self._records[request_id],actual_billing=cost,billing_source=source)

    def records(self,job_id=None):
        with self._lock:return tuple(r for r in self._records.values() if job_id is None or r.reservation.job_id==job_id)

    def outstanding(self):
        with self._lock:return tuple(self._outstanding.values())

    def summary(self,job_id=None):
        rows=self.records(job_id)
        def token_sum(source):
            vals=[source(r) for r in rows]; names=('input','output','cached_input','reasoning','cache_write')
            return Tokens(**{n:sum(getattr(v,n) for v in vals) if vals and all(v is not None and getattr(v,n) is not None for v in vals) else None for n in names})
        def cost_sum(source):
            vals=[source(r) for r in rows];known=[v for v in vals if v is not None]
            return (Money(sum(v.amount for v in known),known[0].currency) if known and len({v.currency for v in known})==1 else None,len(vals)-len(known))
        est,eu=cost_sum(lambda r:r.reservation.estimated_cost);c,cu=cost_sum(lambda r:r.calculated_cost);p,pu=cost_sum(lambda r:r.provider_reported_cost);b,bu=cost_sum(lambda r:r.actual_billing)
        duration=sum(r.duration_seconds for r in rows) if all(r.duration_seconds is not None for r in rows) else None
        return UsageSummary(len(rows),sum(r.retry for r in rows),duration,token_sum(lambda r:r.provider_tokens),token_sum(lambda r:r.reservation.estimated_tokens),est,eu,c,cu,p,pu,b,bu)
