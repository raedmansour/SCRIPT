import { library } from '../mocks/library.mock';
import { initialQueue } from '../mocks/queue.mock';
import { initialHistory } from '../mocks/history.mock';
import { defaultSettings, defaultIntegrations } from '../mocks/settings.mock';
import { episodes, canProcess, uid } from '../lib/formatters';
import { subtitleService } from '../services/subtitle.service';
import type { Media } from '../types/media';
import { chooseProvider, queueBlock, monthUsage, sumCost, SAMPLE_COST, SAMPLE_INPUT, SAMPLE_OUTPUT } from './usage.service';
import type { Job, HistoryEntry, LogEntry, UsageEntry } from '../types/subtitle';
import type { Settings, Integration } from '../types/settings';
export interface State {
    media: Media[];
    queue: Job[];
    history: HistoryEntry[];
    logs: LogEntry[];
    settings: Settings;
    integrations: Integration[];
    paused: boolean;
    usage: UsageEntry[];
    retryAt?: number;
}
const log = (message: string, level: LogEntry['level'] = 'info'): LogEntry => ({ id: uid(), time: new Date().toISOString(), level, message });
export const defaults = (): State => ({ media: library, queue: initialQueue, history: initialHistory, logs: [log('Design preview initialized'), log('English reference missing for Chad Powers', 'warning')], settings: defaultSettings, integrations: defaultIntegrations, paused: false, usage: [] });
type Action = {
    type: 'tick';
} | {
    type: 'enqueue';
    mediaId: string;
    codes: string[];
    force?: boolean;
    priority?: boolean;
} | {
    type: 'pause';
} | {
    type: 'remove';
    id: string;
} | {
    type: 'monitor';
    id: string;
} | {
    type: 'settings';
    value: Settings;
} | {
    type: 'integration';
    value: Integration;
} | {
    type: 'log';
    message: string;
} | {
    type: 'clearHistory';
} | {
    type: 'clearLogs';
} | {
    type: 'reset';
} | {
    type: 'scan';
    mediaId?: string;
    reason?: 'startup' | 'periodic' | 'event';
} | { type: 'subtitle-arrival'; mediaId: string; language: 'ar' | 'en' } | { type: 'prioritize'; id: string } | { type: 'retry' };
export function reducer(s: State, a: Action): State { switch (a.type) {
    case 'tick': {
        if (s.paused || !s.queue.length) return s;
        const chosen = chooseProvider(s.settings);
        if (!chosen) {
            if (s.retryAt && Date.now() < s.retryAt) return s;
            return {...s, retryAt: Date.now() + s.settings.retryMinutes*60000};
        }
        if (s.retryAt && Date.now() < s.retryAt) return s;
        let next = {...s, retryAt: undefined as number|undefined, queue: [...s.queue]};
        const active = next.queue.filter(j=>j.status==='processing').length;
        let slots = Math.max(0,s.settings.concurrency-active);
        for (let i=0;i<next.queue.length && slots>0;i++) {
            const j=next.queue[i];
            if(j.status==='queued' && !queueBlock(s.settings,next.usage,next.queue)) {
                next.queue[i]={...j,...chosen,status:'processing'}; slots--;
            }
        }
        const processing=next.queue.filter(j=>j.status==='processing');
        if(s.settings.monthlyBudget>0 && Math.round((sumCost(monthUsage(next.usage))+processing.length*SAMPLE_COST)*100)>Math.round(s.settings.monthlyBudget*100))return s;
        for(const j of processing) {
            const progress=subtitleService.advance(j.progress);
            // Existing simulated jobs follow the currently available provider if needed.
            const provider=j.provider && j.provider===chosen.provider ? j.provider : chosen.provider;
            const model=provider===j.provider ? j.model || chosen.model : chosen.model;
            if(progress<100) { next.queue=next.queue.map(x=>x.id===j.id?{...x,progress,provider,model}:x); continue; }
            const entry={...subtitleService.finish(j,s.settings.suffix),provider,model,cost:SAMPLE_COST,inputTokens:SAMPLE_INPUT,outputTokens:SAMPLE_OUTPUT};
            next={...next,queue:next.queue.filter(x=>x.id!==j.id),history:[entry,...next.history],usage:[{id:entry.id,time:entry.time,provider,model:model||'',cost:SAMPLE_COST,inputTokens:SAMPLE_INPUT,outputTokens:SAMPLE_OUTPUT},...next.usage],media:next.media.map(m=>m.id===j.mediaId?{...m,completed:[...new Set([...m.completed,j.episode])],outputs:{...m.outputs,[j.episode]:entry.output}}:m),logs:[log(`Simulated export: ${entry.output}`),...next.logs].slice(0,200)};
        }
        return next;
    }
    case 'enqueue': {
        const m = s.media.find(x => x.id === a.mediaId);
        if (!m || !canProcess(m))
            return s;
        const jobs: Job[] = [...new Set(a.codes)].filter(c => episodes(m).includes(c) && (a.force || !m.completed.includes(c)) && !s.queue.some(j => j.mediaId === m.id && j.episode === c)).map(c => ({ id: `${m.id}:${c}`, mediaId: m.id, title: m.title, episode: c, added: new Date().toISOString(), status: 'queued', progress: 0 }));
        return { ...s, queue: a.priority ? [...s.queue.filter(j=>j.status==='processing'), ...s.queue.filter(j=>j.status==='queued' && j.mediaId===m.id && a.codes.includes(j.episode)).map(j=>({...j,priority:true})), ...jobs.map(j=>({...j,priority:true})), ...s.queue.filter(j=>j.status==='queued' && !(j.mediaId===m.id && a.codes.includes(j.episode)))] : [...s.queue, ...jobs] };
    }
    case 'subtitle-arrival': {
        const m = s.media.find(x => x.id === a.mediaId);
        const key = a.language === 'ar' ? 'missingArabic' : 'missingEnglish';
        if (!m || !m[key]) return s;
        const next = {...s, media: s.media.map(x => x.id === m.id ? {...x, [key]: false} : x), logs: [log(`Simulated subtitle arrival: ${m.title}`), ...s.logs].slice(0,200)};
        return s.settings.liveDiscovery ? reducer(next, {type:'scan', mediaId:m.id, reason:'event'}) : next;
    }
    case 'scan': {
        let next = s;
        if (s.settings.auto) {
            for (const m of s.media.filter(m => (!a.mediaId || m.id === a.mediaId) && m.monitored && canProcess(m)))
                next = reducer(next, { type: 'enqueue', mediaId: m.id, codes: episodes(m), force: !s.settings.skip });
        }
        const count = a.mediaId ? s.media.filter(m=>m.id===a.mediaId).length : s.media.length;
        const message = a.reason === 'startup' ? `Simulated startup scan: ${count} titles` : a.reason === 'periodic' ? `Simulated backup scan: ${count} titles` : a.reason === 'event' ? `Simulated live discovery: ${count} titles` : `Simulated library scan: ${count} titles`;
        return { ...next, logs: [log(message), ...next.logs].slice(0, 200) };
    }
    case 'pause': return { ...s, paused: !s.paused };
    case 'remove': {
        const queue = s.queue.filter(j => j.id !== a.id);
        return { ...s, queue, paused: queue.length ? s.paused : false };
    }
    case 'monitor': return { ...s, media: s.media.map(m => m.id === a.id ? { ...m, monitored: !m.monitored } : m) };
    case 'settings': return { ...s, settings: a.value, retryAt: undefined };
    case 'retry': return {...s, retryAt: undefined};
    case 'prioritize': { const job=s.queue.find(j=>j.id===a.id); if(!job || job.status==='processing') return s; const rest=s.queue.filter(j=>j.id!==a.id); return {...s,queue:[...rest.filter(j=>j.status==='processing'),{...job,priority:true},...rest.filter(j=>j.status==='queued')]}; }
    case 'integration': return { ...s, integrations: s.integrations.map(i => i.name === a.value.name ? a.value : i) };
    case 'log': return { ...s, logs: [log(a.message), ...s.logs].slice(0, 200) };
    case 'clearHistory': return { ...s, history: [] };
    case 'clearLogs': return { ...s, logs: [] };
    case 'reset': return defaults();
} }
