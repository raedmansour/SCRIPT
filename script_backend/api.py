"""FastAPI application factory. Business state lives in dedicated services."""
from contextlib import asynccontextmanager
from dataclasses import asdict
from typing import Annotated, Literal
import sqlite3
import asyncio
import os
from pathlib import Path
from base64 import b64decode
from pydantic import BaseModel,Field,SecretStr

from fastapi import FastAPI, APIRouter, Depends, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.responses import Response
from hashlib import sha256
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.exceptions import HTTPException
from starlette.concurrency import run_in_threadpool
from script_engine.errors import EngineError, Cancellation
from script_engine.accounting import Money
from .contracts import Login, Preferences, Mode, Budget, Provider, ProviderDraft, ProviderView, EngineSettings, Credential, Active, Price, BillingEvidence, Admission, Action, JobView, UsageView, ErrorEnvelope
from . import __version__
from .releases import ReleaseCheck
from .model_pricing import current_price
from .db import encode, decode, now, setting
from .security import Config
from .service import Service, fail
from .jobs import JobManager
from .accounts import Accounts, SESSION_COOKIE
from .contracts import AccountLogin, AccountSetup, AccountChange
from .backups import MAX_ARCHIVE,MAX_LEGACY_BODY


def json_data(value):
    # Keep exact Decimal monetary representations as strings.
    return decode(encode(value))


def problem(code, status):
    return JSONResponse({'error':{'code':str(code),'parameters':{}}},status_code=status,headers={'Cache-Control':'no-store'})


class BodyLimit:
    def __init__(self, app, limit=64*1024):
        self.app = app
        self.limit = limit

    async def __call__(self, scope, receive, send):
        if scope['type']!='http':
            return await self.app(scope,receive,send)
        limit=14_000_000 if '/upload/' in scope.get('path','') and scope.get('path','').startswith('/api/v1/library/files/') else self.limit
        size = 0
        messages = []
        started = False
        if scope['method'] in ('POST','PUT','PATCH','DELETE') and scope.get('path')!='/api/v1/backups/restore':
            while True:
                message = await receive()
                if message['type']=='http.disconnect':
                    return
                size += len(message.get('body',b''))
                if size > limit or len(messages)>1024:
                    return await problem('request_too_large',413)(scope,receive,send)
                messages.append(message)
                if not message.get('more_body',False):
                    break
        async def replay():
            if messages:
                return messages.pop(0)
            return await receive()
        async def private_send(message):
            nonlocal started
            if message['type']=='http.response.start':
                started = True
                message['headers'] = [(k,v) for k,v in message['headers'] if k.lower()!=b'cache-control']
                message['headers'].append((b'cache-control',b'no-store'))
                message['headers'].append((b'x-content-type-options',b'nosniff'))
            await send(message)
        try:
            return await self.app(scope,replay,private_send)
        except Exception:
            if started:
                raise RuntimeError('Response interrupted') from None
            return await problem('internal_error',500)(scope,replay,private_send)


Offset = Annotated[int,Query(ge=0,le=1000000)]
Limit = Annotated[int,Query(ge=1,le=100)]


