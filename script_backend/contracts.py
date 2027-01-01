"""Versioned API input and output contracts. Secret inputs are write-only."""
from typing import Literal
from decimal import Decimal
from datetime import date
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from script_engine.providers import ProviderKind
from script_engine.contracts import TimingStrategy


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


class Login(StrictModel):
    owner_token: SecretStr


class AccountLogin(StrictModel):
    username: str = Field(max_length=64)
    password: SecretStr = Field(max_length=128)
    remember: bool = False


class AccountSetup(StrictModel):
    username: str = Field(max_length=64)
    password: SecretStr = Field(max_length=128)
    confirmation: SecretStr = Field(max_length=128)


class AccountChange(StrictModel):
    current_password: SecretStr = Field(max_length=128)
    username: str | None = Field(default=None,max_length=64)
    password: SecretStr | None = Field(default=None,max_length=128)
    confirmation: SecretStr | None = Field(default=None,max_length=128)


class Preferences(StrictModel):
    suffix: str = Field(pattern=r'^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$')
    concurrency: int = Field(ge=1,le=4)
    review: bool = False
    timing: TimingStrategy = TimingStrategy.ENGLISH
    max_requests: int = Field(default=250,ge=1,le=5000)
    batch_size: int = Field(default=16,ge=1,le=50)
    context_cues: int = Field(default=2,ge=0,le=10)


class Mode(StrictModel):
    mode: Literal['manual','automatic']
    allow_paid: bool = False
    acknowledge_unlimited: bool = False


class Budget(StrictModel):
    currency: str = Field(default='USD',pattern=r'^[A-Z]{3}$')
    job: Decimal | None = Field(default=None,ge=0,max_digits=18,decimal_places=8)
    monthly: Decimal | None = Field(default=None,ge=0,max_digits=18,decimal_places=8)


class Provider(StrictModel):
    kind: ProviderKind
    model: str | None = Field(default=None,max_length=250)
    endpoint: str | None = Field(default=None,max_length=500)
    timeout_seconds: float = Field(default=45,gt=0,le=600)
    json_mode: bool = True
    legacy_max_tokens: bool = False
    allow_insecure_http: bool = False
    metered: bool = True
    upstream: str | None = Field(default=None,max_length=250)
    model_revision: str = Field(default='',max_length=250)
    accepted_resolved_models: list[str] = Field(default_factory=list,max_length=20)
    enabled: bool = True


class ProviderDraft(Provider):
    secret: SecretStr|None=None
    verification: str|None=Field(default=None,max_length=512)


class ProviderView(Provider):
    id: str
    credential_present: bool
    connection_status: str = 'unverified'
    connection_checked_at: str | None = None
    connection_evidence: dict | None = None
    connection_error: str | None = None
    discovered_models: list[str] = Field(default_factory=list)
    reasoning_levels: dict[str,list[str]] = Field(default_factory=dict)


class Credential(StrictModel):
    secret: SecretStr


class Active(StrictModel):
    provider_id: str = Field(max_length=80)
    model: str = Field(min_length=1,max_length=250)


class Price(StrictModel):
    currency: str = Field(pattern=r'^[A-Z]{3}$')
    source: str = Field(min_length=1,max_length=250)
    effective_date: date
    input_per_million: Decimal = Field(gt=0,max_digits=18,decimal_places=8)
    output_per_million: Decimal = Field(gt=0,max_digits=18,decimal_places=8)
    cached_per_million: Decimal | None = Field(default=None,ge=0,max_digits=18,decimal_places=8)
    cache_write_per_million: Decimal | None = Field(default=None,ge=0,max_digits=18,decimal_places=8)
    off_peak_factor: Decimal | None = Field(default=None,gt=0,le=1,max_digits=9,decimal_places=8)
    peak_weekdays: list[int] = Field(default_factory=list,max_length=7)
    peak_windows_utc: list[tuple[int,int]] = Field(default_factory=list,max_length=24)


class EngineSettings(StrictModel):
    budget: Budget
    review: bool = False
    timing: TimingStrategy
    max_requests: int=Field(ge=1,le=5000)
    batch_size: int=Field(ge=1,le=50)
    context_cues: int=Field(ge=0,le=10)
    provider_id: str|None=Field(default=None,max_length=80)
    provider: ProviderDraft|None=None
    activate: bool=False
    clear_active: bool=False
    price: Price|None=None
    pricing_model: str | None = Field(default=None,max_length=250)
    reasoning_effort: Literal['default','low','medium','high'] | None = None
    reasoning_model: str | None = Field(default=None,max_length=250)


