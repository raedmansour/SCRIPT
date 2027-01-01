import {useRef,useState} from 'react';
import {Check,KeyRound,Radio,Server,Sparkles,Subtitles,Wallet} from 'lucide-react';
import {useI18n} from '../i18n';
import {PageHeader} from '../components/layout/PageHeader';
import {Panel} from '../components/ui/Panel';
import {Button} from '../components/ui/Button';
import {Input} from '../components/ui/Input';
import {Switch} from '../components/ui/Switch';
import {Field} from '../components/ui/Field';
import {Select} from '../components/ui/Select';
import {Dialog} from '../components/ui/Dialog';
import {backend} from '../services/backend.service';
import {useRemote} from '../hooks/useRemote';
import type {ModelRates,Provider,ReasoningEffort,Settings as BackendSettings} from '../types/backend';
import {Notice,useAction} from './common';
import {UnsavedGuard} from './UnsavedGuard';
import {useVerification} from './verification';

const names:Record<string,string>={openai:'OpenAI',deepseek:'DeepSeek',gemini:'Google Gemini',openrouter:'OpenRouter',ollama:'Ollama','openai-compatible':'Custom OpenAI-compatible API'};
const blank=(kind:string):Provider=>({id:kind,kind,model:null,endpoint:null,enabled:true,credential_present:false,timeout_seconds:45,json_mode:true,legacy_max_tokens:false,allow_insecure_http:false,metered:kind!=='ollama',upstream:null,model_revision:'',accepted_resolved_models:[]});
const body=(p:Provider)=>{const {id,credential_present,discovered_models,reasoning_levels,connection_status,connection_checked_at,connection_error,connection_evidence,...values}=p;return values};
const same=(p:Provider,q:Provider)=>JSON.stringify(Object.entries(body(p)).sort(([a],[b])=>a.localeCompare(b)))===JSON.stringify(Object.entries(body(q)).sort(([a],[b])=>a.localeCompare(b)));
function ModelField({value,models,onChange}:{value:string;models:string[];onChange:(value:string)=>void}){
 const {t}=useI18n();const [manual,setManual]=useState(false),[draft,setDraft]=useState('');
 const manualOption='Enter model manually';
 const options=[...new Set([...(value?[value]:[]),...models]),manualOption];
 return <div className="input-group model-selector"><label>{t('Model')}</label>
   <Select label="Model" value={value} options={options} placeholder="Select model" onChange={model=>{if(model===manualOption){setDraft(value);setManual(true)}else onChange(model)}}/>
   <Dialog open={manual} onChange={setManual} title={t(manualOption)} description=""><div className="form-body"><Input label={t('Model name')} dir="ltr" autoComplete="off" value={draft} onChange={e=>setDraft(e.target.value)}/></div><div className="dialog-actions"><Button onClick={()=>setManual(false)}>{t('Cancel')}</Button><Button variant="primary" disabled={!draft.trim()} onClick={()=>{onChange(draft.trim());setManual(false)}}>{t('Save')}</Button></div></Dialog>
 </div>
}
function ReasoningControl({levels,value,onChange}:{
 levels:ReasoningEffort[];
 value:ReasoningEffort|'default';
 onChange:(level:ReasoningEffort|'default')=>void;
}){
 const {t}=useI18n();
 const labels={default:'Default',low:'Low',medium:'Medium',high:'High'};
 return <div className="input-group reasoning-control">
   <span id="reasoning-label">{t('Reasoning Effort')}</span>
   <div className="segmented" role="radiogroup" aria-labelledby="reasoning-label">
     {(['default',...levels] as const).map(level=><label key={level}>
       <input type="radio" name="reasoning-effort" checked={value===level} onChange={()=>onChange(level)}/>
       <span>{t(labels[level])}</span>
     </label>)}
   </div>
 </div>;
}
const rateFields=['input_per_million','output_per_million','cached_per_million','cache_write_per_million'] as const;
const rateLabels=['Input rate','Output rate','Cached input rate','Cache write rate'];
type RateDraft=Record<typeof rateFields[number],string>;

