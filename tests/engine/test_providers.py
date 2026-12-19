import json
import unittest
from dataclasses import replace
from decimal import Decimal
from threading import Thread
from time import sleep,monotonic
from unittest.mock import patch

from script_engine import *
from script_engine.providers import GenerationRequest
from script_engine.transport import HttpRequest,HttpTransport
from fixtures import FixtureCredentials,MockTransport,response,chat_response


class ProvidersTest(unittest.TestCase):
    def setUp(self):self.credentials=FixtureCredentials();self.cancel=Cancellation();self.request=GenerationRequest('System instruction','{"target":"synthetic"}',321)
    def adapter(self,kind,handler=None,**settings):
        if kind==ProviderKind.CUSTOM:settings.setdefault('endpoint','http://127.0.0.1:9999/v1')
        config=ProviderConfig('p',kind,model='fixture-model',credential_ref='primary',**settings)
        transport=MockTransport(handler or (lambda r,c:chat_response('synthetic')))
        return ProviderRegistry([config],self.credentials,transport).adapter(Selection('p')),transport

    def test_openai_deepseek_openrouter_custom_request_contracts(self):
        for kind in (ProviderKind.OPENAI,ProviderKind.DEEPSEEK,ProviderKind.OPENROUTER,ProviderKind.CUSTOM):
            with self.subTest(kind=kind):
                a,t=self.adapter(kind,**({'upstream':'upstream-fixture'} if kind==ProviderKind.OPENROUTER else {}));result=a.generate(self.request,self.cancel)
                req=t.requests[0];body=json.loads(req.body)
                self.assertTrue(req.url.endswith('/chat/completions'));self.assertEqual(body['model'],'fixture-model');self.assertFalse(body['stream']);self.assertEqual(body['messages'][0]['role'],'system');self.assertEqual(body['messages'][1]['content'],self.request.user)
                self.assertEqual(req.headers['Authorization'],'Bearer '+self.credentials.values['primary']);self.assertNotIn(self.credentials.values['primary'],repr(req));self.assertNotIn(self.credentials.values['primary'],repr(a.config))
                self.assertEqual(body['max_tokens' if kind==ProviderKind.DEEPSEEK else 'max_completion_tokens'],321)
                if kind==ProviderKind.DEEPSEEK:self.assertEqual(body['thinking'],{'type':'disabled'})
                if kind==ProviderKind.OPENROUTER:self.assertEqual(body['provider'],{'allow_fallbacks':False,'require_parameters':True,'only':['upstream-fixture']});self.assertNotIn('models',body)
                self.assertEqual(result.tokens,Tokens(100,30,20,3,0));self.assertEqual(result.resolved_model,'fixture-model')

    def test_openrouter_reported_cost_and_routing_failure(self):
        a,t=self.adapter(ProviderKind.OPENROUTER,lambda r,c:chat_response('synthetic',usage={'prompt_tokens':10,'completion_tokens':5,'cost':.003},provider='Upstream'))
        self.assertEqual(a.generate(self.request,self.cancel).reported_cost,Money(Decimal('.003'),'USD'))
        b,_=self.adapter(ProviderKind.OPENROUTER,lambda r,c:chat_response('synthetic','different-model'))
        with self.assertRaises(EngineError) as ctx:b.generate(self.request,self.cancel)
        self.assertEqual(ctx.exception.code,ErrorCode.INVALID_RESPONSE)

    def test_gemini_request_usage_and_paginated_discovery(self):
        def handler(r,c):
            if r.method=='GET':
                if 'pageToken=' not in r.url:return response({'models':[{'name':'models/embedding','supportedGenerationMethods':['embedContent']},{'name':'models/one','supportedGenerationMethods':['generateContent']}],'nextPageToken':'next token'})
                return response({'models':[{'name':'models/fixture-model','supportedGenerationMethods':['generateContent']}]})
            return response({'modelVersion':'fixture-model','candidates':[{'content':{'parts':[{'text':'analysis','thought':True},{'text':'synthetic'}]},'finishReason':'STOP'}],'usageMetadata':{'promptTokenCount':100,'cachedContentTokenCount':20,'candidatesTokenCount':30,'thoughtsTokenCount':7,'totalTokenCount':137}})
        a,t=self.adapter(ProviderKind.GEMINI,handler);self.assertEqual([m.id for m in a.models(self.cancel)],['one','fixture-model'])
        result=a.generate(self.request,self.cancel);req=t.requests[-1];body=json.loads(req.body)
        self.assertTrue(req.url.endswith('/models/fixture-model:generateContent'));self.assertEqual(req.headers['x-goog-api-key'],self.credentials.values['primary']);self.assertNotIn(self.credentials.values['primary'],req.url)
        self.assertEqual(body['systemInstruction']['parts'][0]['text'],self.request.system);self.assertEqual(body['generationConfig']['responseMimeType'],'application/json');self.assertEqual(result.text,'synthetic');self.assertEqual(result.tokens,Tokens(100,37,20,7))

    def test_ollama_native_contract_and_no_cloud_model(self):
        def handler(r,c):
            if r.method=='GET':return response({'models':[{'name':'fixture-model'},{'name':'fixture:cloud'}]})
            return response({'model':'fixture-model','done':True,'done_reason':'stop','message':{'content':'synthetic'},'prompt_eval_count':23,'eval_count':4})
        a,t=self.adapter(ProviderKind.OLLAMA,handler);self.assertFalse(a.config.metered);self.assertEqual([m.id for m in a.models(self.cancel)],['fixture-model']);result=a.generate(self.request,self.cancel)
        self.assertEqual(json.loads(t.requests[-1].body)['options']['num_predict'],321);self.assertEqual(result.tokens,Tokens(23,4));self.assertTrue(t.requests[-1].url.endswith('/api/chat'))

    def test_configuration_isolation_manual_model_discovery_and_connection(self):
        def handler(r,c):return response({'data':[{'id':'fixture-model'},{'id':'model-two'}]}) if r.method=='GET' else chat_response('synthetic',json.loads(r.body)['model'])
        t=MockTransport(handler);configs=[ProviderConfig('one',ProviderKind.OPENAI,'fixture-model',credential_ref='primary'),ProviderConfig('two',ProviderKind.DEEPSEEK,'model-two',credential_ref='secondary')];registry=ProviderRegistry(configs,self.credentials,t)
        a=registry.adapter(Selection('one','manual-model'));b=registry.adapter(Selection('two'))
        self.assertTrue(a.test_connection(self.cancel).reachable);self.assertFalse(a.test_connection(self.cancel).selected_model_listed);a.generate(self.request,self.cancel);b.generate(self.request,self.cancel)
        self.assertEqual(json.loads(t.requests[-2].body)['model'],'manual-model');self.assertEqual(t.requests[-2].headers['Authorization'],'Bearer '+self.credentials.values['primary']);self.assertEqual(t.requests[-1].headers['Authorization'],'Bearer '+self.credentials.values['secondary']);self.assertEqual(registry.adapter(Selection('one')).config.model,'fixture-model')
        custom,_=self.adapter(ProviderKind.CUSTOM,lambda r,c:response({},404));self.assertFalse(custom.test_connection(self.cancel).discovery_available)

    def test_openrouter_explicit_connection_check(self):
        a,t=self.adapter(ProviderKind.OPENROUTER,lambda r,c:response({'data':[{'id':'fixture-model'}]}));self.assertTrue(a.test_connection(self.cancel).authentication_verified);self.assertTrue(t.requests[0].url.endswith('/key'));self.assertTrue(t.requests[1].url.endswith('/models'))

    def test_credentials_redacted_remote_errors_and_echo(self):
        secret=self.credentials.values['primary'];a,_=self.adapter(ProviderKind.OPENAI,lambda r,c:response({'error':{'message':secret}},401))
        with self.assertRaises(EngineError) as ctx:a.generate(self.request,self.cancel)
        self.assertEqual(ctx.exception.code,ErrorCode.AUTHENTICATION);self.assertNotIn(secret,str(ctx.exception));self.assertNotIn(secret,repr(ctx.exception))
        b,_=self.adapter(ProviderKind.OPENAI,lambda r,c:chat_response(secret))
        with self.assertRaises(EngineError) as ctx:b.generate(self.request,self.cancel)
        self.assertNotIn(secret,str(ctx.exception))
        with self.assertRaises(EngineError):ProviderConfig('bad',ProviderKind.OPENAI,endpoint='https://other.invalid/v1',credential_ref='primary')
        with self.assertRaises(EngineError):ProviderConfig('bad',ProviderKind.CUSTOM,endpoint='http://remote.invalid/v1')

    def test_rate_limit_quota_timeout_and_invalid_response(self):
        cases=[(429,{'error':{}},{'Retry-After':'2'},ErrorCode.RATE_LIMIT),(429,{'error':{'code':'insufficient_quota'}},{},ErrorCode.QUOTA),(503,{}, {},ErrorCode.UNAVAILABLE),(408,{}, {},ErrorCode.TIMEOUT)]
        for status,body,headers,code in cases:
            a,_=self.adapter(ProviderKind.OPENAI,lambda r,c:response(body,status,headers))
            with self.assertRaises(EngineError) as ctx:a.generate(self.request,self.cancel)
            self.assertEqual(ctx.exception.code,code)
            if code==ErrorCode.RATE_LIMIT:self.assertEqual(ctx.exception.retry_after,2);self.assertTrue(ctx.exception.retryable)
            if code==ErrorCode.QUOTA:self.assertFalse(ctx.exception.retryable)
        a,_=self.adapter(ProviderKind.OPENAI,lambda r,c:response({'choices':[{'message':{'content':'cut'},'finish_reason':'length'}],'usage':{'prompt_tokens':10,'completion_tokens':4}}))
        with self.assertRaises(EngineError) as ctx:a.generate(self.request,self.cancel)
        self.assertEqual(ctx.exception.usage,Tokens(10,4));self.assertEqual(ctx.exception.code,ErrorCode.INVALID_RESPONSE);self.assertEqual(str(ctx.exception),'Provider reached the output token limit.')

    def test_transport_deadline_and_cancellation_without_network(self):
        class SlowConnection:
            sock=None
            def __init__(self,*a,**k):pass
            def connect(self):sleep(.3)
            def close(self):pass
            def request(self,*a,**k):raise AssertionError('Cancelled request was dispatched.')
        with patch('script_engine.transport.http.client.HTTPConnection',SlowConnection):
            start=monotonic()
            with self.assertRaises(EngineError) as ctx:HttpTransport().send(HttpRequest('GET','http://127.0.0.1:1/test',{},timeout=.05),Cancellation())
            self.assertEqual(ctx.exception.code,ErrorCode.TIMEOUT);self.assertLess(monotonic()-start,.25)
            cancel=Cancellation();thread=Thread(target=lambda:(sleep(.03),cancel.cancel()));thread.start()
            with self.assertRaises(EngineError) as ctx:HttpTransport().send(HttpRequest('GET','http://127.0.0.1:1/test',{},timeout=2),cancel)
            thread.join();self.assertEqual(ctx.exception.code,ErrorCode.CANCELLED)


if __name__=='__main__':unittest.main()
