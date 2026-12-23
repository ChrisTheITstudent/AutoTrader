export const periods = ['minute', 'hour', 'week'] as const;
export type Period = typeof periods[number];
const units = {minute: 10080, hour: 168, week: 1};
export const weeklyGoal = 5000;
export function rate(weekly: number, period: Period) {
  return weekly / units[period];
}

// Calculate in integer cents before converting to a display rate.
export function scenario(gross: string, costs: string): number | null {
  if (!/^-?\d{1,9}(?:\.\d{1,2})?$/.test(gross) || !/^\d{1,9}(?:\.\d{1,2})?$/.test(costs)) return null;
  return (Math.round(Number(gross) * 100) - Math.round(Number(costs) * 100)) / 100;
}

type Values = Record<Period, number | null>;
export type Report = { end: number; synthetic: boolean; actual: Values; pace: Values | null; open: boolean };

export function parseReport(text: string): Report {
  const r = JSON.parse(text);
  const elapsed = r?.end_ms - r?.start_ms;
  if (r?.format !== 'autotrader.paper.realized.v1' || typeof r.open_inventory !== 'boolean' ||
      !Number.isSafeInteger(r.start_ms) || !Number.isSafeInteger(r.end_ms) ||
      r.start_ms < 0 || elapsed < 0 || r.end_ms > 8640000000000000) throw Error('Invalid report');

  function values(input: unknown, pace: boolean): Values {
    if (typeof input !== 'object' || !input || Array.isArray(input)) throw Error('Missing amounts');
    const output: Values = {minute: null, hour: null, week: null};
    for (const p of periods) {
      const value = (input as Record<string, unknown>)[p];
      if (!pace && elapsed < 604800000 / units[p]) {
        if (value !== null) throw Error('Incomplete period');
        continue;
      }
      if (typeof value !== 'string' || !/^-?\d{1,12}(?:\.\d{1,64})?(?:E[+-]?\d{1,3})?$/.test(value)
          || !Number.isFinite(Number(value)) || Math.abs(Number(value)) > 1e12) throw Error('Invalid amount');
      output[p] = Number(value);
    }
    return output;
  }

  if (r.pace_aud !== null && (elapsed < 8 * 604800000 || r.open_inventory)) throw Error('Insufficient history');
  if (r.synthetic_cost_drill === true && r.pace_aud !== null) throw Error('Synthetic projection');
  return {end: r.end_ms, synthetic: r.synthetic_cost_drill === true, actual: values(r.realized_aud, false),
    pace: r.pace_aud === null ? null : values(r.pace_aud, true), open: r.open_inventory};
}
