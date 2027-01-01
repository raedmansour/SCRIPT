"""All text, models, token counts and credentials here are synthetic test data."""
from __future__ import annotations
import json
from pathlib import Path
from dataclasses import replace
from tempfile import TemporaryDirectory
from uuid import uuid4
from script_engine import *
from script_engine.providers import GenerationRequest
from script_engine.transport import HttpResponse
from script_engine.subtitles import format_time


class FixtureCredentials:
    def __init__(self):self.values={'primary':uuid4().hex,'secondary':uuid4().hex}
    def resolve(self,reference):return self.values.get(reference)


class MockTransport:
    def __init__(self,handler):self.handler=handler;self.requests=[]
    def send(self,request,cancellation):
        cancellation.check();self.requests.append(request);return self.handler(request,cancellation)


def response(data,status=200,headers=None):return HttpResponse(status,headers or {},json.dumps(data,ensure_ascii=False).encode('utf8'))


def chat_response(text,model='fixture-model',**fields):
    return response({'model':model,'choices':[{'message':{'content':text},'finish_reason':'stop'}],'usage':{'prompt_tokens':100,'completion_tokens':30,'prompt_tokens_details':{'cached_tokens':20,'cache_write_tokens':0},'completion_tokens_details':{'reasoning_tokens':3}},**fields})


def request_targets(request):
    body=json.loads(request.body)
    targets=json.loads(body['messages'][-1]['content'])['target_cues']
    return [dict(id=row[0],speaker_turns=row[5] if len(row)>5 else 1) if isinstance(row,list) else row for row in targets]


class FixtureHandler:
    def __call__(self,request,cancellation):
        body=json.loads(request.body);data=json.loads(body['messages'][1]['content']);rows=[]
        for item in request_targets(request):
            # Deliberately synthetic, distinct Arabic content; not evidence of AI quality.
            text='جملة عربية اصطناعية رقم '+item['id']
            if item['speaker_turns']==2:text='- سؤال اصطناعي '+item['id']+'\n- جواب اصطناعي '+item['id']
            rows.append({'id':item['id'],'decision':'translate','text':text})
        if isinstance(data['target_cues'][0],list):
            rows=[[r['id'],'t',r['text']] for r in rows]
        return chat_response(json.dumps({'cues':rows},ensure_ascii=False),body['model'])


def srt(rows):
    return ('\n\n'.join(f'{i}\n{format_time(start)} --> {format_time(end)}\n{text}' for i,start,end,text in rows)+'\n').encode('utf8')


class FixtureProject:
    def __enter__(self):
        self.temp=TemporaryDirectory();self.root=Path(self.temp.name);self.out=self.root/'out';self.out.mkdir();self.cache=self.root/'cache';self.cache.mkdir()
        self.a=self.root/'Fixture.ar.hi.srt';self.e=self.root/'Fixture.en.srt'
        starts=(10_000,18_000,26_000,40_000,50_000,62_000)
        self.ar_rows=[(i+1,t,t+3000,f'عبارة عربية تجريبية {i+1}') for i,t in enumerate(starts)]
        self.en_rows=[(i+1,t,t+3000,f'Synthetic source cue {i+1}.') for i,t in enumerate(starts)]
        self.write();self.scope=Scope(ScopeKind.EPISODE,'fixture-episode',('pair',));return self
    def __exit__(self,*args):self.temp.cleanup()
    def write(self):self.a.write_bytes(srt(self.ar_rows));self.e.write_bytes(srt(self.en_rows))
    def job(self,id='job-1',*,provider='fixture',model='fixture-model',options=None,**kwargs):
        auth=Authorization(id,self.scope,provider,model,approved=True,allow_paid=True)
        return Job(id,'pair',self.scope,self.a,self.e,Selection(provider,model),auth,PairEvidence(True),options or EngineOptions(batch_size=2),**kwargs)
    def engine(self,handler=None,**kwargs):
        transport=MockTransport(handler or FixtureHandler());providers=ProviderRegistry([ProviderConfig('fixture',ProviderKind.OPENAI,credential_ref='primary')],FixtureCredentials(),transport)
        return SubtitleEngine(providers,OutputDirectory(self.out),**kwargs),transport
