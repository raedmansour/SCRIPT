"""Typed owner automation routes and dedicated authenticated service webhook."""
from typing import Literal,Annotated
from fastapi import Depends,Header,Query
from pydantic import Field,ConfigDict,BaseModel
from base64 import b64decode
from binascii import Error as BinasciiError
from .contracts import StrictModel,JobView,TokenView,MoneyView,Active


class AutomationSettings(StrictModel):
    live_discovery: bool=True
    periodic_enabled: bool=True
    startup_scan: bool=True
    scan_minutes: int=Field(default=360,ge=1,le=525600)
    fallback_seconds: int=Field(default=60,ge=10,le=3600)
    metadata_probe_minutes: int=Field(default=15,ge=1,le=1440)
    stable_seconds: int=Field(default=2,ge=1,le=60)
    retry_minutes: int=Field(default=5,ge=1,le=525600)
    max_retries: int=Field(default=2,ge=0,le=5)
    provider_limits: dict[Annotated[str,Field(pattern=r'^[A-Za-z0-9_.-]{1,80}$')],Annotated[int,Field(ge=1,le=4)]]=Field(default_factory=dict,max_length=100)


class GeneralSettings(StrictModel):
    automation: AutomationSettings
    suffix: str=Field(pattern=r'^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$')
    concurrency: int=Field(ge=1,le=4)


class MediaRoots(StrictModel):
    roots: list[str]=Field(max_length=50)


class ScopeRequest(StrictModel):
    kind: Literal['episode','season','series','movie','collection']
    work_ids: list[Annotated[str,Field(min_length=1,max_length=120)]]=Field(default_factory=list,max_length=100)
    item_ids: list[Annotated[str,Field(min_length=1,max_length=120)]]=Field(default_factory=list,max_length=100)
    season: int|None=Field(default=None,ge=0,le=9999)
    reprocess: bool=False
    acknowledge_unmatched: bool=False


class ScopeAdmission(ScopeRequest):
    request_id: str=Field(pattern=r'^[A-Za-z0-9_.:-]{1,120}$')
    approved: bool=True
    allow_paid: bool=False
    priority: bool=False
    direct: bool=False


class Choice(StrictModel):
    name: str|None=Field(default=None,min_length=1,max_length=260)
    digest: str|None=Field(default=None,pattern=r'^[a-f0-9]{64}$')


class SubtitleUpload(StrictModel):
    filename: str=Field(max_length=260)
    data: str=Field(max_length=13333336)


class Priority(StrictModel):
    priority: bool


class WebhookIdentity(BaseModel):
    model_config=ConfigDict(extra='ignore')
    id: int=Field(ge=0)


class MediaWebhook(BaseModel):
    model_config=ConfigDict(extra='ignore')
    eventType: str=Field(max_length=80)
    series: WebhookIdentity|None=None
    movie: WebhookIdentity|None=None
    episodeFile: WebhookIdentity|None=None
    movieFile: WebhookIdentity|None=None
    episodes: list[WebhookIdentity]=Field(default_factory=list,max_length=500)


class AdmissionItem(StrictModel):
    item_ids:list[str]
    file_id:str|None=None
    pair_id:str|None=None
    job_id:str|None=None
    code:str|None=None


class ScopeResult(StrictModel):
    total:int
    counts:dict[str,int]
    accepted:list[AdmissionItem]
    skipped:list[AdmissionItem]
    blocked:list[AdmissionItem]


class AdmissionResult(ScopeResult):
    request_id:str


class EstimateView(StrictModel):
    file_id:str
    translation_requests:int|None=None
    estimated_tokens:TokenView|None=None
    estimated_cost:MoneyView|None=None
    code:str|None=None


class PreviewResult(ScopeResult):
    eligible_pairs:int
    pairs:list[AdmissionItem]
    estimates:list[EstimateView]
    provider:Active|None
    estimated_cost:MoneyView|None=None
    excludes_review_cost_and_retries:bool=True


class ScanAck(StrictModel):
    queued:bool
    coalesced:bool


