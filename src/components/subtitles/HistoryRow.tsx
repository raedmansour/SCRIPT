import { useI18n } from '../../i18n';
import { CheckCircle2, AlertCircle, ChevronDown, FileText } from 'lucide-react';
import { useState } from 'react';
import type { HistoryEntry } from '../../types/subtitle';
import { Status } from '../ui/Status';
export function HistoryRow({ entry: e, expandable = true }: {
    entry: HistoryEntry;
    expandable?: boolean;
}) { const { t: tr, display, date } = useI18n();  const [open, setOpen] = useState(false); const Icon = e.status === 'completed' ? CheckCircle2 : AlertCircle; const inside = <><div className={`event-icon ${e.status}`}><Icon size={20}/></div><div className="grow"><h3><bdi>{e.title}</bdi></h3><p><bdi>{tr(e.episode)}</bdi> · {e.status === 'completed' ? tr("Arabic subtitle refined") : tr("Missing subtitle reference")}</p></div><span className="event-time">{date(e.time)}</span><Status kind={e.status}/>{expandable && <ChevronDown size={18} className={open ? 'rotate' : ''}/>}</>; return <div className="history-entry">{expandable ? <button className="history-row" aria-expanded={open} onClick={() => setOpen(x => !x)}>{inside}</button> : <div className="history-row">{inside}</div>}{open && <div className="history-detail">{e.output && <div className="file-example"><FileText size={18}/><code dir="ltr">{e.output}</code></div>}{e.provider&&<div className="history-usage"><span><bdi>{e.provider} {e.model}</bdi></span><span>{tr('Estimated cost')}: <bdi>${e.cost?.toFixed(2)}</bdi></span><span>{tr('Input tokens')}: {e.inputTokens?.toLocaleString()}</span><span>{tr('Output tokens')}: {e.outputTokens?.toLocaleString()}</span></div>}<p>{display(e.detail)}</p><small>{tr("Design preview · no real subtitle file written.")}</small></div>}</div>; }
