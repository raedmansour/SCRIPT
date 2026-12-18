import { useI18n } from "../../i18n";
import { CheckCircle2, Clock, AlertCircle, LoaderCircle, CircleMinus, Dot } from 'lucide-react';
const styles = { completed: { icon: CheckCircle2, label: 'Completed' }, partial: { icon: Dot, label: 'Incomplete' }, ready: { icon: CircleMinus, label: 'Ready' }, missing: { icon: AlertCircle, label: 'Missing' }, queued: { icon: Clock, label: 'Queued' }, processing: { icon: LoaderCircle, label: 'Processing' }, failed: { icon: AlertCircle, label: 'Failed' }, paused: { icon: Clock, label: 'Paused' }, unmonitored: {icon: CircleMinus, label: 'Unmonitored'}, neutral: { icon: Dot, label: 'Not processed' } };
export type StatusKind = keyof typeof styles;
export function Status({ kind, label }: {
    kind: StatusKind;
    label?: string;
}) { const { t } = useI18n(); const { icon: Icon, label: defaultLabel } = styles[kind]; return <span className={`status ${kind}`}><Icon size={14} className={kind === 'processing' ? 'spin' : ''}/>{t(label || defaultLabel)}</span>; }
