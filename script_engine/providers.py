"""Provider configuration, model capabilities, discovery and request adapters."""
from __future__ import annotations
import json
import os
import re
from dataclasses import asdict,dataclass,field,replace
from decimal import Decimal,InvalidOperation
from datetime import datetime,timezone
from email.utils import parsedate_to_datetime
from enum import StrEnum
from typing import Protocol
from urllib.parse import urlsplit,quote,urlencode

from .accounting import Tokens,Money
from .errors import Cancellation,EngineError,ErrorCode
from .transport import HttpRequest,Transport,HttpTransport


class ProviderKind(StrEnum):
    OPENAI='openai'
    DEEPSEEK='deepseek'
    GEMINI='gemini'
    OPENROUTER='openrouter'
    CUSTOM='openai-compatible'
    OLLAMA='ollama'


EFFORTS = ('low', 'medium', 'high')
LOW_HIGH = ('low', 'high')
# Only expose named levels with distinct meanings on the adapter's API.
# OpenRouter and Ollama supply their own per-model capabilities at discovery.
REASONING_LEVELS = {
    ProviderKind.OPENAI: dict.fromkeys((
        'gpt-6.3-astra', 'gpt-6.2-astra', 'gpt-6.2-sol', 'gpt-6.1-sol',
        'gpt-6.1-terra', 'gpt-6-sol', 'gpt-6-astra', 'gpt-6-luna',
        'gpt-5.6', 'gpt-5.6-sol', 'gpt-5.6-luna', 'gpt-5.6-terra',
        'gpt-5.5', 'gpt-5.4', 'gpt-5.4-mini', 'gpt-5.4-nano',
        'gpt-5.2', 'gpt-5.1', 'gpt-5', 'gpt-5-mini', 'gpt-5-nano',
        'o3', 'o3-mini', 'o4-mini', 'o1',
    ), EFFORTS),
    ProviderKind.DEEPSEEK: dict.fromkeys((
        'deepseek-flash', 'deepseek-v4-flash', 'deepseek-v4-pro',
    ), LOW_HIGH),
    ProviderKind.GEMINI: {
        **dict.fromkeys((
            'gemini-4-carbon', 'gemini-4-neon', 'gemini-helium', 'gemini-4-hydrogen',
            'gemini-3.8-flash', 'gemini-3.6-flash', 'gemini-3.5-flash-lite',
            'gemini-3.1-pro-preview', 'gemini-3.1-flash-lite', 'gemini-3-flash-preview',
        ), EFFORTS),
        'gemini-3-pro-preview': LOW_HIGH,
    },
}


def reasoning_levels(kind, model, discovered=None):
    if not model:
        return ()
    if kind == ProviderKind.GEMINI:
        model = model.removeprefix('models/')
    if kind == ProviderKind.OPENAI:
        model = re.sub(r'-\d{4}-\d{2}-\d{2}$', '', model)
    if kind in (ProviderKind.OPENROUTER, ProviderKind.OLLAMA):
        discovered = discovered or {}
        if kind == ProviderKind.OLLAMA and ':' not in model and model not in discovered:
            model += ':latest'
        return tuple(discovered.get(model, ()))
    return REASONING_LEVELS.get(kind, {}).get(model, ())


_BASES={ProviderKind.OPENAI:'https://api.openai.com/v1',ProviderKind.DEEPSEEK:'https://api.deepseek.com',ProviderKind.GEMINI:'https://generativelanguage.googleapis.com/v1beta',ProviderKind.OPENROUTER:'https://openrouter.ai/api/v1',ProviderKind.OLLAMA:'http://127.0.0.1:11434/api'}


def valid_model(value: str) -> bool:
    return isinstance(value,str) and bool(re.fullmatch(r'[A-Za-z0-9_.:/@+\-]{1,250}',value)) and '..' not in value


