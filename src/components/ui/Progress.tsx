import { useI18n } from "../../i18n";
export function Progress({ value, label = 'Progress' }: {
    value: number;
    label?: string;
}) { const { t } = useI18n(); return <div className="progress" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(value)} aria-label={t(label)}><span style={{ width: `${Math.max(0, Math.min(100, value))}%` }}/></div>; }
