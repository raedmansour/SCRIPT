export type Kind = 'series' | 'movie';
export interface Media {
    id: string;
    title: string;
    kind: Kind;
    year: number;
    studio: string;
    poster?: string;
    backdrop?: string;
    seasons: number[];
    completed: string[];
    outputs?: Record<string, string>;
    monitored: boolean;
    missingEnglish?: boolean;
    missingArabic?: boolean;
}
