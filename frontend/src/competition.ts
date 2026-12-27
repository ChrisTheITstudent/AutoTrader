import { check, freeze } from './bundle';
import { units } from './replay';

type Amount = string | null;
export type Trial = {
  id: number; condition: string; reason: string; source: string;
  symbol: 'BTC' | 'ETH' | null; seconds: number | null;
  status: 'Cash' | 'Sold' | 'Held' | 'Unfilled' | 'Skipped';
  net: string; fees: string; drawdown: string; probability: Amount; predicted: Amount;
  alert: boolean; regime: string;
};

export type Contestant = {
  uid: string; name: string; description: string; rule: string;
  role: 'Primary' | 'Challenger' | 'Benchmark' | 'Selector';
  cases: Trial[];
};

export type CostProfile = {
  name: string; evidence: string; accounts: Contestant[];
};

export type Competition = {
  source: string; version: number; initial: string; credit: number; window: number;
  profiles: CostProfile[];
};

const pin = 'aab65f99f7c0668ae8f180d2351ee33be22095782ef8135832b2270a514c147e';

export async function competition(text?: string): Promise<Competition> {
  const raw = text ?? (await import('./competition.json?raw')).default;
  await check(raw,pin);
  const data: Competition = JSON.parse(raw);
  if (data.source !== 'synthetic' || data.version !== 1 || data.credit !== 0 || data.initial !== '50.00')
    throw Error('Unexpected competition');
  freeze(data);
  return data;
}

// Keep totals in exact ledger units for ranking and ties, then convert for display.
const scale = units('1');

function summary(a: Contestant, count: number) {
  const cases = a.cases.slice(0,count);
  if (cases.length !== count || cases.some((c,i)=>c.id!==i+1)) throw Error('Unmatched trials');
  let sold = 0, open = 0, gains = 0, losses = 0, wins = 0, total = 0, fees = 0, alerts = 0;
  const curve = cases.map((c,i)=>{
    const value = units(c.net);
    total += value;
    fees += units(c.fees);
    if (c.status==='Sold') {
      sold++;
      if (value>0) { wins++; gains+=value; }
      else losses-=value;
    }
    if (c.status==='Unfilled' || c.status==='Held') open++;
    if (c.alert) alerts++;
    return total/scale/(i+1);
  });
  return {
    ...a, cases, curve, total, sold, open, wins, alerts,
    current:cases[count-1]!, mean:curve[count-1]!, realised:(gains-losses)/scale,
    factor:losses>0 ? gains/losses : null, fees:fees/scale,
    drawdown:Math.max(...cases.map(c=>Number(c.drawdown))),
  };
}

export function standings(profile: CostProfile, count: number) {
  if (!Number.isInteger(count) || count<1) throw Error('Invalid replay length');
  const rows = profile.accounts.map(a=>summary(a,count)).sort((a,b)=>b.total-a.total);
  let rank = 1;
  return rows.map((row,i)=>{
    if (i>0 && rows[i-1]!.total!==row.total) rank=i+1;
    return {...row,rank};
  });
}
export type Standing = ReturnType<typeof standings>[number];

// Calibration describes the selected model's completed sales. An unfilled limit,
// skipped proposal or open mark cannot establish a win or a loss.
export function reliability(cases: Trial[]) {
  const labels = ['Below 50%', '50 to <80%', '80 to 100%'];
  const bands = labels.map(label=>({label,count:0,sum:0,wins:0}));
  for (const c of cases) {
    if (c.status!=='Sold' || c.probability===null) continue;
    const p = Number(c.probability);
    const band = bands[p<.5 ? 0 : p<.8 ? 1 : 2]!;
    band.count++;
    band.sum+=p;
    if (units(c.net)>0) band.wins++;
  }
  return bands.map(({label,count,sum,wins})=>({
    label,count,wins,estimate:count ? sum/count : null, observed:count ? wins/count : null,
  }));
}

function netError(cases: Trial[]) {
  let count=0, error=0;
  for (const c of cases) {
    if (c.status!=='Sold' || c.predicted===null) continue;
    count++;
    error+=Math.abs(units(c.net)-units(c.predicted));
  }
  return {length:cases.length,count,error,mae:count ? error/scale/count : null};
}

// Informational only. Compare adjacent episode windows, never reach further back
// to fill missing outcomes. Cross-multiply before rounding the displayed means.
export function deterioration(cases: Trial[], size: number) {
  const previous=netError(cases.slice(-2*size,-size));
  const latest=netError(cases.slice(-size));
  const eligible=previous.length===size && latest.length===size &&
    previous.count>=2 && latest.count>=2;
  const now=latest.error*previous.count, prior=previous.error*latest.count;
  const alert=eligible ?
    2*now>3*prior && now-prior>=units('0.01')*previous.count*latest.count : null;
  return {previous,latest,alert};
}
