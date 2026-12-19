"""Authenticated catalog API routes."""
from typing import Literal
from fastapi import Query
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


class Preview(StrictModel):
    work_ids: list[str]=Field(default_factory=list,max_length=100)
    item_ids: list[str]=Field(default_factory=list,max_length=100)
    season: int|None=None
    reprocess: bool=False


def attach(router,catalog,automation=None):
    @router.get('/integrations')
    def configurations():
        return catalog.configuration()

    @router.put('/integrations/{kind}')
    def configure(kind:Kind,body:Integration):
        if automation is not None:
            with automation.lock:
                result=catalog.configure(kind,body.url,body.enabled,[m.model_dump() for m in body.mappings],body.secret.get_secret_value() if body.secret else None,body.remove_credential)
                automation.discovery.refresh_index()
                automation.wake.set()
                return result
        return catalog.configure(kind,body.url,body.enabled,[m.model_dump() for m in body.mappings],body.secret.get_secret_value() if body.secret else None,body.remove_credential)

    @router.post('/integrations/{kind}/connection-test')
    def test(kind:Kind):
        return catalog.test(kind)

    @router.post('/integrations/{kind}/sync')
    def sync(kind:Kind):
        return automation.integration_sync(kind) if automation else catalog.sync(kind)

    @router.get('/library/series')
    def series(offset:int=Query(0,ge=0),limit:int=Query(50,ge=1,le=100),q:str=Query('',max_length=200),sort:Literal['library','title','year','completion']='library',status:Literal['all','completed','incomplete','missing','unmonitored']='all'):
        return catalog.works('sonarr',offset,limit,q,sort,status)

    @router.get('/library/movies')
    def movies(offset:int=Query(0,ge=0),limit:int=Query(50,ge=1,le=100),q:str=Query('',max_length=200),sort:Literal['library','title','year','completion']='library',status:Literal['all','completed','incomplete','missing','unmonitored']='all'):
        return catalog.works('radarr',offset,limit,q,sort,status)

    @router.get('/library/overview')
    def overview():
        return catalog.overview()

    @router.get('/library/works/{id}')
    def work(id:str):
        return catalog.work(id)

    @router.get('/library/works/{id}/seasons')
    def seasons(id:str):
        return catalog.seasons(id)

    @router.get('/library/works/{id}/items')
    def items(id:str,season:int|None=None,offset:int=Query(0,ge=0),limit:int=Query(50,ge=1,le=100)):
        return catalog.items(id,season,offset,limit)

    @router.get('/library/items/{id}')
    def detail(id:str):
        return catalog.detail(id)

    @router.post('/library/scope-preview')
    def preview(body:Preview):
        return catalog.preview(body.work_ids,body.item_ids,body.season,body.reprocess)
