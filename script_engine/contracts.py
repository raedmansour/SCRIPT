"""Processing scopes, explicit authorization, job settings and progress contracts."""
from __future__ import annotations
from dataclasses import dataclass,field
from enum import StrEnum
from pathlib import Path
import re

from .alignment import PairEvidence
from .accounting import BudgetLimits,Pricing
from .errors import EngineError,ErrorCode
from .providers import Selection,ProviderConfig,EFFORTS


class TimingStrategy(StrEnum):
    ENGLISH='english-authoritative'
    CONVERTED='english-converted'
    ARABIC='arabic-authoritative'


class ScopeKind(StrEnum):
    EPISODE='episode'
    SEASON='season'
    SERIES='series'
    MOVIE='movie'
    COLLECTION='collection'


class ProcessingMode(StrEnum):
    MANUAL='manual'
    AUTOMATIC='automatic'


class Trigger(StrEnum):
    MANUAL='manual'
    NEW_ELIGIBLE='new-eligible'
    DISCOVERY='discovery'
    SCAN='scan'
    BACKLOG='backlog'


@dataclass(frozen=True)
class Scope:
    kind: ScopeKind
    reference: str
    pair_ids: tuple[str,...]  # caller-expanded, never discovered by the engine

    def __post_init__(self):
        if not isinstance(self.kind,ScopeKind) or not self.reference or not self.pair_ids or any(not p for p in self.pair_ids) or len(set(self.pair_ids))!=len(self.pair_ids):
            raise EngineError(ErrorCode.CONFIGURATION,'Invalid processing scope.')


@dataclass(frozen=True)
class Authorization:
    """Trusted backend-issued authorization context, not an authentication implementation."""
    job_id: str
    scope: Scope
    provider_id: str
    model: str
    mode: ProcessingMode = ProcessingMode.MANUAL
    trigger: Trigger = Trigger.MANUAL
    approved: bool = False
    allow_paid: bool = False
    automatic_enabled: bool = False
    newly_eligible: tuple[str,...] = ()
    allow_reprocess: bool = False
    acknowledge_unmatched: bool = False
    allow_uncertain_retries: bool = False

    def check(self,job_id,pair_id,scope,provider: ProviderConfig,reprocess):
        approved=self.approved and self.job_id==job_id and self.scope==scope and pair_id in scope.pair_ids and self.provider_id==provider.id and self.model==provider.model
        if self.mode==ProcessingMode.MANUAL:
            approved=approved and self.trigger==Trigger.MANUAL
        elif self.mode==ProcessingMode.AUTOMATIC:
            approved=approved and self.automatic_enabled and self.trigger==Trigger.NEW_ELIGIBLE and pair_id in self.newly_eligible
        else:approved=False
        if not approved:raise EngineError(ErrorCode.UNAUTHORIZED,'The job and selected provider require explicit processing authorization.')
        if provider.metered and not self.allow_paid:raise EngineError(ErrorCode.UNAUTHORIZED,'Metered provider generation was not authorized.')
        if reprocess and not self.allow_reprocess:raise EngineError(ErrorCode.UNAUTHORIZED,'Reprocessing requires explicit authorization.')


@dataclass(frozen=True)
class RetryPolicy:
    attempts: int = 2
    initial_delay: float = .5
    maximum_delay: float = 30.
    def __post_init__(self):
        if not 1<=self.attempts<=5 or not 0<=self.initial_delay<=self.maximum_delay<=120:raise EngineError(ErrorCode.CONFIGURATION,'Invalid bounded retry policy.')


@dataclass(frozen=True)
class EngineOptions:
    timing: TimingStrategy = TimingStrategy.ENGLISH
    suffix: str = 'NOIR'
    batch_size: int = 16
    context_cues: int = 2
    glossary: tuple[tuple[str,str],...] = ()
    max_input_estimate: int = 12000
    max_output_tokens: int | None = None
    max_requests: int = 250
    line_limit: int = 48
    reading_speed: float = 20.
    review: bool = False
    retry: RetryPolicy = field(default_factory=RetryPolicy)
    reasoning_effort: str | None = None
    verified_efforts: tuple[str,...] = ()

    def __post_init__(self):
        if self.max_output_tokens is None:
            # Allow longer edits and reasoning within the adaptive ceiling.
            object.__setattr__(self,'max_output_tokens',2100 if self.timing==TimingStrategy.ARABIC else 1600)
        if self.reasoning_effort is not None and self.reasoning_effort not in EFFORTS:
            raise EngineError(ErrorCode.CONFIGURATION,'Invalid reasoning effort.')
        if any(level not in EFFORTS for level in self.verified_efforts):
            raise EngineError(ErrorCode.CONFIGURATION,'Invalid model reasoning capabilities.')
        if not isinstance(self.timing,TimingStrategy) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,31}',self.suffix) or not 1<=self.batch_size<=50 or not 0<=self.context_cues<=10 or not 500<=self.max_input_estimate<=100_000 or not 100<=self.max_output_tokens<=32_000 or not 1<=self.max_requests<=5000 or not 20<=self.line_limit<=48 or not 0<self.reading_speed<=50 or len(self.glossary)>100 or any(len(k)>200 or len(v)>200 or not k.strip() or not v.strip() for k,v in self.glossary):
            raise EngineError(ErrorCode.CONFIGURATION,'Invalid engine limits, glossary, timing strategy, or output suffix.')


@dataclass(frozen=True)
class Job:
    id: str
    pair_id: str
    scope: Scope
    arabic_path: Path = field(repr=False)
    english_path: Path = field(repr=False)
    selection: Selection
    authorization: Authorization
    evidence: PairEvidence
    options: EngineOptions = field(default_factory=EngineOptions)
    budget: BudgetLimits = field(default_factory=BudgetLimits)
    pricing: Pricing | None = None
    reprocess: bool = False
    expected_hashes: tuple[str,str] | None = None


@dataclass(frozen=True)
class Progress:
    job_id: str
    stage: str
    completed: int = 0
    total: int = 0
    requests: int = 0
    cached_batches: int = 0