@dataclass(frozen=True)
class ProviderConfig:
    id: str
    kind: ProviderKind
    model: str | None = None
    endpoint: str | None = None
    credential_ref: str | None = field(default=None,repr=False)
    timeout_seconds: float = 45.
    json_mode: bool = True
    # Custom endpoints can opt in to the legacy parameter and unsecured trusted LAN transport.
    legacy_max_tokens: bool = False
    allow_insecure_http: bool = False
    # Custom endpoints are metered unless an administrator explicitly configures local/free use.
    metered: bool = True
    upstream: str | None = None
    model_revision: str = ''  # explicit cache invalidation on model/provider changes
    accepted_resolved_models: tuple[str,...] = ()

    def __post_init__(self):
        if not isinstance(self.kind,ProviderKind) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',self.id) or not 0<self.timeout_seconds<=600 or (self.model is not None and not valid_model(self.model)) or (self.credential_ref is not None and not re.fullmatch(r'[A-Za-z0-9_.:/-]{1,160}',self.credential_ref)) or any(not valid_model(model) for model in self.accepted_resolved_models):
            raise EngineError(ErrorCode.CONFIGURATION,'Invalid provider configuration.')
        if self.kind in (ProviderKind.OPENAI,ProviderKind.DEEPSEEK,ProviderKind.GEMINI,ProviderKind.OPENROUTER) and (self.endpoint is not None and self.endpoint.rstrip('/')!=_BASES[self.kind] or not self.metered):
            raise EngineError(ErrorCode.CONFIGURATION,'Official provider endpoint and metered accounting are fixed.')
        if self.kind==ProviderKind.OLLAMA:object.__setattr__(self,'metered',False)
        if self.kind==ProviderKind.OPENROUTER and self.upstream is not None and not valid_model(self.upstream):
            raise EngineError(ErrorCode.CONFIGURATION,'Invalid OpenRouter upstream identifier.')
        if self.kind!=ProviderKind.OPENROUTER and self.upstream is not None:
            raise EngineError(ErrorCode.CONFIGURATION,'Upstream selection applies only to OpenRouter.')
        base=self.endpoint or _BASES.get(self.kind)
        if not base:raise EngineError(ErrorCode.CONFIGURATION,'Custom endpoint must be configured.')
        try:parts=urlsplit(base);port=parts.port
        except ValueError:raise EngineError(ErrorCode.CONFIGURATION,'Invalid provider endpoint.') from None
        if parts.scheme not in ('https','http') or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment or '..' in parts.path or '\\' in base or any(ord(c)<33 for c in base):
            raise EngineError(ErrorCode.CONFIGURATION,'Invalid provider endpoint.')
        if parts.scheme=='http' and parts.hostname not in ('localhost','127.0.0.1','::1') and not self.allow_insecure_http:
            raise EngineError(ErrorCode.CONFIGURATION,'Unencrypted provider endpoint requires explicit trusted-network configuration.')
        if self.kind==ProviderKind.OLLAMA and (parts.hostname=='ollama.com' or parts.hostname.endswith('.ollama.com')):raise EngineError(ErrorCode.CONFIGURATION,'Use a local Ollama endpoint.')
        object.__setattr__(self,'endpoint',base.rstrip('/'))


@dataclass(frozen=True)
class Selection:
    provider_id: str
    model: str | None = None


@dataclass(frozen=True)
class ModelInfo:
    id: str
    reasoning_levels: tuple[str,...] = ()


@dataclass(frozen=True)
class ConnectionCheck:
    reachable: bool
    discovery_available: bool
    selected_model_listed: bool | None
    authentication_verified: bool | None
    discovered_models: tuple[str,...] = ()
    reasoning_levels: dict[str,tuple[str,...]] = field(default_factory=dict)


class Credentials(Protocol):
    def resolve(self,reference: str) -> str | None: ...


class EnvironmentCredentials:
    """Server-only example resolver; the future backend can supply a vault implementation."""
    def resolve(self,reference):
        return os.environ.get(reference)


@dataclass(frozen=True)
class GenerationRequest:
    system: str = field(repr=False)
    user: str = field(repr=False)
    max_output_tokens: int = 1200
    reasoning_effort: str | None = None
    verified_efforts: tuple[str,...] = ()

    def cache_identity(self):
        identity = asdict(self)
        identity.pop('verified_efforts')
        if self.reasoning_effort is None:
            identity.pop('reasoning_effort')
        return identity


