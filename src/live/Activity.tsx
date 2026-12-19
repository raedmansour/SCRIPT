import {useState} from 'react';
import {History,ListOrdered,ScrollText,Wallet} from 'lucide-react';
import {useI18n} from '../i18n';
import {PageHeader} from '../components/layout/PageHeader';
import {Panel} from '../components/ui/Panel';
import {Button} from '../components/ui/Button';
import {Dialog} from '../components/ui/Dialog';
import {Status} from '../components/ui/Status';
import {Progress} from '../components/ui/Progress';
import {backend} from '../services/backend.service';
import {useRemote} from '../hooks/useRemote';
import type {Job,Money,Usage} from '../types/backend';
import {Notice,ActionNotice,useAction} from './common';

function Cost({value}:{value:Money|null|undefined}){const {t}=useI18n();return <bdi>{value?value.amount+' '+value.currency:t('Unknown')}</bdi>}
function UsageDetails({data}:{data:Usage}){const {t}=useI18n();const u=data.usage;return <div className="form-body"><div className="usage-metrics">{[['Requests',u.requests],['Retries',u.retries],['Input tokens',u.provider_tokens.input],['Output tokens',u.provider_tokens.output],['Cached input tokens',u.provider_tokens.cached_input],['Duration (seconds)',u.duration_seconds],['Outstanding reservations',data.outstanding_count],['Uncertain charges',data.uncertain_requests]].map(([label,value])=><div key={label}><small>{t(String(label))}</small> <strong>{value??t('Unknown')}</strong></div>)}</div>{[['Estimated cost',u.known_estimated_request_cost,u.unknown_estimate_requests],['Calculated cost',u.known_calculated_cost,u.unknown_calculated_requests],['Provider-reported cost',u.known_provider_reported_cost,u.unknown_provider_reported_requests],['Verified billing',u.actual_billing,u.unknown_actual_billing_requests]].map(([label,value,unknown])=><p key={String(label)}>{t(String(label))}: <Cost value={value as Money|null}/> · {t('Unknown requests')}: {String(unknown)}</p>)}{data.provider_breakdown?.map(b=><div key={b.provider_id+b.model}><strong><bdi>{b.provider_id}/{b.model}</bdi></strong><p>{t("Requests")}: {b.usage.requests} · {t("Calculated cost")}: <Cost value={b.usage.known_calculated_cost}/></p></div>)}{data.outstanding_estimates.map((m,i)=><p key={i}>{t('Reservation')}: <Cost value={m}/></p>)}{data.completed_item_averages?.calculated?.map(a=><p key={a.media_kind+a.currency}>{t('Average completed item cost')} · {t(a.media_kind)}: {a.average} {a.currency} ({a.known_items})</p>)}</div>}
export function UsagePanel({job}:{job?:string}){const {t}=useI18n();const [period,setPeriod]=useState<'day'|'month'|'all'>(job?'all':'month');const d=useRemote(()=>backend.usage(period,job),period+(job||''),30000);const s=useRemote(backend.settings,'usage-settings');return <Panel title={t('Usage & Cost')} icon={Wallet} action={!job&&<select aria-label={t('Period')} value={period} onChange={e=>setPeriod(e.target.value as typeof period)}>{['day','month','all'].map(p=><option key={p} value={p}>{t(p)}</option>)}</select>}><Notice error={d.error} loading={!d.data}/>{d.data&&<UsageDetails data={d.data}/>}<div className="form-body"><p>{t('Monthly limit')}: {s.data?s.data.budget.monthly??t("Unlimited"):t("Unknown")} {s.data?.budget.currency}</p><p>{t("Remaining monthly budget")}: {s.data?.budget.monthly===null?t("Unlimited"):<Cost value={d.data?.remaining_monthly}/>}</p><p>{t('Per-job limit')}: {s.data?s.data.budget.job??t("Unlimited"):t("Unknown")} {s.data?.budget.currency}</p></div></Panel>}
function JobRow({job,refresh}:{job:Job;refresh?:()=>void}){
  const {t}=useI18n();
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
    <div className="heading-actions"><strong><bdi>{job.media?.filename||job.scope.reference}</bdi></strong><span>{t(job.state)}</span></div>
    <small><bdi>{job.id} · {job.provider_id}/{job.model}</bdi></small>
    {job.progress&&<><Progress value={job.progress.total?100*job.progress.completed/job.progress.total:0}/><p>{t(job.progress.stage)} · {job.progress.completed}/{job.progress.total} · {t('Cached batches')}: {job.progress.cached_batches}</p></>}
    <p>{t('Retries')}: {job.retry_count} {job.retry_at&&<bdi>· {new Date(job.retry_at).toLocaleString()}</bdi>}</p>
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
export function JobList({jobs,error,refresh,compact=false}:{jobs?:Job[];error?:string;refresh?:()=>void;compact?:boolean}){const {t}=useI18n();return <><Notice error={error} loading={!jobs}/>{jobs?.length===0&&<p className="form-body">{t('No jobs')}</p>}{jobs?.map(j=>compact?<div className="job-row" key={j.id}><div className="grow"><h3><bdi>{j.media?.filename||j.id}</bdi></h3><p><bdi>{j.provider_id}/{j.model}</bdi></p>{j.progress&&<Progress value={j.progress.total?100*j.progress.completed/j.progress.total:0}/>}</div><Status kind={j.state==='completed'?'completed':j.state==='processing'?'processing':j.state==='queued'?'queued':j.state==='failed'?'failed':'neutral'} label={j.state}/></div>:<JobRow key={j.id} job={j} refresh={refresh}/>)}</>}
function JobPage({history=false}:{history?:boolean}){const {t}=useI18n();const [offset,setOffset]=useState(0);const d=useRemote(()=>history?backend.history(offset):backend.jobs(offset),String(history)+offset,8000);return <><PageHeader title={t(history?'History':'Queue')} description={t('Processing activity')} icon={history?History:ListOrdered} action={<Button onClick={d.refresh}>{t('Refresh')}</Button>}/><Panel title={t(history?'History':'Processing queue')}><JobList jobs={d.data} error={d.error} refresh={history?undefined:d.refresh}/><div className="heading-actions form-body"><Button disabled={!offset} onClick={()=>setOffset(v=>v-50)}>{t('Previous')}</Button><Button disabled={(d.data?.length||0)<50} onClick={()=>setOffset(v=>v+50)}>{t('Next')}</Button></div></Panel><UsagePanel/></>}
export function Queue(){return <JobPage/>}
export function HistoryPage(){return <JobPage history/>}
export function Logs(){const {t}=useI18n();const [offset,setOffset]=useState(0);const d=useRemote(()=>backend.activity(offset),'activity'+offset,15000);const a=useRemote(()=>backend.admissions(offset),'admissions'+offset,15000);return <><PageHeader title={t('Logs')} description={t('Discovery and admission activity')} icon={ScrollText}/>{[[d,'Discovery events'],[a,'Admission results']].map(([raw,label])=>{const r=raw as typeof d;return <Panel title={t(String(label))} key={String(label)}><Notice error={r.error} loading={!r.data}/>{r.data?.map((event,i)=><div className="form-body" key={i}><strong>{t(event.code||event.kind||'Activity')}</strong><p><bdi>{event.timestamp} {event.reference}</bdi></p>{event.result&&<p>{t('accepted')}: {event.result.accepted?.length??0} · {t('blocked')}: {event.result.blocked?.length??0} · {t('skipped')}: {event.result.skipped?.length??0}</p>}</div>)}</Panel>})}<div className="heading-actions"><Button disabled={!offset} onClick={()=>setOffset(v=>v-50)}>{t('Previous')}</Button><Button disabled={Math.max(d.data?.length||0,a.data?.length||0)<50} onClick={()=>setOffset(v=>v+50)}>{t('Next')}</Button></div></>}
