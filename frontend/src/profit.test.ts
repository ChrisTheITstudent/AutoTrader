import { expect, test } from 'vitest';
import { parseReport, rate, scenario, weeklyGoal } from './profit';

const report = {
  format: 'autotrader.paper.realized.v1', start_ms: 0, end_ms: 60000, open_inventory: false,
  realized_aud: { minute: '-0.12865686', hour: null, week: null }, pace_aud: null,
};

test('converts the AUD goal without compounding it', () => {
  expect(rate(weeklyGoal, 'week')).toBe(5000);
  expect(rate(weeklyGoal, 'hour')).toBeCloseTo(29.761905);
  expect(rate(weeklyGoal, 'minute')).toBeCloseTo(0.496032);
});

test('subtracts costs once and rejects invalid assumptions', () => {
  expect(scenario('0.30', '0.10')).toBe(0.2);
  expect(scenario('-0.02', '0.03')).toBe(-0.05);
  expect(scenario('0', '0')).toBe(0);
  for (const input of ['', 'Infinity', '1e6', '-1', '1.001']) expect(scenario('5', input)).toBeNull();
});

test('keeps unavailable intervals distinct from zero or negative results', () => {
  const parsed = parseReport(JSON.stringify(report));
  expect(parsed.actual).toEqual({minute: -0.12865686, hour: null, week: null});
  expect(parsed.pace).toBeNull();
  for (const invalid of [{...report, end_ms: 59999}, {...report, pace_aud: {}},
    {...report, realized_aud: {...report.realized_aud, minute: 'NaN'}}, {}, null]) {
    expect(() => parseReport(JSON.stringify(invalid))).toThrow();
  }
});

test('allows flat eight-week pace only', () => {
  const zero = {minute: '0E-8', hour: '0', week: '0'};
  const data = {...report, end_ms: 604800000 * 8, realized_aud: zero, pace_aud: zero};
  expect(parseReport(JSON.stringify(data)).pace?.week).toBe(0);
  expect(() => parseReport(JSON.stringify({...data, open_inventory: true}))).toThrow();
});