@dataclass(frozen=True)
class GenerationResponse:
    text: str = field(repr=False)
    tokens: Tokens | None = None
    reported_cost: Money | None = None
    resolved_model: str | None = None
    upstream: str | None = None


class Adapter(Protocol):
    config: ProviderConfig
    def generate(self,request: GenerationRequest,cancellation: Cancellation) -> GenerationResponse: ...
    def models(self,cancellation: Cancellation) -> tuple[ModelInfo,...]: ...
    def test_connection(self,cancellation: Cancellation) -> ConnectionCheck: ...


def _integer(value):return value if type(value) is int and value>=0 else None


def _cost(value):
    if isinstance(value,bool) or value is None:return None
    try:
        amount=Decimal(str(value))
        return Money(amount,'USD') if amount.is_finite() and amount>=0 else None
    except (InvalidOperation,ValueError):return None


def _retry_after(headers):
    raw=headers.get('retry-after')
    if not raw:return None
    try:seconds=float(raw)
    except ValueError:
        try:seconds=(parsedate_to_datetime(raw)-datetime.now(timezone.utc)).total_seconds()
        except (ValueError,TypeError,OverflowError):return None
    # Preserve a valid server deadline. The caller decides whether it can wait
    # within its configured bounded retry policy.
    return max(0.,seconds) if seconds==seconds and abs(seconds)!=float('inf') else None


def _remote_error(status,body,headers):
    # Allowlist remote error codes; do not include messages or request data in exceptions.
    error=body.get('error',{}) if isinstance(body,dict) else {}
    if not isinstance(error,dict):error={}
    code=error.get('code');kind=error.get('type');error_status=error.get('status')
    if status==402 or code in ('insufficient_quota','billing_hard_limit_reached','insufficient_balance') or kind in ('insufficient_quota','billing_hard_limit_reached'):
        return EngineError(ErrorCode.QUOTA,'Provider quota or balance is insufficient.')
    if status==429 or error_status=='RESOURCE_EXHAUSTED':return EngineError(ErrorCode.RATE_LIMIT,'Provider rate limit reached.',retryable=True,retry_after=_retry_after(headers))
    if status in (401,403):return EngineError(ErrorCode.AUTHENTICATION,'Provider authentication or authorization failed.')
    if status in (404,405,501):return EngineError(ErrorCode.UNSUPPORTED,'Provider endpoint or model is unavailable.')
    if status==408:return EngineError(ErrorCode.TIMEOUT,'Provider reported a request timeout.',retryable=True,uncertain_charge=True)
    if status>=500:return EngineError(ErrorCode.UNAVAILABLE,'Provider temporarily unavailable.',retryable=True,retry_after=_retry_after(headers),uncertain_charge=True)
    return EngineError(ErrorCode.INVALID_RESPONSE,'Provider rejected the request.')


