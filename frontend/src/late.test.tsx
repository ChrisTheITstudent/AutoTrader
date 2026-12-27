import { renderToStaticMarkup as render } from 'react-dom/server';
import { expect, test } from 'vitest';
import { lateReplies } from './late';
import raw from './late.json?raw';
import { LateComparison, LaterEvidence } from './OrderPanel';
import { orders } from './orders';
import { units } from './replay';

test('only the four unresolved purchases at record ten offer a closed comparison', async () => {
  let comparisons = 0;
  for (const item of (await orders()).cases) {
    for (const point of item.points) {
      const html = render(<LaterEvidence item={item} point={point}/>);
      if (item.path === 'unknown' && point.seq === 10) {
        expect(html).toBe('<details class="late-replies"><summary>Later evidence</summary></details>');
        comparisons++;
      } else expect(html).toBe('');
    }
    if (item.path !== 'unknown') await expect(lateReplies(item)).rejects.toThrow('Unmatched late replies');
  }
  expect(comparisons).toBe(4);
});

test('each reply matches its original reservation without changing the withheld account', async () => {
  const data = await orders();
  for (const item of data.cases.filter(c => c.path === 'unknown')) {
    const original = item.points.at(-1)!;
    const replies = await lateReplies(item, raw.replace(/\r?\n/g, '\r\n'));
    expect(() => replies[0]!.cash_aud = '50.00').toThrow();
    expect(replies.map(r => r.status)).toEqual(['filled', 'cancelled']);
    const html = render(<LateComparison replies={replies}/>);
    expect(html).toContain('If filled');
    expect(html).toContain('If cancelled');
    expect(html).toContain('Never add their balances');
    expect(html).toContain('Equity and return are unavailable');
    expect(html).toContain(item.stress ? '00:00:00.500' : '00:00:00.000');
    expect(html).toContain('00:00:02.500');
    expect(html).toContain('00:00:03.000');
    expect(html).not.toMatch(/<button|<form|<input|NaN|undefined/);
    for (const r of replies) {
      expect(r).toMatchObject({
        parent: item.receipt, asset: item.asset + 'USDT', stress: item.stress,
        original_reserved_aud: original.reserved, original: 'unresolved',
        effective_ms: original.at + (item.stress ? 500 : 0),
        received_ms: original.at + 2500, confirmed_ms: original.at + 3000,
        net_aud: null, equity_aud: null, windows: [], qualified: false, blocked: true,
        credited_learning_days: 0, credited_paper_days: 0, credited_trades: 0,
      });
      const filled = r.status === 'filled';
      expect(units(r.quantity)).toBe(filled ? units(original.remaining) : 0);
      expect(units(original.cash) - units(r.cash_aud)).toBe(filled ? units('9') + units(r.fees_aud) : 0);
      expect(html).toContain('Cash</dt><dd>$' + r.cash_aud);
      expect(html).toContain('Held</dt><dd>' + r.quantity + ' ' + item.asset);
      expect(html).toContain('Fees</dt><dd>$' + (filled ? r.fees_aud : '0.00'));
    }
    expect(item).toMatchObject({reason: 'unknown', complete: false, net: null, windows: []});
    expect(original).toMatchObject({kind: 'unresolved', equity: null, cash: '50.00'});
  }
});

test('a changed reply file or a different order cannot supply a comparison', async () => {
  const cases = (await orders()).cases.filter(c => c.path === 'unknown');
  const item = cases[0]!;
  for (const changed of [raw.slice(1), raw.replace(item.receipt, cases[1]!.receipt),
    raw.replace('synthetic', 'live'), raw.replace('50.00', '500.00'), raw.replace('"credit":0', '"credit":1'),
    raw.replace('"blocked":true', '"blocked":false'), raw.replace('"filled"', '"cancelled"')]) {
    expect(changed).not.toBe(raw);
    await expect(lateReplies(item, changed)).rejects.toThrow('Unexpected evidence');
  }
  for (const changed of [{...item, receipt: 'different'}, {...item, stress: !item.stress},
    {...item, receipt: cases[1]!.receipt}, {...item, points: item.points.slice(0, 9)},
    {...item, asset: item.asset === 'BTC' ? 'ETH' as const : 'BTC' as const}]) {
    await expect(lateReplies(changed)).rejects.toThrow('Unmatched late replies');
  }
});
