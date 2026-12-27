import { renderToStaticMarkup as render } from 'react-dom/server';
import { expect, test } from 'vitest';
import { aud } from './ExitChart';
import { MLChart, netBound } from './MLChart';
import { MLComparison } from './MLComparison';
import { MLDecision, MLLab } from './MLPanel';
import { Profit } from './ProfitPanel';
import { mlStudy } from './ml';
import raw from './ml.json?raw';

test('the fourth tool stays closed until requested and only reads the reviewed study', async () => {
  const initial=render(<Profit/>);
  expect(initial).toMatch(/aria-pressed="true".*Calculator.*Compare markets.*Exit lab.*aria-pressed="false".*ML lab/);
  expect(initial).not.toMatch(/Checking the offline ML study|Machine learning comparison/);
  const copy=await mlStudy(raw.replace(/\r?\n/g,'\r\n'));
  expect(copy).toMatchObject({version:1,source:'synthetic',initial:'50.00',credit:0,train:96,calibration:16});
  expect(()=>copy.profiles[0]!.accounts[0]!.cases.pop()).toThrow();
  for (const changed of [raw.slice(1),raw.replace('50.00','500.00'),raw.replace('synthetic','live'),
    raw.replace(/"credit":\s*0/,'"credit":1'),raw.replace('Ensemble','Altered')]) {
    await expect(mlStudy(changed)).rejects.toThrow('Unexpected evidence');
  }
});

test('ML lab defaults to the frozen baseline Ensemble and displays no execution controls', async () => {
  const data=await mlStudy();
  const html=render(<MLLab data={data}/>);
  expect(html).toContain('AUD 50.00 per episode');
  expect(html).toContain('Zero qualification credit');
  expect(html).toContain('Live trading and automatic learning off');
  expect(html).toContain('Account results · Baseline');
  expect(html).toContain('Forecast checks · Ensemble');
  expect(html).toContain('Learning from earlier errors');
  expect(html).not.toMatch(/<button|<input|<form|NaN|undefined/);
  expect(data.profiles.map(p=>p.name)).toEqual(['Baseline','Stress']);
  const names=data.profiles[0]!.accounts.map(a=>a.name);
  expect(new Set(names).size).toBe(16);
  for (const name of names) expect(html).toContain('>'+name+'</option>');
  for (const p of data.profiles) expect(p.accounts.map(a=>a.name)).toEqual(names);
});

test('all comparisons show the selected account and only recorded alerts for its four blocks', async () => {
  const {profiles,train,calibration}=await mlStudy();
  for (const profile of profiles) for (const selected of profile.accounts) {
    const html=render(<MLComparison profile={profile} selected={selected} train={train} calibration={calibration}/>);
    expect(html.match(/scope="row"/g)).toHaveLength(profile.accounts.length);
    expect(html).toContain('aria-current="true"><th scope="row">'+selected.name);
    expect(html).toContain('>'+aud(selected.fixed)+'</td>');
    expect(html).toContain('>'+aud(selected.worst)+'</td>');
    expect(selected.blocks).toHaveLength(4);
    for (const block of selected.blocks) {
      expect(html).toContain('>'+block.name+'</strong>');
      expect(html).toContain('MAE<b>'+aud(block.mae));
    }
    expect(html.match(/Error alert/g)??[]).toHaveLength(selected.blocks.filter(b=>b.alert).length);
    expect(html).not.toMatch(/NaN|Infinity|undefined/);
  }
});

test('every account plots 24 separate results with one common scale and no invented forecasts', async () => {
  const data=await mlStudy();
  const bound=netBound(data);
  expect(bound).toBeGreaterThan(0);
  for (const profile of data.profiles) for (const account of profile.accounts) {
    const episodes=account.cases;
    expect(episodes.map(e=>e.id)).toEqual(Array.from({length:24},(_,i)=>i+1));
    const html=render(<MLChart episodes={episodes} index={23} inspect={()=>{}} bound={bound}/>);
    expect(html).toContain('aria-valuenow="24"');
    expect(html.match(/class="ml-bar /g)).toHaveLength(24);
    expect(html.match(/class="ml-column selected"/g)).toHaveLength(1);
    expect(html.match(/class="estimate" style/g)??[]).toHaveLength(episodes.filter(e=>e.predicted!==null).length);
    expect(html.match(/class="skipped" style/g)??[]).toHaveLength(
      episodes.filter(e=>e.status==='Skipped' && e.actual!==null).length);
    expect(html).not.toMatch(/NaN|Infinity|undefined/);
    for (const e of episodes) for (const v of [e.predicted,e.actual,e.net]) {
      if (v!==null) expect(Math.abs(Number(v))).toBeLessThan(bound);
    }
  }
});

test('individual explanations distinguish hypothetical sales, realised outcomes and open marks', async () => {
  const seen=new Set<string>();
  for (const profile of (await mlStudy()).profiles) for (const account of profile.accounts) {
    for (const e of account.cases) {
      const html=render(<MLDecision episode={e}/>);
      seen.add(e.status);
      expect(html).not.toMatch(/NaN|undefined/);
      expect(html).toContain('>'+e.status+'</span>');
      expect(html).toContain('Fees paid</dt><dd>'+aud(e.fees));
      expect(html.includes('Forecast net')).toBe(e.predicted!==null);
      if (e.predicted!==null) expect(html).toContain('Forecast net</dt><dd>'+aud(e.predicted));
      expect(html.includes('Even 0% and 100% can be wrong')).toBe(e.probability!==null);
      if (profile.name==='Stress' && e.id===11 && ['Leaf boost','Ordered boost'].includes(account.name)) {
        expect(html).toContain('Chance of profit if filled</dt><dd>100.00%');
        expect(html).toContain('Separate gain, loss and probability estimates can disagree');
        expect(e.net).toBe('-0.22584825');
      }
      if (e.driver!==null) expect(html).toContain(e.driver+' · '+aud(e.impact));
      expect(html.includes('position remains open')).toBe(e.status==='Unfilled' || e.status==='Held');
      if (e.status==='Unfilled') {
        expect(e.actual).toBeNull();
        expect(html).toContain('The sale did not fill');
      }
      if (e.status==='Skipped' && e.symbol!==null) {
        expect(Number(e.net)).toBe(0);
        expect(html).toContain('Net if taken</dt><dd>'+aud(e.actual));
      } else expect(html).not.toContain('Net if taken');
    }
  }
  expect([...seen].sort()).toEqual(['Cash','Held','Skipped','Sold','Unfilled']);
});