class BaseAdapter:
    def __init__(self,config: ProviderConfig,credentials: Credentials,transport: Transport):
        self.config=config;self._credentials=credentials;self._transport=transport

    def _headers(self):
        headers={'Content-Type':'application/json','Accept':'application/json'}
        if self.config.credential_ref:
            try:secret=self._credentials.resolve(self.config.credential_ref)
            except Exception:raise EngineError(ErrorCode.AUTHENTICATION,'Credential resolution failed.') from None
            if not isinstance(secret,str) or not secret or any(ord(c)<32 or ord(c)>126 for c in secret):raise EngineError(ErrorCode.AUTHENTICATION,'Credential unavailable or invalid.')
            if self.config.kind==ProviderKind.GEMINI:headers['x-goog-api-key']=secret
            else:headers['Authorization']='Bearer '+secret
        elif self.config.kind not in (ProviderKind.CUSTOM,ProviderKind.OLLAMA):
            raise EngineError(ErrorCode.AUTHENTICATION,'A configured credential reference is required.')
        return headers

    def _json(self,method,path,cancellation,payload=None):
        cancellation.check();data=json.dumps(payload,ensure_ascii=False,separators=(',',':')).encode('utf8') if payload is not None else None
        request=HttpRequest(method,self.config.endpoint+path,self._headers(),data,self.config.timeout_seconds)
        try:response=self._transport.send(request,cancellation)
        except EngineError as exc:
            raise EngineError(exc.code,'Provider transport did not complete.',retryable=exc.retryable,retry_after=exc.retry_after,uncertain_charge=exc.uncertain_charge,usage=exc.usage,reported_cost=exc.reported_cost) from None
        except Exception:raise EngineError(ErrorCode.CONNECTION,'Provider transport failed.',retryable=True,uncertain_charge=method=='POST') from None
        try:body=json.loads(response.body)
        except (ValueError,UnicodeError):body=None
        headers={k.lower():v for k,v in response.headers.items()}
        if not 200<=response.status<300:raise _remote_error(response.status,body,headers)
        if not isinstance(body,dict):raise EngineError(ErrorCode.INVALID_RESPONSE,'Provider did not return a valid JSON object.',uncertain_charge=method=='POST')
        # A remote service must not echo supplied credentials into returned data.
        secret=request.headers.get('x-goog-api-key') or request.headers.get('Authorization','').removeprefix('Bearer ')
        def contains_secret(value):
            if isinstance(value,str):return secret in value
            if isinstance(value,dict):return any(contains_secret(k) or contains_secret(v) for k,v in value.items())
            if isinstance(value,list):return any(contains_secret(v) for v in value)
            return False
        if secret and (secret.encode('utf8') in response.body or contains_secret(body)):
            raise EngineError(ErrorCode.INVALID_RESPONSE,'Provider returned sensitive credential material.',uncertain_charge=method=='POST')
        if body.get('error'):
            error=body['error'];status=error.get('code') if isinstance(error,dict) else None
            if type(status) is int:raise _remote_error(status,body,headers)
            raise EngineError(ErrorCode.INVALID_RESPONSE,'Provider returned an error instead of a completion.',uncertain_charge=method=='POST')
        return body

    def models(self,cancellation):
        body=self._json('GET','/models',cancellation)
        data=body.get('data')
        if not isinstance(data,list):raise EngineError(ErrorCode.INVALID_RESPONSE,'Invalid provider model listing.')
        models = {}
        for item in data:
            if not isinstance(item,dict) or not valid_model(item.get('id')):
                continue
            name = item['id']
            levels = ()
            if self.config.kind == ProviderKind.OPENROUTER:
                reasoning = item.get('reasoning')
                if isinstance(reasoning,dict) and 'supported_efforts' in reasoning:
                    supported = reasoning['supported_efforts']
                    if supported is None:
                        levels = EFFORTS
                    elif isinstance(supported,list):
                        levels = tuple(level for level in EFFORTS if level in supported)
            models[name] = ModelInfo(name,levels)
        return tuple(models.values())

    def test_connection(self,cancellation):
        try:models=self.models(cancellation)
        except EngineError as exc:
            if self.config.kind==ProviderKind.CUSTOM and exc.code==ErrorCode.UNSUPPORTED:return ConnectionCheck(True,False,None,None)
            raise
        selected=self.config.model
        if selected and self.config.kind==ProviderKind.GEMINI:selected=selected.removeprefix('models/')
        if selected and self.config.kind==ProviderKind.OLLAMA and ':' not in selected and any(m.id==selected+':latest' for m in models):
            selected += ':latest'
        levels = {m.id:m.reasoning_levels for m in models if m.reasoning_levels}
        return ConnectionCheck(True,True,None if selected is None else any(m.id==selected for m in models),True if self.config.kind not in (ProviderKind.CUSTOM,ProviderKind.OLLAMA) else None,tuple(m.id for m in models[:100]),levels)

    def _effort(self, request):
        effort = request.reasoning_effort
        if effort is None:
            return None
        kind = self.config.kind
        # Dynamic capabilities are pinned to the job at admission.
        allowed = request.verified_efforts if kind in (ProviderKind.OPENROUTER, ProviderKind.OLLAMA) else reasoning_levels(kind, self.config.model)
        if effort not in EFFORTS or effort not in allowed:
            raise EngineError(ErrorCode.CONFIGURATION, 'Unsupported reasoning effort for this model.')
        return effort

    def _model(self):
        model=self.config.model
        if not model or not valid_model(model):raise EngineError(ErrorCode.CONFIGURATION,'Select a provider model before generation.')
        if self.config.kind==ProviderKind.OPENROUTER and (model.lower().startswith('openrouter/auto') or model.lower()=='openrouter/free'):
            raise EngineError(ErrorCode.CONFIGURATION,'Select an explicit OpenRouter model instead of automatic model routing.')
        if self.config.kind==ProviderKind.OLLAMA and (':cloud' in model.lower() or model.lower().endswith('-cloud')):
            raise EngineError(ErrorCode.CONFIGURATION,'Select a local Ollama model.')
        return model

    def _resolved(self,returned,requested):
        if returned is None:return None
        if not valid_model(returned):raise ValueError('Invalid resolved model')
        if returned==requested or returned in self.config.accepted_resolved_models:return returned
        if self.config.kind==ProviderKind.OPENAI and re.fullmatch(re.escape(requested)+r'-\d{4}-\d{2}-\d{2}',returned):return returned
        if self.config.kind==ProviderKind.OLLAMA and ':' not in requested and returned==requested+':latest':return returned
        if self.config.kind==ProviderKind.GEMINI and returned.removeprefix('models/')==requested:return returned
        raise ValueError('Unexpected resolved model')


