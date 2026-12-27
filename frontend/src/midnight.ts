import { check, freeze } from './bundle';

export type MidnightPoint = {
  seq: number; at: number;
  kind: 'mark' | 'close' | 'fill' | 'partial' | 'refusal' | 'request' | 'pending';
  equity: string | null; peak: string; opening: string; held: string;
  cash: string; fees: string; stop: string | null; suspended: boolean;
};

export type MidnightDay = {
  opening: string; closing: string; net: string; returnPct: string;
};

export type MidnightCase = {
  id: string; asset: 'BTC' | 'ETH'; partial: boolean; stress: boolean;
  receipt: string; filled: string; cancelled: string; cash: string; fees: string;
  realised: string; complete: boolean; reasons: string[]; net: string | null;
  returnPct: string | null; drawdown: string | null; suspended: boolean;
  stop: string | null; days: MidnightDay[]; points: MidnightPoint[];
};

export type MidnightData = {
  source: 'synthetic'; version: 1; initial: '50.00'; credit: 0; cases: MidnightCase[];
};

const pin = '80b6523a22a4990152f289b2f702076c4a893ce8b7f2ac16a3e4c7c9b026b4ec';

export async function midnight(text?: string): Promise<MidnightData> {
  const raw = text ?? (await import('./midnight.json?raw')).default;
  await check(raw, pin);
  const data: MidnightData = JSON.parse(raw);
  if (data.source !== 'synthetic' || data.version !== 1 || data.initial !== '50.00'
    || data.credit !== 0 || data.cases.length !== 14) throw Error('Unexpected midnight evidence');
  freeze(data);
  return data;
}
