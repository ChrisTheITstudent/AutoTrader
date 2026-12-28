import { check, freeze } from './bundle';

export const paths = {
  purchase: 'Purchase', sale: 'Sale', partial: 'Partial fill', cancel: 'Cancellation',
  unknown: 'Unknown order', emergency: 'Emergency stop', drawdown: 'Drawdown stop',
  suspension: 'Daily suspension',
};

export type OrderPoint = {
  seq: number; at: number;
  kind: 'reserved' | 'pending' | 'close' | 'filled' | 'partial' | 'cancelled' | 'unresolved' | 'mark';
  order: string | null; side: 'buy' | 'sell' | null;
  requested: string; remaining: string; filled: string; cancelled: string;
  reserved: string; cash: string; available: string; held: string;
  equity: string | null; fees: string; realised: string;
};

export type OrderCase = {
  id: string; asset: 'BTC' | 'ETH'; path: keyof typeof paths; stress: boolean; receipt: string;
  complete: boolean; reason: 'unknown' | 'emergency' | 'drawdown' | 'suspension' | null;
  net: string | null; realised: string; fees: string; points: OrderPoint[];
  windows: {label: 'before' | 'after'; net_aud: string}[];
};

export type OrderData = {
  version: 1; source: 'synthetic'; initial: '50.00'; credit: 0; cases: OrderCase[];
};

const pin = '38e4300e60ac5085a3d7ca013bf6e6f5beac2983417516d205cb45957f4785f4';

export async function orders(text?: string): Promise<OrderData> {
  const raw = text ?? (await import('./orders.json?raw')).default;
  await check(raw, pin);
  const data: OrderData = JSON.parse(raw);
  if (data.source !== 'synthetic' || data.version !== 1 || data.initial !== '50.00'
    || data.credit !== 0 || data.cases.length !== 32) throw Error('Unexpected order evidence');
  freeze(data);
  return data;
}

// Keep the original decimal places, including fractions of a cent in fees.
export function aud(value: string | null) {
  if (value === null) return 'Unavailable';
  if (Number(value) === 0) return '$0.00';
  return value.startsWith('-') ? '-$' + value.slice(1) : '$' + value;
}

// Simulated Brisbane time is UTC+10 regardless of the computer clock.
export function brisbane(at: number) {
  return new Date(at + 36_000_000).toISOString().slice(11,23);
}
