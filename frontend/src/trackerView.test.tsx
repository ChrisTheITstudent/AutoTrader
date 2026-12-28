import { renderToStaticMarkup as render } from 'react-dom/server';
import { expect, test } from 'vitest';
import { evidence, money, snapshot, start, titles, units, type Day, type LedgerId } from './replay';
import { closedStats, observed, posted } from './trackerMath';
import { TrackerView } from './TrackerView';
import { balances, TrackerBalance } from './TrackerBalance';
import { TrackerChart } from './TrackerChart';

const drill = (day:Day, index:number) => render(<TrackerView day={day} index={index}
  gaps={[6, 7]} stops={[16]} status="preview"/>);

test('all accounts open independently with no later activity, gap, stop or ranking', async () => {
  for (const day of (await evidence()).windows) {
    const html = drill(day, 0);
    for (const a of day.accounts) {
      const s = snapshot(day, a.id as LedgerId, 0);
      expect(html).toContain(titles[s.id]);
      expect(observed(s, [])).toEqual([{ Equity:start, 'Net P&L':0, Drawdown:0, worst:0 }]);
      expect(posted(s)).toEqual([]);
    }
    expect(html.match(/<strong>\$50\.0000<\/strong>/g)).toHaveLength(6);
    expect(html).not.toMatch(/tv-gap|tv-stop|Drill halted|probe-|BTCUSDT|ETHUSDT|\$300/);
    expect(html).toContain('no synchronised trading ledger');
    expect(html).toContain('Qualifying trades 0');
    expect(html).toContain('Last 24 hours</dt><dd>Unavailable');
  }
});

test('posted request times and profit statistics use confirmed fills only', async () => {
  const data = await evidence();
  const day = data.windows[0]!;
  expect(posted(snapshot(day, 'primary', 3))).toEqual([]);
  expect(posted(snapshot(day, 'primary', 4))).toMatchObject([{request:3, i:4, side:'buy'}]);
  expect(posted(snapshot(day, 'stress', 4))).toEqual([]);
  expect(posted(snapshot(day, 'stress', 5))).toMatchObject([{request:3, i:5, side:'buy'}]);
  expect(closedStats(snapshot(day, 'primary', 7))).toMatchObject({
    wins:0, losses:0, rate:'Unavailable', average:'Unavailable', factor:'Unavailable',
  });
  expect(closedStats(snapshot(day, 'primary', 8))).toMatchObject({
    wins:1, losses:0, rate:'100.000%', average:'+$0.0630', factor:'Unavailable',
  });
  expect(closedStats(snapshot(day, 'challenger', 18))).toMatchObject({
    wins:0, losses:2, rate:'0.000%', average:'-$0.1344', factor:'0.000',
  });
  for (const window of data.windows) for (const a of window.accounts) {
    const s = snapshot(window, a.id as LedgerId, window.times.length - 1);
    const rows = posted(s);
    expect(rows.every(f => f.request < f.i)).toBe(true);
    expect(rows.reduce((sum, row) => sum + row.change, 0)).toBe(s.realised);
    expect(rows.reduce((sum, row) => sum + row.fee, 0)).toBe(s.fees);
  }
});

test('gaps break both chart paths, hide all six marks and preserve fill evidence', async () => {
  const day = (await evidence()).windows[0]!;
  const gap = drill(day, 6);
  expect(gap.match(/<strong>Unavailable<\/strong>/g)).toHaveLength(6);
  expect(gap).toContain('Last market mark 00:00:02.500 AEST');
  expect(gap).toContain('0.060 BTC');
  expect(gap).toContain('probe-1800972001500');
  expect(gap).not.toMatch(/probe-1800972003500|\$50\.0639|tv-stop/);
  const after = drill(day, 8);
  expect(after).toContain('Scheduled exit after 2 s');
  expect(after.match(/class="tv-gap"/g)).toHaveLength(2);
  const paths = after.match(/<path [^>]* d="[^"]+"/g) ?? [];
  // Both comparison lines and the two market-dependent balance lines break.
  // The remaining cash line is backed by the posting journal during a gap.
  expect(paths).toHaveLength(5);
  expect(paths.filter(p => p.includes('tv-balance-cash'))).toHaveLength(1);
  for (const path of paths)
    expect(path.match(/M/g)).toHaveLength(path.includes('tv-balance-cash') ? 1 : 2);
  const s = snapshot(day, 'primary', 8);
  const marks = observed(s, [6, 7]);
  expect(marks[6]).toBeNull();
  expect(marks[8]?.Drawdown).toBe(0);
  expect(observed(s, [])[8]?.Drawdown).toBeGreaterThan(0);
  expect(marks[8]?.worst).toBeCloseTo((start - units(s.book.points[4]!)) / start, 10);
});

test('stop drills preserve the open lot, exclude later sales and do not change the original record', async () => {
  const day = (await evidence()).windows[0]!;
  const stop = drill(day, 16);
  expect(stop).toContain('class="tv-stop"');
  expect(stop).toContain('Drill halted');
  expect(stop).toContain('0.060 ETH');
  expect(stop).toContain('Completed</dt><dd>1');
  expect(stop).not.toContain('probe-1800972008500');
  const normal = render(<TrackerView day={day} index={43} gaps={[]} stops={[]} status="complete"/>);
  expect(normal).toContain('Completed</dt><dd>2');
  expect(normal).toContain('Replay maximum</dt><dd>0.087%');
  expect(normal).toContain('Last minute</dt><dd>$0.0000');
  expect(normal).toContain('Last hour</dt><dd>$0.0000');
  expect(normal).toContain('Last week</dt><dd>Unavailable');
  expect(normal).toContain('Since start</dt><dd>+$0.1171');
});

