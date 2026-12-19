import {useRef,useState} from 'react';
import {Check,FileText,Folder,Radio,Settings,ShieldCheck,SlidersHorizontal,Workflow} from 'lucide-react';
import {useI18n} from '../i18n';
import {PageHeader} from '../components/layout/PageHeader';
import {Panel} from '../components/ui/Panel';
import {Button} from '../components/ui/Button';
import {Input} from '../components/ui/Input';
import {Switch} from '../components/ui/Switch';
import {Field} from '../components/ui/Field';
import {DurationInput} from '../components/ui/DurationInput';
import {validDuration,type DurationUnit} from '../lib/durations';
import {Dialog} from '../components/ui/Dialog';
import {backend} from '../services/backend.service';
import {ApiError,api} from '../services/api';
import {useRemote} from '../hooks/useRemote';
import type {Automation,Settings as BackendSettings,Status,Provider} from '../types/backend';
import {Notice,useAction} from './common';
import {AccountSettings} from './AccountSettings';
import {UnsavedGuard} from './UnsavedGuard';

type General={automation:Automation;suffix:string;concurrency:number};
const unitFor=(minutes:number):DurationUnit=>minutes%1440===0?'Days':minutes%60===0?'Hours':'Minutes';
const advanceFields=[['fallback_seconds',10,3600],['metadata_probe_minutes',1,1440],['stable_seconds',1,60],['max_retries',0,5]] as const;
function validGeneral(value:General){const a=value.automation;return /^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$/.test(value.suffix)&&Number.isInteger(value.concurrency)&&value.concurrency>=1&&value.concurrency<=4&&validDuration(a.scan_minutes,'Minutes')&&validDuration(a.retry_minutes,'Minutes')&&advanceFields.every(([key,min,max])=>Number.isInteger(a[key])&&a[key]>=min&&a[key]<=max)&&Object.entries(a.provider_limits).every(([id,n])=>/^[A-Za-z0-9_.-]{1,80}$/.test(id)&&Number.isInteger(n)&&n>=1&&n<=4)}
function importGeneral(text:string):General{
 const obj=JSON.parse(text);const a=obj?.automation;
 if(obj?.version!==1||!a||typeof obj.suffix!=='string'||typeof obj.concurrency!=='number'||!a.provider_limits||typeof a.provider_limits!=='object'||Array.isArray(a.provider_limits)||!['live_discovery','periodic_enabled','startup_scan'].every(k=>typeof a[k]==='boolean'))throw new ApiError('Invalid preferences file',400);
 const automation:Automation={live_discovery:a.live_discovery,periodic_enabled:a.periodic_enabled,startup_scan:a.startup_scan,scan_minutes:a.scan_minutes,retry_minutes:a.retry_minutes,fallback_seconds:a.fallback_seconds,metadata_probe_minutes:a.metadata_probe_minutes,stable_seconds:a.stable_seconds,max_retries:a.max_retries,provider_limits:Object.fromEntries(Object.entries(a.provider_limits)) as Record<string,number>};
 const value={automation,suffix:obj.suffix,concurrency:obj.concurrency};if(!validGeneral(value))throw new ApiError('Invalid preferences file',400);return value;
}
function ModeControl({status,refresh}:{status:Status;refresh:()=>void}){
 const {t}=useI18n();const action=useAction(refresh);
 return <><Field label={t('Processing mode')} description={t(status.mode==='manual'?'Processing begins when you request it.':'New eligible pairs may consume AI credits. Existing backlog requires separate authorization.')}><div className="segmented">{(['manual','automatic'] as const).map(mode=><button key={mode} className={status.mode===mode?'selected':''} disabled={action.busy||status.mode===mode&&!(mode==='automatic'&&!status.automatic_policy_valid)} onClick={()=>void action.run(()=>backend.mode(mode))}>{t(mode==='manual'?'Manual':'Automatic')}</button>)}</div></Field>{status.mode==='automatic'&&!status.automatic_policy_valid&&<Notice error="Automatic policy invalidated"/>}</>
}
function MediaFolders(){
 const {t}=useI18n();const roots=useRemote(backend.roots,'roots');const [folder,setFolder]=useState('');const action=useAction(roots.refresh);
 return <Panel title={t('Media Folders')} icon={Folder}><div className="form-body"><Notice error={roots.error} loading={!roots.data}/>{roots.data?.input_roots.map(root=><div className="integration-status" key={root}><bdi>{root}</bdi>{roots.data?.editable_roots.includes(root)&&<Button small busy={action.busy} onClick={()=>action.run(()=>backend.saveRoots(roots.data!.editable_roots.filter(r=>r!==root)))}>{t('Remove')}</Button>}</div>)}<Input label={t('Local Path')} dir="ltr" value={folder} onChange={e=>setFolder(e.target.value)}/><div className="form-actions"><Button disabled={!folder.trim()||!roots.data} busy={action.busy} onClick={async()=>{if(await action.run(()=>backend.saveRoots([...roots.data!.editable_roots,folder.trim()])))setFolder('')}}>{t('Authorize folder')}</Button></div></div></Panel>
}
function BackupSettings(){
 const {t,date}=useI18n();
 const state=useRemote(()=>api<{enabled:boolean;interval_days:number;last_success:string|null;last_error?:string|null;max_archive_bytes:number;billing_hold?:boolean}>('/backups'),'backup-settings');
 const [password,setPassword]=useState(''),[file,setFile]=useState<File|null>(null),[mode,setMode]=useState<'export'|'restore'|null>(null);
 const action=useAction(state.refresh);
 const close=()=>{setMode(null);setPassword('');setFile(null)};
 const transfer=async()=>{
   if(mode==='export'){
     const response=await fetch('/api/v1/backups/export',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Script-Request':'1'},body:JSON.stringify({password})});
     if(!response.ok)throw new ApiError('invalid_backup',response.status);
     const url=URL.createObjectURL(await response.blob());const link=document.createElement('a');link.href=url;link.download='SCRIPT-'+new Date().toISOString().slice(0,10)+'.scriptbackup';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
   }else if(file){
     if(file.size>(state.data?.max_archive_bytes||128*1024*1024))throw new ApiError('invalid_backup',400);
     const encodedPassword=btoa(String.fromCharCode(...new TextEncoder().encode(password)));
     const response=await fetch('/api/v1/backups/restore',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/octet-stream','X-Script-Request':'1','X-Script-Restore-Confirmed':'1','X-Script-Backup-Password':encodedPassword},body:file});
     if(!response.ok){const error=await response.json().catch(()=>null);throw new ApiError(error?.error?.code||'invalid_backup',response.status)}
     window.location.reload();
   }
   close();return true;
 };
 const value=state.data;
 return <Panel title={t('Backup & Restore')} icon={ShieldCheck}><div className="form-body">
   <Notice error={state.error} loading={!value}/>
   {value&&<><Field label={t('Automatic Backup')}><Switch label={t('Automatic Backup')} checked={value.enabled} onChange={enabled=>void action.run(()=>api('/backups','PUT',{enabled,interval_days:value.interval_days}))}/></Field>
   <Field label={t('Backup interval')}><select aria-label={t('Backup interval')} value={value.interval_days} onChange={e=>void action.run(()=>api('/backups','PUT',{enabled:value.enabled,interval_days:Number(e.target.value)}))}>{Array.from(new Set([1,7,14,30,value.interval_days])).sort((a,b)=>a-b).map(n=><option key={n} value={n}>{n} {t('Days')}</option>)}</select></Field>
   <Field label={t('Last Backup')}><span>{value.last_success?date(value.last_success):t('Unknown')}{value.last_error&&<small className="muted"> · {t(value.last_error)}</small>}</span></Field></>}
   {value?.billing_hold&&<p className="muted">{t('Restored spending history is incomplete; metered processing is held until the next UTC month.')}</p>}
   <div className="form-actions"><Button onClick={()=>setMode('export')}>{t('Create Backup')}</Button><Button onClick={()=>setMode('restore')}>{t('Restore Backup')}</Button></div>
   <Dialog open={mode!==null} onChange={open=>{if(!open&&!action.busy)close()}} title={t(mode==='restore'?'Restore Backup':'Create Backup')} description={t(mode==='restore'?'Replace current application data with the selected backup. You will sign in again.':'Use a password to protect the portable backup.')}>
     <div className="form-body">{mode==='restore'&&<Input label={t('Backup file')} type="file" accept=".scriptbackup" onChange={e=>setFile(e.target.files?.[0]||null)}/>}<Input label={t('Backup password')} type="password" value={password} onChange={e=>setPassword(e.target.value)} autoComplete="off"/></div>
     <div className="dialog-actions"><Button disabled={action.busy} onClick={close}>{t('Cancel')}</Button><Button variant={mode==='restore'?'danger':'primary'} busy={action.busy} disabled={password.length<8||mode==='restore'&&!file} onClick={()=>void action.run(transfer)}>{t(mode==='restore'?'Restore Backup':'Create Backup')}</Button></div>
   </Dialog>
 </div></Panel>
}
function GeneralForm({status,settings,providers,refresh}:{status:Status;settings:BackendSettings;providers:Provider[];refresh:()=>void}){
 const {t,date,language,setLanguage}=useI18n();const initial={automation:status.settings,suffix:settings.preferences.suffix,concurrency:settings.preferences.concurrency};
 const [saved,setSaved]=useState<General>(initial),[draft,setDraft]=useState<General>(initial),[scanUnit,setScanUnit]=useState(unitFor(initial.automation.scan_minutes)),[retryUnit,setRetryUnit]=useState(unitFor(initial.automation.retry_minutes)),[imported,setImported]=useState<General|null>(null);
 const action=useAction(refresh),fileRef=useRef<HTMLInputElement>(null);const a=draft.automation;const dirty=JSON.stringify(saved)!==JSON.stringify(draft);const valid=validGeneral(draft)&&validDuration(a.scan_minutes,scanUnit)&&validDuration(a.retry_minutes,retryUnit);
 const patch=(value:Partial<Automation>)=>setDraft(d=>({...d,automation:{...d.automation,...value}}));
 async function save(){const result=await backend.saveGeneral(draft);setSaved(draft);return result}
 function download(){const url=URL.createObjectURL(new Blob([JSON.stringify({version:1,...saved},null,2)],{type:'application/json'}));const link=document.createElement('a');link.href=url;link.download='script-preferences.json';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}
 return <><PageHeader title={t('Settings')} icon={Settings} action={<><span className="muted">{dirty?t('Unsaved changes'):''}</span><Button variant="primary" busy={action.busy} disabled={!valid||!dirty} onClick={()=>action.run(save)}><Check size={18}/>{t('Save changes')}</Button></>}/><UnsavedGuard dirty={dirty&&!action.busy}/>
 <Panel title={t('Appearance')} icon={Settings}><div className="form-body"><Field label={t('Interface language')}><div className="segmented language-settings"><button className={language==='en'?'selected':''} lang="en" aria-pressed={language==='en'} onClick={()=>setLanguage('en')}>English</button><button className={language==='ar'?'selected':''} lang="ar" aria-pressed={language==='ar'} onClick={()=>setLanguage('ar')}>العربية</button></div></Field></div></Panel>
 <Panel title={t('Library Discovery')} icon={Radio}><div className="form-body discovery-form"><Field label={t('Instant discovery')}><Switch label={t('Instant discovery')} checked={a.live_discovery} onChange={live_discovery=>patch({live_discovery})}/></Field><Field label={t('Periodic backup scan')}><Switch label={t('Periodic backup scan')} checked={a.periodic_enabled} onChange={periodic_enabled=>patch({periodic_enabled})}/></Field><Field label={t('Scan interval')}><DurationInput label="Scan interval" minutes={a.scan_minutes} unit={scanUnit} onChange={(scan_minutes,unit)=>{setScanUnit(unit);patch({scan_minutes})}} showError/></Field><Field label={t('Scan on startup')}><Switch label={t('Scan on startup')} checked={a.startup_scan} onChange={startup_scan=>patch({startup_scan})}/></Field><Field label={t('Discovery status')} description={status.watcher==='no-roots'?t('No trusted media locations configured'):t(status.watcher)}><span className="muted">{status.scheduler.last_success?date(status.scheduler.last_success):t('Unknown')}</span></Field><div className="form-actions"><Button busy={action.busy} onClick={()=>action.run(backend.refreshLibrary,'Library refreshed','Refreshing library...')}>{t('Refresh library')}</Button></div></div></Panel>
 <Panel title={t('Processing and automation')} icon={Workflow}><div className="form-body discovery-form"><ModeControl status={status} refresh={refresh}/><Field label={t('Concurrent jobs')}><div className="concurrency-control"><Input aria-label={t('Concurrent jobs')} type="number" min={1} max={4} value={draft.concurrency} onChange={e=>setDraft(d=>({...d,concurrency:e.target.valueAsNumber}))}/></div></Field><Field label={t('Retry interval')}><DurationInput label="Retry interval" minutes={a.retry_minutes} unit={retryUnit} onChange={(retry_minutes,unit)=>{setRetryUnit(unit);patch({retry_minutes})}} showError/></Field></div></Panel>
 <MediaFolders/>
 <Panel title={t('File management')} icon={FileText}><div className="form-body"><Field label={t('Output suffix')}><Input aria-label={t('Output suffix')} value={draft.suffix} dir="ltr" onChange={e=>setDraft(d=>({...d,suffix:e.target.value}))}/></Field><div className="file-example"><FileText size={19}/><div><small>{t('Output filename')}</small><code dir="ltr">Series.S01E01.ar.{draft.suffix||'NOIR'}.srt</code></div></div></div></Panel>
 <AccountSettings/>
 <BackupSettings/>
 <Panel title={t('Preferences backup')} icon={FileText}><div className="form-body"><div className="form-actions"><Button onClick={download}>{t('Export preferences')}</Button><Button onClick={()=>fileRef.current?.click()}>{t('Import preferences')}</Button><input hidden type="file" ref={fileRef} accept=".json,application/json" onChange={async e=>{const file=e.target.files?.[0];e.target.value='';if(!file)return;await action.run(async()=>{if(file.size>100000)throw new ApiError('Invalid preferences file',400);setImported(importGeneral(await file.text()));return true},'')}}/></div></div></Panel>
 <section className="panel"><details><summary className="config-summary"><SlidersHorizontal size={18}/>{t('Advanced Settings')}</summary><div className="form-body discovery-form">{advanceFields.map(([key,min,max])=><Field key={key} label={t(key)}><Input aria-label={t(key)} type="number" min={min} max={max} value={a[key]} onChange={e=>patch({[key]:e.target.valueAsNumber})}/></Field>)}{providers.map(p=><Field key={p.id} label={`${t('Provider concurrency')} - ${p.kind}`}><Input type="number" min={1} max={4} value={a.provider_limits[p.id]||1} onChange={e=>patch({provider_limits:{...a.provider_limits,[p.id]:e.target.valueAsNumber}})}/></Field>)}</div></details></section>
 <Dialog open={!!imported} onChange={open=>{if(!open)setImported(null)}} title={t('Review imported preferences')} description={t('Review these values before applying them to the draft. Save Changes will persist the draft.')}>
 {imported&&<div className="form-body"><p>{t('Output suffix')}: <bdi>{imported.suffix}</bdi></p><p>{t('Concurrent jobs')}: {imported.concurrency}</p><p>{t('Scan interval')}: {imported.automation.scan_minutes} {t('Minutes')}</p><p>{t('Retry interval')}: {imported.automation.retry_minutes} {t('Minutes')}</p><p>{t('Instant discovery')}: {t(imported.automation.live_discovery?'On':'Off')}</p><p>{t('Periodic backup scan')}: {t(imported.automation.periodic_enabled?'On':'Off')}</p><p>{t('Scan on startup')}: {t(imported.automation.startup_scan?'On':'Off')}</p>{advanceFields.map(([key])=><p key={key}>{t(key)}: {imported.automation[key]}</p>)}{Object.entries(imported.automation.provider_limits).map(([id,n])=><p key={id}>{t('Provider concurrency')} ({id}): {n}</p>)}</div>}<div className="dialog-actions"><Button onClick={()=>setImported(null)}>{t('Cancel')}</Button><Button variant="primary" onClick={()=>{if(imported){setDraft(imported);setScanUnit(unitFor(imported.automation.scan_minutes));setRetryUnit(unitFor(imported.automation.retry_minutes));setImported(null)}}}>{t('Apply to draft')}</Button></div></Dialog></>
}
export function SettingsPage(){const {t}=useI18n();const s=useRemote(backend.automation,'settings-automation',10000),p=useRemote(backend.providers,'settings-providers'),settings=useRemote(backend.settings,'settings-general');return s.data&&settings.data?<GeneralForm status={s.data} settings={settings.data} providers={p.data||[]} refresh={()=>{s.refresh();settings.refresh();p.refresh()}}/>:<><PageHeader title={t('Settings')} icon={Settings}/><Notice error={s.error||settings.error} loading/></>}
