import { renderToStaticMarkup as render } from 'react-dom/server';
import { expect, test } from 'vitest';
import raw from './continuation.json?raw';
import { continuation, examples } from './continuation';
import { ContinuationPanel, IntervalChart, IntervalLab } from './ContinuationPanel';
import { lateReplies } from './late';
import { aud, brisbane, orders } from './orders';
import { units } from './replay';

async function orderCases() {
  return (await orders()).cases.filter(c => c.path === 'unknown');
}

test('a continued interval starts closed and requires both original and linked receipts', async () => {
  const original = await orderCases();
  const replies = await lateReplies(original[0]!);
  const other = await lateReplies(original[1]!);
  const html = render(<ContinuationPanel replies={replies}/>);
  expect(html).toContain('<summary>Next interval</summary></details>');
  expect(html).not.toMatch(/<input|<button|<select/);
  const [a, b] = [replies[0]!, replies[1]!];
  for (const wrong of [
    [b, a], [a, a], [a], [a, other[1]!],
    [{...a, receipt: b.receipt}, b],
    [{...a, asset: 'OTHER'}, b],
    [{...a, stress: !a.stress}, b],
    [{...a, cash_aud: '50.00'}, b],
    [{...a, fees_aud: '0'}, b],
    [{...a, confirmed_ms: a.confirmed_ms + 500}, b],
    [a, {...b, quantity: '0.060'}],
  ]) await expect(continuation(wrong, raw)).rejects.toThrow();
});

test('altered continuation data cannot supply a value or change credit', async () => {
  const replies = await lateReplies((await orderCases())[0]!);
  for (const changed of [raw.slice(1), raw.replace('synthetic', 'live'),
    raw.replace('50.00', '500.00'), raw.replace('"credit":0', '"credit":1'),
    raw.replace('"gap":true', '"gap":false'), raw.replace(replies[0]!.parent, 'different'),
    raw.replace(replies[1]!.receipt, replies[0]!.receipt)]) {
    expect(changed).not.toBe(raw);
    await expect(continuation(replies, changed)).rejects.toThrow('Unexpected evidence');
  }
});

test('the next interval preserves cash, fees and holdings without repairing any earlier gap', async () => {
  const receipts = new Set<string>();
  for (const item of await orderCases()) {
    const replies = await lateReplies(item);
    const cases = await continuation(replies, raw.replace(/\r?\n/g, '\r\n'));
    const lab = render(<IntervalLab cases={cases}/>);
    expect(lab).toContain('The original result stays unavailable');
    for (const label of ['Settlement outcome', 'Continuation example'])
      expect(lab).toContain('<select aria-label="' + label + '">');
    for (const path of Object.keys(examples))
      expect(lab).toContain(`value="${path}"`);
    expect(() => cases[0]!.points.pop()).toThrow();
    for (const row of cases) {
      receipts.add(row.receipt);
      const reply = replies.find(r => r.status === row.outcome)!;
      expect(row).toMatchObject({asset: reply.asset, stress: reply.stress,
        parent: item.receipt, late: reply.receipt, gap: true});
      expect(units(row.cash) + units(reply.basis_aud)).toBe(units('50'));
      expect(units(row.fees)).toBe(units(reply.fees_aud));
      expect(units(row.quantity)).toBe(units(reply.quantity));
      const first = row.points[0]!, last = row.points.at(-1)!;
      const html = render(<IntervalChart row={row}/>);
      expect(html).toContain('aria-label="Inspect continuation record"');
      expect(html).toContain('No new orders or qualification credit');
      expect(html).toContain('Next interval change</dt><dd>' + aud(row.net));
      expect(html).not.toMatch(/NaN|undefined|<form/);
      expect(html.match(/<button /g)?.length).toBe(row.points.length);
      let peak = units('50');
      row.points.forEach((point, i) => {
        expect(point.at).toBe(reply.confirmed_ms + 500 * (i + 1));
        expect(point.seq).toBe(i + 1);
        if (point.equity !== null) peak = Math.max(peak, units(point.equity));
        expect(units(point.peak)).toBe(peak);
        expect(html).toContain(`Record ${point.seq}, ${brisbane(point.at)} AEST`);
        expect(html).toContain(`equity ${aud(point.equity)}, peak ${aud(point.peak)} AUD`);
      });
      if (row.path === 'ordinary') {
        expect(units(row.net!)).toBe(units(last.equity!) - units(first.equity!));
      } else {
        expect(row.net).toBeNull();
        expect(html).toContain('Its return is withheld');
      }
      if (row.path === 'gap' || row.path === 'emergency') {
        expect(last.equity).toBeNull();
        expect(html).toContain('A cross marks a missing valuation.');
        expect(html).toContain(row.path === 'gap' ? 'Missing evidence' : 'Emergency stop');
      }
    }
    expect(item).toMatchObject({reason: 'unknown', complete: false, net: null, windows: []});
  }
  expect(receipts.size).toBe(32);
});
