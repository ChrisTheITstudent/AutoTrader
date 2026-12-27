import { renderToStaticMarkup as render } from 'react-dom/server';
import { expect, test } from 'vitest';
import { aud, ExitChart, seconds, trace } from './ExitChart';
import { ExitLab, ExitReplay } from './ExitPanel';
import { Profit } from './ProfitPanel';
import { exitStudy } from './exits';
import raw from './exits.json?raw';

test('only the pinned synthetic study can be displayed, including on a Windows checkout', async () => {
  const data = await exitStudy(raw.replace(/\r?\n/g, '\r\n'));
  expect(data).toMatchObject({version:1, source:'synthetic', initial:'50.00', credit:0});
  expect(() => data.profiles[0]!.scenarios[0]!.runs.pop()).toThrow();
  for (const altered of [raw.slice(1), raw.replace('50.00','500.00'), raw.replace('synthetic','live'),
    raw.replace(/"credit":\s*0/,'"credit":1'), raw.replace('Hybrid','Altered')]) {
    await expect(exitStudy(altered)).rejects.toThrow('Unexpected evidence');
  }
  const initial = render(<Profit/>);
  expect(initial).toMatch(/aria-pressed="true".*Calculator.*Compare markets.*aria-pressed="false".*Exit lab/);
  expect(initial).toContain('Checking the offline exit study');
  expect(initial).not.toContain('Rise and fade');
});

test('the read-only default shows the hybrid run, matched comparisons and frozen scores', async () => {
  const data=await exitStudy();
  const html=render(<ExitLab data={data}/>);
  expect(html).toContain('AUD 50.00 per run');
  expect(html).toContain('No qualification credit or live trading');
  expect(html).toContain('Losses in these replays can exceed AUD 0.25.');
  expect(html).not.toMatch(/<button|<input|<form|NaN|undefined/);
  expect(data.profiles.map(p=>p.name)).toEqual(['Baseline','Stress']);
  for (const profile of data.profiles) {
    expect(html).toContain('>'+profile.name+'</option>');
    expect(profile.scenarios).toHaveLength(8);
    for (const s of profile.scenarios) {
      expect(html).toContain('>'+s.name+'</option>');
      expect(s.runs.map(r=>r.policy)).toEqual(profile.summary.map(r=>r.policy));
    }
  }
  const baseline=data.profiles[0]!;
  expect(baseline.summary).toHaveLength(8);
  for (const row of baseline.summary) {
    expect(html).toContain('>'+row.policy+'</option>');
    expect(html).toContain('>'+aud(row.mean)+'</td>');
    expect(html).toContain('>'+aud(row.delta)+'</td>');
  }
  expect(html).toContain('aria-current="true"><th scope="row">Hybrid');
  expect(html).toContain(render(<ExitReplay scenario={baseline.scenarios[0]!}
    run={baseline.scenarios[0]!.runs.find(r=>r.policy==='Hybrid')!}/>));
  const {brier,baseline:reference,neutral,unpaired}=baseline.ml;
  for (const score of [brier,reference,neutral]) expect(html).toContain('>'+score+'</dd>');
  expect(html).toContain(unpaired+' unpaired examples were excluded');
});

test('every replay separates earlier marks, sale requests, fills, and open valuations', async () => {
  const statuses = new Set<string>();
  for (const profile of (await exitStudy()).profiles) {
    for (const scenario of profile.scenarios) for (const run of scenario.runs) {
      statuses.add(run.status);
      const html=render(<ExitReplay scenario={scenario} run={run}/>);
      expect(html).not.toMatch(/NaN|Infinity|undefined/);
      expect(html).toContain('Bought '+seconds(scenario.entry));
      expect(html).toContain('>'+aud(run.net)+'</strong>');
      expect(html).toContain('Peak if held<b>'+aud(run.peak));
      if (run.status==='Sold') {
        expect(run.realised).toBe(run.net);
        expect(run.fill).toBeGreaterThan(run.request!);
        expect(html).toContain('Sold '+seconds(run.fill!));
        expect(html).toContain('Realised result');
        expect(html.includes('After sale · if held')).toBe(run.fill!<scenario.points.at(-1)!.at);
      } else {
        expect(run.realised).toBeNull();
        expect(html).toContain('Final marked result');
        expect(html).toContain('No sale');
        expect(html).toContain('Peak captured<b>Unavailable');
        expect(html).not.toContain('After sale · if held');
      }
      if (run.status==='Held') {
        expect(html).toContain('No sell request');
        expect(html).not.toContain('role="slider"');
        continue;
      }
      if (run.status==='Unfilled') expect(html).toContain('The sale did not fill.');
      const decision=run.reviews.at(-1)!;
      expect(run.request).toBe(decision.at);
      expect(html).toContain('Requested '+seconds(decision.at));
      expect(html).toContain(decision.reason);
      expect(html).toContain('Net mark at '+seconds(decision.at-500)+'</dt><dd>'+aud(decision.mark));
      expect(html).toContain('Peak seen so far</dt><dd>'+aud(decision.peak));
      expect(html.includes('<i class="floor"')).toBe(run.reviews.some(r=>r.floor!==null));
      const first=run.reviews[0]!;
      const chart=render(<ExitChart scenario={scenario} run={run} index={0} inspect={()=>{}}/>);
      expect(chart).toContain('aria-valuenow="1"');
      expect(chart).toContain('aria-valuetext="'+seconds(first.at)+' · '+first.action+' · '+aud(first.mark)
        +' at '+seconds(first.at-500)+'"');
    }
  }
  expect([...statuses].sort()).toEqual(['Held','Sold','Unfilled']);
});

test('the floor steps at review times and mark lines break across missing data', () => {
  const series=['1','2',null,'4','3'].map((net,at)=>({at,net}));
  expect(trace(series,t=>t,Number)).toBe('M0 1 L1 2  M3 4 L4 3');
  expect(trace(series,t=>t,Number,true)).toBe('M0 1 H1V2  M3 4 H4V3');
});
