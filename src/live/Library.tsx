import {useState,useEffect,useLayoutEffect,useRef} from 'react';
import {Link,useParams,useOutletContext} from 'react-router-dom';
import {Tv,Clapperboard,LayoutDashboard,RefreshCw,History,ListOrdered,Subtitles,Sparkles,ArrowLeft,ArrowUpRight,CheckCircle2,Clock,Bookmark,FileText,Wallet,Plug} from 'lucide-react';
import {useI18n} from '../i18n';
import {PageHeader} from '../components/layout/PageHeader';
import {Button} from '../components/ui/Button';
import {Panel} from '../components/ui/Panel';
import {Poster} from '../components/media/Poster';
import {SearchInput} from '../components/ui/Input';
import {useIncremental} from '../hooks/useIncremental';
import {useRemote} from '../hooks/useRemote';
import {backend} from '../services/backend.service';
import type {Work,Scope,Item,MediaFile} from '../types/backend';
import type {Media} from '../types/media';
import type {LibraryPresentation} from './Layout';
import {Notice,useAction} from './common';
import {ApiError} from '../services/api';
import {uid} from '../lib/formatters';
import {JobList} from './Activity';
import {Progress} from '../components/ui/Progress';
import {Status} from '../components/ui/Status';

import {Dialog} from '../components/ui/Dialog';

const poster=(w:Work,kind:'series'|'movies'):Media=>({
  id:w.id,title:w.metadata.title||w.id,kind:kind==='series'?'series':'movie',year:w.metadata.year||0,studio:'',
  poster:w.metadata.poster_available?'api/v1/library/works/'+encodeURIComponent(w.id)+'/poster':undefined,
  seasons:[],completed:[],monitored:w.metadata.monitored!==false
});
const emptyScope=(kind:Scope['kind'],work_ids:string[]=[],item_ids:string[]=[]):Scope=>({kind,work_ids,item_ids,reprocess:false});

