import type { Settings } from '../types/settings';
import type { UsageEntry, Job } from '../types/subtitle';
export const SAMPLE_INPUT = 12000, SAMPLE_OUTPUT = 4000, SAMPLE_COST = 0.08;
export function monthKey(date: string | Date) { const d = new Date(date); return `${d.getFullYear()}-${d.getMonth()}`; }
export function monthUsage(entries: UsageEntry[], now = new Date()) { return entries.filter(e => monthKey(e.time) === monthKey(now)); }
export function sumCost(entries: UsageEntry[]) { return Math.round(entries.reduce((n,e)=>n+e.cost,0)*100)/100; }
export function chooseProvider(s: Settings) { if (!s.previewPrimaryUnavailable) return {provider:s.provider,model:s.model}; if (s.fallbackEnabled && !s.previewFallbackUnavailable) return {provider:s.fallbackProvider,model:s.fallbackModel}; return null; }
export function queueBlock(s: Settings, usage: UsageEntry[], queue: Job[], additional = 1) { if (!chooseProvider(s)) return 'Providers unavailable'; const active = queue.filter(j=>j.status==='processing').length; if (s.monthlyBudget > 0 && Math.round((sumCost(monthUsage(usage)) + (active+additional)*SAMPLE_COST)*100) > Math.round(s.monthlyBudget*100)) return 'Monthly budget reached'; return null; }