def _chat_usage(body):
    u=body.get('usage')
    if not isinstance(u,dict):return None,None
    # Some gateways split the cache fields across the two detail objects.
    # An explicit zero is meaningful. Missing or conflicting counts stay unknown.
    def count(*fields):
        values=[source[key] for source,key in fields if isinstance(source,dict) and key in source]
        if not values or any(_integer(v) is None or v!=values[0] for v in values):return None
        return values[0]
    prompt=u.get('prompt_tokens_details')
    inputs=u.get('input_tokens_details')
    completion=u.get('completion_tokens_details')
    outputs=u.get('output_tokens_details')
    try:
        tokens=Tokens(
            input=count((u,'prompt_tokens'),(u,'input_tokens')),
            output=count((u,'completion_tokens'),(u,'output_tokens')),
            cached_input=count((prompt,'cached_tokens'),(inputs,'cached_tokens'),(u,'prompt_cache_hit_tokens')),
            reasoning=count((completion,'reasoning_tokens'),(outputs,'reasoning_tokens')),
            cache_write=count((prompt,'cache_write_tokens'),(inputs,'cache_write_tokens'),(u,'cache_write_tokens')))
    except ValueError:tokens=None
    return tokens,_cost(u.get('cost'))


class ChatAdapter(BaseAdapter):
    """Shared OpenAI-style protocol, with provider-specific options applied explicitly."""
    def generate(self,request,cancellation):
        model=self._model();kind=self.config.kind
        messages=[{'role':'system','content':request.system},{'role':'user','content':request.user}]
        payload={'model':model,'messages':messages,'stream':False}
        payload['max_tokens' if kind==ProviderKind.DEEPSEEK or self.config.legacy_max_tokens else 'max_completion_tokens']=request.max_output_tokens
        if self.config.json_mode:payload['response_format']={'type':'json_object'}
        if kind==ProviderKind.OPENAI:payload['store']=False
        effort = self._effort(request)
        if kind==ProviderKind.DEEPSEEK:
            payload['thinking']={'type':'enabled' if effort else 'disabled'}
        if effort and kind in (ProviderKind.OPENAI, ProviderKind.DEEPSEEK):
            payload['reasoning_effort'] = effort
        if kind==ProviderKind.OPENROUTER:
            if effort:payload['reasoning']={'effort':effort}
            payload['provider']={'allow_fallbacks':False,'require_parameters':True}
            if self.config.upstream:payload['provider']['only']=[self.config.upstream]
        body=self._json('POST','/chat/completions',cancellation,payload)
        tokens,cost=_chat_usage(body)
        if kind!=ProviderKind.OPENROUTER:cost=None
        try:
            choice=body['choices'][0]
            if choice.get('finish_reason')=='length':
                raise EngineError(ErrorCode.INVALID_RESPONSE,'Provider reached the output token limit.',retryable=True,uncertain_charge=True,usage=tokens,reported_cost=cost,truncated=True)
            message=choice['message'];text=message['content']
            if len(body['choices'])!=1 or choice.get('finish_reason')!='stop' or not isinstance(text,str) or not text.strip() or message.get('refusal') or message.get('tool_calls'):
                raise ValueError()
            if kind!=ProviderKind.CUSTOM and not body.get('model'):raise ValueError()
            resolved=self._resolved(body.get('model'),model)
        except (KeyError,IndexError,TypeError,ValueError,AttributeError):
            raise EngineError(ErrorCode.INVALID_RESPONSE,'Provider completion was empty, truncated, refused, or incompatible.',retryable=True,uncertain_charge=True,usage=tokens,reported_cost=cost) from None
        upstream=body.get('provider') if kind==ProviderKind.OPENROUTER else None
        if not isinstance(upstream,str) or not re.fullmatch(r'[A-Za-z0-9 _./-]{1,100}',upstream):upstream=None
        return GenerationResponse(text,tokens,cost,resolved,upstream)

    def test_connection(self,cancellation):
        if self.config.kind==ProviderKind.OPENROUTER:self._json('GET','/key',cancellation)
        return super().test_connection(cancellation)


