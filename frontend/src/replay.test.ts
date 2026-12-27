import { expect, test } from 'vitest';
import raw from './ledger.json?raw';
import studyRaw from './study.json?raw';
import { accounts } from './layout';
import { csv, decimal, entries, evidence, money, report, snapshot, stamp, start, units } from './replay';
import type { LedgerId } from './replay';

test('accepts Windows newlines and refuses corrupted evidence or injected credit', async () => {
  const crlf = (data: string) => data.replace(/\r?\n/g, '\r\n');
  const source = await evidence(crlf(raw), crlf(studyRaw));
  expect(source.initial).toBe('50.00');
  expect(source.source).toBe('synthetic');
  expect(() => source.windows[0]!.accounts[0]!.fills.pop()).toThrow();
  for (const bad of [raw.slice(0, -5), raw.replace('50.00', '500.00'),
    raw.replace('{', '{"qualification_credit":true,'), raw.replace('synthetic', 'live')]) {
    await expect(evidence(bad)).rejects.toThrow('Unexpected evidence');
  }
  await expect(evidence(raw, studyRaw.replace('prior', 'full_all'))).rejects.toThrow();
});

test('reconciles each of 18 account and window records at every recorded instant', async () => {
  const data = await evidence();
  expect(data.windows.map(d => d.id)).toEqual(['continuation', 'reversal', 'mixed']);
  for (const day of data.windows) {
    expect(day.accounts.map(b => b.id)).toEqual(accounts.filter(id => id !== 'learning'));
    expect(day.times).toHaveLength(44);
    for (const book of day.accounts) {
      expect(book.journal).toMatch(/^[a-f0-9]{64}$/);
      let cash = start, fees = 0, realised = 0, closed = 0;
      for (const [i, time] of day.times.entries()) {
        const s = snapshot(day, book.id as LedgerId, i);
        expect(s.elapsed).toBe(time);
        expect(s.complete).toBe(i === 43);
        expect(s.equity).toBe(units(book.points[i]!));
        expect(s.net).toBe(s.equity - units('50'));
        expect(s.openChange + s.realised).toBe(s.net);
        expect(s.cash + s.inventory).toBe(s.equity);
        expect(s.inventory > 0).toBe(s.holding !== null);
        const posted = entries(s).filter(f => f.i === i);
        for (const f of posted) {
          expect(f.fee).toBeGreaterThan(0);
          expect(f.flow < 0).toBe(f.side === 'buy');
          cash += f.flow;
          fees += f.fee;
          realised += f.change;
          if (f.side === 'sell') closed++;
        }
        expect([s.cash, s.fees, s.realised, s.closed]).toEqual([cash, fees, realised, closed]);
        if (!s.holding) expect(s.cash).toBe(start + s.realised);
        if (!i || s.id === 'cash') expect([cash, fees, realised]).toEqual([start, 0, 0]);
      }
    }
  }
});

test('keeps both idle accounts distinct even when their empty journal hashes match', async () => {
  const day = (await evidence()).windows[2]!;
  const idle = snapshot(day, 'cash', 43);
  const stress = snapshot(day, 'stress', 43);
  expect(idle.book.journal).toBe(stress.book.journal);
  expect(idle.decisions).toHaveLength(0);
  expect(stress.decisions).toHaveLength(2);
  expect(idle.book).not.toBe(stress.book);
  expect(csv(stress).trim().split('\r\n')).toHaveLength(1);
  expect(() => snapshot(day, 'learning' as LedgerId, 0)).toThrow();
  for (const index of [-1, 0.5, 44, NaN]) expect(() => snapshot(day, 'btc', index)).toThrow();
});

test('reports only completed trailing intervals, excluding a sale on the left boundary', async () => {
  const day = (await evidence()).windows[0]!;
  expect(snapshot(day, 'primary', 18)).toMatchObject({ minute: null, hour: null, week: null });
  expect(snapshot(day, 'primary', 20)).toMatchObject({
    minute: 0, hour: units('0.11707843'), week: null,
  });
  const boundary = { ...day, times: day.times.map((t, i) => i === 19 ? 64_000 : t) };
  expect(snapshot(boundary, 'primary', 19).minute).toBe(units('0.05405120'));
  expect(snapshot(day, 'primary', 43)).toMatchObject({ minute: 0, hour: 0, week: null });
});

test('exports just the visible account prefix with exact AUD fees, UTC and zero credit', async () => {
  const data = await evidence();
  const day = data.windows[0]!;
  const open = snapshot(day, 'primary', 4);
  const partial = JSON.parse(report(open, data));
  expect(partial).toMatchObject({
    source: 'synthetic', account: 'primary', version: 'Momentum v1', window: 'continuation',
    cash_aud: '40.98108919', fees_aud: '0.01801081000', realised_aud: '0.00000000',
    equity_aud: '49.95711018', conservative_inventory_aud: '8.97602099',
    complete: false, qualification_credit: false, provisional_only: true, max_drawdown_pct: null,
    offsets_ms: day.times.slice(0, 5), post_event_equity_aud: open.book.points.slice(0, 5),
  });
  expect(partial.fills).toEqual(open.book.fills.slice(0, 1));
  expect(partial.decisions).toEqual(open.book.decisions.slice(0, 1));
  const rows = csv(open).trim().split('\r\n');
  expect(rows).toHaveLength(2);
  expect(rows[1]!.split(',')).toEqual([
    'synthetic', 'continuation', 'primary', 'Momentum v1', 'probe-1800972001500',
    new Date(day.start + 2000).toISOString(), 'BTCUSDT', 'buy', '0.060', '100.01',
    '0.01801081000', '-9.01891081', '40.98108919', '0.00000000', open.book.journal,
  ]);
  const final = JSON.parse(report(snapshot(day, 'primary', 43), data));
  expect(final).toMatchObject({ complete: true, qualification_credit: false,
    fees_aud: '0.07238596440', max_drawdown_pct: '0.087463018828' });
});

test('avoids floating point rounding errors and rejects unrepresentable amounts', () => {
  expect(money(units('1.005'), 2, true)).toBe('+$1.01');
  expect(money(units('-1.005'), 2)).toBe('-$1.01');
  expect(money(-1, 2)).toBe('$0.00');
  expect(decimal(1, 11)).toBe('0.00000000001');
  expect(stamp(86_399_999)).toBe('23:59:59.999');
  for (const bad of ['1e2', '+2', '1.000000000001', '99999', 'NaN', '']) expect(() => units(bad)).toThrow();
  for (const bad of [-1, 12, 2.5]) expect(() => decimal(1, bad)).toThrow();
  expect(() => decimal(Number.MAX_SAFE_INTEGER + 1)).toThrow();
});
