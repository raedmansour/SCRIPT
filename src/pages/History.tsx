import { useI18n } from '../i18n';
import { useState } from 'react';
import { History as HistoryIcon, Trash2, SearchX } from 'lucide-react';
import { PageHeader } from '../components/layout/PageHeader';
import { Button } from '../components/ui/Button';
import { SearchInput } from '../components/ui/Input';
import { Confirm } from '../components/ui/Dialog';
import { HistoryRow } from '../components/subtitles/HistoryRow';
import { EmptyState } from '../components/ui/EmptyState';
import { useWorkspace } from '../hooks/useWorkspace';
export default function History() { const { t: tr } = useI18n();  const { state, dispatch, notify } = useWorkspace(); const [query, setQuery] = useState(''), [filter, setFilter] = useState('All'), [confirm, setConfirm] = useState(false); const rows = state.history.filter(h => `${h.title} ${h.episode} ${h.output}`.toLowerCase().includes(query.toLowerCase()) && (filter === 'All' || h.status === filter.toLowerCase())); return <><PageHeader title={tr("History")} description={tr("{count} recorded processing results", {count:state.history.length})} icon={HistoryIcon} action={<Button variant="danger" disabled={!state.history.length} onClick={() => setConfirm(true)}><Trash2 size={17}/> {tr("Clear history")}</Button>}/><div className="library-toolbar"><SearchInput value={query} onChange={setQuery} placeholder={tr("Search history…")}/><div className="segmented">{['All', 'Completed', 'Failed'].map(v => <button key={v} className={v === filter ? 'selected' : ''} aria-pressed={v === filter} onClick={() => setFilter(v)}>{tr(v)}</button>)}</div></div><section className="panel">{rows.length ? rows.map(h => <HistoryRow key={h.id} entry={h}/>) : <EmptyState icon={SearchX} title={tr("No matching history")} description={tr("Try another search or filter.")}/>}</section><Confirm open={confirm} onChange={setConfirm} title={tr("Clear history?")} description={tr("This removes local preview history only. Library completion and subtitle files are not changed.")} action={tr("Clear history")} onConfirm={() => { dispatch({ type: 'clearHistory' }); notify('Preview history cleared'); }}/></>; }
