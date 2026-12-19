import {useRef,useState} from 'react';
import {Check,KeyRound,Link2,Plug,Radio,RefreshCw,Settings2} from 'lucide-react';
import {useI18n} from '../i18n';
import {PageHeader} from '../components/layout/PageHeader';
import {Panel} from '../components/ui/Panel';
import {Button} from '../components/ui/Button';
import {Input} from '../components/ui/Input';
import {Switch} from '../components/ui/Switch';
import {Dialog} from '../components/ui/Dialog';
import {backend} from '../services/backend.service';
import {ApiError} from '../services/api';
import {useRemote} from '../hooks/useRemote';
import type {Integration} from '../types/backend';
import {Notice,useAction} from './common';
import {useVerification} from './verification';
import {UnsavedGuard} from './UnsavedGuard';

const services=['Sonarr','Radarr','Bazarr'];
const empty=(kind:string):Integration=>({kind,url:'',enabled:false,credential_present:false,status:'unconfigured',last_success:null,error:null,mappings:[]});
function stateLabel(item:Integration){if(!item.credential_present)return 'Not configured';if(!item.enabled)return 'Disabled';return item.status==='synchronized'?'Connected':item.status==='synchronizing'?'Synchronizing':item.status==='error'?'Synchronization failed':item.status==='connected'?'Connected':'Pending synchronization'}
function failure(item:Integration){if(item.status==='error')throw new ApiError(item.error||'refresh_failed',400);return item}
function ConnectionEditor({item,name,close,refresh}:{item:Integration;name:string;close:()=>void;refresh:()=>void}){
 const {t}=useI18n();const [url,setUrl]=useState(item.url),[secret,setSecret]=useState(''),[mappings,setMappings]=useState(item.mappings),[verification,setVerification]=useVerification();
 const [testStatus,setTestStatus]=useState('');const revision=useRef(0),action=useAction(refresh);
 const dirty=url!==item.url||!!secret||JSON.stringify(mappings)!==JSON.stringify(item.mappings);
 const invalidate=()=>{revision.current++;setVerification('');setTestStatus('')};
 const test=()=>action.run(async()=>{const current=revision.current;setTestStatus('Testing');setVerification('');try{const result=await backend.testIntegration(item.kind,{url,...(secret?{secret}:{})});if(current!==revision.current)return;setVerification(result.verification);setTestStatus('Verified but not saved')}catch(error){if(current===revision.current)setTestStatus('Connection failed');throw error}},'Connection tested','Testing connection...');
 const save=()=>action.run(async()=>{const saved=await backend.saveIntegration(item.kind,{url,enabled:item.credential_present?item.enabled:true,mappings,verification,...(secret?{secret}:{})});setSecret('');close();return failure(saved)},saved=>saved.enabled&&saved.sync_result?'Synchronization completed':'Saved','Saving and synchronizing...');
 const safeSettings=item.credential_present&&url===item.url&&!secret&&JSON.stringify(mappings)!==JSON.stringify(item.mappings);
 const remove=()=>action.run(async()=>{await backend.saveIntegration(item.kind,{url:item.url,enabled:false,mappings:item.mappings,remove_credential:true});close();return true});
 return <Dialog open onChange={open=>{if(!open&&!action.busy&&(!dirty||window.confirm(t('Discard unsaved changes and leave this page?'))))close()}} title={`${name} - ${t('Connection')}`} description={t('Test the service connection before saving.')}>
  <UnsavedGuard dirty={dirty&&!action.busy}/>
  <div className="form-body compact-config">
   <Input label={t('Server URL')} dir="ltr" icon={<Link2 size={17}/>} value={url} onChange={e=>{invalidate();setUrl(e.target.value)}} disabled={action.busy} placeholder="http://service:port"/>
   <Input label={t('API key')} type="password" icon={<KeyRound size={17}/>} value={secret} placeholder={item.credential_present?'••••••••':t('Enter API key')} hint={item.credential_present?t('Credential stored'):undefined} autoComplete="new-password" name="integration-api-key" onChange={e=>{invalidate();setSecret(e.target.value)}} disabled={action.busy}/>
   <div className="form-actions"><Button busy={action.busy} disabled={!url||(!secret&&!item.credential_present)} onClick={test}><Radio size={16}/>{t('Test connection')}</Button><Button variant="primary" busy={action.busy} disabled={!verification&&!safeSettings} onClick={save}><Check size={16}/>{t('Save')}</Button></div>
   <div className="connection-result" aria-live="polite">{testStatus&&t(verification?testStatus:testStatus==='Verified but not saved'?'Test expired':testStatus)}{action.error&&<small className="error-text">{t(action.error)}</small>}</div>
   <details><summary className="config-summary"><Settings2 size={16}/>{t('Advanced Settings')}</summary><div className="advanced-content"><h3>{t('Path mappings')}</h3><p>{t('Optional when the media path is accessible within a trusted library root.')}</p>{mappings.map((mapping,i)=><div className="mapping-row" key={i}><Input label={t('Source path')} dir="ltr" value={mapping.source} onChange={e=>setMappings(v=>v.map((m,j)=>i===j?{...m,source:e.target.value}:m))}/><Input label={t('Destination path')} dir="ltr" value={mapping.destination} onChange={e=>setMappings(v=>v.map((m,j)=>i===j?{...m,destination:e.target.value}:m))}/><Button small onClick={()=>setMappings(v=>v.filter((_,j)=>i!==j))}>{t('Remove mapping')}</Button></div>)}<Button small onClick={()=>setMappings(v=>[...v,{source:'',destination:''}])}>{t('Add mapping')}</Button>{item.credential_present&&<Button small variant="danger" busy={action.busy} onClick={()=>{if(window.confirm(t('Remove credential')))void remove()}}>{t('Remove credential')}</Button>}</div></details>
  </div></Dialog>
}
function IntegrationCard({item,name,index,refresh,edit,onSync}:{item:Integration;name:string;index:number;refresh:()=>void;edit:()=>void;onSync:(active:boolean)=>void}){
 const {t,date}=useI18n();const action=useAction(refresh);
 async function toggle(enabled:boolean){onSync(true);try{const verification=enabled?(await backend.testIntegration(item.kind,{url:item.url})).verification:undefined;return failure(await backend.saveIntegration(item.kind,{url:item.url,enabled,mappings:item.mappings,verification}))}finally{onSync(false)}}
 return <Panel title={name} action={<Switch label={t('Enable {name}',{name})} checked={item.enabled} disabled={!item.credential_present||action.busy||item.status==='synchronizing'} onChange={enabled=>action.run(()=>toggle(enabled),enabled?'Synchronization completed':'Disabled',enabled?'Testing connection...':'Working...')}/>}><div className="form-body compact-config">
  <div className="service-description"><div className={`service-mark service-${index}`}>{name[0]}</div><div><h3>{t(index===2?'Subtitle discovery':'Library synchronization')}</h3><p>{t(index===2?'Find Arabic and English subtitle pairs.':'Import titles and media paths.')}</p></div></div>
  <div className="integration-status"><span className={item.status==='error'?'error-text':item.enabled&&item.status==='synchronized'?'success-text':'muted'}>{t(stateLabel(item))}</span><span>{item.credential_present?t('Credential stored'):t('No credential stored')}</span></div>
  <div className="integration-status"><span>{t(index===2?'Subtitle metadata':index===0?'TV Shows':'Movies')}</span><strong>{item.catalog_count??0}</strong></div>
  <div className="integration-status"><span>{t('Last successful synchronization')}</span><bdi>{item.last_success?date(item.last_success):t('Unknown')}</bdi></div>
  {item.error&&<p className="error-text">{t(item.error)}</p>}{item.status==='synchronizing'&&<progress max={item.progress?.total||1} value={item.progress?.completed||0}/>}
  <div className="form-actions"><Button small onClick={edit}>{t(item.url?'Edit connection':'Configure')}</Button><Button small busy={action.busy} disabled={!item.enabled||!item.credential_present||item.status==='synchronizing'} onClick={()=>action.run(async()=>{onSync(true);try{return await backend.sync(item.kind)}finally{onSync(false)}},'Synchronization completed','Synchronizing...')}><RefreshCw size={15}/>{t('Synchronize')}</Button></div>
 </div></Panel>
}
export function Integrations(){
 const {t}=useI18n();const [editing,setEditing]=useState<string|null>(null),[syncs,setSyncs]=useState(0);const d=useRemote(backend.integrations,'integrations',syncs?3000:30000);
 const onSync=(active:boolean)=>setSyncs(v=>Math.max(0,v+(active?1:-1)));const items=services.map(name=>d.data?.find(i=>i.kind===name.toLowerCase())||empty(name.toLowerCase()));
 const item=items.find(i=>i.kind===editing);
 return <><PageHeader title={t('Integrations')} description={t('Media services')} icon={Plug}/><Notice error={d.error} loading={!d.data}/>{d.data&&<div className="integrations-grid live-integrations">{items.map((i,index)=><IntegrationCard key={i.kind} item={i} name={services[index]} index={index} refresh={d.refresh} edit={()=>setEditing(i.kind)} onSync={onSync}/>)}</div>}{item&&<ConnectionEditor key={item.kind} item={item} name={services[items.indexOf(item)]} close={()=>setEditing(null)} refresh={d.refresh}/>}</>
}
