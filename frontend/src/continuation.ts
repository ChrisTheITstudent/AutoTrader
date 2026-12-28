import { check, freeze } from './bundle';
import type { Reply } from './late';
import { units } from './replay';

export const examples = {
  ordinary: 'Ordinary', gap: 'Missing evidence', emergency: 'Emergency stop',
  suspension: 'Daily suspension', drawdown: 'Drawdown stop',
};

export type IntervalPoint = {
  seq: number; at: number; equity: string | null; peak: string;
  status: 'marked' | 'gap' | 'emergency' | 'suspended' | 'drawdown';
};

export type Interval = {
  asset: string; stress: boolean; parent: string; late: string; receipt: string;
  outcome: Reply['status']; path: keyof typeof examples;
  cash: string; quantity: string; fees: string; gap: true;
  net: string | null; points: IntervalPoint[];
};

type Evidence = { source: 'synthetic'; initial_aud: '50.00'; credit: 0; cases: Interval[] };
const pin = 'ec2c68e7c5100614e4d2e27eb50f7785192ae587b7cb6bc6d13885626e2b364a';

function matches(row: Interval, reply: Reply) {
  if (reply.source !== 'synthetic' || reply.original !== 'unresolved' || !reply.blocked
    || reply.qualified || reply.equity_aud !== null || reply.net_aud !== null
    || reply.credited_learning_days !== 0 || reply.credited_paper_days !== 0 || reply.credited_trades !== 0
    || row.parent !== reply.parent || row.late !== reply.receipt || row.asset !== reply.asset
    || row.stress !== reply.stress || row.gap !== true || row.outcome !== reply.status
    || units(row.cash) !== units(reply.cash_aud) || units(row.quantity) !== units(reply.quantity)
    || units(row.fees) !== units(reply.fees_aud)) return false;

  const {points, path, net} = row;
  const last = points.at(-1);
  if (!last || points.length !== (path === 'ordinary' ? 5 : 3) || points.some((p, i) =>
    p.seq !== i + 1 || p.at !== reply.confirmed_ms + 500 * (i + 1)
    || (p !== last && p.status !== 'marked')
    || ((p.status === 'gap' || p.status === 'emergency') !== (p.equity === null)))) return false;
  if (path === 'ordinary') {
    const first = points[0]!;
    return last.status === 'marked'
      && last.equity !== null && first.equity !== null && net !== null
      && units(net) === units(last.equity) - units(first.equity);
  }
  return net === null && last.status === (path === 'suspension' ? 'suspended' : path);
}

// Only join the immutable late answers already verified for this unresolved order.
export async function continuation(replies: Reply[], text?: string) {
  const raw = text ?? (await import('./continuation.json?raw')).default;
  await check(raw, pin);
  const data: Evidence = JSON.parse(raw);
  if (data.source !== 'synthetic' || data.initial_aud !== '50.00' || data.credit !== 0
    || data.cases.length !== 32 || new Set(data.cases.map(c => c.receipt)).size !== 32
    || replies.length !== 2 || replies[0]!.status !== 'filled' || replies[1]!.status !== 'cancelled'
    || replies[0]!.parent !== replies[1]!.parent) throw Error('Unexpected continuation evidence');
  const cases = data.cases.filter(c => c.parent === replies[0]!.parent);
  for (const reply of replies) {
    const rows = cases.filter(c => c.outcome === reply.status);
    const paths = reply.status === 'filled' ? Object.keys(examples) : ['ordinary', 'gap', 'emergency'];
    if (rows.length !== paths.length || !paths.every(path => rows.some(r => r.path === path))
      || !rows.every(r => matches(r, reply))) throw Error('Unmatched continuation');
  }
  freeze(cases);
  return cases;
}
