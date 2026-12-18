export const durationUnits = ['Minutes', 'Hours', 'Days'] as const;
export type DurationUnit = typeof durationUnits[number];
export const unitMinutes: Record<DurationUnit, number> = { Minutes: 1, Hours: 60, Days: 1440 };
export const MAX_DURATION_MINUTES = 365 * 1440;
export const validDuration = (minutes: number, unit: DurationUnit) => durationUnits.includes(unit) && Number.isSafeInteger(minutes) && minutes > 0 && minutes <= MAX_DURATION_MINUTES && Number.isSafeInteger(minutes / unitMinutes[unit]);
export const validConcurrency = (value: number) => Number.isInteger(value) && value >= 1 && value <= 4;
/** Convert legacy V3.3 scan strings without losing an existing explicit interval. */
export function legacyScan(value: unknown): {scanMinutes: number; scanUnit: DurationUnit} | undefined {
  if (value === 'Manual only') return { scanMinutes: 360, scanUnit: 'Hours' };
  if (typeof value !== 'string') return;
  const m = /^(\d+) (minutes?|hours?|days?)$/.exec(value);
  if (!m) return;
  const scanUnit: DurationUnit = m[2].startsWith('hour') ? 'Hours' : m[2].startsWith('day') ? 'Days' : 'Minutes';
  const scanMinutes = Number(m[1]) * unitMinutes[scanUnit];
  if (validDuration(scanMinutes, scanUnit)) return {scanMinutes, scanUnit};
}
/** Bounded timeout delays avoid JS timer overflow for day-scale schedules. */
export const scanDelay = (dueAt: number, now: number) => Math.max(0, Math.min(dueAt - now, 60_000));