class GeminiAdapter(BaseAdapter):
    def models(self,cancellation):
        output=[];seen=set();page=None
        for _ in range(100):
            path='/models?'+urlencode({'pageSize':100,**({'pageToken':page} if page else {})})
            body=self._json('GET',path,cancellation);models=body.get('models',[])
            if not isinstance(models,list):raise EngineError(ErrorCode.INVALID_RESPONSE,'Invalid Gemini model listing.')
            for item in models:
                if not isinstance(item,dict):continue
                ident=item.get('name','')
                methods=item.get('supportedGenerationMethods')
                if valid_model(ident) and isinstance(methods,list) and 'generateContent' in methods and ident not in seen:
                    seen.add(ident);output.append(ModelInfo(ident.removeprefix('models/')))
            new=body.get('nextPageToken')
            if not new:return tuple(output)
            if not isinstance(new,str) or new==page:break
            page=new
        raise EngineError(ErrorCode.INVALID_RESPONSE,'Gemini model listing exceeded pagination limits.')

    def generate(self,request,cancellation):
        model=self._model().removeprefix('models/')
        if '/' in model or not model:raise EngineError(ErrorCode.CONFIGURATION,'Invalid Gemini model identifier.')
        config={'maxOutputTokens':request.max_output_tokens}
        effort = self._effort(request)
        if effort:config['thinkingConfig']={'thinkingLevel':effort.upper()}
        if self.config.json_mode:config['responseMimeType']='application/json'
        body=self._json('POST','/models/'+quote(model,safe='')+':generateContent',cancellation,{'systemInstruction':{'parts':[{'text':request.system}]},'contents':[{'role':'user','parts':[{'text':request.user}]}],'generationConfig':config})
        usage=body.get('usageMetadata',{});tokens=None
        if isinstance(usage,dict):
            inp=_integer(usage.get('promptTokenCount'));visible=_integer(usage.get('candidatesTokenCount'));reason=_integer(usage.get('thoughtsTokenCount'));total=_integer(usage.get('totalTokenCount'))
            output=visible+reason if visible is not None and reason is not None else (total-inp if inp is not None and total is not None and total>=inp else None)
            try:tokens=Tokens(inp,output,_integer(usage.get('cachedContentTokenCount')),reason)
            except ValueError:pass
        try:
            candidates=body['candidates'];candidate=candidates[0]
            if candidate.get('finishReason')=='MAX_TOKENS':
                raise EngineError(ErrorCode.INVALID_RESPONSE,'Provider reached the output token limit.',retryable=True,uncertain_charge=True,usage=tokens,truncated=True)
            parts=candidate['content']['parts']
            if len(candidates)!=1 or candidate.get('finishReason')!='STOP' or any('functionCall' in p for p in parts):raise ValueError()
            text=''.join(p['text'] for p in parts if 'text' in p and not p.get('thought'))
            if not text.strip():raise ValueError()
            resolved=self._resolved(body.get('modelVersion'),model)
        except (KeyError,IndexError,TypeError,ValueError,AttributeError):
            raise EngineError(ErrorCode.INVALID_RESPONSE,'Gemini completion was empty, truncated, blocked, or incompatible.',retryable=True,uncertain_charge=True,usage=tokens) from None
        return GenerationResponse(text,tokens,resolved_model=resolved)


