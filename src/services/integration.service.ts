export const validUrl = (s: string) => { try {
    return ['http:', 'https:'].includes(new URL(s).protocol);
}
catch {
    return false;
} };
export const integrationService = { test: async (url: string) => ({ ok: validUrl(url), simulated: true as const }) };
