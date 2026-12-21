import type { Media } from '../types/media';
export const total = (m: Media) => m.seasons.reduce((a, b) => a + b, 0);
export const code = (s: number, e: number) => `S${String(s + 1).padStart(2, '0')}E${String(e + 1).padStart(2, '0')}`;
export const episodes = (m: Media) => m.kind === 'movie' ? ['Movie'] : m.seasons.flatMap((n, s) => Array.from({ length: n }, (_, e) => code(s, e)));
export const outputName = (title: string, ep: string, suffix: string) => `${title.replace(/[^\p{L}\p{N} ._-]/gu, '').trim().replace(/\s+/g, '.')}${ep === 'Movie' ? '' : '.' + ep}.ar.${suffix}.srt`;
export const dateLabel = (iso: string) => new Date(iso).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
export const canProcess = (m: Media) => !m.missingArabic && !m.missingEnglish;
export const mediaStatus = (m: Media) => m.completed.length === total(m) ? 'completed' : !canProcess(m) ? 'missing' : !m.monitored ? 'unmonitored' : m.completed.length ? 'partial' : 'ready';
export const validSuffix = (s: string) => /^[A-Za-z0-9_-]{1,24}$/.test(s);
export function uid(): string {
  // getRandomValues is supported on trusted LAN HTTP as well as secure contexts.
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, byte => byte.toString(16).padStart(2, '0')).join('');
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}
