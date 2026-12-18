import type { Media } from '../types/media';
export const libraryService = { scan: async (media: Media[]) => ({ titles: media.length, mode: 'simulation' as const }) };
