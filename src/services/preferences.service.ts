import {defaultSettings} from '../mocks/settings.mock';
import {validSuffix} from '../lib/formatters';
import {legacyScan, validDuration, validConcurrency} from '../lib/durations';
import type {Settings} from '../types/settings';
const providers = ['OpenAI','Google Gemini','Anthropic','DeepSeek','Ollama','Custom endpoint'];
export function normalizePreferences(raw: unknown): Settings {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) throw Error('Invalid preferences file');
  const data = raw as Record<string, unknown>;
  const s = {...defaultSettings};
  if (data.scanMinutes === undefined && data.scanInterval !== undefined) {
    const migrated = legacyScan(data.scanInterval);
    if (!migrated) throw Error('Invalid preferences file');
    Object.assign(s, migrated);
  }
  for (const k of Object.keys(defaultSettings) as (keyof Settings)[]) {
    const v = data[k];
    if (v !== undefined) {
      if (typeof v !== typeof defaultSettings[k]) throw Error('Invalid preferences file');
      Object.assign(s, {[k]:v});
    }
  }
  if (!validSuffix(s.suffix) || !s.root.trim() || !Number.isFinite(s.monthlyBudget) || s.monthlyBudget < 0 || !validConcurrency(s.concurrency) || !validDuration(s.retryMinutes,s.retryUnit) || !validDuration(s.scanMinutes,s.scanUnit) || !providers.includes(s.provider) || !providers.includes(s.fallbackProvider)) throw Error('Invalid preferences file');
  return s;
}
export function parsePreferences(raw:string):Settings {
  const data=JSON.parse(raw);
  if (data?.version!==1 && data?.version!==2) throw Error('Invalid preferences file');
  return {...normalizePreferences(data.settings), previewPrimaryUnavailable:false, previewFallbackUnavailable:false};
}
export function exportPreferences(s:Settings){return JSON.stringify({version:2,settings:{...s,previewPrimaryUnavailable:false,previewFallbackUnavailable:false}},null,2);}
