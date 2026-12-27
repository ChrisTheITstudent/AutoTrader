import { renderToStaticMarkup as render } from 'react-dom/server';
import { expect, test } from 'vitest';
import { competition, deterioration, reliability, standings, type Trial } from './competition';
import { CompetitionChart } from './CompetitionChart';
import { CompetitionLab } from './CompetitionPanel';
import { Decision, ForecastReview, Leaderboard } from './CompetitionReview';
import { Profit } from './ProfitPanel';
import raw from './competition.json?raw';
import { aud } from './ExitChart';

test('the competition stays closed on startup and verifies all evidence before replay', async ()=>{
  const initial=render(<Profit/>);
  expect(initial).toContain('aria-pressed="true"');
  expect(initial).toContain('Competition');
  expect(initial).not.toMatch(/Checking the offline competition|Running mean/);
  const data = await competition(raw.replace(/\r?\n/g,'\r\n'));
  expect(data).toMatchObject({version:1,credit:0,source:'synthetic',initial:'50.00',window:6});
  expect(()=>data.profiles[0]!.accounts[0]!.cases.reverse()).toThrow();
  for (const variant of [raw.slice(1),raw.replace('50.00','300.00'),raw.replace('synthetic','live'),
    raw.replace(/"credit":\s*0/,'"credit":1'),raw.replace('logistic@1','logistic@4')])
    await expect(competition(variant)).rejects.toThrow('Unexpected evidence');
});

test('the initial view compares the selector with the fixed primary and never activates it', async ()=>{
  const data=await competition();
  const html=render(<CompetitionLab data={data}/>);
  expect(data.profiles.map(p=>p.name)).toEqual(['Baseline','Stress']);
  expect(html).toContain('Adaptive · adaptive@1');
  expect(html).toContain('Primary <b>Logistic</b>');
  expect(html).toContain('Zero qualification credit');
  expect(html).toContain('Live trading and autonomous learning off');
  expect(html).toContain('Replay');
  expect(html).toContain('Probability checks · Adaptive');
  expect(html).not.toMatch(/<form|>Promote|>Trade|NaN|Infinity|undefined%/);
  const versions=data.profiles[0]!.accounts.map(a=>a.uid);
  expect(new Set(versions).size).toBe(9);
  for (const p of data.profiles) {
    expect(p.accounts.map(a=>a.uid)).toEqual(versions);
    for (const a of p.accounts) {
      expect(a.cases).toHaveLength(36);
      expect(html).toContain('value="'+a.uid+'"');
    }
  }
});

test('all rankings, risks and alerts use the same prefix and count completed sales separately', async ()=>{
  for (const p of (await competition()).profiles) {
    for (const bad of [0,-1,1.2,NaN,Infinity,p.accounts[0]!.cases.length+1])
      expect(()=>standings(p,bad)).toThrow();
    const damaged=structuredClone(p);
    damaged.accounts[0]!.cases.shift();
    expect(()=>standings(damaged,1)).toThrow();
    for (let n=1;n<=p.accounts[0]!.cases.length;n++) {
      const rows=standings(p,n);
      const html=render(<Leaderboard rows={rows} selected={rows[0]!} select={()=>{}}/>);
      expect(html.match(/scope="row"/g)).toHaveLength(p.accounts.length);
      expect(html.match(/aria-pressed="true"/g)).toHaveLength(1);
      expect(html).not.toMatch(/NaN|Infinity|undefined%/);
      for (const row of rows) {
        const cases=p.accounts.find(a=>a.uid===row.uid)!.cases.slice(0,n);
        const sold=cases.filter(c=>c.status==='Sold').map(c=>Number(c.net));
        const gains=sold.reduce((s,x)=>s+Math.max(x,0),0);
        const losses=sold.reduce((s,x)=>s-Math.min(x,0),0);
        const recent=cases.slice(-6).filter(c=>c.status==='Sold');
        expect(row.current.alert).toBe(n>=6 && recent.length>=2 &&
          recent.reduce((s,c)=>s+Number(c.net),0)<0);
        expect(row.rank).toBe(1+rows.filter(other=>other.mean>row.mean).length);
        expect(row.curve).toHaveLength(n);
        expect(row.mean).toBeCloseTo(cases.reduce((s,c)=>s+Number(c.net),0)/n,10);
        expect(row.realised).toBeCloseTo(gains-losses,10);
        expect(row.open).toBe(cases.filter(c=>['Held','Unfilled'].includes(c.status)).length);
        expect(row.sold).toBe(sold.length);
        expect(row.wins).toBe(sold.filter(x=>x>0).length);
        expect(row.drawdown).toBe(Math.max(...cases.map(c=>Number(c.drawdown))));
        if (losses===0) expect(row.factor).toBeNull();
        else expect(row.factor).toBeCloseTo(gains/losses,8);
        expect(html).toContain(aud(String(row.mean)));
      }
    }
  }
});

