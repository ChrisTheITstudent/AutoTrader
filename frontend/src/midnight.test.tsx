import { renderToStaticMarkup as render } from 'react-dom/server';
import { expect, test } from 'vitest';
import { midnight, type MidnightCase, type MidnightData } from './midnight';
import raw from './midnight.json?raw';
import { MidnightChart } from './MidnightChart';
import MidnightPanel, { MidnightLab } from './MidnightPanel';
import { Profit } from './ProfitPanel';
import { money, units } from './replay';

function selected(data: MidnightData, item: MidnightCase) {
  // Render each selection first without changing the reviewed object or dropping its peers.
  const cases = [item, ...data.cases.filter(c => c !== item)];
  return render(<MidnightLab data={{...data, cases}}/>);
}

test('profit lab opens on the calculator and defers all midnight amounts until verification', async () => {
  const initial = render(<Profit/>);
  expect(initial).toContain('Midnight');
  expect(initial).not.toMatch(/Brisbane midnight|Checking the saved midnight/);
  const loading = render(<MidnightPanel/>);
  expect(loading).toContain('role="status"');
  expect(loading).not.toMatch(/Equity by record|Two-day change|\$/);
  const data = await midnight(raw.replace(/\r?\n/g, '\r\n'));
  expect(data).toMatchObject({source:'synthetic', version:1, initial:'50.00', credit:0});
  expect(() => data.cases[0]!.days.reverse()).toThrow();
  expect(() => data.cases[0]!.points[0]!.equity = '70').toThrow();
  for (const changed of [
    raw.slice(1), raw.replace('50.00', '500.00'), raw.replace('synthetic', 'live'),
    raw.replace('"credit":0', '"credit":1'), raw.replace('49.80807890', '49.00000000'),
    raw.replace(data.cases[0]!.receipt, 'unverified'), raw.replace('"kind":"close"', '"kind":"mark"'),
  ]) await expect(midnight(changed)).rejects.toThrow('Unexpected evidence');
});

test('all 14 examples have separate receipts, positions and exactly one visible account result', async () => {
  const data = await midnight();
  expect(new Set(data.cases.map(item => item.id)).size).toBe(14);
  expect(new Set(data.cases.map(item => item.receipt)).size).toBe(14);
  for (const item of data.cases) {
    const html = selected(data, item);
    expect(html).toContain('aria-label="Midnight example"');
    expect(html.match(/<option /g)).toHaveLength(14);
    expect(html).toContain('value="' + item.id + '" selected=""');
    expect(html.match(/aria-label="Account result"/g)).toHaveLength(1);
    expect(html).toContain('AUD 50.00 per independent account');
    expect(html).toContain('Zero qualification credit');
    expect(html).toContain('Live trading and autonomous learning off');
    expect(html).toContain('Saved examples only');
    expect(html).not.toMatch(/<form|<input|>Trade|>Promote|undefined|NaN|Infinity/);
    expect(item.filled).toBe('0.060');
    expect(item.cancelled).toBe(item.partial ? '0.001' : '0.000');
    expect(item.points.filter(p => p.kind === (item.partial ? 'partial' : 'fill'))).toHaveLength(1);
    expect(units(item.points.at(-1)!.held)).toBe(units(item.filled));
    expect(html).toContain('Open position</dt><dd>0.060 ' + item.asset);
    expect(html).toContain(item.partial ? '0.001 ' + item.asset + ' cancelled.' : 'Full fill.');
    expect(html).toContain(item.stress ? '750 ms order delay' : '250 ms order delay');
    expect(units(item.realised)).toBe(0);
    expect(html).toContain('Realised profit</dt><dd>$0.00');
  }
});

test('both days reconcile to the held account and exclude the new-day price from the first close', async () => {
  const data = await midnight();
  const complete = data.cases.filter(item => item.complete);
  expect(complete).toHaveLength(8);
  for (const item of complete) {
    const html = selected(data,item);
    expect(html).toContain('Daily balances · AUD');
    expect(html).toContain(money(units(item.net!),8));
    expect(html).toContain(Number(item.drawdown) + '%');
    expect(html).toContain(Number(item.returnPct) + '%');
    expect(html).not.toContain('Unavailable');
    const [first, second] = item.days;
    expect(item.points).toHaveLength(21);
    const closes = item.points.filter(p => p.kind === 'close');
    expect(closes.map(p => p.seq)).toEqual([14,21]);
    expect(closes.map(p => p.equity)).toEqual(item.days.map(d => d.closing));
    expect(closes[0]!.at).toBe(item.points[14]!.at);
    expect(closes[0]!.equity).not.toBe(item.points[14]!.equity);
    expect(first!.opening).toBe(data.initial);
    expect(second!.opening).toBe(first!.closing);
    expect(units(second!.closing) - units(data.initial)).toBe(units(item.net!));
    expect(units(first!.net) + units(second!.net)).toBe(units(item.net!));
    for (const day of item.days) {
      expect(html).toContain('$' + day.closing);
      expect(html).toContain(money(units(day.net),8));
    }
  }
});

test('all refusals withhold returns and never substitute an earlier close for a missing mark', async () => {
  const data = await midnight();
  const withheld = data.cases.filter(c => !c.complete);
  const labels = ['Daily suspension','Drawdown stop','Emergency stop','Unknown order','Late close','Missing close'];
  expect(withheld).toHaveLength(labels.length);
  for (const [i, item] of withheld.entries()) {
    expect(item).toMatchObject({net:null, returnPct:null, drawdown:null, days:[]});
    const html = selected(data, item);
    expect(html).toContain('Withheld');
    expect(html).toContain('<strong>' + labels[i] + '</strong>');
    expect(html).not.toMatch(/Daily balances|Change after costs|Closing equity|0\.19192110/);
    expect(html).toContain('Maximum drawdown</dt><dd>Unavailable');
    expect(html).toContain('Two-day return</dt><dd class="">Unavailable');
    const last = item.points.at(-1)!;
    const equity = last.equity === null ? 'Unavailable' : '$' + last.equity;
    expect(html).toContain('Equity at last record</dt><dd>' + equity);
    const prior = item.points.find(p => p.kind === 'close');
    if (prior) expect(html).toContain('Earlier close · day 1</dt><dd>$' + prior.equity);
    else expect(html).not.toContain('Earlier close');
  }
});

test('the chart starts on the first close or the last refusal and marks absent evidence as a gap', async () => {
  for (const item of (await midnight()).cases) {
    const html = render(<MidnightChart item={item}/>);
    const last = item.points.at(-1)!;
    const selectedPoint = item.complete ? item.points[13]! : last;
    expect(html).toContain('role="slider"');
    expect(html).toContain('aria-label="Inspect midnight record"');
    expect(html).toContain('aria-valuemax="' + last.seq + '"');
    expect(html).toContain('aria-valuenow="' + selectedPoint.seq + '"');
    expect(html).toContain('AEST');
    expect(html.match(/aria-pressed="true"/g)).toHaveLength(1);
    if (item.complete) {
      expect(html).toContain('14 · Day 1 close');
      expect(html).toContain('15 · New-day price');
      expect(html).toContain('21 · Day 2 close');
    }
    if (last.equity === null) {
      expect(html.match(/class="mn-gap"/g)).toHaveLength(1);
      expect(html).toContain('equity Unavailable AUD');
      expect(html).not.toContain('$0.00');
    } else {
      expect(html).not.toContain('mn-gap');
      expect(html).toContain('equity $' + selectedPoint.equity + ' AUD');
    }
  }
});
