import { useEffect, useMemo, useState } from 'react';
import { aud } from './ExitChart';
import { Icon } from './Icon';
import { MLChart, netBound } from './MLChart';
import { MLComparison } from './MLComparison';
import { mlStudy, type Episode, type Study } from './ml';

export function MLDecision({episode:e}: {episode: Episode}) {
  const open = e.status==='Held' || e.status==='Unfilled';
  return <section className="card ml-decision" aria-label="Episode decision" aria-live="polite">
    <div className="card-head">
      <div>
        <div className="overline">Episode {e.id} <span>/</span> {e.symbol ?? 'Cash'}</div>
        <h2>{e.condition}</h2>
      </div>
      <span className={'ml-status '+e.status.toLowerCase()}>{e.status}</span>
    </div>
    <div className="ml-reason">
      <strong>{e.reason}</strong>
      {e.seconds!==null && <p className="caption">Proposed sale {e.seconds}s after the buy request.</p>}
    </div>
    <dl className="facts">
      {e.predicted!==null && <>
        <div><dt>Expected gain</dt><dd>{aud(e.gain)}</dd></div>
        <div><dt>Expected loss</dt><dd>{aud(e.loss)}</dd></div>
        <div><dt>Forecast net</dt><dd>{aud(e.predicted)}</dd></div>
        {e.probability!==null && <div><dt>Chance of profit if filled</dt><dd>{(Number(e.probability)*100).toFixed(2)}%</dd></div>}
      </>}
      {e.status==='Skipped' && e.symbol!==null && <div><dt>Net if taken</dt><dd>{aud(e.actual)}</dd></div>}
      <div><dt>Fees paid</dt><dd>{aud(e.fees)}</dd></div>
      <div><dt>Gap to best result</dt><dd>{aud(e.alternative)}</dd></div>
    </dl>
    {e.status==='Skipped' && <p className="caption">This account stayed in cash.
      {e.symbol!==null && (e.actual===null?' The proposed sale would have gone unfilled.':' The proposed result is hypothetical.')}</p>}
    {open && <p className="caption">{e.status==='Unfilled' && 'The sale did not fill. '}
      The 0.060 unit position remains open. Net uses estimated resale after costs.</p>}
    {e.predicted!==null && <p className="caption">Forecast net equals expected gain less expected loss before rounding. Neither amount limits the outcome.</p>}
    {e.probability!==null && <p className="caption ml-caution">The model estimates the chance of profit if filled. Even 0% and 100% can be wrong. Separate gain, loss and probability estimates can disagree.</p>}
    <p className="caption">The best result across all alternatives, including cash, is known only in hindsight.</p>
    {e.driver!==null && e.impact!==null && <div className="hint"><Icon name="info"/>
      <div><strong>{e.driver} · {aud(e.impact)}</strong>
        <p className="caption">Largest change when one input is neutralised at a time. The amount is the forecast minus the neutral estimate for the same asset and sale time. This cannot establish causation.</p>
      </div>
    </div>}
  </section>;
}

export function MLLab({data}: {data: Study}) {
  const [costs, setCosts] = useState('Baseline');
  const [name, setName] = useState('Ensemble');
  const [index, setIndex] = useState(0);
  const bound = useMemo(()=>netBound(data),[data]);
  const profile = data.profiles.find(p=>p.name===costs)!;
  const account = profile.accounts.find(a=>a.name===name)!;
  const episode = account.cases[index]!;
  const open = episode.status==='Held' || episode.status==='Unfilled';
  return <div className="ml-lab">
    <div className="ml-tools">
      <div>
        <div className="overline">Synthetic <span>/</span> Offline</div>
        <h2>Machine learning comparison</h2>
        <p className="caption">AUD {data.initial} per episode · Zero qualification credit · Live trading and automatic learning off</p>
      </div>
      <div className="actions">
        <label>Account<select aria-label="ML account" value={name} onChange={e=>setName(e.target.value)}>
          {profile.accounts.map(a=><option key={a.name}>{a.name}</option>)}
        </select></label>
        <label>Costs<select aria-label="ML costs" value={costs} onChange={e=>setCosts(e.target.value)}>
          {data.profiles.map(p=><option key={p.name}>{p.name}</option>)}
        </select></label>
        <label>Episode<select aria-label="Episode" value={index} onChange={e=>setIndex(Number(e.target.value))}>
          {account.cases.map((e,i)=><option key={e.id} value={i}>{e.id} of {account.cases.length}</option>)}
        </select></label>
      </div>
    </div>
    <div className="tiles">
      <section className="card" aria-label="Episode comparison">
        <div className="overline">{name} <span>/</span> Episode {episode.id}</div>
        <h2><Icon name="compare"/>{open?'Marked':episode.status==='Sold'?'Realised':'Account'} net · AUD</h2>
        <div className="hero"><strong className={Number(episode.net)>0?'up':Number(episode.net)<0?'down':''}>
          {aud(episode.net)}</strong></div>
        <p className="caption">{account.description}</p>
        <MLChart episodes={account.cases} bound={bound} index={index} inspect={setIndex}/>
        <div className="stats">
          <div>Mean net<b>{aud(account.mean)}</b></div>
          <div>Worst result<b>{aud(account.worst)}</b></div>
          <div>Max drawdown<b>{Number(account.drawdown).toFixed(3)}%</b></div>
        </div>
        <p className="caption">Leaving out one episode at a time puts mean net between {aud(account.omitMin)} and {aud(account.omitMax)}.</p>
      </section>
      <MLDecision episode={episode}/>
    </div>
    <p className="caption">{costs} · {profile.feeBps/100}% exchange fee and {profile.feeBps/100}% conversion fee each way · {profile.latency} ms minimum order delay. The simulator checks for fills every 500 ms.</p>
    <MLComparison profile={profile} selected={account} train={data.train} calibration={data.calibration}/>
  </div>;
}

export default function MLPanel() {
  const [data,setData]=useState<Study>();
  const [error,setError]=useState(false);
  useEffect(()=>{
    let active=true;
    mlStudy().then(study=>{if(active) setData(study)},()=>{if(active) setError(true)});
    return ()=>{active=false};
  },[]);
  if (error) return <p role="alert" className="error">The ML study could not be verified. Reopen a trusted local copy.</p>;
  return data ? <MLLab data={data}/> : <p role="status">Checking the offline ML study…</p>;
}
