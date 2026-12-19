import {useState} from 'react';
import {useOutletContext} from 'react-router-dom';
import {History,ListOrdered,ScrollText,Wallet,CheckCircle2,AlertCircle,ChevronDown,Trash2,X,Clapperboard} from 'lucide-react';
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
import {Poster} from '../components/media/Poster';
import {EmptyState} from '../components/ui/EmptyState';

function Cost({value}:{value:Money|null|undefined}){const {t}=useI18n();return <bdi>{value?value.amount+' '+value.currency:t('Unknown')}</bdi>}
function UsageDetails({data}:{data:Usage}){
 const {t}=useI18n();const u=data.usage;
 const costs=[['Estimated cost',u.known_estimated_request_cost],['Calculated cost',u.known_calculated_cost],['Provider-reported cost',u.known_provider_reported_cost],['Verified billing',u.actual_billing]] as const;
 return <div className="form-body"><div className="usage-metrics">{[['Processing duration (seconds)',u.duration_seconds===null?null:Math.round(u.duration_seconds)],['Requests',u.requests],['Input tokens',u.provider_tokens.input],['Output tokens',u.provider_tokens.output]].filter(([,value])=>value!==null&&Number(value)>0).map(([label,value])=><div key={label}><small>{t(String(label))}</small><strong>{value}</strong></div>)}</div>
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
const providerNames:Record<string,string>={deepseek:'DeepSeek',openai:'OpenAI',anthropic:'Anthropic',gemini:'Google',google:'Google',openrouter:'OpenRouter',ollama:'Ollama','openai-compatible':'OpenAI-compatible'};
const providerName=(job:Job)=>providerNames[job.provider_id]||providerNames[job.provider_kind||'']||job.provider_id;
const mediaTitle=(job:Job)=>job.media?.title||job.media?.filename.replace(/\.[^.]+$/,'')||job.scope.kind;
const progressValue=(job:Job)=>job.state==='completed'?100:job.progress?.total?Math.min(100,100*job.progress.completed/job.progress.total):0;
function HistorySummary({job,expandable=false}:{job:Job;expandable?:boolean}){
 const {t,date}=useI18n();const Icon=job.state==='completed'?CheckCircle2:AlertCircle;
 return <><div className={'event-icon '+job.state}><Icon size={20}/></div><div className="grow"><h3><bdi>{mediaTitle(job)}</bdi></h3><p>{job.media?.episode&&<><bdi>{job.media.episode}</bdi> · </>}{t(job.state==='completed'?'Arabic subtitle refined':job.state==='cancelled'?'Processing cancelled':'Processing failed')}</p></div><span className="event-time">{date(job.updated)}</span><Status kind={jobStatus(job.state)} label={job.state}/>{expandable&&<ChevronDown className="history-chevron" size={18}/>}</>
}
function TechnicalDetails({job}:{job:Job}){
 const {t,date}=useI18n();
 return <div className="form-body job-details"><p><bdi>{providerName(job)} · {job.model}</bdi>{job.options?.review&&<> · {t('Historical AI Review')}</>}</p>
 <small><bdi>{job.id} · {job.media?.filename}</bdi></small>
 {job.progress&&<p>{t(job.progress.stage)} · {job.progress.completed}/{job.progress.total} · {t('Cached batches')}: {job.progress.cached_batches}</p>}
 <p>{t('Request retries')}: {job.progress?.request_retries??0} · {t('Job retries')}: {job.retry_count} {job.retry_at&&<bdi>· {date(job.retry_at)}</bdi>}</p>
 {job.error&&<Notice error={job.error}/>}
 {job.receipt&&<p><bdi>{job.receipt.path}</bdi> · {t('Cues')}: {job.receipt.cue_count} · {t(job.receipt.quality_verified?'Validation verified':'Validation unverified')}</p>}
 <UsagePanel job={job.id}/></div>
}
function JobRow({job,refresh,compact=false}:{job:Job;refresh?:()=>void;compact?:boolean}){
  const {t}=useI18n();
  const reload=()=>{refresh?.();window.dispatchEvent(new Event('script-queue-change'))};
  const action=useAction(reload);
  const [recovery,setRecovery]=useState<'retry'|'resume'>();
  const [uncertain,setUncertain]=useState(false),[details,setDetails]=useState(false);
  const [refreshBudget,setRefreshBudget]=useState(false),[refreshPricing,setRefreshPricing]=useState(false);
  const terminal=['completed','failed','cancelled'].includes(job.state);
  const canResume=['paused','interrupted','awaiting-authorization'].includes(job.state);
  const canRetry=['failed','cancelled','blocked-budget','blocked-prerequisites'].includes(job.state);
  const retired=job.error==='legacy_pipeline_retired';
  function openRecovery(kind:'retry'|'resume'){
    setUncertain(false);setRefreshBudget(false);setRefreshPricing(false);setRecovery(kind);
  }
  return <div className="job-entry">
    <div className="job-row">
      {job.media?.poster_id?<Poster media={{id:job.media.poster_id,title:mediaTitle(job),kind:job.media.kind==='movie'?'movie':'series',year:0,studio:'',poster:'api/v1/library/works/'+encodeURIComponent(job.media.poster_id)+'/poster',seasons:[],completed:[],monitored:true}} className="mini-poster"/>:<div className="event-icon"><Clapperboard size={19}/></div>}
      <div className="grow job-main"><h3><bdi>{mediaTitle(job)}</bdi></h3><p>{job.media?.episode&&<><bdi>{job.media.episode}</bdi> · </>}{!compact&&job.media?.episode_title&&<><bdi>{job.media.episode_title}</bdi> · </>}{t('Arabic + English')} · <bdi>{providerName(job)}</bdi></p>
      <div className="job-progress"><Progress value={progressValue(job)}/><span>{Math.round(progressValue(job))}%</span></div>
      {job.error&&!compact&&<small className="muted">{t(job.error)}</small>}</div>
      <Status kind={jobStatus(job.state)} label={job.retry_at&&job.state==='queued'?'retry-wait':job.state}/>
      {!compact&&<div className="queue-controls">
        {refresh&&<>
        {['queued','preparing','processing'].includes(job.state)&&<Button small busy={action.busy} onClick={()=>action.run(()=>backend.jobAction(job.id,'pause',{}))}>{t('Pause')}</Button>}
        {canResume&&!retired&&<Button small onClick={()=>openRecovery('resume')}>{t('Resume')}</Button>}
        {canRetry&&!retired&&<Button small onClick={()=>openRecovery('retry')}>{t('Retry')}</Button>}
        {!terminal&&<Button variant="ghost" className="icon-btn" aria-label={t('Cancel')} busy={action.busy} onClick={()=>action.run(()=>backend.jobAction(job.id,'cancel',{}))}><X size={18}/></Button>}
        {job.state==='queued'&&<Button small busy={action.busy} onClick={()=>action.run(()=>backend.prioritize(job.id,!job.priority))}>{t(job.priority?'Remove priority':'Priority')}</Button>}
        </>}
        <Button small variant="ghost" aria-label={t('Details')} aria-expanded={details} onClick={()=>setDetails(v=>!v)}><ChevronDown size={18} className={details?'rotate':''}/></Button>
      </div>}
    </div>
    {details&&<TechnicalDetails job={job}/>}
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
export function JobList({jobs,error,refresh,compact=false,history=false}:{jobs?:Job[];error?:string;refresh?:()=>void;compact?:boolean;history?:boolean}){
 const {t}=useI18n();
 return <><Notice error={error} loading={!jobs}/>{jobs?.length===0&&<EmptyState icon={ListOrdered} title={t(history?'No recent activity':'Queue is empty')} description={t(history?'Completed jobs will appear here.':'No monitored files are currently queued.')}/>}{jobs?.map(j=>history?<div className="history-row" key={j.id}><HistorySummary job={j}/></div>:<JobRow key={j.id} job={j} refresh={refresh} compact={compact}/>)}</>
}
function HistoryEntry({job}:{job:Job}){
 const [open,setOpen]=useState(false);
 return <div className="history-entry"><button className="history-row" aria-expanded={open} onClick={()=>setOpen(v=>!v)}><HistorySummary job={job} expandable/></button>{open&&<TechnicalDetails job={job}/>}</div>
}
function JobPage({history=false}:{history?:boolean}){
 const {t}=useI18n();const [query,setQuery]=useState(''),[filter,setFilter]=useState('All statuses'),[clear,setClear]=useState(false);
 const shell=useOutletContext<{active?:number;waiting?:number;refresh:()=>void}>();
 const d=useIncremental(offset=>history?backend.history(offset):backend.jobs(offset),String(history),8000);
 const refresh=()=>{d.refresh();shell?.refresh()};
 const action=useAction(refresh);
 const rows=d.data?.filter(j=>(filter==='All statuses'||j.state===filter)&&(!query||[mediaTitle(j),j.media?.episode,j.media?.episode_title,j.media?.filename].join(' ').toLowerCase().includes(query.toLowerCase())));
 const active=shell?.active??d.data?.filter(j=>['processing','preparing'].includes(j.state)).length??0;
 const waiting=shell?.waiting??d.data?.filter(j=>!['processing','preparing','failed','completed','cancelled'].includes(j.state)).length??0;
 return <><PageHeader title={t(history?'History':'Queue')} icon={history?History:ListOrdered} action={history?<Button variant="danger" disabled={!d.data?.length} onClick={()=>setClear(true)}><Trash2 size={16}/>{t('Clear history')}</Button>:<Button onClick={refresh}>{t('Refresh')}</Button>}/>
 {history&&<div className="library-toolbar"><SearchInput value={query} onChange={setQuery} placeholder={t('Search')}/><Select label={t('Filter status')} value={filter} onChange={setFilter} options={['All statuses','completed','failed','cancelled']}/></div>}
 {!history&&<div className="queue-summary">{[['Active',active],['Waiting',waiting],['Engine',t(active?'Processing':'Idle')]].map(([label,value])=><div key={label}><small>{t(String(label))}</small><strong>{value}</strong></div>)}</div>}
 {history?<section className="panel"><Notice error={d.error} loading={!rows}/>{rows?.length?rows.map(j=><HistoryEntry key={j.id} job={j}/>):<JobList jobs={rows} history/>}<div ref={d.sentinel}/></section>:<Panel title={t('Processing queue')} icon={ListOrdered}><JobList jobs={rows} error={d.error} refresh={refresh}/><div ref={d.sentinel}/></Panel>}
 <Dialog open={clear} onChange={setClear} title={t('Clear history?')} description={t('Clearing history hides entries and preserves usage and subtitle files.')}><div className="dialog-actions"><Button onClick={()=>setClear(false)}>{t('Cancel')}</Button><Button variant="danger" busy={action.busy} onClick={async()=>{if(await action.run(backend.clearHistory))setClear(false)}}>{t('Clear history')}</Button></div></Dialog></>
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