class OllamaAdapter(BaseAdapter):
    def models(self,cancellation):
        body=self._json('GET','/tags',cancellation);models=body.get('models')
        if not isinstance(models,list):raise EngineError(ErrorCode.INVALID_RESPONSE,'Invalid Ollama model listing.')
        entries = tuple(ModelInfo(x['name']) for x in models if isinstance(x,dict) and valid_model(x.get('name')) and ':cloud' not in x['name'].lower() and not x['name'].lower().endswith('-cloud'))
        selected = self.config.model
        if not selected or not any(m.id in (selected,selected+':latest') for m in entries):
            return entries
        try:
            info = self._json('POST','/show',cancellation,{'model':selected})
        except EngineError as exc:
            if exc.code == ErrorCode.CANCELLED:raise
            return entries
        thinking = info.get('thinking')
        values = thinking.get('values') if isinstance(thinking,dict) else None
        if not isinstance(values,list):return entries
        levels = tuple(level for level in EFFORTS if level in values)
        return tuple(replace(m,reasoning_levels=levels) if m.id in (selected,selected+':latest') else m for m in entries)

    def generate(self,request,cancellation):
        payload={'model':self._model(),'messages':[{'role':'system','content':request.system},{'role':'user','content':request.user}],'stream':False,'options':{'num_predict':request.max_output_tokens}}
        effort = self._effort(request)
        if effort:payload['think']=effort
        if self.config.json_mode:payload['format']='json'
        body=self._json('POST','/chat',cancellation,payload)
        tokens=Tokens(_integer(body.get('prompt_eval_count')),_integer(body.get('eval_count')))
        try:
            if body.get('done_reason')=='length':
                raise EngineError(ErrorCode.INVALID_RESPONSE,'Provider reached the output token limit.',retryable=True,usage=tokens,truncated=True)
            text=body['message']['content']
            if body.get('done') is not True or body.get('done_reason') not in ('stop',None) or not isinstance(text,str) or not text.strip():raise ValueError()
            resolved=self._resolved(body.get('model'),self._model())
        except (KeyError,TypeError,ValueError):raise EngineError(ErrorCode.INVALID_RESPONSE,'Ollama completion was empty, truncated, or incompatible.',retryable=True,usage=tokens) from None
        return GenerationResponse(text,tokens,resolved_model=resolved)


class ProviderRegistry:
    def __init__(self,configs,credentials: Credentials,transport: Transport|None=None):
        configs=tuple(configs);self._configs={c.id:c for c in configs}
        if len(self._configs)!=len(configs):raise EngineError(ErrorCode.CONFIGURATION,'Duplicate provider identifiers.')
        self._credentials=credentials;self._transport=transport if transport is not None else HttpTransport()

    def adapter(self,selection: Selection):
        config=self._configs.get(selection.provider_id)
        if not config:raise EngineError(ErrorCode.CONFIGURATION,'Unknown provider selection.')
        if selection.model is not None:config=replace(config,model=selection.model)
        cls=GeminiAdapter if config.kind==ProviderKind.GEMINI else OllamaAdapter if config.kind==ProviderKind.OLLAMA else ChatAdapter
        return cls(config,self._credentials,self._transport)