test('future changes cannot affect earlier chart bounds, decision or ranking', async ()=>{
  const data=await competition();
  const profile=data.profiles[0]!;
  const truncated=structuredClone(profile);
  for (const a of truncated.accounts) {
    for (const c of a.cases.slice(6)) {
      c.net='5.0'; c.reason='Earlier views must never include this'; c.alert=true;
    }
  }
  const before=standings(profile,6);
  expect(standings(truncated,6)).toEqual(before);
  expect(standings(truncated,7)).not.toEqual(standings(profile,7));
  const selected=before.find(a=>a.role==='Selector')!;
  const primary=before.find(a=>a.role==='Primary')!;
  const chart=render(<CompetitionChart selected={selected} primary={primary} length={36} seek={()=>{}}/>);
  expect(chart).toContain('aria-valuenow="6"');
  expect(chart).toContain('aria-valuemax="36"');
  expect(chart.match(/<polyline/g)).toHaveLength(2);
  for (const [,points] of chart.matchAll(/<polyline points="([^"]+)"/g))
    expect(points!.split(' ')).toHaveLength(6);
  expect(selected.cases.every(c=>c.source==='cash@1')).toBe(true);
});

test('forecast bands respect exact boundaries and exclude unfilled, skipped and unscored outcomes', async ()=>{
  const sample=(await competition()).profiles[0]!.accounts[0]!.cases[0]!;
  const trial=(probability:string|null,net:string,status:Trial['status']='Sold') =>
    ({...sample,status,probability,net});
  const bands=reliability([
    trial('0','-0.03'),trial('0.50','0.01'),trial('0.80','0.00'),trial('1','0.04'),
    trial(null,'0.01'),trial('1','0.03','Unfilled'),trial('0','0.00','Skipped'),
  ]);
  expect(bands).toMatchObject([
    {count:1,estimate:0,observed:0}, {count:1,estimate:.5,observed:1}, {count:2,estimate:.9,observed:.5},
  ]);
  expect(reliability([]).every(b=>b.estimate===null && b.observed===null)).toBe(true);
});

test('positive marks never count as realised profits, wins or completed sales', async ()=>{
  const profile=(await competition()).profiles[0]!;
  const a=profile.accounts[0]!;
  const cases:Trial[] = (['Held','Unfilled'] as const).map((status,i)=>({
    ...a.cases[i]!,status,net:'0.25',probability:'0.9',predicted:'0.16',
  }));
  const row=standings({...profile,accounts:[{...a,cases}]},2)[0]!;
  expect(row).toMatchObject({open:2,mean:.25,wins:0,sold:0,realised:0,factor:null});
  expect(reliability(cases).every(b=>b.count===0)).toBe(true);
  expect(deterioration(cases,6).latest.count).toBe(0);
});

test('error alerts need two complete adjacent windows with two scored sales in each', async ()=>{
  const sample=(await competition()).profiles[0]!.accounts[0]!.cases[0]!;
  const sale=(net:string):Trial=>({...sample,net,status:'Sold',predicted:'0'});
  const unscored:Trial[]=[
    {...sale('5'),predicted:null}, {...sale('5'),status:'Skipped'},
    {...sale('5'),status:'Held'}, {...sale('5'),status:'Unfilled'},
  ];
  const previous=[sale('-0.01'),sale('0.03'),...unscored];
  const latest=[...unscored,sale('0.04'),sale('-0.025')];
  const compare=(v:Trial[])=>deterioration([...previous,...v],6);
  expect(compare(latest)).toMatchObject({
    previous:{count:2,mae:.02}, latest:{count:2,mae:.0325}, alert:true,
  });
  expect(compare([...unscored,sale('0.03'),sale('-0.03')]).alert).toBe(false); // Exactly 1.5x
  expect(compare(latest.slice(0,5)).alert).toBeNull();
  expect(compare([...unscored,sale('0.4'),unscored[0]!]).alert).toBeNull();
  expect(deterioration([...previous.slice(0,5),...latest],6).alert).toBeNull();
  expect(deterioration([...previous,...previous.slice(1),unscored[0]!,...latest],6).alert).toBeNull();
  const fromZero=(net:string)=>deterioration([...unscored,sale('0'),sale('0'),
    ...unscored,sale(net),sale(net)],6);
  expect(fromZero('0.00999999').alert).toBe(false);
  expect(fromZero('0.01').alert).toBe(true);
});

test('each account and selector choice discloses its own status, source and uncertainty', async ()=>{
  const seen = new Set<string>();
  for (const p of (await competition()).profiles) {
    for (let n=1;n<=p.accounts[0]!.cases.length;n++) {
      const rows=standings(p,n);
      for (const selected of rows) {
        const c=selected.current;
        const source=rows.find(a=>a.uid===c.source)!;
        const html=render(<Decision selected={selected} source={source}/>);
        seen.add(c.status);
        expect(html).toContain('>'+c.status+'</span>');
        expect(html).toContain(aud(c.net));
        expect(html.includes('Open estimate')).toBe(['Held','Unfilled'].includes(c.status));
        expect(html.includes('Profit chance if filled')).toBe(c.probability!==null);
        if (selected.role==='Selector') {
          expect(html).toContain('Selected '+source.name+' · '+source.uid);
          expect(c.net).toBe(source.current.net);
          expect(source.cases.at(-2)?.alert).not.toBe(true);
        }
        const checks=render(<ForecastReview selected={selected} windowSize={6}/>);
        expect(checks.includes('>Loss alert</span>')).toBe(c.alert);
        const errors=deterioration(selected.cases,6);
        expect(checks.includes('>Forecast alert</span>')).toBe(errors.alert===true);
        expect(checks.includes('Insufficient evidence')).toBe(errors.alert===null);
        expect(checks).not.toMatch(/NaN|Infinity|undefined/);
      }
    }
  }
  expect([...seen].sort()).toEqual(['Cash','Held','Skipped','Sold','Unfilled']);
});
