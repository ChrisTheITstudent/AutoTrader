import { check, freeze } from './bundle';

type Amount = string | null;
type Policy = 'Fixed 2s' | 'Adaptive target' | 'Trailing' | 'Reversal' | 'Net edge' | 'Hybrid' | 'Frozen model' | 'Hold';
export type Point = { at: number; net: Amount };
export type Review = {
  at: number; mark: Amount; move: Amount; peak: Amount; floor: Amount; target: Amount; extra: Amount;
  prob: Amount; action: 'Hold' | 'Sell' | 'Wait'; reason: string;
};
export type Run = {
  policy: Policy; request: number | null; fill: number | null; status: 'Sold' | 'Held' | 'Unfilled';
  net: Amount; realised: Amount; fees: string; peak: Amount; capture: Amount; reviews: Review[];
};
export type Scenario = {
  name: string; symbol: string; entry: number; quantity: string; basis: string;
  points: Point[]; runs: Run[];
};
export type Profile = {
  name: string; latency: number; feeBps: number;
  ml: {
    train: number; test: number; worse: number; unpaired: number;
    prior: string; brier: string; baseline: string; neutral: string;
  };
  summary: {
    policy: Policy; cases: number; sold: number; wins: number; mean: string;
    delta: string; fees: string; drawdown: string; worst: string; ahead: number; behind: number;
  }[];
  scenarios: Scenario[];
};
export type Study = { source: string; version: number; initial: string; credit: number; profiles: Profile[] };

const pin = '32bfaba1cc744caaed05e47d54548bf3dfcda77d213a68c3d5c0311394c781b1';

// Only the reviewed local study. Never parse an uploaded file or obtain live inputs.
export async function exitStudy(text?: string): Promise<Study> {
  const source = text ?? (await import('./exits.json?raw')).default;
  await check(source, pin);
  const data: Study = JSON.parse(source);
  if (data.source !== 'synthetic' || data.version !== 1 || data.initial !== '50.00' || data.credit !== 0)
    throw Error('Unexpected exit study');
  freeze(data);
  return data;
}
