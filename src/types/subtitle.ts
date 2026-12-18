export interface Job {
    id: string;
    mediaId: string;
    title: string;
    episode: string;
    added: string;
    status: 'queued' | 'processing';
    progress: number;
    priority?: boolean;
    provider?: string;
    model?: string;
}
export interface HistoryEntry {
    id: string;
    mediaId: string;
    title: string;
    episode: string;
    time: string;
    status: 'completed' | 'failed';
    output: string;
    detail: string;
    provider?: string;
    model?: string;
    cost?: number;
    inputTokens?: number;
    outputTokens?: number;
}
export interface LogEntry {
    id: string;
    time: string;
    level: 'info' | 'warning' | 'error';
    message: string;
}

export interface UsageEntry { id: string; time: string; provider: string; model: string; cost: number; inputTokens: number; outputTokens: number; }