export function Dashboard(){
  const {t}=useI18n();
  const overview=useRemote(backend.overview,'overview',15000);
  const jobs=useRemote(()=>backend.jobs(),'dash-jobs',8000);
  const history=useRemote(()=>backend.history(),'dash-history',15000);
  const usage=useRemote(()=>backend.usage('month'),'dash-usage',30000);
  const daily=useRemote(()=>backend.usage('day'),'dash-day',30000);
  const settings=useRemote(backend.settings,'dash-settings');
  const integrations=useRemote(backend.integrations,'dash-integrations',30000);
  const action=useAction(overview.refresh);
  const o=overview.data;
  const currency=settings.data?.budget.currency||'USD';
  const amount=(v:NonNullable<typeof usage.data>['usage'])=>!v.requests?0:v.actual_billing&&!v.unknown_actual_billing_requests&&v.actual_billing.currency===currency?Number(v.actual_billing.amount):v.known_calculated_cost&&!v.unknown_calculated_requests&&v.known_calculated_cost.currency===currency?Number(v.known_calculated_cost.amount):null;
  const format=(v:number|null)=>v===null?t('Unknown'):new Intl.NumberFormat('en',{style:'currency',currency,minimumFractionDigits:2,maximumFractionDigits:6}).format(v);
  const cost=(u:typeof usage.data)=>format(u?amount(u.usage):null);
  const monthly=usage.data?.usage;
  const providers=new Map<string,number|null>();
  for(const row of usage.data?.provider_breakdown||[]){const value=amount(row.usage),prior=providers.get(row.provider_id);providers.set(row.provider_id,value===null||prior===null?null:(prior??0)+value)}
  const total=[...providers.values()].reduce<number>((sum,value)=>sum+(value??0),0);
  return <div className="dashboard">
    <PageHeader title={t('Dashboard')} icon={LayoutDashboard} action={<Button variant="primary" busy={action.busy} onClick={()=>action.run(backend.refreshLibrary,'Library refreshed','Refreshing library...')}><RefreshCw size={18}/>{t('Refresh library')}</Button>}/>
    <Notice error={overview.error} loading={!o}/>
    <div className="stat-grid">{[
      {label:'TV Shows',value:o?.series,Icon:Tv,path:'/series',color:'blue'},
      {label:'Movies',value:o?.movies,Icon:Clapperboard,path:'/movies',color:'violet'},
      {label:'Refined subtitles',value:o?.enhanced,Icon:CheckCircle2,path:'/history',color:'green'},
      {label:'Ready',value:o?.ready,Icon:Clock,path:'/queue',color:'amber'}
    ].map(({label,value,Icon,path,color})=><Link className="stat-card" to={path} key={label}>
      <div className="stat-top"><div className={'stat-icon '+color}><Icon size={22}/></div><span className="stat-label">{t(label)}</span><ArrowUpRight className="stat-arrow" size={16}/></div>
      <div className="stat-number">{value??'—'}</div>
    </Link>)}</div>
    <div className="dashboard-grid">
      <Panel title={t('Library coverage')} icon={Subtitles} action={<span className="muted">{t('Arabic SRT')}</span>}>{o&&<div className="coverage">
        <div className="coverage-head"><div className="coverage-number">{o.total?Math.round(o.enhanced/o.total*100):0}<span>%</span></div><p>{t('{done} of {count} files refined',{done:o.enhanced,count:o.total})}</p></div>
        <div className="coverage-track" role="img" aria-label={t('{done} refined, {remaining} remaining, {missing} missing source subtitles',{done:o.enhanced,remaining:o.remaining,missing:o.missing})}>
         <span className="coverage-refined" style={{width:(o.total?100*o.enhanced/o.total:0)+'%'}}/>
         <span className="coverage-remaining" style={{width:(o.total?100*o.remaining/o.total:0)+'%'}}/>
         <span className="coverage-missing" style={{width:(o.total?100*o.missing/o.total:0)+'%'}}/>
        </div>
        <div className="coverage-legend">{[['Completed',o.enhanced,'refined'],['Remaining',o.remaining,'remaining'],['Missing',o.missing,'missing']].map(([label,count,style])=><span key={label}><i className={'legend-dot '+style}/>{t(String(label))}<b>{count}</b></span>)}</div>
      </div>}</Panel>
      <Panel title={t('Processing queue')} icon={ListOrdered} action={<Link className="text-link" to="/queue">{t('View queue')}<ArrowUpRight size={16}/></Link>}><JobList jobs={jobs.data?.filter(j=>!['completed','cancelled'].includes(j.state)).slice(0,3)} error={jobs.error} compact/></Panel>
      <Panel title={t('Recent Activity')} icon={History} action={<Link className="text-link" to="/history">{t('View history')}<ArrowUpRight size={16}/></Link>}><JobList jobs={history.data?.slice(0,3)} error={history.error} compact history/></Panel>
      <Panel title={t('Integrations')} icon={Plug} action={<Link className="text-link" to="/integrations">{t('Manage')}<ArrowUpRight size={16}/></Link>}>
        <Notice error={integrations.error} loading={!integrations.data}/>{integrations.data&&['Sonarr','Radarr','Bazarr'].map((name,index)=>{
          const i=integrations.data!.find(row=>row.kind===name.toLowerCase());
          const configured=!!i?.credential_present&&i.enabled&&['synchronized','connected'].includes(i.status);
          const label=!i?.credential_present?'Not configured':!i.enabled?'Disabled':configured?'Configured':i.status==='synchronizing'?'Synchronizing':i.status==='error'?'Synchronization failed':'Pending synchronization';
          return <div className="integration-mini" key={name}><div className={'service-mark service-'+index}>{name[0]}</div><div className="grow"><h3>{name}</h3><p>{t(index===2?'Subtitle discovery':'Library synchronization')}</p></div><span className="mini-status"><i className={configured?'green-dot':'gray-dot'}/>{t(label)}</span></div>
        })}</Panel>
    </div>
    <Panel title={t('AI consumption')} icon={Wallet} action={<Link to="/engine">{t('AI Engine')}</Link>}><div className="usage-body"><Notice error={usage.error||daily.error||settings.error}/><div className="usage-metrics">{[['Today',cost(daily.data)],['This month',cost(usage.data)],['Input tokens',monthly?.provider_tokens.input??(monthly?.requests===0?0:t('Unknown'))],['Output tokens',monthly?.provider_tokens.output??(monthly?.requests===0?0:t('Unknown'))]].map(([label,value])=><div key={label}><span>{t(String(label))}</span><strong><bdi>{value}</bdi></strong></div>)}</div>
    {[...providers].map(([provider,value])=><div className="usage-provider" key={provider}><bdi>{provider}</bdi><Progress value={value!==null&&total?100*value/total:0}/><bdi>{format(value)}</bdi></div>)}<div className="usage-budget"><span>{t('Monthly limit')}</span><strong><bdi>{settings.data?settings.data.budget.monthly===null?t('Unlimited'):settings.data.budget.monthly+' '+settings.data.budget.currency:t('Unknown')}</bdi></strong></div></div></Panel>

  </div>
}
export function Library({kind}:{kind:'series'|'movies'}){
  const {t}=useI18n();
  const saved=useOutletContext<{libraries:Record<'series'|'movies',LibraryPresentation>}>().libraries[kind];
  const [query,setQuery]=useState(saved.query),[sort,setSort]=useState(saved.sort),[filter,setFilter]=useState(saved.filter),[view,setView]=useState(saved.view);
  const restore=useRef({scroll:saved.scroll,count:saved.loaded,pending:true});
  const data=useIncremental(offset=>backend.works(kind,offset,query,sort,filter),[kind,query,sort,filter].join('|'),0,restore.current.count);
  const action=useAction(data.refresh);
  const change=(fn:(s:string)=>void)=>(v:string)=>{restore.current={scroll:0,count:0,pending:false};saved.scroll=0;saved.loaded=0;void window.scrollTo(0,0);fn(v)};
  useLayoutEffect(()=>{Object.assign(saved,{query,sort,filter,view});},[query,sort,filter,view,saved]);
  useLayoutEffect(()=>{
    if(!data.data)return;
    if(restore.current.pending&&(data.data.length>=restore.current.count||!data.more)){
      void window.scrollTo(0,restore.current.scroll);restore.current.pending=false;
    }
    if(!restore.current.pending)saved.loaded=data.data.length;
  },[data.data,data.more,saved]);
  useEffect(()=>{
    const remember=()=>{if(!restore.current.pending)saved.scroll=window.scrollY};
    window.addEventListener('scroll',remember,{passive:true});
    return()=>window.removeEventListener('scroll',remember);
  },[saved]);
  return <>
    <PageHeader title={t(kind==='series'?'TV Shows':'Movies')} icon={kind==='series'?Tv:Clapperboard} action={<Button busy={action.busy} onClick={()=>action.run(backend.refreshLibrary,'Library refreshed','Refreshing library...')}><RefreshCw size={17}/>{t('Refresh library')}</Button>}/>
    <div className="library-toolbar">
      <SearchInput value={query} onChange={change(setQuery)} placeholder={t('Search')}/>
      <div className="segmented">{['Grid','List'].map(v=><button className={v===view?'selected':''} onClick={()=>setView(v)} key={v}>{t(v)}</button>)}</div>
      <select aria-label={t('Sort library')} value={sort} onChange={e=>change(setSort)(e.target.value)}>{[['library','Library order'],['title','Title A–Z'],['year','Release year'],['completion','Completion']].map(([v,l])=><option value={v} key={v}>{t(l)}</option>)}</select>
      <select aria-label={t('Filter status')} value={filter} onChange={e=>change(setFilter)(e.target.value)}>{[['all','All statuses'],['completed','Completed'],['incomplete','Incomplete'],['missing','Missing subtitles']].map(([v,l])=><option value={v} key={v}>{t(l)}</option>)}<optgroup label={t('Monitoring')}><option value='monitored'>{t('Monitored')}</option><option value='unmonitored'>{t('Unmonitored')}</option></optgroup></select>
    </div>
    <Notice error={data.error} loading={!data.data}/>{data.data?.length===0&&<p>{t('No matching titles')}</p>}
    <div className={view==='Grid'?'media-grid medium':'media-list'}>{data.data?.map(w=><div className="library-card-wrap" key={w.id}><Link className="media-card live-media-card" onClick={()=>{saved.scroll=window.scrollY}} to={'/'+kind+'/'+encodeURIComponent(w.id)}>
      <div className="poster-wrap"><Poster media={poster(w,kind)}/>{(w.metadata.network||w.metadata.studio)&&<span className="poster-network">{w.metadata.network||w.metadata.studio}</span>}</div>
      <div className="media-info"><h3><bdi>{w.metadata.title||w.id}</bdi></h3>
        <div className="media-meta"><span>{w.metadata.year||''}</span>{w.summary&&<span className="media-count" dir="ltr" aria-label={t('{done} / {total} refined',{done:w.summary.enhanced,total:w.summary.total})}>{w.summary.enhanced}/{w.summary.total}</span>}</div>
        {w.summary&&<Progress value={w.summary.total?100*w.summary.enhanced/w.summary.total:0}/>}
      </div>
    </Link><MonitorButton monitored={w.metadata.monitored!==false} disabled={action.busy} onChange={enabled=>void action.run(()=>backend.monitor(w.id,enabled))}/></div>)}</div>
    <div ref={data.sentinel} />
  </>
}
const inaccessible=['media-unavailable','unsafe-media-path','path-mapping-required','trusted-library-root-required'];
const eligible=['ready','already-enhanced','enhanced-stale','output-unverified'];

