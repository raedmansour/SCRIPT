"""Authenticated catalog API routes."""
from typing import Literal
from contextlib import nullcontext
from fastapi import Query
from fastapi.responses import Response
from script_engine.errors import EngineError
from pydantic import Field, SecretStr
from .contracts import StrictModel

Kind=Literal['sonarr','radarr','bazarr']


class Mapping(StrictModel):
    source: str=Field(max_length=2000)
    destination: str=Field(max_length=2000)


class Integration(StrictModel):
    url: str=Field(max_length=500)
    enabled: bool=True
    mappings: list[Mapping]=Field(default_factory=list,max_length=50)
    secret: SecretStr|None=None
    remove_credential: bool=False
    verification: str|None=Field(default=None,max_length=100)


class ConnectionDraft(StrictModel):
    url: str=Field(max_length=500)
    secret: SecretStr|None=None
    authorized: bool|None=None  # Deprecated Stage 05.02 field; explicit authenticated test authorizes the draft.


class Preview(StrictModel):
    work_ids: list[str]=Field(default_factory=list,max_length=100)
    item_ids: list[str]=Field(default_factory=list,max_length=100)
    season: int|None=None
    reprocess: bool=False


class Monitoring(StrictModel):
    monitored: bool


def attach(router,catalog,automation=None):
    @router.get('/integrations')
    def configurations():
        return catalog.configuration()

    @router.put('/integrations/{kind}')
    def configure(kind:Kind,body:Integration):
        with automation.lock if automation is not None else nullcontext():
            previous=next((row for row in catalog.configuration() if row['kind']==kind),None)
            result,initial=catalog.save_draft(kind,body.url,body.enabled,[m.model_dump() for m in body.mappings],body.secret.get_secret_value() if body.secret is not None else None,body.remove_credential,body.verification)
            sync_result=None
            if initial:
                try:
                    sync_result=catalog.sync(kind)
                except EngineError:
                    pass  # Configuration is saved; synchronization status records failure.
            if automation is not None:
                automation.discovery.refresh_index()
                if not initial and kind!='bazarr' and previous and previous['mappings']!=result['mappings']:
                    with catalog.db.transaction() as c:
                        ids=[r[0] for r in c.execute('SELECT f.id FROM media_files f JOIN media_works w ON w.id=f.work_id WHERE w.service=? AND f.available=1',(kind,))]
                    automation.discovery.reconcile(ids,origin='baseline')
            response=next(row for row in catalog.configuration() if row['kind']==kind)
            if sync_result is not None:
                response['sync_result']=sync_result
            return response

    @router.post('/integrations/{kind}/connection-test')
    def test(kind:Kind,body:ConnectionDraft):
        return catalog.test_draft(kind,body.url,body.secret.get_secret_value() if body.secret is not None else None)

    @router.post('/integrations/{kind}/sync')
    def sync(kind:Kind):
        return automation.integration_sync(kind) if automation else catalog.sync(kind)

    @router.get('/library/series')
    def series(offset:int=Query(0,ge=0),limit:int=Query(50,ge=1,le=100),q:str=Query('',max_length=200),sort:Literal['library','title','year','completion']='library',status:Literal['all','completed','incomplete','missing','monitored','unmonitored']='all'):
        return catalog.works('sonarr',offset,limit,q,sort,status)

    @router.get('/library/movies')
    def movies(offset:int=Query(0,ge=0),limit:int=Query(50,ge=1,le=100),q:str=Query('',max_length=200),sort:Literal['library','title','year','completion']='library',status:Literal['all','completed','incomplete','missing','monitored','unmonitored']='all'):
        return catalog.works('radarr',offset,limit,q,sort,status)

    @router.get('/library/overview')
    def overview():
        return catalog.overview()

    @router.post('/library/works/{id}/refresh')
    def refresh_work(id:str):
        catalog.work(id)
        kind,external=id.split(':')
        if kind not in ('sonarr','radarr') or not external.isdecimal():
            from .service import fail
            fail('not_found')
        return automation.integration_sync(kind,int(external)) if automation else catalog.sync(kind,target=int(external))

    @router.get('/library/works/{id}/poster')
    def poster(id:str):
        return Response(catalog.poster(id),media_type='image/jpeg',headers={'X-Content-Type-Options':'nosniff'})

    @router.get('/library/works/{id}')
    def work(id:str):
        return catalog.work(id)

    @router.put('/library/works/{id}/monitor')
    def monitor(id:str,body:Monitoring):
        return catalog.monitor(id,body.monitored)

    @router.put('/library/works/{id}/seasons/{season}/monitor')
    def monitor_season(id:str,season:int,body:Monitoring):
        return catalog.monitor_season(id,season,body.monitored)

    @router.put('/library/items/{id}/monitor')
    def monitor_item(id:str,body:Monitoring):
        return catalog.monitor_item(id,body.monitored)

    @router.get('/library/works/{id}/seasons')
    def seasons(id:str):
        return catalog.seasons(id)

    @router.get('/library/works/{id}/items')
    def items(id:str,season:int|None=None,offset:int=Query(0,ge=0),limit:int=Query(50,ge=1,le=100)):
        return catalog.items(id,season,offset,limit)

    @router.get('/library/items/{id}')
    def detail(id:str,embedded:bool=False):
        return catalog.detail(id,embedded=embedded)

    @router.post('/library/scope-preview')
    def preview(body:Preview):
        return catalog.preview(body.work_ids,body.item_ids,body.season,body.reprocess)
