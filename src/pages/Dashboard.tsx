import { useI18n } from '../i18n';
import {
  LayoutDashboard, Tv, Clapperboard, CheckCircle2, Clock, RefreshCw,
  ArrowUpRight, ListOrdered, History, Plug, Subtitles, FileCheck2,
  Sparkles, FolderSearch,
} from 'lucide-react';
import { Link } from 'react-router-dom';
import { useLibrary } from '../hooks/useLibrary';
import { total, canProcess, episodes } from '../lib/formatters';
import { PageHeader } from '../components/layout/PageHeader';
import { Button } from '../components/ui/Button';
import { Panel } from '../components/ui/Panel';
import { JobRow } from '../components/subtitles/JobRow';
import { HistoryRow } from '../components/subtitles/HistoryRow';
import { UsagePanel } from '../components/subtitles/UsagePanel';
import { EmptyState } from '../components/ui/EmptyState';

export default function Dashboard() { const { t: tr, display } = useI18n(); 
  const { state, scan } = useLibrary();
  const { media, queue, history, settings } = state;
  const count = media.reduce((a, m) => a + total(m), 0);
  const done = media.reduce((a, m) => a + m.completed.length, 0);
  const missing = media.filter(m => !canProcess(m)).reduce((a, m) => a + total(m) - m.completed.length, 0);
  const remaining = Math.max(0, count - done - missing);
  const percentage = (n: number) => count ? 100 * n / count : 0;
  const eligible = media.filter(m => m.monitored && canProcess(m)).reduce((a, m) => a + episodes(m).filter(ep => !m.completed.includes(ep) && !queue.some(j => j.mediaId === m.id && j.episode === ep)).length, 0);
  const stats = [
    { label: 'TV Shows', value: media.filter(m => m.kind === 'series').length, caption: 'Series in library', icon: Tv, to: '/series', color: 'blue' },
    { label: 'Movies', value: media.filter(m => m.kind === 'movie').length, caption: 'Movies in library', icon: Clapperboard, to: '/movies', color: 'violet' },
    { label: 'Refined subtitles', value: done, caption: `of ${count} media files`, icon: CheckCircle2, to: '/history', color: 'green' },
    { label: 'Awaiting refinement', value: Math.max(0, count - done), caption: `${missing} missing source subtitles`, icon: Clock, to: '/queue', color: 'amber' },
  ];
  return (
    <div className="dashboard">
      <PageHeader title={tr("Dashboard")} description={tr("An overview of your subtitle library.")} icon={LayoutDashboard}
        action={<Button variant="primary" onClick={()=>scan()}><RefreshCw size={18} /> {tr("Refresh library")}</Button>} />
      <div className="stat-grid">
        {stats.map(({ label, value, caption, icon: Icon, to, color }) => (
          <Link to={to} className="stat-card" key={label}>
            <div className="stat-top">
              <div className={`stat-icon ${color}`}><Icon size={22} /></div>
              <span className="stat-label">{tr(label)}</span>
              <ArrowUpRight size={17} className="stat-arrow" />
            </div>
            <div className="stat-number">{value.toLocaleString()}</div>
            <p>{display(caption)}</p>
          </Link>
        ))}
      </div>
      <div className="dashboard-grid">
        <Panel title={tr("Processing queue")} icon={ListOrdered} className="dashboard-queue"
          action={<Link className="text-link" to="/queue">{tr("View queue")}<ArrowUpRight size={16} /></Link>}>
          {queue.length ? <>
            {queue.slice(0, 2).map((j, i) => <JobRow key={j.id} job={j} index={i} />)}
            {queue.length > 2 && <div className="queue-more"><Link to="/queue" className="text-link">{tr("View {count} more jobs", {count: queue.length - 2})} <ArrowUpRight size={15} /></Link></div>}
          </> : <EmptyState icon={ListOrdered}
            title={count > 0 && done === count ? tr("All caught up") : tr("Queue is empty")}
            description={eligible > 0 ? tr("{count} monitored files are ready for refinement.", {count:eligible}) : remaining > 0 ? tr("No monitored files are currently queued.") : missing > 0 ? tr("Waiting for missing source subtitles.") : count === 0 ? tr("Add media to begin refinement.") : tr("No files are waiting for refinement.")}
            action={eligible > 0 && settings.auto ? <Button onClick={()=>scan()} small><RefreshCw size={15} /> {tr("Refresh library")}</Button> : remaining > 0 || missing > 0 ? <Link className="text-link" to="/series">{tr("Browse library")}<ArrowUpRight size={15} /></Link> : undefined} />}
        </Panel>
        <Panel title={tr("Library coverage")} icon={Subtitles} action={<span className="muted">{tr("Arabic SRT")}</span>}>
          <div className="coverage">
            <div className="coverage-head"><div className="coverage-number">{Math.round(percentage(done))}<span>%</span></div><p>{tr("{done} of {count} files refined", {done:done.toLocaleString(),count:count.toLocaleString()})}</p></div>
            <div className="coverage-track" role="img" aria-label={tr("{done} refined, {remaining} remaining, {missing} missing source subtitles", {done,remaining,missing})}>
              <span className="coverage-refined" style={{ width: `${percentage(done)}%` }} />
              <span className="coverage-remaining" style={{ width: `${percentage(remaining)}%` }} />
              <span className="coverage-missing" style={{ width: `${percentage(missing)}%` }} />
            </div>
            <div className="coverage-legend">
              <span><i className="legend-dot refined" /> {tr("Refined")}<b>{done}</b></span>
              <span><i className="legend-dot remaining" /> {tr("Remaining")}<b>{remaining}</b></span>
              <span><i className="legend-dot missing" /> {tr("Missing")}<b>{missing}</b></span>
            </div>
          </div>
        </Panel>
      </div>
      <div className="dashboard-grid">
        <Panel title={tr("Recent activity")} icon={History} action={<Link to="/history" className="text-link">{tr("View history")}<ArrowUpRight size={16} /></Link>}>
          {history.length ? history.slice(0, 3).map(h => <HistoryRow key={h.id} entry={h} expandable={false} />) : <EmptyState icon={History} title={tr("No recent activity")} description={tr("Completed jobs will appear here.")} />}
        </Panel>
        <Panel title={tr("Integrations")} icon={Plug} action={<Link className="text-link" to="/integrations">{tr("Manage")}<ArrowUpRight size={16} /></Link>}>
          {state.integrations.map((i, index) => (
            <div className="integration-mini" key={i.name}>
              <div className={`service-mark service-${index}`}>{i.name[0]}</div>
              <div className="grow"><h3>{i.name}</h3><p>{index === 2 ? tr("Subtitle discovery") : tr("Library synchronization")}</p></div>
              <span className="mini-status"><i className={i.enabled ? 'green-dot' : 'gray-dot'} />{i.enabled ? tr("Configured") : tr("Disabled")}</span>
            </div>
          ))}
        </Panel>
      </div>
      <UsagePanel />
    </div>
  );
}