class StatusView(StrictModel):
    scheduler:dict
    watcher:str
    settings:AutomationSettings
    mode:Literal['manual','automatic']
    automatic_policy_valid:bool
    stabilizing_files:int
    pending_notifications:int
    metrics:dict[str,int]
    queue_active:int=0
    queue_waiting:int=0


def attach(router,public,automation,owner,manager):
    @router.get('/automation/settings',response_model=AutomationSettings)
    def settings():
        return automation.configuration()

    @router.put('/automation/settings',response_model=AutomationSettings)
    def configure(body:AutomationSettings):
        return automation.configure(body.model_dump())

    @router.put('/settings/general')
    def general(body:GeneralSettings):
        automation.configure(body.automation.model_dump(),{'suffix':body.suffix,'concurrency':body.concurrency})
        return automation.service.settings()

    @router.get('/settings/roots')
    def roots():
        return {'input_roots':[str(p) for p in automation.service.config.input_roots],'output_roots':[str(p) for p in automation.service.config.output_roots],'editable_roots':automation.service.media_roots()}

    @router.put('/settings/roots')
    def save_roots(body:MediaRoots):
        with automation.lock:
            automation.service.save_media_roots(body.roots)
            automation.watcher.close()
            automation.watcher.roots=automation.service.config.input_roots
            automation.discovery.refresh_index()
            automation.discovery.reconcile(origin='baseline',force=True)
        automation.wake.set()
        return roots()

    @router.get('/automation/status',response_model=StatusView)
    def status():
        return automation.status()

    @router.post('/automation/scan',status_code=202,response_model=ScanAck)
    def scan():
        return automation.request_scan()

    @router.post('/automation/refresh')
    def refresh():
        return automation.refresh_library()

    @router.get('/automation/history')
    def history(offset:int=Query(0,ge=0,le=1000000),limit:int=Query(50,ge=1,le=100)):
        return automation.history(offset,limit)

    @router.get('/automation/admissions')
    def admissions(offset:int=Query(0,ge=0,le=1000000),limit:int=Query(50,ge=1,le=100)):
        return automation.history(offset,limit,admissions=True)

    @router.post('/automation/scope-preview',response_model=PreviewResult)
    def preview(body:ScopeRequest):
        return automation.preview(body.model_dump())

    @router.post('/automation/admit',status_code=202,response_model=AdmissionResult)
    def admit(body:ScopeAdmission,actor:Annotated[str,Depends(owner)]):
        return automation.admit(body.model_dump(),actor)

    @router.put('/library/files/{id}/selection/{language}')
    def select(id:str,language:Literal['enhanced','ar','en'],body:Choice):
        return automation.select(id,language,body.name,body.digest)

    @router.post('/library/files/{id}/upload/{language}')
    def upload(id:str,language:Literal['enhanced','ar','en'],body:SubtitleUpload):
        try:
            data=b64decode(body.data,validate=True)
        except (ValueError,BinasciiError):
            from .service import fail
            fail('invalid_subtitle')
        return automation.upload(id,language,body.filename,data)

    @router.put('/jobs/{id}/priority',response_model=JobView)
    def priority(id:str,body:Priority):
        return manager.prioritize(id,body.priority)

    @public.post('/automation/events/{service}',status_code=202)
    def webhook(service:Literal['sonarr','radarr'],body:MediaWebhook,token:str|None=Header(default=None,alias='X-Script-Webhook-Token'),authorization:str|None=Header(default=None)):
        if token is None and authorization and authorization.startswith('Basic ') and len(authorization)<=600:
            try:
                username,password=b64decode(authorization[6:],validate=True).decode('ascii').split(':',1)
                if username=='script':token=password
            except (ValueError,UnicodeError,BinasciiError):
                pass
        identity=body.series if service=='sonarr' else body.movie
        ids=sorted({entry.id for entry in body.episodes})
        file=body.episodeFile if service=='sonarr' else body.movieFile
        return automation.handle_webhook(service,identity.id if identity else None,body.eventType,token,{'file':file.id if file else None,'episodes':ids})
