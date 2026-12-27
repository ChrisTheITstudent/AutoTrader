import { renderToStaticMarkup as render } from 'react-dom/server';
import { expect, test } from 'vitest';
import { MarketTable } from './MarketPanel';
import { Profit } from './ProfitPanel';
import { comparison, type Observation } from './markets';
import raw from './markets.json?raw';

function table(frame: Observation, selected: string) {
  return render(<MarketTable frame={frame} selected={selected} setSelected={() => {}}/>);
}

test('checks the local projection before parsing and freezes its rows', async () => {
  const copy = await comparison(raw.replace(/\r?\n/g, '\r\n'));
  expect(copy).toMatchObject({initial: '50.00', source: 'synthetic', orders: 0, credit: 0});
  expect(() => copy.frames[0]!.rows[0]!.reasons.push('Changed')).toThrow();
  for (const other of [raw.slice(1), raw.replace('50.00', '500.00'), raw.replace('synthetic', 'live'),
    raw.replace(/"credit":\s*0/, '"credit":1'), raw.replace('0.22633057', '0.123')]) {
    await expect(comparison(other)).rejects.toThrow('Unexpected evidence');
  }
});

test('the calculator stays the default and market data are hidden until verified', () => {
  const html = render(<Profit/>);
  expect(html).toMatch(/aria-pressed="true".*Calculator.*aria-pressed="false".*Compare markets/);
  expect(html).toContain('Net profit');
  expect(html).toContain('Checking the offline market comparison');
  expect(html).not.toContain('COIN/USDT');
});

test('each observation shows all seven choices and one current set of terms and reasons', async () => {
  const frames = (await comparison()).frames;
  expect(frames).toHaveLength(7);
  for (const frame of frames) {
    expect(frame.rows.map(r => r.id)).toEqual(
      ['coin-a','coin-b','us-share','au-share','fund','currency','metal']);
    for (const row of frame.rows) {
      const html = table(frame, row.id);
      expect(html.match(/<button /g)).toHaveLength(7);
      expect(html.match(/aria-pressed="true"/g)).toHaveLength(1);
      expect(html.match(/<article /g)).toHaveLength(1);
      const details = html.match(/<article .*?<\/article>/)![0];
      expect(details).toContain(row.label + ' details');
      expect(details).toContain(row.venue);
      expect(details).toContain(row.symbol);
      expect(details).toContain(row.minimum + ' ' + row.quote);
      row.reasons.forEach(reason => expect(details).toContain(reason));
      if (row.pricing) {
        expect(details).toContain(row.status === 'limited' ? 'Limit reached' : 'Priced only');
        expect(details).toContain(new Date(row.pricing.observedAt).toISOString());
        if (row.quote === 'AUD') {
          expect(details).toContain('Already AUD');
          expect(details).not.toContain('Conversion time');
        } else {
          expect(details).toContain('AUD per ' + row.quote);
          expect(details).toContain(new Date(row.pricing.fxAt!).toISOString());
        }
      } else {
        expect(details).toContain(row.status === 'closed' ? 'Session closed' : 'Data gap');
        expect(details).toContain('Prices and costs unavailable');
        expect(details).not.toMatch(/\$|Quote time|Conversion time|Fees included/);
      }
    }
  }
});

test('interruptions never substitute zero or the last price, and recovery uses fresh amounts', async () => {
  const [opening, outage, recovery, later, delayed] = (await comparison()).frames;
  const first = table(opening!, 'coin-a');
  expect(first).toContain('$8.99995696');
  expect(first).toContain('$0.04788799');
  expect(first).toContain('$0.22633057');
  const missing = table(outage!, 'coin-a');
  expect(missing.match(/Unavailable/g)).toHaveLength(7);
  expect(missing).toContain('Price missing');
  expect(missing).not.toMatch(/\$|market-bar/);
  const restored = table(recovery!, 'coin-a');
  expect(restored).not.toContain('$0.22633057');
  expect(restored).toContain('$0.23046757');
  expect(table(opening!, 'au-share')).toContain('Exceeds exposure cap');
  expect(table(later!, 'us-share')).toContain('$0.1854437');
  expect(table(delayed!, 'us-share')).toContain('USD/AUD rate not yet received');
});
