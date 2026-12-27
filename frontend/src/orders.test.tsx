import { renderToStaticMarkup as render } from 'react-dom/server';
import { expect, test } from 'vitest';
import OrderPanel, { OrderLab, OrderRecord } from './OrderPanel';
import raw from './orders.json?raw';
import { orders, paths, type OrderCase, type OrderData } from './orders';
import { units } from './replay';

function selected(data: OrderData, item: OrderCase) {
  const cases = [item, ...data.cases.filter(c => c !== item)];
  return render(<OrderLab data={{...data, cases}}/>);
}

test('orders wait for verified local bytes, reject changes and freeze nested records', async () => {
  const loading = render(<OrderPanel/>);
  expect(loading).toContain('role="status"');
  expect(loading).not.toMatch(/\$|Six-second|<select|<input/);
  const data = await orders(raw.replace(/\r?\n/g, '\r\n'));
  expect(data).toMatchObject({source:'synthetic',initial:'50.00',credit:0,version:1});
  expect(() => data.cases.reverse()).toThrow();
  expect(() => data.cases[0]!.points[8]!.kind = 'filled').toThrow();
  expect(() => data.cases[0]!.windows.pop()).toThrow();
  for (const [from, to] of [
    ['synthetic','live'], ['"credit":0','"credit":1'], ['50.00','500.00'],
    ['"kind":"close"','"kind":"mark"'], ['"kind":"unresolved"','"kind":"cancelled"'],
    [data.cases[0]!.receipt,'different'],
  ] as const) {
    await expect(orders(raw.replace(from,to))).rejects.toThrow('Unexpected evidence');
  }
  await expect(orders(raw.slice(1))).rejects.toThrow('Unexpected evidence');
});

test('all 32 independent accounts start at the close, before the same-time update', async () => {
  const data = await orders();
  expect(new Set(data.cases.map(c => c.id)).size).toBe(32);
  expect(new Set(data.cases.map(c => c.receipt)).size).toBe(32);
  expect(new Set(data.cases.map(c => [c.asset,c.stress,c.path].join('/'))).size).toBe(32);
  for (const item of data.cases) {
    const html = selected(data,item);
    expect(html.match(/<select /g)).toHaveLength(3);
    expect(html.match(/<option /g)).toHaveLength(12);
    expect(html).toContain('value="' + item.asset + '" selected=""');
    expect(html).toContain('value="' + item.path + '" selected=""');
    expect(html).toContain('value="' + (item.stress ? 'higher' : 'baseline') + '" selected=""');
    expect(html.match(/aria-label="Order example result"/g)).toHaveLength(1);
    expect(html.match(/aria-label="Inspect order record"/g)).toHaveLength(1);
    expect(html).toContain('type="range"');
    expect(html).toContain('value="9"');
    expect(html).toContain('9 · Midnight close');
    expect(html).toContain('10 · First update');
    expect(html).toContain('00:00:00.000 AEST');
    expect(html).toContain('Zero qualification credit');
    expect(html).toContain('AUD 50.00 per independent account');
    expect(html).toContain('Six seconds cannot establish a daily return');
    expect(html).not.toMatch(/<form|type="submit"|NaN|undefined|Infinity/);
    const [reservation, close, first] = item.points.slice(7,10);
    expect(reservation!.kind).toBe('reserved');
    expect(close!.kind).toBe('close');
    expect(close!.at).toBe(first!.at);
    expect(close!.remaining).toBe(reservation!.requested);
    expect(close!.reserved).toBe(reservation!.reserved);
    expect(close!.held).toBe(reservation!.held);
    expect(close!.cash).toBe(reservation!.cash);
    expect(html).toContain(close!.side === 'sell'
      ? 'Reserved for sale</dt><dd>' + close!.remaining + ' ' + item.asset
      : 'Reserved cash</dt><dd>$' + close!.reserved);
  }
});

test('all 384 snapshots reconcile cash, holdings, reservations and order quantities', async () => {
  let count = 0;
  for (const item of (await orders()).cases) {
    for (const [i, point] of item.points.entries()) {
      count++;
      expect(point.seq).toBe(i + 1);
      expect(units(point.cash) - units(point.reserved)).toBe(units(point.available));
      expect(units(point.requested)).toBe(units(point.filled) + units(point.cancelled) + units(point.remaining));
      if (point.side === 'sell') expect(units(point.remaining)).toBeLessThanOrEqual(units(point.held));
      const html = render(<OrderRecord item={item} point={point}/>);
      expect(html).toContain('Cash</dt><dd>$' + point.cash);
      expect(html).toContain('Available cash</dt><dd>$' + point.available);
      expect(html).toContain('Held</dt><dd>' + point.held + ' ' + item.asset);
      if (point.order) {
        expect(html).toContain('Filled</dt><dd>' + point.filled + ' ' + item.asset);
        expect(html).toContain('Cancelled</dt><dd>' + point.cancelled + ' ' + item.asset);
      } else {
        expect(html).toContain('No order yet');
      }
    }
  }
  expect(count).toBe(384);
});

test('confirmed outcomes reconcile both windows, including partial and cancelled purchases', async () => {
  const data = await orders();
  const complete = data.cases.filter(item => item.complete);
  expect(complete).toHaveLength(16);
  for (const item of complete) {
    const html = selected(data,item);
    const result = item.points[item.stress ? 10 : 9]!;
    const last = item.points.at(-1)!;
    if (item.stress) expect(item.points[9]!.kind).toBe('pending');
    expect(result.kind).toBe(item.path === 'partial' ? 'partial' : item.path === 'cancel' ? 'cancelled' : 'filled');
    expect(units(last.remaining)).toBe(0);
    expect(last.cancelled).toBe(item.path === 'partial' ? '0.001' : item.path === 'cancel' ? '0.060' : '0.000');
    expect(html).toContain('Confirmed cancellation</dt><dd>' + last.cancelled + ' ' + item.asset);
    expect(html).toContain('Confirmed fill</dt><dd>' + last.filled + ' ' + item.asset);
    expect(html).toContain('Verified');
    expect(html).toContain('4 s before midnight');
    expect(html).toContain('2 s from midnight');
    expect(html).not.toContain('Withheld');
    expect(item.windows.reduce((sum,w) => sum + units(w.net_aud), 0)).toBe(units(item.net!));
    expect(units(last.equity!) - units(data.initial)).toBe(units(item.net!));
    expect(units(item.realised)).toBe(item.path === 'sale' ? units(item.net!) : 0);
    expect(units(item.fees)).toBe(units(last.fees));
  }
});

test('unknown and stopped orders retain outstanding quantities without a return or cancellation', async () => {
  const data = await orders();
  const withheld = data.cases.filter(item => !item.complete);
  expect(withheld).toHaveLength(16);
  for (const item of withheld) {
    expect(item.net).toBeNull();
    expect(item.windows).toEqual([]);
    const html = selected(data,item);
    expect(html).toContain('Withheld');
    expect(html).toContain('<strong>' + paths[item.reason!] + '</strong>');
    expect(html).toContain('Unavailable');
    expect(html).not.toContain('4 s before midnight');
    const last = item.points.at(-1)!;
    expect(last).toMatchObject({kind:'unresolved',filled:'0.000',cancelled:'0.000',remaining:'0.060'});
    expect(html).toContain('Unresolved</dt><dd class="down">0.060 ' + item.asset);
    if (item.reason === 'unknown') {
      expect(last.equity).toBeNull();
      expect(html).toContain('No fill or cancellation was confirmed');
      expect(render(<OrderRecord point={last} item={item}/>)).toContain('last recorded amounts');
    }
  }
});
