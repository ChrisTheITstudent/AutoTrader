import raw from './ledger.json?raw';
import studyRaw from './study.json?raw';
import { study } from './research';
import type { Account } from './layout';
import type ledger from './ledger.json';

export type Evidence = typeof ledger;
export type Day = Evidence['windows'][number];
export type Book = Day['accounts'][number];
export type Fill = Book['fills'][number];
export type LedgerId = Exclude<Account, 'learning'>;

export const titles: Record<Account, string> = {
  primary: 'Primary', challenger: 'Challenger', stress: 'Stress',
  btc: 'BTC hold', eth: 'ETH hold', cash: 'Cash', learning: 'Learning',
};
export const rules: Record<Account, string> = {
  primary: 'Momentum v1', challenger: 'Mean reversion v1', stress: 'Momentum v1 · higher costs',
  btc: 'Passive BTC v1', eth: 'Passive ETH v1', cash: 'Cash benchmark v1', learning: 'M9 study v1',
};

const ledgerPin = 'cb116fdd8d130db6c895111c91faf70969ea1d0aa488238aee66f50af7fe8018';
const studyPin = '76e2b13ae4ad74a30e33b7471d4242e0685480775514dbedf357b669b9cc8e54';

async function check(bytes: string, pin: string) {
  const input = new TextEncoder().encode(bytes.replaceAll('\r\n', '\n'));
  const digest = await crypto.subtle.digest('SHA-256', input);
  if (Array.from(new Uint8Array(digest), n => n.toString(16).padStart(2, '0')).join('') !== pin)
    throw Error('Unexpected evidence');
}

function freeze(value: unknown): void {
  if (!value || typeof value !== 'object') return;
  Object.values(value).forEach(freeze);
  Object.freeze(value);
}

// Trust only the reviewed local bundle. No browser-imported account or progress records.
export async function evidence(accountsText = raw, researchText = studyRaw): Promise<Evidence> {
  await Promise.all([check(accountsText, ledgerPin), check(researchText, studyPin)]);
  const data: Evidence = JSON.parse(accountsText);
  if (data.source !== 'synthetic' || data.initial !== '50.00' ||
      JSON.stringify(JSON.parse(researchText)) !== JSON.stringify(study)) throw Error('Wrong study');
  freeze(data);
  return data;
}

// Exact within this bounded synthetic ledger, including 11 fractional places for fees.
const scale = 100_000_000_000;
export const start = 50 * scale;
export function units(value: string): number {
  if (!/^-?\d{1,5}(?:\.\d{1,11})?$/.test(value)) throw Error('Invalid AUD amount');
  const [whole, fraction = ''] = value.replace('-', '').split('.');
  const n = Number(whole) * scale + Number(fraction.padEnd(11, '0'));
  if (!Number.isSafeInteger(n)) throw Error('Amount outside ledger');
  return value.startsWith('-') ? -n : n;
}

export function decimal(n: number, places = 8) {
  if (!Number.isSafeInteger(n) || !Number.isInteger(places) || places < 0 || places > 11)
    throw Error('Invalid precision');
  const divisor = 10n ** BigInt(11 - places);
  const rounded = (BigInt(Math.abs(n)) + divisor / 2n) / divisor;
  const digits = String(rounded).padStart(places + 1, '0');
  return (n < 0 && rounded ? '-' : '') +
    (places ? digits.slice(0, -places) + '.' + digits.slice(-places) : digits);
}

export function money(n: number, places = 4, signed = false) {
  const value = decimal(n, places);
  return value.startsWith('-') ? '-$' + value.slice(1)
    : (signed && n > 0 && Number(value) ? '+$' : '$') + value;
}

export function stamp(offset: number) {
  return new Date(offset).toISOString().slice(11, 23);
}

function balance(fills: Fill[]) {
  const last = fills.at(-1);
  return { cash: last ? units(last.cash) : start, realised: last ? units(last.realised) : 0,
    fees: last ? units(last.fees) : 0, holding: last?.side === 'buy' ? last : null };
}

export function snapshot(day: Day, id: LedgerId, index: number) {
  const book = day.accounts.find(a => a.id === id);
  const elapsed = day.times[index];
  if (!book || elapsed === undefined || !Number.isInteger(index)) throw Error('Unknown snapshot');
  const fills = book.fills.filter(f => f.i <= index);
  const posted = balance(fills);
  const equity = units(book.points[index]!);
  function trailing(ms: number) {
    if (elapsed! < ms) return null;
    const before = fills.filter(f => day.times[f.i]! <= elapsed! - ms);
    return posted.realised - balance(before).realised;
  }
  return { ...posted, id, day, book, index, fills, equity, elapsed, net: equity - start,
    inventory: equity - posted.cash, openChange: equity - start - posted.realised,
    decisions: book.decisions.filter(d => d.i <= index),
    closed: fills.filter(f => f.side === 'sell').length,
    minute: trailing(60_000), hour: trailing(3_600_000), week: trailing(604_800_000),
    complete: index === day.times.length - 1,
  };
}
export type Snapshot = ReturnType<typeof snapshot>;

export function entries(s: Snapshot) {
  return s.fills.map((fill, i) => {
    const prev = balance(s.fills.slice(0, i));
    return { ...fill, at: stamp(s.day.times[fill.i]!), fee: units(fill.fees) - prev.fees,
      change: units(fill.realised) - prev.realised, flow: units(fill.cash) - prev.cash };
  });
}

// Only pinned, machine-generated fields. Monetary data stay in decimal form on export.
export function csv(s: Snapshot) {
  const header = 'source,window,account,version,order,utc,asset,side,units,price_usdt,fee_aud,cash_change_aud,cash_aud,realised_change_aud,journal';
  const rows = entries(s).map(f => [
    'synthetic', s.day.id, s.id, rules[s.id], f.order,
    new Date(s.day.start + s.day.times[f.i]!).toISOString(), f.symbol, f.side, f.quantity,
    f.price, decimal(f.fee, 11), decimal(f.flow), f.cash, decimal(f.change), s.book.journal,
  ].join(','));
  return [header, ...rows, ''].join('\r\n');
}

export function report(s: Snapshot, source: Evidence) {
  return JSON.stringify({
    source: source.source, report: source.sha256, account: s.id, version: rules[s.id],
    window: s.day.id, journal: s.book.journal, complete: s.complete, start_ms: s.day.start,
    end_ms: s.day.start + s.elapsed, initial_aud: source.initial, equity_aud: decimal(s.equity),
    cash_aud: decimal(s.cash), conservative_inventory_aud: decimal(s.inventory),
    realised_aud: decimal(s.realised), fees_aud: decimal(s.fees, 11),
    max_drawdown_pct: s.complete ? s.book.drawdown : null,
    provisional_only: true, qualification_credit: false, fills: s.fills, decisions: s.decisions,
    post_event_equity_aud: s.book.points.slice(0, s.index + 1),
    offsets_ms: s.day.times.slice(0, s.index + 1),
  }, null, 2);
}
