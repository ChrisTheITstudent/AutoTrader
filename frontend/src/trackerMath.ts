import { entries, money, start, units, type Snapshot } from './replay';

export type Metric = 'Equity' | 'Net P&L' | 'Drawdown';
export const percent = (ratio:number) => (100 * ratio).toFixed(3) + '%';
export const signed = (amount:number | null) => amount === null ? 'Unavailable' : money(amount, 4, true);

// A missing mark can hide a peak. Use only observed post-event marks across
// the prefix, including those before the displayed range. No interpolation.
export function observed(s:Snapshot, gaps:readonly number[]) {
  let peak = start;
  let worst = 0;
  return s.book.points.slice(0, s.index + 1).map((value, i) => {
    if (gaps.includes(i)) return null;
    const equity = units(value);
    peak = Math.max(peak, equity);
    const drawdown = (peak - equity) / peak;
    worst = Math.max(worst, drawdown);
    return { Equity: equity, 'Net P&L': equity - start, Drawdown: drawdown, worst };
  });
}

export function closedStats(s:Snapshot) {
  const sales = entries(s).filter(f => f.side === 'sell');
  const wins = sales.filter(f => f.change > 0);
  const losses = sales.filter(f => f.change < 0);
  const gains = wins.reduce((total, f) => total + f.change, 0);
  const lost = losses.reduce((total, f) => total - f.change, 0);
  return {
    wins: wins.length, losses: losses.length, flat: sales.length - wins.length - losses.length,
    rate: sales.length ? percent(wins.length / sales.length) : 'Unavailable',
    average: sales.length ? signed(Math.round((gains - lost) / sales.length)) : 'Unavailable',
    factor: lost ? (gains / lost).toFixed(3) : 'Unavailable',
  };
}

// M7's probe identifier encodes the request time. Only a posted fill
// establishes that link here. Never infer a request from a future fill.
export function posted(s:Snapshot) {
  return entries(s).map(f => {
    const request = s.day.times.indexOf(Number(f.order.slice('probe-'.length)) - s.day.start);
    if (request < 0 || request > f.i) throw Error('Unmatched M7 request');
    const reason = f.side === 'sell' ? 'Scheduled exit after 2 s'
      : s.id === 'btc' || s.id === 'eth' ? 'Passive benchmark purchase' : 'Positive entry estimate';
    return { ...f, request, reason };
  });
}
