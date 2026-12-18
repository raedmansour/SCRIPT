import type { Job, HistoryEntry } from '../types/subtitle';
import { outputName, uid } from '../lib/formatters';
export const subtitleService = { finish: (job: Job, suffix: string): HistoryEntry => ({ id: uid(), mediaId: job.mediaId, title: job.title, episode: job.episode, time: new Date().toISOString(), status: 'completed', output: outputName(job.title, job.episode, suffix), detail: 'Simulated processing only. No AI request or filesystem write occurred.' }), advance: (progress: number) => Math.min(100, progress + 8) };
export async function inspectSrt(file: File) { if (!file.name.toLowerCase().endsWith('.srt'))
    throw Error('Choose an SRT file.'); if (file.size > 5 * 1024 * 1024)
    throw Error('SRT files must be smaller than 5 MB.'); const text = await file.text(); const count = (text.match(/\d{2}:\d{2}:\d{2}[,.]\d{3}\s*-->\s*\d{2}:\d{2}:\d{2}[,.]\d{3}/g) || []).length; if (!count)
    throw Error('No valid SRT timing cues found.'); return { name: file.name, count, size: file.size }; }
