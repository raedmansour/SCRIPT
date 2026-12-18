import { useI18n } from '../../i18n';
import { Input } from './Input';
import { Select } from './Select';
import { durationUnits, unitMinutes, validDuration, type DurationUnit } from '../../lib/durations';

export function DurationInput({ label, minutes, unit, onChange, showError }: {
  label: string; minutes: number; unit: DurationUnit;
  onChange: (minutes: number, unit: DurationUnit) => void; showError: boolean;
}) {
  const { t } = useI18n();
  const magnitude = minutes / unitMinutes[unit];
  const error = showError && !validDuration(minutes, unit);
  return <div className="duration-control">
    <div className="duration-inputs">
      <Input aria-label={t(label)} dir="ltr" type="number" inputMode="numeric" min={1} max={365*1440/unitMinutes[unit]} step={1}
        value={Number.isFinite(magnitude) ? magnitude : ''} onChange={e => onChange(e.target.valueAsNumber * unitMinutes[unit],unit)} aria-invalid={error}/>
      <Select label={t('{label} unit',{label:t(label)})} value={unit} options={[...durationUnits]} onChange={v => onChange(magnitude*unitMinutes[v as DurationUnit],v as DurationUnit)}/>
    </div>
    {error && <small className="error-text" role="alert">{t('Enter a whole number between 1 minute and 365 days.')}</small>}
  </div>;
}