function ModelPricing({rates,draft,onChange,currency}:{
 rates?:ModelRates;
 draft?:RateDraft;
 onChange:(values:RateDraft)=>void;
 currency:string;
}){
 const {t}=useI18n();
 const values:RateDraft=draft??{
   input_per_million:rates?.input_per_million??'',output_per_million:rates?.output_per_million??'',
   cached_per_million:rates?.cached_per_million??'',cache_write_per_million:rates?.cache_write_per_million??''
 };
 const fields=<div className="model-pricing-grid">{rateFields.map((key,index)=>
   <Input key={key} label={t(rateLabels[index])} dir="ltr" inputMode="decimal" required={index<2}
     placeholder={index<2?'0.00':t('Optional')} value={values[key]}
     onChange={e=>onChange({...values,[key]:e.target.value.trim()})}/>
 )}</div>;
 const units=t('Rates per million tokens ({currency})',{currency});
 return <div className="model-pricing">
   {rates?<details>
     <summary>{units} · {t('Input rate')} <bdi>{rates.input_per_million}</bdi> · {t('Output rate')} <bdi>{rates.output_per_million}</bdi></summary>
     {fields}
   </details>:<>
     <Notice error="missing_model_pricing"/>
     <span>{units}</span>{fields}
   </>}
   {rates&&rates.currency!==currency&&!draft&&<Notice error="pricing_currency_mismatch"/>}
 </div>;
}
function EngineForm({entries,settings,refresh}:{entries:Provider[];settings:BackendSettings;refresh:()=>void}){
 const {t}=useI18n();const initial=entries.find(p=>p.id===settings.active?.provider_id)||entries[0];
 const [p,setP]=useState(initial),[original,setOriginal]=useState(initial),[secret,setSecret]=useState(''),[models,setModels]=useState<string[]>(initial.discovered_models||[]),[verification,setVerification]=useVerification(),[activate,setActivate]=useState(false),[clearActive,setClearActive]=useState(false);
 const [budget,setBudget]=useState(settings.budget),[prefs,setPrefs]=useState(settings.preferences),[savedSettings,setSavedSettings]=useState(settings);
 const [draftPrice,setDraftPrice]=useState<RateDraft>();
 const [draftEffort,setDraftEffort]=useState<ReasoningEffort|'default'>();
 const model=p.model||'';
 const modelKey=p.kind==='gemini'?model.replace(/^models\//,''):p.kind==='openai'?model.replace(/-\d{4}-\d{2}-\d{2}$/,''):model;
 const levels=savedSettings.reasoning_levels?.[p.kind]?.[modelKey]??p.reasoning_levels?.[model]??p.reasoning_levels?.[model+':latest']??[];
 const savedEffort=savedSettings.reasoning_efforts?.[p.id]?.[model]??'default';
 const effort=draftEffort??savedEffort;
 const effortDirty=effort!==savedEffort;
 const priceKey=p.kind==='gemini'?modelKey:model;
 const official=savedSettings.pricing_defaults?.[p.kind]?.[priceKey];
 const manual=savedSettings.saved_prices?.find(row=>row.provider_id===p.id&&row.model===model);
 const rates=manual??official;
 const priceDirty=!!draftPrice;
 const validPrice=!draftPrice||rateFields.every((key,i)=>{
   const raw=draftPrice[key];
   return raw===''?i>=2:/^\d{1,10}(\.\d{1,8})?$/.test(raw)&&Number(raw)>(i<2?0:-1);
 });
 const [manage,setManage]=useState(false);const modelCache=useRef(new Map(entries.map(entry=>[entry.id,entry.discovered_models||[]])));const revision=useRef(0),action=useAction();
 const providerDirty=!same(p,original)||!!secret;const policyDirty=JSON.stringify(budget)!==JSON.stringify(savedSettings.budget)||JSON.stringify(prefs)!==JSON.stringify(savedSettings.preferences);const dirty=priceDirty||effortDirty||providerDirty||policyDirty||activate||clearActive;
 const invalidate=()=>{revision.current++;setVerification('')};const patch=(values:Partial<Provider>)=>{if('model' in values){setDraftEffort(undefined);setDraftPrice(undefined)}invalidate();setP(v=>({...v,...values}));if('endpoint' in values){setModels([])}};
 const choose=(id:string,primary:boolean)=>{if((providerDirty||effortDirty||priceDirty)&&!window.confirm(t('Discard unsaved provider changes?')))return;const entry=entries.find(e=>e.id===id);if(!entry)return;setDraftEffort(undefined);setDraftPrice(undefined);invalidate();setSecret('');setModels(modelCache.current.get(id)||[]);setP(entry);setOriginal(entry);setActivate(primary&&entry.id!==savedSettings.active?.provider_id);setClearActive(false);setManage(false)};
 const draftBody=()=>({...body(p),...(secret?{secret}:{})});
 const testProvider=(verify:boolean)=>action.run(async()=>{const current=revision.current;if(verify)setVerification('');const result=await backend.testProvider(p.id,draftBody());if(current!==revision.current)return;if(result.discovery_available){setModels(result.discovered_models);setP(v=>({...v,reasoning_levels:result.reasoning_levels}))}if(result.discovery_available&&!secret&&p.endpoint===original.endpoint)modelCache.current.set(p.id,result.discovered_models);if(verify)setVerification(result.verification||'');return result},result=>!result?'':verify?(result.selected_model_listed===false?'Selected model not listed':result.authentication_verified===true?'Connection tested':'Connection reachable; authentication unverified'):(result.discovery_available?'Model discovery available':'Model discovery unavailable'),verify?'Testing connection...':'Discovering models...');
 const configured=entries.some(x=>x.id===p.id&&(x.endpoint||x.credential_present||x.model));const safeProvider=providerDirty&&!secret&&configured&&!p.enabled&&same({...p,enabled:original.enabled},original);
 const canSave=dirty&&validPrice&&(!effortDirty||effort==='default'||levels.includes(effort))&&(!providerDirty||!!verification||safeProvider)&&(!activate||!!p.model&&p.enabled&&(configured||!!verification));
 async function submit(){const result=await backend.saveEngine({budget,timing:prefs.timing,max_requests:prefs.max_requests,batch_size:prefs.batch_size,context_cues:prefs.context_cues,provider_id:p.id,...(draftPrice?{pricing_model:model,price:{...draftPrice,cached_per_million:draftPrice.cached_per_million||null,cache_write_per_million:draftPrice.cache_write_per_million||null,currency:budget.currency,source:'Manual',effective_date:savedSettings.pricing_date}}:{}),...(effortDirty?{reasoning_model:model,reasoning_effort:effort}:{}),...(providerDirty?{provider:{...draftBody(),verification:verification||null}}:{}),activate:!clearActive&&(activate||providerDirty&&!!p.model&&p.enabled&&(!savedSettings.active||savedSettings.active.provider_id===p.id)),clear_active:clearActive});const list=await backend.providers();const persisted=list.find(x=>x.id===p.id)||p;setP(persisted);setOriginal(persisted);setModels(persisted.discovered_models||[]);modelCache.current.set(p.id,persisted.discovered_models||[]);setSecret('');setSavedSettings(result);setDraftPrice(undefined);setDraftEffort(undefined);setPrefs(result.preferences);setBudget(result.budget);setActivate(false);setClearActive(false);invalidate();refresh();return result}
 const local=p.kind==='ollama'||p.kind==='openai-compatible';
 return <><PageHeader title={t('AI Engine')} icon={Sparkles} action={<><span className="muted">{dirty?t('Unsaved changes'):''}</span><Button variant="primary" busy={action.busy} disabled={!canSave} onClick={()=>action.run(submit)}><Check size={18}/>{t('Save changes')}</Button></>}/><UnsavedGuard dirty={dirty&&!action.busy}/>
 <Panel title={t('Primary provider')} icon={Server} action={<Button small onClick={()=>setManage(v=>!v)}>{t('Manage providers')}</Button>}><div className="form-body compact-config"><Field label={t('Provider')} description={savedSettings.active?t('Active')+' - '+(names[entries.find(x=>x.id===savedSettings.active?.provider_id)?.kind||'']||savedSettings.active.provider_id):t('No active provider')}><select aria-label={t('AI provider')} value={p.id} onChange={e=>choose(e.target.value,true)}>{entries.map(x=><option key={x.id} value={x.id}>{t(names[x.kind]||x.kind)}</option>)}</select></Field>
 {manage&&<div className="saved-providers">{entries.map(x=><div key={x.id} className="integration-status"><span>{t(names[x.kind]||x.kind)} <small>{x.credential_present?t('Credential stored'):x.model?t('Configured'):t('Not configured')}</small></span><Button small onClick={()=>choose(x.id,false)}>{t('Edit connection')}</Button></div>)}{configured&&<Field label={t('Enabled')}><Switch label={t('Enabled')} checked={p.enabled} onChange={enabled=>patch({enabled})}/></Field>}{original.credential_present&&<Button small variant="danger" busy={action.busy} onClick={()=>{if(window.confirm(t('Remove credential')))void action.run(async()=>{await backend.credential(p.id,null);setOriginal(v=>({...v,credential_present:false}));setP(v=>({...v,credential_present:false}));setModels([]);modelCache.current.set(p.id,[]);refresh();return true})}}>{t('Remove credential')}</Button>}{savedSettings.active&&<Button small onClick={()=>{setClearActive(true);setActivate(false)}}>{t('Clear active provider')}</Button>}</div>}
 <div className="provider-fields credentials-fields"><Input label={t('API key')} type="password" icon={<KeyRound size={17}/>} value={secret} placeholder={original.credential_present?'••••••••':t('Enter API key')} autoComplete="new-password" name="provider-api-key" onChange={e=>{invalidate();setModels([]);setSecret(e.target.value)}}/><div className="model-settings">
   <ModelField value={model} models={models} onChange={value=>patch({model:value||null})}/>
   {levels.length>0&&<ReasoningControl levels={levels} value={effort} onChange={setDraftEffort}/>}
   {effort!=='default'&&!levels.includes(effort)&&<Notice error="unsupported_reasoning_effort"/>}
 </div>{local&&<Input label={t('Server URL')} dir="ltr" value={p.endpoint||''} placeholder={p.kind==='ollama'?'http://127.0.0.1:11434/api':'https://provider.example/v1'} onChange={e=>patch({endpoint:e.target.value||null})}/>}</div>
 <div className="form-actions"><Button busy={action.busy} onClick={()=>testProvider(false)}>{t('Discover models')}</Button><Button busy={action.busy} onClick={()=>testProvider(true)}><Radio size={16}/>{t('Test connection')}</Button>{configured&&p.model&&p.id!==savedSettings.active?.provider_id&&<Button small disabled={activate||providerDirty&&!verification} onClick={()=>{setActivate(true);setClearActive(false)}}>{t('Use as primary')}</Button>}</div>
</div></Panel>
 <Panel title={t('Spending controls')} icon={Wallet}><div className="form-body compact-config"><div><Input label={t('Monthly limit')} type="number" min={0} value={budget.monthly??''} placeholder={t('Unlimited')} onChange={e=>setBudget(b=>({...b,monthly:e.target.value||null}))}/></div>
 {p.metered&&model&&<ModelPricing rates={rates} draft={draftPrice} onChange={setDraftPrice} currency={budget.currency}/>}
 </div></Panel>
</>

}
export function Engine(){const {t}=useI18n();const providers=useRemote(backend.providers,'providers'),settings=useRemote(backend.settings,'engine-settings');const entries=providers.data?[...providers.data,...Object.keys(names).filter(k=>!providers.data!.some(p=>p.kind===k)).map(blank)]:[];return providers.data&&settings.data?<EngineForm entries={entries} settings={settings.data} refresh={()=>{providers.refresh();settings.refresh()}}/>:<><PageHeader title={t('AI Engine')} description={t('Provider configuration')} icon={Sparkles}/><Notice error={providers.error||settings.error} loading/></>}
