import type { DurationUnit } from '../lib/durations';
export interface Settings {
    auto: boolean;
    skip: boolean;
    scanMinutes: number;
    scanUnit: DurationUnit;
    liveDiscovery: boolean;
    startupScan: boolean;
    root: string;
    suffix: string;
    provider: string;
    model: string;
    fallbackEnabled: boolean;
    fallbackProvider: string;
    fallbackModel: string;
    monthlyBudget: number;
    concurrency: number;
    retryMinutes: number;
    retryUnit: DurationUnit;
    previewPrimaryUnavailable: boolean;
    previewFallbackUnavailable: boolean;
    context: boolean;
    profanity: boolean;
    removeSDH: boolean;
    twoLines: boolean;
}
export interface Integration {
    name: 'Sonarr' | 'Radarr' | 'Bazarr';
    url: string;
    enabled: boolean;
}
