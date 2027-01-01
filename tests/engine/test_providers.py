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
        config=ProviderConfig('p',kind,model=settings.pop('model','fixture-model'),credential_ref='primary',**settings)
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

    def test_reasoning_effort_and_usage(self):
        for kind,model,levels in (
            (ProviderKind.OPENAI,'gpt-6.2-sol',('low','medium','high')),
            (ProviderKind.DEEPSEEK,'deepseek-flash',('low','high')),
            (ProviderKind.DEEPSEEK,'deepseek-v4-pro',('low','high')),
        ):
            adapter,transport=self.adapter(kind,lambda r,c:chat_response('synthetic',model),model=model)
            for level in levels:
                with self.subTest(model=model,level=level):
                    result=adapter.generate(replace(self.request,reasoning_effort=level),self.cancel)
                    body=json.loads(transport.requests[-1].body)
                    self.assertEqual(body['reasoning_effort'],level)
                    self.assertEqual(body['messages'][0]['content'],self.request.system)
                    self.assertEqual(body['response_format'],{'type':'json_object'})
                    self.assertEqual(result.tokens,Tokens(100,30,20,3,0))
                    if kind==ProviderKind.DEEPSEEK:self.assertEqual(body['thinking'],{'type':'enabled'})
            adapter.generate(self.request,self.cancel)
            body=json.loads(transport.requests[-1].body)
            self.assertNotIn('reasoning_effort',body)
            if kind==ProviderKind.DEEPSEEK:self.assertEqual(body['thinking'],{'type':'disabled'})
            else:self.assertNotIn('thinking',body)

    def test_openai_cache_write_and_reasoning_are_counted_once(self):
        from datetime import date
        price=Pricing('p','gpt-6.2-sol','USD','official',date(2027,1,1),Decimal('2'),Decimal('10'),Decimal('.1'),Decimal('2.5'))
        usage={'prompt_tokens':12000,'completion_tokens':1500,
               'prompt_tokens_details':{'cached_tokens':4000,'cache_write_tokens':7000},
               'completion_tokens_details':{'reasoning_tokens':900}}
        adapter,_=self.adapter(ProviderKind.OPENAI,lambda r,c:chat_response('synthetic','gpt-6.2-sol',usage=usage),model='gpt-6.2-sol')
        result=adapter.generate(replace(self.request,reasoning_effort='medium'),self.cancel)
        self.assertEqual(result.tokens,Tokens(12000,1500,4000,900,7000))
        self.assertEqual(price.calculate(result.tokens).amount,Decimal('.0349'))
        self.assertEqual(price.reserve_estimate(Tokens(12000,1500)).amount,Decimal('.045'))
        del usage['prompt_tokens_details']['cache_write_tokens']
        self.assertIsNone(price.calculate(adapter.generate(self.request,self.cancel).tokens))

    def test_cache_details_preserve_zero_and_distinguish_missing_or_conflicting_counts(self):
        usage={'prompt_tokens':2080,'completion_tokens':418,
               'prompt_tokens_details':{'cached_tokens':0},
               'input_tokens_details':{'cache_write_tokens':2077},
               'completion_tokens_details':{'reasoning_tokens':190}}
        adapter,_=self.adapter(ProviderKind.OPENAI,lambda r,c:chat_response('synthetic',usage=usage))
        self.assertEqual(adapter.generate(self.request,self.cancel).tokens,Tokens(2080,418,0,190,2077))
        usage['input_tokens_details']['cached_tokens']=3
        self.assertIsNone(adapter.generate(self.request,self.cancel).tokens.cached_input)
        del usage['prompt_tokens_details']['cached_tokens']
        self.assertEqual(adapter.generate(self.request,self.cancel).tokens.cached_input,3)
        del usage['input_tokens_details']['cached_tokens']
        self.assertIsNone(adapter.generate(self.request,self.cancel).tokens.cached_input)

    def test_other_providers_preserve_usage_on_truncation(self):
        cases=((ProviderKind.GEMINI,{'candidates':[{'finishReason':'MAX_TOKENS'}],
                    'usageMetadata':{'promptTokenCount':100,'candidatesTokenCount':12,'thoughtsTokenCount':8}}),
               (ProviderKind.OLLAMA,{'done':True,'done_reason':'length','prompt_eval_count':100,'eval_count':20}))
        for kind,body in cases:
            adapter,_=self.adapter(kind,lambda r,c:response(body))
            with self.assertRaises(EngineError) as caught:
                adapter.generate(self.request,self.cancel)
            self.assertTrue(caught.exception.truncated)
            self.assertEqual(caught.exception.usage.output,20)

    def test_unsupported_effort_is_rejected_before_transport(self):
        for kind,model in ((ProviderKind.OPENAI,'gpt-4o'),(ProviderKind.DEEPSEEK,'deepseek-flash'),
                           (ProviderKind.GEMINI,'gemini-3-pro-preview'),(ProviderKind.CUSTOM,'gpt-6.2-sol'),
                           (ProviderKind.OPENROUTER,'unknown/model'),(ProviderKind.OLLAMA,'unknown')):
            with self.subTest(model=model):
                adapter,transport=self.adapter(kind,model=model)
                with self.assertRaises(EngineError) as ctx:
                    adapter.generate(replace(self.request,reasoning_effort='medium'),self.cancel)
                self.assertEqual(ctx.exception.code,ErrorCode.CONFIGURATION)
                self.assertFalse(transport.requests)

    def test_discovered_reasoning_controls(self):
        def router(r,c):
            if r.url.endswith('/models'):
                return response({'data':[{'id':'vendor/model','reasoning':{'supported_efforts':['high','low','max']}},
                                         {'id':'vendor/plain','reasoning':{'supports_max_tokens':True}}]})
            return chat_response('synthetic','vendor/model')
        adapter,transport=self.adapter(ProviderKind.OPENROUTER,router,model='vendor/model')
        models=adapter.models(self.cancel)
        self.assertEqual(models[0].reasoning_levels,('low','high'))
        self.assertFalse(models[1].reasoning_levels)
        adapter.generate(replace(self.request,reasoning_effort='low',verified_efforts=models[0].reasoning_levels),self.cancel)
        self.assertEqual(json.loads(transport.requests[-1].body)['reasoning'],{'effort':'low'})

        def local(r,c):
            if r.url.endswith('/tags'):return response({'models':[{'name':'gpt-oss:latest'}]})
            if r.url.endswith('/show'):return response({'thinking':{'values':['low','medium','high']}})
            return response({'model':'gpt-oss:latest','done':True,'message':{'content':'synthetic','thinking':'private'}})
        adapter,transport=self.adapter(ProviderKind.OLLAMA,local,model='gpt-oss')
        check=adapter.test_connection(self.cancel)
        self.assertTrue(check.selected_model_listed)
        result=adapter.generate(replace(self.request,reasoning_effort='medium',verified_efforts=check.reasoning_levels['gpt-oss:latest']),self.cancel)
        self.assertEqual(result.text,'synthetic')
        self.assertEqual(json.loads(transport.requests[-1].body)['think'],'medium')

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
        self.assertNotIn('thinkingConfig',body['generationConfig'])
        a,t=self.adapter(ProviderKind.GEMINI,lambda r,c:response({'modelVersion':'gemini-3-flash-preview',
            'candidates':[{'content':{'parts':[{'text':'synthetic'}]},'finishReason':'STOP'}],
            'usageMetadata':{'promptTokenCount':100,'candidatesTokenCount':30,'thoughtsTokenCount':7}}),model='gemini-3-flash-preview')
        result=a.generate(replace(self.request,reasoning_effort='medium'),self.cancel)
        self.assertEqual(json.loads(t.requests[-1].body)['generationConfig']['thinkingConfig'],{'thinkingLevel':'MEDIUM'})
        self.assertEqual(result.tokens.output,37)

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
