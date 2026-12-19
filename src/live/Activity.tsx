import {useState} from 'react';
import {History,ListOrdered,ScrollText,Wallet} from 'lucide-react';
import {useI18n} from '../i18n';
import {PageHeader} from '../components/layout/PageHeader';
import {Panel} from '../components/ui/Panel';
import {Button} from '../components/ui/Button';
import {Dialog} from '../components/ui/Dialog';
import {Status,type StatusKind} from '../components/ui/Status';
import {Progress} from '../components/ui/Progress';
import {backend} from '../services/backend.service';
import {useIncremental} from '../hooks/useIncremental';
import {useRemote} from '../hooks/useRemote';
import type {Job,Money,Usage} from '../types/backend';
import {Notice,ActionNotice,useAction} from './common';
import {SearchInput} from '../components/ui/Input';
import {Select} from '../components/ui/Select';
import {EmptyState} from '../components/ui/EmptyState';

function Cost({value}:{value:Money|null|undefined}){const {t}=useI18n();return <bdi>{value?value.amount+' '+value.currency:t('Unknown')}</bdi>}
function UsageDetails({data}:{data:Usage}){
 const {t}=useI18n();const u=data.usage;
 const costs=[['Calculated cost',u.known_calculated_cost],['Provider-reported cost',u.known_provider_reported_cost],['Verified billing',u.actual_billing]] as const;
 return <div className="form-body"><div className="usage-metrics">{[['Requests',u.requests],['Input tokens',u.provider_tokens.input],['Output tokens',u.provider_tokens.output]].filter(([,value])=>value!==null&&Number(value)>0).map(([label,value])=><div key={label}><small>{t(String(label))}</small><strong>{value}</strong></div>)}</div>
 {costs.filter(([,value])=>value).map(([label,value])=><p key={label}>{t(label)}: <Cost value={value}/></p>)}{!costs.some(([,value])=>value)&&<p className="muted">{t('Actual spending unavailable')}</p>}
 {!!data.uncertain_requests&&<p>{t('Uncertain charges')}: {data.uncertain_requests}</p>}</div>
}
export function UsagePanel({job}:{job?:string}){
 const {t}=useI18n();const d=useRemote(()=>backend.usage(job?'all':'month',job),job||'month',30000);
 return <Panel title={t('Usage & Cost')} icon={Wallet}><Notice error={d.error} loading={!d.data}/>{d.data&&<UsageDetails data={d.data}/>}</Panel>
}
function jobStatus(state:string):StatusKind{
 if(state==='preparing'||state==='processing')return 'processing';
 if(state==='queued'||state==='completed'||state==='failed'||state==='paused')return state;
 return 'neutral';
}
function JobRow({job,refresh}:{job:Job;refresh?:()=>void}){
  const {t,date}=useI18n();
  const action=useAction(refresh);
  const [recovery,setRecovery]=useState<'retry'|'resume'>();
  const [uncertain,setUncertain]=useState(false),[usage,setUsage]=useState(false);
  const [refreshBudget,setRefreshBudget]=useState(false),[refreshPricing,setRefreshPricing]=useState(false);
  const terminal=['completed','failed','cancelled'].includes(job.state);
  const canResume=['paused','interrupted','awaiting-authorization'].includes(job.state);
  const canRetry=['failed','cancelled','blocked-budget','blocked-prerequisites'].includes(job.state);
  function openRecovery(kind:'retry'|'resume'){
    setUncertain(false);setRefreshBudget(false);setRefreshPricing(false);setRecovery(kind);
  }
  return <div className="form-body job-row-live">
    <div className="heading-actions"><strong><bdi>{job.media?.filename||job.scope.reference}</bdi></strong><Status kind={jobStatus(job.state)} label={job.state}/></div>
    <small><bdi>{job.id} · {job.provider_id}/{job.model}</bdi></small>
    {job.progress&&<><Progress value={job.progress.total?100*job.progress.completed/job.progress.total:0}/><p>{t(job.progress.stage)} · {job.progress.completed}/{job.progress.total} · {t('Cached batches')}: {job.progress.cached_batches}</p></>}
    <p>{job.progress?.request_retries!==undefined&&<>{t('Request retries')}: {job.progress.request_retries} · </>}{t('Job retries')}: {job.retry_count} {job.retry_at&&<bdi>· {date(job.retry_at)}</bdi>}</p>
    {job.command&&<p>{t('Pending job command')}: {t(job.command)}</p>}
    {job.error&&<Notice error={job.error}/>}
    {job.receipt&&<p><bdi>{job.receipt.path}</bdi> · {t('Cues')}: {job.receipt.cue_count} · {t(job.receipt.quality_verified?'Validation verified':'Validation unverified')}</p>}
    <div className="heading-actions">
      {refresh&&<>
        {['queued','preparing','processing'].includes(job.state)&&<Button small busy={action.busy} onClick={()=>action.run(()=>backend.jobAction(job.id,'pause',{}))}>{t('Pause')}</Button>}
        {canResume&&<Button small onClick={()=>openRecovery('resume')}>{t('Resume')}</Button>}
        {canRetry&&<Button small onClick={()=>openRecovery('retry')}>{t('Retry')}</Button>}
        {!terminal&&<Button small busy={action.busy} onClick={()=>action.run(()=>backend.jobAction(job.id,'cancel',{}))}>{t('Cancel')}</Button>}
        {job.state==='queued'&&<Button small busy={action.busy} onClick={()=>action.run(()=>backend.prioritize(job.id,!job.priority))}>{t(job.priority?'Remove priority':'Priority')}</Button>}
      </>}
      <Button small onClick={()=>setUsage(v=>!v)}>{t('Usage & Cost')}</Button>
    </div>
    <ActionNotice {...action}/>
    {usage&&<UsagePanel job={job.id}/>}
    <Dialog open={!!recovery} onChange={v=>!v&&setRecovery(undefined)} title={t(recovery==='resume'?'Resume':'Retry')} description={t('Previous requests may have incurred charges.')}>
      <div className="form-body">
        <label><input type="checkbox" checked={uncertain} onChange={e=>setUncertain(e.target.checked)}/>{t('Acknowledge uncertain charges')}</label>
        <label><input type="checkbox" checked={refreshBudget} onChange={e=>setRefreshBudget(e.target.checked)}/>{t('Use current budget')}</label>
        <label><input type="checkbox" checked={refreshPricing} onChange={e=>setRefreshPricing(e.target.checked)}/>{t('Use current pricing')}</label>
        <ActionNotice {...action}/>
      </div>
      <div className="dialog-actions">
        <Button onClick={()=>setRecovery(undefined)}>{t('Cancel')}</Button>
        <Button variant="primary" busy={action.busy} onClick={async()=>{
          if(recovery&&await action.run(()=>backend.jobAction(job.id,recovery,{approved:true,allow_uncertain:uncertain,refresh_budget:refreshBudget,refresh_pricing:refreshPricing})))setRecovery(undefined)
        }}>{t(recovery==='resume'?'Resume':'Retry')}</Button>
      </div>
    </Dialog>
  </div>
}
export function JobList({jobs,error,refresh,compact=false,history=false}:{jobs?:Job[];error?:string;refresh?:()=>void;compact?:boolean;history?:boolean}){const {t}=useI18n();return <><Notice error={error} loading={!jobs}/>{jobs?.length===0&&<EmptyState icon={ListOrdered} title={t(history?'No recent activity':'Queue is empty')} description={t(history?'Completed jobs will appear here.':'No monitored files are currently queued.')}/>}{jobs?.map(j=>compact?<div className="job-row" key={j.id}><div className="grow"><h3><bdi>{j.media?.filename||j.scope.reference}</bdi></h3><p><bdi>{j.provider_id}/{j.model}</bdi></p>{j.progress&&<Progress value={j.progress.total?100*j.progress.completed/j.progress.total:0}/>}</div><Status kind={jobStatus(j.state)} label={j.state}/></div>:<JobRow key={j.id} job={j} refresh={refresh}/>)}</>}
function JobPage({history=false}:{history?:boolean}){
 const {t,date}=useI18n();const [query,setQuery]=useState(''),[filter,setFilter]=useState('All statuses');
 const d=useIncremental(offset=>history?backend.history(offset):backend.jobs(offset),String(history),8000);
 const rows=d.data?.filter(j=>(filter==='All statuses'||j.state===filter)&&(!query||[j.media?.filename,j.id,j.model].join(' ').toLowerCase().includes(query.toLowerCase())));
 return <><PageHeader title={t(history?'History':'Queue')} icon={history?History:ListOrdered} action={<Button onClick={d.refresh}>{t('Refresh')}</Button>}/>
 {history&&<div className="library-toolbar"><SearchInput value={query} onChange={setQuery} placeholder={t('Search')}/><Select label={t('Filter status')} value={filter} onChange={setFilter} options={['All statuses','completed','failed','cancelled']}/></div>}
 {!history&&d.data&&<div className="queue-summary">{[['Processing',d.data.filter(j=>['processing','preparing'].includes(j.state)).length],['Queued',d.data.filter(j=>j.state==='queued').length],['Engine',t(d.data.some(j=>['processing','preparing'].includes(j.state))?'Processing':'Idle')]].map(([label,value])=><div key={label}><small>{t(String(label))}</small><strong>{value}</strong></div>)}</div>}
 <Panel title={t(history?'History':'Processing queue')}>{history&&rows?.length?rows.map(j=><details className="history-entry" key={j.id}><summary className="history-row"><strong className="grow"><bdi>{j.media?.filename||j.scope.reference}</bdi></strong><small>{date(j.updated)}</small><Status kind={j.state==='completed'?'completed':j.state==='failed'?'failed':'neutral'} label={j.state}/></summary><JobRow job={j}/></details>):<JobList jobs={rows} error={d.error} refresh={history?undefined:d.refresh} history={history}/>}<div ref={d.sentinel}/></Panel></>
}
export function Queue(){return <JobPage/>}
export function HistoryPage(){return <JobPage history/>}
export function Logs(){
 const {t,date}=useI18n();const [offset,setOffset]=useState(0),[query,setQuery]=useState(''),[level,setLevel]=useState('All levels');
 const d=useRemote(()=>backend.activity(offset),'activity'+offset,15000),a=useRemote(()=>backend.admissions(offset),'admissions'+offset,15000);
 const warnings=['blocked','partial_failure','ambiguous','arabic-missing','english-missing','both-missing','media-unavailable','path-mapping-required','trusted-library-root-required','unsafe-media-path'];
 const infos=['completed','ready','already-enhanced','queued','coalesced','accepted','automation_updated','automatic_baseline_established','Download','Import','ImportComplete','SeriesAdd','MovieAdded','MovieAdd','Rename','SeriesDelete','MovieDelete','EpisodeFileDelete','MovieFileDelete','EpisodeFileDeleteForUpgrade','MovieFileDeleteForUpgrade','Upgrade','Filesystem','MetadataProbe'];
 const events=[...(d.data||[]).map(event=>({id:'event-'+event.id,timestamp:event.timestamp,source:event.reference?.match(/^(sonarr|radarr|bazarr)(:|$)/i)?.[1]||event.kind||'Activity',message:t(event.code||event.kind||'Activity'),severity:warnings.includes(event.code||'')?'Warning':infos.includes(event.code||'')||event.kind!=='metadata-probe'&&event.kind!=='media-event'?'Info':'Error'})),...(a.data||[]).map(event=>({id:'admission-'+event.id,timestamp:event.timestamp,source:'Admission results',severity:event.result?.blocked?.length?'Warning':'Info',message:[['accepted',event.result?.accepted?.length],['blocked',event.result?.blocked?.length],['skipped',event.result?.skipped?.length]].map(([label,count])=>t(String(label))+': '+(count??0)).join(' · ')}))];
 const rows=events.sort((x,y)=>y.timestamp.localeCompare(x.timestamp)).filter(e=>(level==='All levels'||level===e.severity)&&[e.message,t(e.source),t(e.severity)].some(value=>value.toLowerCase().includes(query.toLowerCase())));
 return <><PageHeader title={t('Logs')} icon={ScrollText}/>
 <div className="library-toolbar"><SearchInput value={query} onChange={setQuery} placeholder={t('Search events…')}/><Select label={t('Log level')} value={level} onChange={setLevel} options={['All levels','Info','Warning','Error']}/></div>
 <section className="panel"><Notice error={d.error||a.error} loading={!d.data||!a.data}/><div className="table-scroll"><table><thead><tr><th scope="col">{t('Time')}</th><th scope="col">{t('Level')}</th><th scope="col">{t('Source')}</th><th scope="col">{t('Message')}</th></tr></thead><tbody>{rows.map(event=><tr key={event.id}><td className="event-time"><bdi>{date(event.timestamp)}</bdi></td><td><span className={'log-level '+event.severity.toLowerCase()}>{t(event.severity)}</span></td><td>{['sonarr','radarr','bazarr'].includes(event.source)?event.source[0].toUpperCase()+event.source.slice(1):t(event.source)}</td><td>{event.message}</td></tr>)}</tbody></table></div>{d.data&&a.data&&!rows.length&&<p className="form-body">{t('No events')}</p>}</section>
 <div className="heading-actions"><Button disabled={!offset} onClick={()=>setOffset(v=>Math.max(0,v-50))}>{t('Previous')}</Button><Button disabled={Math.max(d.data?.length||0,a.data?.length||0)<50} onClick={()=>setOffset(v=>v+50)}>{t('Next')}</Button></div></>
}
