import { check, freeze } from './bundle';

type Estimate = string | null;
export type Episode = {
  id: number; condition: string; symbol: 'BTC' | 'ETH' | null; seconds: 2 | 4 | 6 | null;
  status: 'Sold' | 'Unfilled' | 'Held' | 'Skipped' | 'Cash';
  predicted: Estimate; gain: Estimate; loss: Estimate; probability: Estimate; actual: Estimate;
  net: string; fees: string; reason: string;
  driver: string | null; impact: Estimate; alternative: Estimate;
};

export type Account = {
  name: string; description: string; mean: string; worst: string; fixed: string;
  drawdown: string; fees: string; sold: number; open: number; wins: number;
  omitMin: string; omitMax: string;
  mae: Estimate; brier: Estimate; reference: Estimate; gainError: Estimate; lossError: Estimate;
  blocks: {name: string; mean: string; mae: Estimate; alert: boolean}[];
  cases: Episode[];
};
export type Profile = {
  name: string; feeBps: number; latency: number; matched: number; unmatched: number; accounts: Account[];
};
export type Study = {
  source: string; version: number; initial: string; credit: number;
  train: number; calibration: number; profiles: Profile[];
};

const pin = '58d777fc9e80f19f186f0dbaa53da623c25b5b834ff53de90ad98c9cccf05632';

// Keep the experiment out of the startup bundle. Only the reviewed bytes are parsed.
export async function mlStudy(text?: string): Promise<Study> {
  const source = text ?? (await import('./ml.json?raw')).default;
  await check(source,pin);
  const data: Study = JSON.parse(source);
  if (data.source !== 'synthetic' || data.version !== 1 || data.initial !== '50.00' || data.credit !== 0)
    throw Error('Unexpected ML study');
  freeze(data);
  return data;
}
