import { check, freeze } from './bundle';

export type Comparison = {
  better: number; worse: number; same: number; changed_requests: number; mean_delta_aud: string;
};

export type Summary = {
  group: 'original' | 'delayed' | 'timing' | 'paired';
  rule: 'Trailing' | 'Volatility' | 'Confirmation' | 'Reversal' | 'Combined';
  step_ms: 2000 | 1000 | 500;
  paths: number; sold: number; mean_aud: string; worst_aud: string; max_drawdown_pct: string;
  vs_control: Comparison; vs_cadence: Comparison;
};

export type Profile = {name: 'Baseline' | 'Stress'; summary: Summary[]};
export type AdaptiveData = {
  source: 'synthetic'; initial_aud: '50.00'; activated: false; credit: 0; profiles: Profile[];
};

const pin = 'daae9fe27c4cd40b8f2faa99b7d5915d05d3fcf6cde404e12c3eff99ece2b90d';

export async function adaptive(text?: string): Promise<AdaptiveData> {
  const raw = text ?? (await import('./adaptive.json?raw')).default;
  await check(raw, pin);
  const data: AdaptiveData = JSON.parse(raw);
  if (data.source !== 'synthetic' || data.initial_aud !== '50.00' || data.activated !== false
    || data.credit !== 0 || data.profiles.length !== 2 || data.profiles.some(p => p.summary.length !== 60))
    throw Error('Unexpected adaptive evidence');
  freeze(data);
  return data;
}
