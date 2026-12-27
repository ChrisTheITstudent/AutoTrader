import { check, freeze } from './bundle';
import raw from './markets.json?raw';
import type markets from './markets.json';

export type Comparison = typeof markets;
export type Observation = Comparison['frames'][number];
export type Instrument = Observation['rows'][number];

const pin = '15f1196a517706bbaf2d154d49c9d55bae9e31765733b83bad48d1507c0cba1b';

// Only the reviewed offline projection is accepted. No uploads, accounts or live inputs.
export async function comparison(text = raw): Promise<Comparison> {
  await check(text, pin);
  const data: Comparison = JSON.parse(text);
  if (data.source !== 'synthetic' || data.version !== 1 || data.initial !== '50.00' ||
      data.orders !== 0 || data.credit !== 0) throw Error('Wrong comparison');
  freeze(data);
  return data;
}