class BillingEvidence(StrictModel):
    currency: str = Field(pattern=r'^[A-Z]{3}$')
    amount: Decimal = Field(ge=0,max_digits=18,decimal_places=8)
    source: str = Field(min_length=1,max_length=250)


class Admission(StrictModel):
    scope_id: str = Field(min_length=1,max_length=120)
    approved: bool = True
    allow_paid: bool = False
    reprocess: bool = False
    acknowledge_unmatched: bool = False


class Action(StrictModel):
    approved: bool = False
    allow_uncertain: bool = False
    refresh_budget: bool = False
    refresh_pricing: bool = False
    max_requests: int | None = Field(default=None,ge=1,le=5000)


class ProgressView(StrictModel):
    job_id: str
    stage: str
    completed: int
    total: int
    requests: int
    cached_batches: int
    request_retries: int = Field(default=0, ge=0)


class ScopeView(StrictModel):
    kind: Literal['episode','season','series','movie','collection']
    reference: str
    pair_ids: list[str]


class AuthorizationView(StrictModel):
    authorized_at: str
    mode: Literal['manual','automatic']
    trigger: Literal['manual','new-eligible']
    approved: bool
    allow_paid: bool
    allow_reprocess: bool
    acknowledge_unmatched: bool
    allow_uncertain_retries: bool
    provider_id: str
    model: str
    policy_enabled_at: str | None = None
    eligibility_at: str | None = None
    budget: Budget | None = None
    pricing: dict | None = None
    scope: ScopeView | None = None
    max_requests: int | None = None
    recovery: dict | None = None


class OptionsView(StrictModel):
    suffix: str
    timing: TimingStrategy
    review: bool
    max_requests: int
    batch_size: int = 8
    context_cues: int = 2
    reasoning_effort: Literal['low','medium','high'] | None = None
    verified_efforts: list[str] = Field(default_factory=list)


class ReceiptView(StrictModel):
    path: str
    sha256: str
    cue_count: int
    input_fingerprint: str
    quality_verified: bool
    warning_count: int | None = None
    discrepancy_count: int | None = None
    cached_batches: int | None = None


class MoneyView(StrictModel):
    amount: Decimal
    currency: str


class TokenView(StrictModel):
    input: int | None
    output: int | None
    cached_input: int | None
    reasoning: int | None
    cache_write: int | None


class UsageTotals(StrictModel):
    requests: int
    retries: int
    duration_seconds: float | None
    provider_tokens: TokenView
    estimated_tokens: TokenView
    known_estimated_request_cost: MoneyView | None
    unknown_estimate_requests: int
    known_calculated_cost: MoneyView | None
    unknown_calculated_requests: int
    known_provider_reported_cost: MoneyView | None
    unknown_provider_reported_requests: int
    actual_billing: MoneyView | None
    unknown_actual_billing_requests: int


class UsageView(StrictModel):
    usage: UsageTotals
    outstanding_count: int
    uncertain_requests: int
    outstanding_estimates: list[MoneyView | None]
    completed_item_averages: dict | None = None
    provider_breakdown: list[dict] = Field(default_factory=list)
    remaining_monthly: MoneyView | None = None


class ErrorDetail(StrictModel):
    code: str
    parameters: dict


class ErrorEnvelope(StrictModel):
    error: ErrorDetail


class JobView(StrictModel):
    id: str
    pair_id: str
    state: Literal['queued','preparing','processing','paused','interrupted','completed','failed','cancelled','awaiting-authorization','blocked-budget','blocked-prerequisites']
    error: str | None
    created: str
    updated: str
    command: str | None
    priority: int = 0
    retry_at: str | None = None
    retry_count: int = 0
    provider_id: str
    provider_kind: str | None = None
    model: str
    media: dict[str,str | None] | None = None
    scope: ScopeView
    authorization: AuthorizationView
    budget: Budget
    options: OptionsView
    progress: ProgressView | None
    receipt: ReceiptView | None
    events: list[dict] | None = None
    authorizations: list[AuthorizationView] | None = None
