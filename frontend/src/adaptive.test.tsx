import { renderToStaticMarkup as render } from 'react-dom/server';
import { expect, test } from 'vitest';
import { adaptive } from './adaptive';
import raw from './adaptive.json?raw';
import { AdaptiveLab, AdaptiveResults } from './AdaptivePanel';
import { aud } from './ExitChart';
import { ExitLab } from './ExitPanel';
import { exitStudy } from './exits';

test('the separate study stays closed until requested and refuses modified evidence', async () => {
  const html = render(<ExitLab data={await exitStudy()}/>);
  expect(html).toContain('<summary>Adaptive exit comparison</summary></details>');
  expect(html).not.toContain('Adaptive costs');
  const data = await adaptive(raw.replace(/\r?\n/g, '\r\n'));
  expect(data).toMatchObject({initial_aud: '50.00', source: 'synthetic', credit: 0, activated: false});
  expect(() => data.profiles[0]!.summary.pop()).toThrow();
  for (const altered of [raw.slice(1), raw.replace('50.00', '500.00'), raw.replace('false', 'true'),
    raw.replace('synthetic', 'live'), raw.replace('"credit":0', '"credit":1'),
    raw.replace('"changed_requests":0', '"changed_requests":1')]) {
    expect(altered).not.toEqual(raw);
    await expect(adaptive(altered)).rejects.toThrow('Unexpected evidence');
  }
});

test('the initial comparison offers independent read-only selectors and names its assumptions', async () => {
  const html = render(<AdaptiveLab data={await adaptive()}/>);
  for (const label of ['Path group', 'Adaptive costs', 'Review interval', 'Rule'])
    expect(html).toContain('<select aria-label="' + label + '">');
  for (const selected of ['Original paths', 'Baseline', '500 ms', 'Combined'])
    expect(html).toContain('selected="">' + selected + '</option>');
  expect(html).toContain('AUD 50.00 per account · No active rule or qualification credit');
  expect(html).toContain('Only filled sales count as sold');
  expect(html).toContain('7 sold · 1 open');
  expect(html).not.toMatch(/<button|<input|<form/);
});

test('every rule shows matched net outcomes, changes in request time and actual fills separately', async () => {
  const data = await adaptive();
  expect(data.profiles.map(p => p.name)).toEqual(['Baseline', 'Stress']);
  for (const profile of data.profiles) {
    const {summary} = profile;
    expect(new Set(summary.map(r => [r.group, r.step_ms, r.rule].join('/'))).size).toBe(60);
    for (const row of summary) {
      expect(row.paths).toBe({original: 8, delayed: 24, timing: 32, paired: 20}[row.group]);
      const html = render(<AdaptiveResults profile={profile} row={row}/>);
      expect(html).not.toMatch(/NaN|Infinity|undefined/);
      expect(html.match(/<li[ >]/g)).toHaveLength(5);
      expect(html.match(/aria-current="true"/g)).toHaveLength(1);
      expect(html).toContain('<li aria-current="true"><div><b>' + row.rule + '</b><span>'
        + row.sold + ' sold · ' + (row.paths - row.sold) + ' open');
      expect(html).toContain(aud(row.mean_aud));
      expect(html).toContain(aud(row.worst_aud));
      expect(html).toContain(Number(row.max_drawdown_pct).toFixed(2) + '%');
      if (row.rule === 'Reversal') {
        expect(html).toContain('two consecutive declines totalling at least 2 cents');
        expect(html).toContain('one fall of at least 2 cents immediately after a gain');
      }
      expect(html.match(/Against Trailing/g)).toHaveLength(row.step_ms === 2000 ? 1 : 2);
      for (const [ms, c] of [[2000, row.vs_control], [row.step_ms, row.vs_cadence]] as const) {
        const ref = summary.find(r => r.group === row.group && r.rule === 'Trailing' && r.step_ms === ms)!;
        expect(Number(c.mean_delta_aud)).toBeCloseTo(Number(row.mean_aud) - Number(ref.mean_aud), 12);
        expect(c.better + c.worse + c.same).toEqual(row.paths);
        expect(c.changed_requests).toBeGreaterThanOrEqual(c.better + c.worse);
        expect(c.changed_requests).toBeLessThanOrEqual(row.paths);
        expect(html).toContain('Against Trailing · ' + ms + ' ms');
        expect(html).toContain(aud(c.mean_delta_aud));
        expect(html).toContain(c.better + ' better · ' + c.worse + ' worse · ' + c.same + ' equal');
        expect(html).toContain('Sale request time changed on ' + c.changed_requests + ' of ' + row.paths);
      }
    }
  }
});
