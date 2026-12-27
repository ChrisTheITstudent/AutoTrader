import { useState, type ReactNode } from 'react';
import { Head } from './Controls';
import { Icon } from './Icon';
import { study } from './research';
import { entries, money, rules, snapshot, stamp, titles, units } from './replay';
import type { LedgerId, Snapshot } from './replay';
import type { Layout, Widget } from './layout';

export function Facts({items}: {items: [string, ReactNode][]}) {
  return <dl className="facts">{items.map(([label,value])=>
    <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>;
}
const tint = (n:number) => n>0 ? 'up' : n<0 ? 'down' : '';

export function Risk({s}: {s?:Snapshot}) {
  return <>
    <Head icon="shield" label="Risk controls"><span className="badge">Read only</span></Head>
    <Facts items={[
      ['Estimated loss per trade','0.5%'],['Daily suspension','2%'],['Peak drawdown stop','10%'],
      ['Exposure ceiling','50% · AUD $25'],
      ...(s ? [['Marked exposure', (100*s.inventory/s.equity).toFixed(2)+'%'],
        ['Recorded stop', !s.complete?'At close':s.book.stopped||s.book.suspended?'Triggered':'None'],
      ] as [string,string][]:[]),
    ]}/>
    <p>Thresholds apply independently. This view cannot change risk settings or release a stop.</p>
  </>;
}

function Activity({s, layout}: {s:Snapshot;layout:Layout}) {
  const [mode,setMode]=useState<'Fills'|'Decisions'>('Fills');
  const [all,setAll]=useState(false);
  const events = entries(s).reverse();
  const n = layout.precision;
  return <>
    <Head icon="ledger" label="Activity">
      <div className="switcher">{(['Fills','Decisions'] as const).map(m=>
        <button key={m} aria-pressed={mode===m} onClick={()=>setMode(m)}>{m} {m==='Fills'?events.length:s.decisions.length}</button>)}</div>
    </Head>
    {mode==='Fills' ? events.length ? <>
      <div className="scroll"><table aria-label="Recorded fills"><thead><tr>
        {['Time · AEST','Asset','Side','Units','Price · USDT','Fee · AUD','Realised · AUD','Cash · AUD'].map(v=><th key={v}>{v}</th>)}
      </tr></thead><tbody>{events.slice(0,all?events.length:layout.rows).map(f=>
        <tr key={f.order}>
          <td><details><summary>{f.at}</summary><code>{f.order}</code></details></td>
          <td>{f.symbol.replace('USDT','')}</td>
          <td><span className={'side '+(f.side==='buy'?'buy':'sell')}>{f.side}</span></td>
          <td>{f.quantity}</td><td>{f.price}</td><td>{money(f.fee,n)}</td>
          <td className={tint(f.change)}>{f.side==='sell'?money(f.change,n,true):'–'}</td>
          <td>{money(units(f.cash),n)}</td>
        </tr>)}</tbody></table></div>
      {events.length>layout.rows && <button className="link" onClick={()=>setAll(v=>!v)}>{all?'Show fewer':'Show all fills'}</button>}
      <p className="caption">Most recent first · Select a time for the order reference. Fees are already included.</p>
    </>:<p>No fills recorded at this point. The account holds cash.</p>
    :s.decisions.length?<><Facts items={s.decisions.map(d=>[stamp(s.day.times[d.i]!)+' AEST',
      d.symbol ? d.symbol+' · positive estimate' : 'Abstained · no positive estimate'])}/>
      <p>An entry estimate can be wrong. Only a completed sale contributes realised profit.</p></>
      :<p>{['btc','eth','cash'].includes(s.id)?'This benchmark has no strategy signals.':'No strategy decisions yet.'}</p>}
  </>;
}

function Comparison({s, n, select}: {s:Snapshot;n:number;select:(id:LedgerId)=>void}) {
  const rows=s.day.accounts.map(a=>snapshot(s.day,a.id as LedgerId,s.index)).sort((a,b)=>b.equity-a.equity);
  const btc=rows.find(r=>r.id==='btc')!;
  return <>
    <Head icon="compare" label="Compare accounts"><span className="caption">Same instant · AUD</span></Head>
    <div className="scroll"><table aria-label="Account comparison">
      <thead><tr>{['Account','Rule','Equity','Net vs cash','Vs BTC hold','Realised','Fees','Closed'].map(v=><th key={v}>{v}</th>)}</tr></thead>
      <tbody>{rows.map(r=><tr key={r.id} className={s.id===r.id?'chosen':''}>
        <td><button className="link" onClick={()=>select(r.id)}>{titles[r.id]}</button></td>
        <td>{rules[r.id]}</td><td>{money(r.equity,n)}</td>
        <td className={tint(r.net)}>{money(r.net,n,true)}</td>
        <td className={tint(r.net-btc.net)}>{money(r.net-btc.net,n,true)}</td>
        <td>{money(r.realised,n,true)}</td><td>{money(r.fees,n)}</td><td>{r.closed}</td>
      </tr>)}</tbody>
    </table></div>
    <p>Each account starts with its own AUD $50. Open positions use estimated exit values. Stress rechecks decisions at higher costs. A single window cannot establish a winner.</p>
  </>;
}

export function Details({id,s,layout,select}: {id:Widget;s:Snapshot;layout:Layout;select:(id:LedgerId)=>void}) {
  const n=layout.precision;
  const tick=s.day.ticks[s.index]!;
  const stressed=s.id==='stress';
  switch(id) {
    case 'activity':return <Activity s={s} layout={layout}/>;
    case 'comparison':return <Comparison s={s} n={n} select={select}/>;
    case 'profit':return <>
      <Head icon="clock" label="Profit by period"/>
      <Facts items={[['Last minute',s.minute],['Last hour',s.hour],['Last week',s.week]].map(([label,value])=>
        [String(label),typeof value==='number'?money(value,n,true):'Unavailable'])}/>
      <p>Realised AUD after costs over full trailing periods. The fills happen in the opening seconds. A quiet final minute can show $0 even after a gain or loss.</p>
    </>;
    case 'risk':return <Risk s={s}/>;
    case 'research':return <>
      <Head icon="ledger" label="Account record"/>
      <Facts items={[['Rule',rules[s.id]],['Cash',money(s.cash,n)],
        ['Open holding',s.holding ? s.holding.quantity+' '+s.holding.symbol.slice(0,3) : 'None'],
        ['Estimated exit value',money(s.inventory,n)],['Open gain or loss',money(s.openChange,n,true)],
        ['Round trips',s.closed],['Orders at close',!s.complete?'At close':s.fills.length?s.fills.length+' filled, none rejected':'None sent'],['Status',s.complete?'Complete replay':'Viewing earlier mark']]}/>
      <details><summary>Journal reference</summary><code>{s.book.journal}</code>
        <p>Use the account, version and window together. The failed M4 historical comparison remains excluded.</p>
      </details>
    </>;
    case 'market':return <>
      <Head icon="pulse" label="Market snapshot"/>
      <Facts items={[['BTC ask · USDT',tick.btc],['ETH ask · USDT',tick.eth],
        ['Exchange / FX fee',stressed?'0.15% each':'0.10% each'],
        ['Modelled latency',stressed?'750 ms':'250 ms'],['Recorded marks',(s.index+1)+' / '+s.day.times.length],
        ['Evidence issues',s.complete?s.book.issues.join(', ')||'None recorded':'At close']]}/>
      <p>Invented prices. Half-second marks until 9.5 seconds, then hourly samples and the close. No observations between marks. No active feed.</p>
    </>;
    default:return null;
  }
}

const methods:Record<string,string>={
  prior:'Earlier success rate',full_all:'Both · full history',book_all:'Book · full history',
  return_all:'Return · full history',full_recent:'Both · recent',book_recent:'Book · recent',return_recent:'Return · recent',
};

export function Learning({id, n}: {id:Widget;n:number}) {
  switch(id){
    case 'equity':return <>
      <Head icon="learning" label="Learning study"><span className="badge">Frozen · M9</span></Head>
      <h3>Earlier success rate retained</h3>
      <p>Six alternatives made larger probability errors. The reference gave both assets the same forecast and chose neither. This offline study has no trading ledger.</p>
      <div className="stats"><div>Examples<b>{study.samples}</b></div><div>Training rows<b>{study.trained}</b></div><div>Held out<b>{study.heldOut}</b></div></div>
      <div className="hint"><Icon name="info"/>No model was promoted. The simulated AUD $50 remains untouched.</div>
    </>;
    case 'activity':return <>
      <Head icon="switch" label="Cost sensitivity"/>
      <Facts items={(['baseline','same','refit'] as const).map((key,i)=>{
        const amount=units(study.quotes[key]);
        return [['Baseline','Same choices, higher costs','Refitted, higher costs'][i]+' · '+study.counts[key]+' choices',
          <span className={tint(amount)}>{money(amount,n,true)}</span>];
      })}/>
      <p>Hypothetical two-input quotes only. The same choices lost money after fees and delays increased. Refitting changed the choices. No figure here is an account return.</p>
    </>;
    case 'comparison':return <>
      <Head icon="compare" label="Forecast comparison"/>
      <div className="scroll"><table><thead><tr><th>Validation method</th><th>Baseline</th><th>Stress</th><th>Worst block</th></tr></thead>
        <tbody>{[...study.trials].sort((a,b)=>Math.max(a.baseline,a.stress)-Math.max(b.baseline,b.stress)).map(t=>
          <tr key={t.id} className={t.id===study.selected?'chosen':''}><td>{methods[t.id]}</td>
            <td>{t.baseline.toFixed(6)}</td><td>{t.stress.toFixed(6)}</td><td>{t.worst.toFixed(6)}</td></tr>)}</tbody></table></div>
      <p>Lower scores mean smaller squared probability errors. The comparison used earlier price changes and order book imbalance. Recent variants used two preceding blocks.</p>
    </>;
    case 'risk':return <Risk/>;
    case 'profit':return <>
      <Head icon="target" label="Held-out errors"/>
      <Facts items={[['Baseline reference',study.final.baseline.prior.toFixed(6)],['Baseline model',study.final.baseline.full.toFixed(6)],
        ['Stress reference',study.final.stress.prior.toFixed(6)],['Stress model',study.final.stress.full.toFixed(6)]]}/>
      <p>All 48 final examples per case were excluded from selection.</p>
    </>;
    case 'research':return <>
      <Head icon="ledger" label="Study record"/>
      <p>Stored M9 evidence only. These are separate from the M7 account windows. Training, deployment and ongoing optimisation are disabled.</p>
      <details><summary>Report SHA-256</summary><code>{study.sha256}</code></details>
      <details><summary>Selection SHA-256</summary><code>{study.lock}</code></details>
    </>;
    case 'market':return <>
      <Head icon="line" label="Model history"/>
      <div className="scroll"><table><thead><tr><th>Block</th><th>Rows</th><th>Return</th><th>Book</th><th>Error</th></tr></thead>
        <tbody>{study.weights.map(r=><tr key={r.period}><td>{r.period}</td><td>{r.seen}</td>
          <td>{r.price.toFixed(3)}</td><td>{r.book.toFixed(3)}</td><td>{r.brier.toFixed(4)}</td></tr>)}</tbody></table></div>
      <p>Baseline two-input weights. Patterns reversed by design in blocks 4 and 6. This illustrates forecast drift without monitoring a market.</p>
    </>;
    default:return null;
  }
}