function Candidates({file,onDone,label}:{file:MediaFile;onDone:()=>void;label:string}){
  const {t}=useI18n();const action=useAction(onDone);
  if(inaccessible.includes(file.state))return <div className="form-body"><Notice error={file.state}/><bdi>{file.path}</bdi><Link to="/settings">{t('Media Folders')}</Link></div>;
  const stem=file.path?.split(/[\\/]/).pop()?.replace(/\.[^.]+$/,'');
  return <div className="subtitle-groups">{['selection-invalid','embedded-selection-required','unsupported-format','incompatible','ambiguous','stabilizing'].includes(file.state)&&<Notice error={file.state}/>}
    {(['enhanced','ar','en'] as const).map(category=>{
    const rows=file.subtitles.filter(s=>category==='enhanced'?s.enhanced:!s.enhanced&&s.language===category);
    const manual=file.choices?.[category];
    return <section className="subtitle-group" key={category}>
      <div className="subtitle-group-head"><h3>{t(category==='enhanced'?'Enhanced Subtitles':category==='ar'?'Arabic Subtitles':'English Subtitles')}</h3>
        <label className="btn subtitle-upload" aria-disabled={action.busy}>{t('Upload Subtitle')}<input type="file" accept=".srt" disabled={action.busy} onChange={e=>{const upload=e.target.files?.[0];e.target.value='';if(upload)void action.run(()=>backend.upload(file.id,category,upload))}}/></label>
      </div>
      <div role="group" aria-label={t(category==='enhanced'?'Enhanced Subtitles':category==='ar'?'Arabic Subtitles':'English Subtitles')}>
        <button className={'subtitle-choice'+(!manual?' selected':'')} aria-pressed={!manual} disabled={action.busy} onClick={()=>action.run(()=>backend.select(file.id,category,null,null))}><span>{t('Automatic')}</span>{!manual&&<CheckCircle2 size={17}/>}</button>
        {rows.map(s=>{
          const name=s.extractable||s.stream_index!==undefined? t('Embedded subtitle')+' '+s.stream_index+' · '+s.format+(s.title?' · '+s.title:''):stem&&s.name.toLowerCase().startsWith(stem.toLowerCase()+'.')?label+s.name.slice(stem.length):s.name;
          const chosen=s.manual_selected||manual?.name===s.name&&manual.digest===s.digest;
          return <button key={s.name} title={s.name} className={'subtitle-choice'+(chosen?' selected':'')} aria-pressed={!!chosen} disabled={(!s.valid&&!s.extractable)||s.forced||action.busy} onClick={()=>action.run(()=>backend.select(file.id,category,s.name,s.digest))}><bdi className="subtitle-name">{name}</bdi><small>{!s.valid?t(s.reason||'Invalid'):s.forced?t('Forced'):s.timing_evidence==='structural-only'?t('Locally valid · timing unchecked'):s.selected?t('Selected')+' · '+t(s.source==='embedded'?'Embedded subtitle':s.source==='upload'?'Manual upload':s.manual_selected?'Manual selection':'External subtitle'):s.sdh?'SDH':s.output_status?t(s.output_status):t(s.source==='embedded'?'Embedded subtitle':s.source==='upload'?'Manual upload':'External subtitle')}</small>{chosen&&<CheckCircle2 size={17}/>}</button>
        })}
      </div>
      {category==='enhanced'&&file.subtitles.some(s=>!s.enhanced&&s.valid&&s.language==='ar'&&!s.forced)&&<select className="subtitle-adopt" aria-label={t('Adopt existing enhanced subtitle')} value="" disabled={action.busy} onChange={e=>{const candidate=file.subtitles.find(s=>s.name===e.target.value);if(candidate)void action.run(()=>backend.select(file.id,'enhanced',candidate.name,candidate.digest))}}><option value="">{t('Adopt existing enhanced subtitle')}</option>{file.subtitles.filter(s=>!s.enhanced&&s.valid&&s.language==='ar'&&!s.forced).map(s=><option key={s.name} value={s.name}>{stem&&s.name.toLowerCase().startsWith(stem.toLowerCase()+'.')?label+s.name.slice(stem.length):s.name}</option>)}</select>}
    </section>
  })}</div>
}
function episodeCode(item:Item){
  return item.season!==null&&typeof item.metadata.episodeNumber==='number'
    ? 'S'+String(item.season).padStart(2,'0')+'E'+String(item.metadata.episodeNumber).padStart(2,'0') : item.id;
}
function SourceStatus({item,lang}:{item:Item;lang:'ar'|'en'}){
  const reported=item.bazarr?.subtitles.some(s=>s.code2===lang||s.code3===(lang==='ar'?'ara':'eng'));
  if(!item.files.length)return <Status kind="neutral" label={reported?'Bazarr reported · unverified':'Unavailable'}/>;
  if(item.state==='stabilizing')return <Status kind="neutral" label="Unverified"/>;
  if(item.files.length>1)return <Status kind="neutral" label="ambiguous"/>;
  const file=item.files[0];
  if(inaccessible.includes(file.state))return <Status kind="missing" label={reported?'Bazarr reported · unverified':'Unavailable'}/>;
  const source=file.subtitles.find(s=>s.language===lang&&s.valid&&!s.forced&&!s.enhanced&&s.selected);
  const label=source?.source==='embedded'?'Embedded subtitle':source?.source==='upload'?'Manual upload':'SRT';
  return <Status kind={source?'completed':'missing'} label={source?label:reported?'Bazarr reported · unverified':'Missing'}/>;
}
function OutputStatus({item}:{item:Item}){
  if(!item.files.length)return <Status kind="neutral" label="Unavailable"/>;
  if(inaccessible.includes(item.state))return <Status kind="missing" label="Unavailable"/>;
  if(item.state==='already-enhanced')return <Status kind="completed"/>;
  const job=item.files.length===1?item.files[0].job_state:null;
  if(job==='failed')return <Status kind="failed"/>;
  if(job==='blocked-prerequisites')return <Status kind="missing" label={item.files[0].job_error||'blocked-prerequisites'}/>;
  if(job==='queued'||job==='processing'||job==='preparing')return <Status kind={job==='queued'?'queued':'processing'}/>;
  if(item.state==='ready')return <Status kind="ready"/>;
  return <Status kind={item.state.includes('missing')?'missing':'neutral'} label={item.state}/>;
}
export function Details({kind}:{kind:'series'|'movies'}){
  const {id}=useParams();
  return <TitleDetails key={id} id={id!} kind={kind}/>;
}
function MonitorButton({monitored,effective=monitored,disabled,onChange}:{monitored:boolean;effective?:boolean;disabled?:boolean;onChange:(enabled:boolean)=>void}){
  const {t}=useI18n();
  const label=t(monitored?'Unmonitor':'Monitor')+' · '+t(effective?'Monitored':'Unmonitored')+(monitored&&!effective?' · '+t('Excluded by parent'):'');
  return <button type="button" className={'monitor-bookmark'+(effective?' monitored':'')} title={label} aria-label={label} aria-pressed={effective} disabled={disabled} onClick={e=>{e.stopPropagation();onChange(!monitored)}}><Bookmark size={19} fill={effective?'currentColor':'none'}/></button>
}
function TitleDetails({id,kind}:{id:string;kind:'series'|'movies'}){
  const {t}=useI18n();
  const [season,setSeason]=useState<number>(),[offset,setOffset]=useState(0),[detail,setDetail]=useState<string>();
  const seasons=useRemote(()=>backend.seasons(id),id+'seasons');
  const ordered=seasons.data?.filter(s=>s.items>0).sort((a,b)=>(a.season===0?Infinity:a.season)-(b.season===0?Infinity:b.season));
  const remembered=localStorage.getItem('script-season:'+id);
  const initial=ordered?.find(s=>remembered!==null&&s.season===Number(remembered)&&s.effective_monitored)
    ||ordered?.find(s=>s.effective_monitored&&s.monitored_incomplete>0)
    ||ordered?.find(s=>s.effective_monitored)||ordered?.[0];
  const activeSeason=ordered?.some(s=>s.season===season)?season:initial?.season;
  useEffect(()=>{if(activeSeason!==undefined){setSeason(activeSeason);localStorage.setItem('script-season:'+id,String(activeSeason))}},[activeSeason,id]);
  const data=useRemote(()=>kind==='series'&&activeSeason===undefined?Promise.resolve([] as Item[]):backend.items(id,offset,activeSeason),[id,offset,activeSeason].join('|'),10000);
  const work=useRemote(()=>backend.work(id),id+'work');
  const refresh=()=>{data.refresh();work.refresh();seasons.refresh()};
  const action=useAction(refresh);
  const process=async(scope:Scope)=>{
    await action.run(async()=>{
      const key='script-direct:'+JSON.stringify(scope);let request=localStorage.getItem(key);
      if(!request){request=uid();localStorage.setItem(key,request)}
      const result=await backend.direct(scope,request);localStorage.removeItem(key);
      if(!result.accepted.length)throw new ApiError(result.blocked[0]?.code||result.skipped[0]?.code||'missing_prerequisites',400);
      window.dispatchEvent(new Event('script-queue-change'));return result;
    },'Processing request recorded');
  };
  const w=work.data,summary=w?.summary,title=w?.metadata.title||id;
  const percent=summary?.total?Math.round(100*summary.enhanced/summary.total):0;
  const selected=detail?data.data?.find(i=>i.id===detail):undefined;
  const detailSources=useRemote(()=>detail?backend.item(detail):Promise.resolve(undefined),detail||'');
  const selectedFiles=detailSources.data&&detailSources.data.id===detail?detailSources.data.files:selected?.files;
  const seasonLabel=(n:number)=>n===0?t('Specials'):t('Season {number}',{number:n});
  return <>
    <Link className="back-link" to={'/'+kind}><ArrowLeft size={18}/>{t(kind==='series'?'TV Shows':'Movies')}</Link>
    <Notice error={work.error} loading={!w}/>
    {w&&<section className="detail-hero live-detail-hero">
      <Poster media={poster(w,kind)} className="hero-poster"/>
      <div className="detail-copy">
        <span className="eyebrow">{t(kind==='series'?'TV SERIES':'FEATURE FILM')}</span><div className="detail-title-monitor"><h1><bdi>{title}</bdi></h1><MonitorButton monitored={w.metadata.monitored!==false} disabled={action.busy||!w.available} onChange={enabled=>void action.run(()=>backend.monitor(id,enabled))}/></div>
        <div className="detail-meta">{w.metadata.year&&<span>{w.metadata.year}</span>}{(w.metadata.network||w.metadata.studio)&&<span>{w.metadata.network||w.metadata.studio}</span>}{kind==='series'&&ordered&&<span>{t('{count} seasons',{count:ordered.filter(s=>s.season!==0).length})}</span>}</div>
        {summary&&<><div className="detail-stats"><div><strong>{summary.total}</strong><span>{t('Media files')}</span></div><div><strong>{summary.enhanced}</strong><span>{t('Refined')}</span></div><div><strong>{summary.remaining}</strong><span>{t('Remaining')}</span></div></div>
          <div className="detail-coverage"><Progress value={percent}/><span>{t('{percent}% refined',{percent})}</span></div></>}
        <div className="heading-actions"><Button variant="primary" disabled={action.busy||!(kind==='series'?summary?.ready:data.data?.some(item=>item.state==='ready'))} onClick={()=>void process(emptyScope(kind==='series'?'series':'movie',[id]))}><Sparkles size={18}/>{t('Process remaining')}</Button><Button busy={action.busy} onClick={()=>action.run(()=>backend.refreshWork(id),'Synchronization completed')}><RefreshCw size={17}/>{t('Scan Subtitles')}</Button></div>
      </div>
    </section>}
    {kind==='series'&&<div className="season-tabs" aria-label={t('Seasons')}>{ordered?.map(s=><div className={'season-monitor-card'+(activeSeason===s.season?' selected':'')} key={s.season}><button aria-pressed={activeSeason===s.season} onClick={()=>{setSeason(s.season);setOffset(0)}}><strong>{seasonLabel(s.season)}</strong><small>{t('{count} episodes',{count:s.items})}</small></button><MonitorButton monitored={s.monitored} effective={s.effective_monitored} disabled={action.busy} onChange={enabled=>void action.run(()=>backend.monitorSeason(id,s.season,enabled))}/></div>)}</div>}
    <Panel title={kind==='series'&&activeSeason!==undefined?seasonLabel(activeSeason):t('Subtitle files')} icon={Subtitles} action={kind==='series'&&activeSeason!==undefined?<Button small disabled={action.busy||!ordered?.find(s=>s.season===activeSeason)?.ready} onClick={()=>void process({...emptyScope('season',[id]),season:activeSeason})}>{t('Process remaining')}</Button>:undefined}>
      <Notice error={data.error||seasons.error} loading={!data.data||(kind==='series'&&!seasons.data)}/>
      <div className="table-scroll"><table><thead><tr><th scope="col">{t(kind==='series'?'Episode':'Media')}</th><th scope="col">{t('Arabic subtitle')}</th><th scope="col">{t('English subtitle')}</th><th scope="col">{t('Generated subtitle')}</th><th scope="col" className="right">{t('Actions')}</th></tr></thead>
        <tbody>{data.data?.map(item=><tr key={item.id}><td><div className="episode-heading">{kind==='series'&&<MonitorButton monitored={item.monitored} effective={item.effective_monitored} disabled={action.busy} onChange={enabled=>void action.run(()=>backend.monitorItem(item.id,enabled))}/>}<strong><bdi>{kind==='series'?episodeCode(item):title}</bdi></strong></div>{kind==='series'&&item.metadata.title&&item.metadata.title!=='TBA'&&<p><bdi>{item.metadata.title}</bdi></p>}</td><td><SourceStatus item={item} lang="ar"/></td><td><SourceStatus item={item} lang="en"/></td><td><OutputStatus item={item}/></td><td><div className="table-actions"><Button small onClick={()=>setDetail(item.id)}><FileText size={15}/>{t('Details')}</Button>{eligible.includes(item.state)&&<Button small disabled={action.busy||['queued','preparing','processing'].includes(item.files[0]?.job_state||'')} onClick={()=>void process({...emptyScope(kind==='series'?'episode':'movie',[],[item.id]),reprocess:item.state!=='ready'||!!item.files[0]?.requires_reprocess})}>{t(item.state==='ready'&&!item.files[0]?.requires_reprocess?'Process':'Reprocess')}</Button>}</div></td></tr>)}</tbody>
      </table></div>
      {(offset>0||(data.data?.length||0)>=50)&&<div className="heading-actions form-body"><Button disabled={!offset} onClick={()=>setOffset(x=>Math.max(0,x-50))}>{t('Previous')}</Button><Button disabled={(data.data?.length||0)<50} onClick={()=>setOffset(x=>x+50)}>{t('Next')}</Button></div>}
    </Panel>
    <Dialog open={!!selected} onChange={open=>!open&&setDetail(undefined)} title={t('Subtitle Details')} className="subtitle-dialog" description={selected?title+(kind==='series'?' · '+episodeCode(selected):''):''}>
      <div className="subtitle-dialog-body">{selected&&selectedFiles?.map(file=><Candidates key={file.id} file={file} onDone={()=>{refresh();detailSources.refresh()}} label={kind==='series'?episodeCode(selected):title}/>)}</div>
      <div className="dialog-actions"><Button onClick={()=>setDetail(undefined)}>{t('Close')}</Button></div>
    </Dialog>
  </>
}
