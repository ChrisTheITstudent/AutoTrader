import { check, freeze } from './bundle';
import type { OrderCase } from './orders';

export type Reply = {
  receipt: string; basis_aud: string;
  asset: string; stress: boolean; parent: string; original_reserved_aud: string;
  source: 'synthetic'; original: 'unresolved'; status: 'filled' | 'cancelled';
  effective_ms: number; received_ms: number; confirmed_ms: number;
  cash_aud: string; quantity: string; fees_aud: string; blocked: true;
  net_aud: null; equity_aud: null; windows: []; qualified: false;
  credited_learning_days: 0; credited_paper_days: 0; credited_trades: 0;
};

type Evidence = {source: 'synthetic'; initial_aud: '50.00'; credit: 0; cases: Reply[]};
const pin = '26273d0dcae3d6a0cf550daf12fcb05f5945ba86559e1915874e947c5d1f0367';

export async function lateReplies(item: OrderCase, text?: string) {
  const raw = text ?? (await import('./late.json?raw')).default;
  await check(raw, pin);
  const data: Evidence = JSON.parse(raw);
  const original = item.points.at(-1)!;
  const pair = data.cases.filter(r => r.parent === item.receipt);
  if (data.source !== 'synthetic' || data.initial_aud !== '50.00' || data.credit !== 0
    || data.cases.length !== 8 || pair.length !== 2 || pair[0]!.status !== 'filled'
    || pair[1]!.status !== 'cancelled' || item.path !== 'unknown' || item.reason !== 'unknown'
    || item.complete || item.net !== null || original.seq !== 10 || original.kind !== 'unresolved'
    || pair.some(r => r.asset !== item.asset + 'USDT' || r.stress !== item.stress
      || r.original !== 'unresolved' || r.original_reserved_aud !== original.reserved
      || r.effective_ms !== original.at + (item.stress ? 500 : 0)
      || r.received_ms !== original.at + 2500 || r.confirmed_ms !== original.at + 3000
      || r.source !== 'synthetic' || !r.blocked || r.qualified || r.credited_learning_days !== 0
      || r.credited_paper_days !== 0 || r.credited_trades !== 0 || r.windows.length !== 0
      || r.equity_aud !== null || r.net_aud !== null)) throw Error('Unmatched late replies');
  freeze(pair);
  return pair;
}