def create_app(config=None, *, transport_factory=None, integration_transport_factory=None, background=True):
    config = config or Config.from_env()
    service = Service(config, transport_factory=transport_factory)
    accounts = Accounts(service.db)
    manager = JobManager(service)
    from .catalog import Catalog
    from .catalog_api import attach
    from .automation import Automation
    from .automation_api import attach as attach_automation
    catalog = Catalog(service,integration_transport_factory)
    automation = Automation(service,catalog,manager)

    @asynccontextmanager
    async def lifespan(app):
        manager.start(background=background)
        try:
            with service.db.transaction(True) as connection:
                connection.execute("UPDATE integrations SET status='error',error='synchronization_interrupted' WHERE status='synchronizing'")
            automation.start(background=background)
            app.state.ready = True
            yield
        finally:
            app.state.ready = False
            automation.close()
            manager.close()

    app = FastAPI(title='SCRIPT Backend',version=__version__,lifespan=lifespan,
                  responses={code:{'model':ErrorEnvelope} for code in (400,401,403,404,409,413,422,500,503)})
    app.add_middleware(BodyLimit)
    condition=asyncio.Condition()
    restore_transfer=asyncio.Lock()
    active_requests=0
    restoring=False

    @app.middleware('http')
    async def restore_gate(request,call_next):
        nonlocal active_requests
        restore_request=request.url.path=='/api/v1/backups/restore' and request.method=='POST'
        async with condition:
            if restoring:
                return problem('storage_unavailable',503)
            if not restore_request:
                active_requests+=1
        try:
            # Authenticate before reading or allocating a potentially large
            # archive, and before entering any restoration lock.
            if restore_request:
                try:
                    await run_in_threadpool(owner,request,await bearer(request))
                except EngineError as exc:
                    code=str(exc.code)
                    return problem(code,401 if code in ('authentication_required','invalid_credentials') else 403)
            return await call_next(request)
        finally:
            if not restore_request:
                async with condition:
                    active_requests-=1
                    condition.notify_all()

    app.state.service,app.state.manager = service,manager
    app.state.automation,app.state.catalog = automation,catalog
    app.state.ready = False

    @app.exception_handler(EngineError)
    async def engine_error(request,exc):
        code = str(exc.code)
        status = 401 if code in ('authentication_required','invalid_credentials') else 429 if code=='rate_limited' else 403 if code in ('unauthorized','csrf_rejected','setup_unavailable','secure_connection_required','inference_disabled') else 404 if code=='not_found' else 409 if code in (
            'duplicate','invalid_transition','uncertain_charge_authorization','cache_in_use','missing_prerequisites','source_changed','source_changed_requires_cancel','source_file_inaccessible','budget','provider_unavailable','publication_unverified','idempotency_conflict','retry_existing_job','mode_request_superseded') else 400
        return problem(code,status)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request,exc):
        return problem('invalid_request',422)

    @app.exception_handler(ValueError)
    async def value_error(request,exc):
        return problem('invalid_request',422)

    @app.exception_handler(sqlite3.OperationalError)
    async def database_error(request,exc):
        return problem('storage_unavailable',503)

    @app.exception_handler(sqlite3.IntegrityError)
    async def integrity_error(request,exc):
        return problem('conflict',409)

    @app.exception_handler(HTTPException)
    async def http_error(request,exc):
        return problem('not_found' if exc.status_code==404 else 'http_error',exc.status_code)

    @app.exception_handler(Exception)
    async def internal_error(request,exc):
        return problem('internal_error',500)

    bearer = HTTPBearer(auto_error=False)

    def local_request(request, *, allow_lan=False):
        hosts=('127.0.0.1','::1','localhost')
        if allow_lan:
            hosts+=tuple(host.strip() for host in os.environ.get('SCRIPT_LOCAL_HTTP_HOSTS','').split(',') if host.strip())
        return (request.client is not None and request.client.host in ('127.0.0.1','::1',*os.environ.get('SCRIPT_LOCAL_PROXY_PEERS','').split(',')) and
                request.url.hostname in hosts and
                not any(name in request.headers for name in ('forwarded','x-forwarded-for','x-forwarded-host','x-forwarded-proto')))

    def cookie_transport(request):
        if request.url.scheme!='https' and not local_request(request,allow_lan=True):
            fail('secure_connection_required')

    def csrf(request):
        origin=f'{request.url.scheme}://{request.url.netloc}'
        if request.headers.get('origin')!=origin or request.headers.get('x-script-request')!='1':
            fail('csrf_rejected')

    def setup_allowed(request):
        return bool(config.allow_local_setup and not config.owner_token and local_request(request))

    def owner(request: Request, credentials: Annotated[HTTPAuthorizationCredentials | None,Depends(bearer)]):
        if credentials:
            if len(credentials.credentials)>256:
                fail('authentication_required')
            return service.sessions.check(credentials.credentials)
        token=request.cookies.get(SESSION_COOKIE)
        if not token:
            fail('authentication_required')
        cookie_transport(request)
        actor=accounts.check(token)
        if request.method not in ('GET','HEAD','OPTIONS'):
            csrf(request)
        return actor

    public = APIRouter(prefix='/api/v1')
    protected = APIRouter(prefix='/api/v1',dependencies=[Depends(owner)])
    releases = ReleaseCheck()

    @protected.get('/version')
    def version():
        return releases.status()

    @public.get('/health')
    def health():
        return {'status':'ok','api_version':1}

    @public.get('/ready')
    def ready():
        try:
            with service.db.transaction() as connection:
                connection.execute('SELECT 1 FROM settings LIMIT 1')
            if app.state.ready and manager.lock.file:
                return {'status':'ready'}
        except sqlite3.Error:
            pass
        return problem('not_ready',503)

    @public.post('/auth/session')
    def login(body: Login):
        return service.sessions.create(body.owner_token.get_secret_value())

    @public.get('/auth/status')
    def account_status(request: Request):
        status=accounts.status()
        return {'initialized':status['initialized'],
                'setup_available':not status['initialized'] and not status['legacy_required'] and setup_allowed(request)}

    @public.post('/auth/setup',status_code=201)
    def account_setup(request: Request,body: AccountSetup):
        if not setup_allowed(request):
            fail('setup_unavailable')
        csrf(request)
        accounts.setup(body.username,body.password.get_secret_value(),body.confirmation.get_secret_value())
        return {'initialized':True}

    @public.post('/auth/login')
    def account_login(request: Request,body: AccountLogin):
        cookie_transport(request)
        csrf(request)
        token,seconds=accounts.login(body.username,body.password.get_secret_value(),body.remember,
                                     request.cookies.get(SESSION_COOKIE))
        response=JSONResponse({'authenticated':True,'role':'owner'})
        response.set_cookie(SESSION_COOKIE,token,max_age=seconds if body.remember else None,
                            httponly=True,secure=request.url.scheme=='https',samesite='strict',path='/api/v1')
        return response

    @protected.get('/auth/session')
    def session():
        return {'authenticated':True,'role':'owner'}

    @protected.delete('/auth/session')
    def logout(request: Request,actor: Annotated[str,Depends(owner)]):
        accounts.revoke(actor)
        response=JSONResponse({'revoked':True})
        response.delete_cookie(SESSION_COOKIE,path='/api/v1',httponly=True,samesite='strict',secure=request.url.scheme=='https')
        return response

    @protected.get('/auth/account')
    def current_account():
        return {'username':accounts.username()}

    @protected.put('/auth/account')
    def change_account(request: Request,body: AccountChange,actor: Annotated[str,Depends(owner)]):
        accounts.change(actor,body.current_password.get_secret_value(),body.username,
                        body.password.get_secret_value() if body.password is not None else None,
                        body.confirmation.get_secret_value() if body.confirmation is not None else None)
        response=JSONResponse({'changed':True})
        response.delete_cookie(SESSION_COOKIE,path='/api/v1',httponly=True,samesite='strict',secure=request.url.scheme=='https')
        return response

    @protected.get('/settings')
    def settings():
        return service.settings()

    @protected.put('/settings')
    def preferences(body: Preferences):
        service.preferences(body.model_dump(mode='json'))
        manager.wake.set()
        return service.settings()

    @protected.put('/settings/engine')
    def engine_settings(body:EngineSettings):
        from .db import setting,save_setting
        with service.db.transaction(True) as connection:
            prefs=setting(connection,'preferences')
            service.preferences({**prefs,**body.model_dump(mode='json',include={'review','timing','max_requests','batch_size','context_cues'})},connection=connection)
            service.set_budget(body.budget.model_dump(mode='json'),connection=connection)
            if body.provider is not None:
                if not body.provider_id:
                    fail('configuration')
                draft=body.provider
                service.save_provider_draft(body.provider_id,draft.model_dump(mode='json',exclude={'secret','verification'}),draft.secret.get_secret_value() if draft.secret is not None else None,draft.verification,connection=connection)
            if body.price is not None or body.activate or body.reasoning_effort is not None:
                if not body.provider_id:
                    fail('configuration')
                selected=service.get_provider(connection,body.provider_id)
                if not selected.model:
                    fail('configuration')
                if body.reasoning_effort is not None:
                    if body.reasoning_model is not None and body.reasoning_model != selected.model:
                        fail('configuration')
                    service.save_reasoning_effort(connection, selected, body.reasoning_effort)
                if body.price is not None:
                    if body.pricing_model is not None and body.pricing_model != selected.model:
                        fail('configuration')
                    service.set_price(body.provider_id,selected.model,body.price.model_dump(mode='json'),connection=connection)
                if body.activate:
                    service.select(body.provider_id,selected.model,require_verified_selection=True,connection=connection)
            if body.clear_active:
                save_setting(connection,'active',None)
        manager.wake.set()
        return service.settings()

    @protected.put('/processing-mode')
    def mode(body: Mode):
        return automation.mode(body.mode,True,True)

    @protected.put('/budget')
    def set_budget(body: Budget):
        service.set_budget(body.model_dump(mode='json'))
        return service.settings()['budget']

    @protected.get('/budget')
    def get_budget():
        return service.settings()['budget']

    @protected.get('/providers',response_model=list[ProviderView])
    def providers(offset: Offset=0,limit: Limit=50):
        return service.providers(offset,limit)

    @protected.put('/providers/{id}',response_model=ProviderView)
    def put_provider(id: str,body: ProviderDraft):
        return service.save_provider_draft(id,body.model_dump(mode='json',exclude={'secret','verification'}),body.secret.get_secret_value() if body.secret is not None else None,body.verification)

    @protected.put('/providers/{id}/credential')
    def set_credential(id: str,body: Credential):
        fail('integration_verification_required')

    @protected.delete('/providers/{id}/credential')
    def remove_credential(id: str):
        return service.credential(id,None)

    @protected.post('/providers/{id}/models')
    def models(id: str,offset: Offset=0,limit: Limit=50):
        values = service.discover_models(id,Cancellation())
        return {'items':[asdict(x) for x in values[offset:offset+limit]],'total':len(values)}

    @protected.post('/providers/{id}/connection-test')
    def test_connection(id: str,body: ProviderDraft|None=None):
        if body is None:
            return service.test_provider(id,Cancellation())
        return service.test_provider_draft(id,body.model_dump(mode='json',exclude={'secret','verification'}),body.secret.get_secret_value() if body.secret is not None else None,Cancellation())

    @protected.put('/selection')
    def selection(body: Active):
        return service.select(body.provider_id,body.model,require_verified_selection=True)

    @protected.delete('/selection')
    def deselect():
        from .db import save_setting
        with service.db.transaction(True) as connection:
            save_setting(connection,'active',None)
        return {'active':None}

    @protected.put('/pricing/{id}')
    def put_price(id: str,body: Price,model: Annotated[str,Query(min_length=1,max_length=250)]):
        return json_data(service.set_price(id,model,body.model_dump(mode='json')))

    @protected.get('/pricing')
    def get_price(offset: Offset=0,limit: Limit=50):
        with service.db.transaction() as connection:
            prices={(r['provider_id'],r['model']):decode(r['value']) for r in connection.execute('SELECT * FROM pricing')}
            for row in connection.execute('SELECT id,config FROM providers'):
                model=decode(row['config']).get('model')
                if model and (row['id'],model) not in prices:
                    price=current_price(connection,row['id'],model)
                    if price:prices[row['id'],model]=price
            return [prices[key] for key in sorted(prices)[offset:offset+limit]]

    @protected.get('/scopes')
    def scopes(offset: Offset=0,limit: Limit=50):
        with service.db.transaction() as connection:
            return [{'id':row['id'],'kind':row['kind'],'pair_ids':decode(row['pairs'])} for row in connection.execute('SELECT * FROM scopes ORDER BY id LIMIT ? OFFSET ?',(limit,offset))]

    @protected.get('/scopes/{id}/preflight')
    def preflight(id: str,acknowledge_unmatched: bool=False,offset: Offset=0,limit: Annotated[int,Query(ge=1,le=20)]=20):
        return json_data(service.preflight(id,acknowledge_unmatched,offset,limit))

    @protected.post('/jobs',status_code=202)
    def admit(body: Admission,actor: Annotated[str,Depends(owner)]):
        ids = service.admit(body.scope_id,actor=actor,approved=True,allow_paid=True,reprocess=body.reprocess,acknowledge_unmatched=body.acknowledge_unmatched or service.settings()['preferences']['timing']=='arabic-authoritative')
        manager.wake.set()
        return {'job_ids':ids}

    @protected.get('/jobs',response_model=list[JobView])
    def list_jobs(request: Request,offset: Offset=0,limit: Limit=50,queue:bool=False):
        items=[JobView.model_validate(item).model_dump(mode='json') for item in manager.list(offset,limit,queue=queue)]
        tag='"'+sha256(encode(items).encode('utf8')).hexdigest()+'"'
        if request.headers.get('if-none-match')==tag:
            return Response(status_code=304,headers={'ETag':tag})
        return JSONResponse(items,headers={'ETag':tag})

    @protected.get('/jobs/{id}',response_model=JobView)
    def job(id: str):
        return manager.get(id)

    @protected.get('/jobs/{id}/progress')
    def progress(id: str,request: Request):
        item=manager.get(id)
        result={key:item[key] for key in ('id','state','error','command','updated','progress','priority','retry_at','retry_count')}
        tag='"'+sha256(encode(result).encode('utf8')).hexdigest()+'"'
        if request.headers.get('if-none-match')==tag:
            return Response(status_code=304,headers={'ETag':tag})
        return JSONResponse(result,headers={'ETag':tag})

    @protected.post('/jobs/{id}/{action}',response_model=JobView)
    def job_action(id: str,action: Literal['cancel','pause','resume','retry'],body: Action,actor: Annotated[str,Depends(owner)]):
        return manager.action(id,action,actor=actor,approved=True,allow_uncertain=True,refresh_budget=action in ('retry','resume'),refresh_pricing=action in ('retry','resume'),max_requests=body.max_requests)

    @protected.get('/history',response_model=list[JobView])
    def history(offset: Offset=0,limit: Limit=50):
        return manager.list(offset,limit,history=True)

    @protected.delete('/history')
    def clear_history():
        manager.clear_history()
        return {'cleared':True}

    @protected.get('/usage',response_model=UsageView)
    def usage(period: Literal['all','day','month']='all',job_id: str | None=None):
        stamp = now()
        since = stamp[:10] if period=='day' else stamp[:7] if period=='month' else None
        result = service.ledger.details(job_id,since)
        if not job_id:
            result['completed_item_averages'] = service.ledger.completed_averages(since)
        return json_data(result)

    @protected.get('/usage/records')
    def usage_records(offset: Offset=0,limit: Limit=50):
        with service.db.transaction() as connection:
            return [{'reservation':decode(r['reservation']),'record':decode(r['record']) if r['record'] else None,'uncertain':bool(r['uncertain'])}
                     for r in connection.execute('SELECT * FROM usage ORDER BY timestamp DESC,id LIMIT ? OFFSET ?',(limit,offset))]

    @protected.put('/usage/records/{id}/billing')
    def reconcile_billing(id: str,body: BillingEvidence):
        return json_data(service.ledger.reconcile_billing(id,Money(body.amount,body.currency),body.source))

    @protected.get('/cache')
    def cache():
        return service.ledger.cache_stats()

    @protected.delete('/cache')
    def cleanup_cache():
        return manager.cache_cleanup()

    class BackupSettings(BaseModel):
        enabled: bool
        interval_days: int=Field(ge=1,le=365)

    class BackupPassword(BaseModel):
        password: SecretStr

    class BackupRestore(BackupPassword):
        data: str=Field(max_length=MAX_LEGACY_BODY)
        confirmed: Literal[True]

    @protected.get('/backups')
    def backup_status():
        with service.db.transaction() as connection:
            hold=setting(connection,'restore_billing_hold')==now()[:7]
        return {**automation.backups.status(),'max_archive_bytes':MAX_ARCHIVE,'billing_hold':hold}

    @protected.put('/backups')
    def backup_settings(body:BackupSettings):
        return automation.backups.configure(body.enabled,body.interval_days)

    @protected.post('/backups/export')
    def backup_export(body:BackupPassword):
        data=automation.backups.portable(body.password.get_secret_value())
        return Response(data,media_type='application/octet-stream',headers={'Content-Disposition':'attachment; filename=SCRIPT-portable.scriptbackup'})

    @protected.post('/backups/restore')
    async def backup_restore(request:Request):
        nonlocal restoring
        if restore_transfer.locked():
            return problem('storage_unavailable',503)
        async with restore_transfer:
            binary=request.headers.get('content-type','').split(';')[0]=='application/octet-stream'
            limit=MAX_ARCHIVE if binary else MAX_LEGACY_BODY
            data=bytearray()
            try:
                async with asyncio.timeout(300):
                    async for chunk in request.stream():
                        if len(data)+len(chunk)>limit:
                            return problem('request_too_large',413)
                        data.extend(chunk)
                if binary:
                    if request.headers.get('x-script-restore-confirmed')!='1':
                        fail('invalid_backup')
                    password=b64decode(request.headers.get('x-script-backup-password',''),validate=True).decode('utf8')
                    contents=bytes(data)
                else:
                    body=BackupRestore.model_validate_json(data)
                    password=body.password.get_secret_value()
                    contents=b64decode(body.data,validate=True)
                del data
            except (ValueError,UnicodeError,TimeoutError):
                fail('invalid_backup')
            # A valid archive can be decrypted and checked while the existing
            # application remains available. Only replacement is exclusive.
            staging=automation.backups.stage(contents,password)
            staged=await run_in_threadpool(staging.__enter__)
            del contents
            try:
                async with condition:
                    restoring=True
                try:
                    async with condition:
                        await condition.wait_for(lambda:active_requests==0)
                    # A session may have been revoked during upload or validation.
                    await run_in_threadpool(owner,request,await bearer(request))
                    await run_in_threadpool(automation.backups.restore_staged,*staged,manager,automation,background)
                finally:
                    async with condition:
                        restoring=False
                        condition.notify_all()
            finally:
                await run_in_threadpool(staging.__exit__,None,None,None)
            return {'restored':True}

    attach(protected,catalog,automation)
    attach_automation(protected,public,automation,owner,manager)
    app.include_router(public)
    app.include_router(protected)
    static=os.environ.get('SCRIPT_FRONTEND_DIR')
    if static:
        from fastapi.staticfiles import StaticFiles
        app.mount('/',StaticFiles(directory=static,html=True),name='frontend')
    return app