test('stale status removes all account readings and historical controls', async () => {
  const day = (await evidence()).windows[0]!;
  const html = render(<TrackerView day={day} index={8} gaps={[]} stops={[]} status="stale"/>);
  expect(html.match(/<strong>Unavailable<\/strong>/g)).toHaveLength(6);
  expect(html).toContain('Stale · last record');
  expect(html).not.toMatch(/\$\d+\.\d|probe-|Latest record|Follow latest|<svg/);
});

test('historical inspection compares matched marks with keyboard-accessible controls', async () => {
  const day = (await evidence()).windows[0]!;
  const selected = snapshot(day, 'primary', 12);
  const comparison = snapshot(day, 'btc', 12);
  const html = render(<TrackerChart selected={selected} comparison={comparison} cursor={4}
    gaps={[]} stops={[]} inspect={() => undefined}/>);
  for (const s of [selected, comparison])
    expect(html).toContain(titles[s.id] + ' Equity ' + money(units(s.book.points[4]!)));
  expect(html).toContain('aria-label="Inspect observation"');
  expect(html).toContain('Historical point');
  expect(html).toContain('buy fill · 0.060 BTCUSDT at 100.01 USDT');
  expect(html).toContain('Follow latest');
});

test('changing unseen prices, decisions, confirmations and end-of-day outcomes leaves the prefix identical', async () => {
  const day = (await evidence()).windows[0]!;
  for (const index of [3, 6, 12, 16]) {
    const copy = structuredClone(day);
    for (const a of copy.accounts) {
      a.points.fill('999.00', index + 1);
      a.decisions = a.decisions.filter(d => d.i <= index);
      a.fills = a.fills.filter(f => f.i <= index);
      a.stopped = a.suspended = true;
      a.drawdown = '100.00';
    }
    expect(drill(copy, index)).toBe(drill(day, index));
  }
});

test('all six balance histories reconcile to the checked account at every observation', async () => {
  for (const day of (await evidence()).windows) for (const a of day.accounts) {
    const id = a.id as LedgerId;
    const points = balances(snapshot(day, id, day.times.length-1), []);
    expect(points).toHaveLength(day.times.length);
    expect(points[0]).toEqual({worth:start, cash:start, asset:0});
    points.forEach((point, i) => {
      const s = snapshot(day, id, i);
      expect(point).toEqual({cash:s.cash, worth:s.equity, asset:s.inventory});
      expect(point.cash + point.asset!).toBe(point.worth);
      for (const value of Object.values(point)) {
        expect(value).toBeGreaterThanOrEqual(0);
        expect(value).toBeLessThanOrEqual(start*6/5);
      }
    });
  }
});

test('a historical balance point uses its posted amounts while new samples arrive', async () => {
  const day = (await evidence()).windows[0]!;
  for (const index of [5, 8, 18]) {
    const html = render(<TrackerBalance selected={snapshot(day, 'primary', index)} cursor={4}
      status="following" gaps={[]} halted={false} inspect={() => undefined}/>);
    expect(html).toContain('Historical · 00:00:02.000 AEST');
    expect(html).toContain('Net worth $49.9571 · Available AUD $40.9811 · Asset value $8.9760');
    expect(html).toContain('Return to latest');
    expect(html).toContain('Observation 5 of '+(index+1));
  }
});

test('preview and Follow local expose one shared AUD scale and separate overlapping series', async () => {
  const day = (await evidence()).windows[0]!;
  for (const status of ['preview','following','complete'] as const) {
    const index = status === 'complete' ? 43 : 0;
    const html = render(<TrackerView day={day} index={index} status={status} gaps={[]} stops={[]}/>);
    const head = html.split('</section>')[0]!;
    expect(head).toContain('aria-label="Account value in AUD"');
    expect(head).toContain('aria-label="Inspect account value"');
    expect(head.match(/<path class="tv-balance-/g)).toHaveLength(3);
    expect(head).toMatch(/>\$60<.*>\$30<.*>\$0</);
    expect(head).toContain('Asset value $0.0000');
    expect(head).toContain('Latest');
    expect(head).not.toContain('Return to latest');
    if (!index) expect(head).toContain('Net worth $50.0000 · Available AUD $50.0000');
  }
});

test('gaps hide market estimates and never substitute zero or the preceding mark', async () => {
  const day = (await evidence()).windows[0]!;
  const html = drill(day, 7).split('</section>')[0]!;
  expect(html).toContain('Net worth Unavailable · Available AUD $40.9811 · Asset value Unavailable');
  expect(html).toContain('Market gap');
  expect(html).not.toMatch(/\$50\.0639|NaN|Infinity/);
  const recovered = drill(day, 8).split('</section>')[0]!;
  expect(recovered).toContain('Net worth $50.0630 · Available AUD $50.0630 · Asset value $0.0000');
  expect(drill(day, 16).split('</section>')[0]).toContain('Drill halted');
});
