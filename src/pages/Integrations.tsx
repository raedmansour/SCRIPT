import { useI18n } from '../i18n';
import { useState } from 'react';
import { Plug, Check, Radio, Link2, KeyRound } from 'lucide-react';
import { PageHeader } from '../components/layout/PageHeader';
import { Panel } from '../components/ui/Panel';
import { Button } from '../components/ui/Button';
import { Input } from '../components/ui/Input';
import { Switch } from '../components/ui/Switch';
import { useWorkspace } from '../hooks/useWorkspace';
import type { Integration } from '../types/settings';
import { integrationService, validUrl } from '../services/integration.service';
function IntegrationCard({ item, index }: {
    item: Integration;
    index: number;
}) { const { t: tr, display } = useI18n();  const { dispatch, notify } = useWorkspace(); const [draft, setDraft] = useState(item), [key, setKey] = useState(''), [error, setError] = useState(''), [result, setResult] = useState(''), [busy, setBusy] = useState(false); const patch = (v: Partial<Integration>) => { setDraft(x => ({ ...x, ...v })); setResult(''); setError(''); }; async function test() { setBusy(true); const r = await integrationService.test(draft.url); setBusy(false); setResult(r.ok ? 'URL format valid. No connection was attempted.' : 'Enter a valid HTTP or HTTPS URL.'); } function save() { if (!validUrl(draft.url)) {
    setError('Enter a valid HTTP or HTTPS URL.');
    return;
} dispatch({ type: 'integration', value: draft }); setKey(''); notify(`${draft.name} preferences saved. API key discarded.`); } return <Panel title={item.name} action={<Switch checked={draft.enabled} onChange={v => patch({ enabled: v })} label={tr("Enable {name}", {name:item.name})}/>}><div className="form-body"><div className="service-description"><div className={`service-mark service-${index}`}>{item.name[0]}</div><div><h3>{index === 2 ? tr("Subtitle discovery") : tr("Library synchronization")}</h3><p>{index === 2 ? tr("Find Arabic and English subtitle pairs.") : tr("Import titles and media paths.")}</p></div></div><Input label={tr("Server URL")} dir="ltr" icon={<Link2 size={18}/>} value={draft.url} onChange={e => patch({ url: e.target.value })} error={error} placeholder="http://service:port"/><Input label={tr("API key")} icon={<KeyRound size={18}/>} type="password" value={key} onChange={e => setKey(e.target.value)} placeholder={tr("Enter API key")} hint={tr("Not saved or transmitted by the preview.")} autoComplete="off"/>{result && <p role="status" className="inline-notice">{display(result)}</p>}<div className="form-actions"><Button busy={busy} onClick={test}><Radio size={17}/> {tr("Test URL")}</Button><Button variant="primary" onClick={save}><Check size={17}/> {tr("Save")}</Button></div></div></Panel>; }
export default function Integrations() { const { t: tr } = useI18n();  const { state } = useWorkspace(); return <><PageHeader title={tr("Integrations")} description={tr("Connect your existing Docker services.")} icon={Plug}/><div className="integrations-grid">{state.integrations.map((item, index) => <IntegrationCard key={item.name} item={item} index={index}/>)}</div><p className="subtle-note">{tr("This prototype never contacts your services. Connection testing validates URL format only.")}</p></>; }
