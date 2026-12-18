import { useI18n } from '../../i18n';
import { Radio, RefreshCw, Zap } from 'lucide-react';
import { Panel } from '../ui/Panel';
import { Field } from '../ui/Field';
import { Switch } from '../ui/Switch';
import { Input } from '../ui/Input';
import { DurationInput } from '../ui/DurationInput';
import { validConcurrency } from '../../lib/durations';
import type { Settings } from '../../types/settings';
export function DiscoverySettings({draft, patch, showError}: {draft: Settings; patch: <K extends keyof Settings>(key:K,value:Settings[K])=>void; showError:boolean}) {
  const {t}=useI18n();
  return <>
    <Panel title={t('Library discovery')} icon={Radio}><div className="form-body discovery-form">
      <Field label={t('Live discovery')} description={t('Detect new media and subtitles as soon as they become available, without waiting for the next scan.')}>
        <Switch label={t('Live discovery')} checked={draft.liveDiscovery} onChange={v=>patch('liveDiscovery',v)}/>
      </Field>
      <Field label={t('Backup scan interval')} description={t('Periodically reconcile the library to recover any missed changes.')}>
        <DurationInput label="Backup scan interval" minutes={draft.scanMinutes} unit={draft.scanUnit} showError={showError} onChange={(n,u)=>{patch('scanMinutes',n);patch('scanUnit',u);}}/>
      </Field>
      <Field label={t('Scan at startup')} description={t('Check for changes that occurred while Script was stopped.')}>
        <Switch label={t('Scan at startup')} checked={draft.startupScan} onChange={v=>patch('startupScan',v)}/>
      </Field>
      <div className="discovery-note"><Zap size={18} aria-hidden="true"/><span>{t('Live discovery does not wait for the backup scan. Both can run together.')}</span></div>
    </div></Panel>
    <Panel title={t('Automation')} icon={RefreshCw}><div className="form-body discovery-form">
      <Field label={t('Automatic processing')} description={t('Process when both source subtitles are available.')}><Switch checked={draft.auto} onChange={v=>patch('auto',v)} label={t('Automatic processing')}/></Field>
      <Field label={t('Skip existing outputs')} description={t('Avoid duplicate work when a valid output exists.')}><Switch checked={draft.skip} onChange={v=>patch('skip',v)} label={t('Skip existing outputs')}/></Field>
      <Field label={t('Concurrent jobs')} description={t('Maximum number of movies or episodes processed at the same time.')}>
        <div className="concurrency-control"><Input aria-label={t('Concurrent jobs')} dir="ltr" type="number" inputMode="numeric" min={1} max={4} step={1} value={Number.isFinite(draft.concurrency)?draft.concurrency:''} onChange={e=>patch('concurrency',e.target.valueAsNumber)} error={showError&&!validConcurrency(draft.concurrency)?t('Enter a whole number from 1 to 4.'):undefined}/><small className="muted">{t('1–4 jobs')}</small></div>
      </Field>
      <Field label={t('Retry interval')} description={t('Wait before retrying a temporary provider failure.')}>
        <DurationInput label="Retry interval" minutes={draft.retryMinutes} unit={draft.retryUnit} showError={showError} onChange={(n,u)=>{patch('retryMinutes',n);patch('retryUnit',u);}}/>
      </Field>
    </div></Panel>
  </>;
}
