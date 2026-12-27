import { useEffect, useState } from 'react';
import { AdaptivePanel } from './AdaptivePanel';
import { aud, ExitChart, seconds } from './ExitChart';
import { exitStudy, type Profile, type Run, type Scenario, type Study } from './exits';
import { Icon } from './Icon';
import './exits.css';

const explanations: Record<Run['policy'],string> = {
  'Fixed 2s':'This benchmark requests a sale two seconds after the buy request, even if the buy took time to fill.',
  'Adaptive target':'The target rises with the latest gain, from 6 to 18 cents. Reaching the target triggers a sale request.',
  Trailing:'After a 5 cent peak, the floor follows the peak at a distance of 2 cents or 30% of the peak, whichever is greater.',
  Reversal:'A fall of at least 2 cents immediately after a gain triggers a sale request.',
  'Net edge':'This rule requests a sale when waiting another review offers no estimated gain after costs.',
  Hybrid:'This rule checks the floor, a reversal and the net benefit of waiting. Reaching the target triggers a request only if waiting offers less than 2.5 cents more.',
  'Frozen model':'This rule requests a sale when the model estimates at least a 55% chance that waiting one review leaves less money.',
  Hold:'The hold benchmark keeps the position open for the whole scenario. It has no exit reviews.',
};

function colour(n: string | null) {
  return Number(n)>0 ? 'up' : Number(n)<0 ? 'down' : '';
}
function percent(n: string | null) {
  return n===null ? 'Unavailable' : Number(n).toFixed(2)+'%';
}

function Choice({label,options,value,choose}: {
  label:string; options:string[]; value:string; choose:(v:string)=>void;
}) {
  return <label>{label}
    <select aria-label={label} value={value} onChange={e=>choose(e.target.value)}>
      {options.map(v=><option key={v}>{v}</option>)}
    </select>
  </label>;
}

export function ExitReplay({scenario,run}: {scenario: Scenario; run: Run}) {
  const [index, inspect] = useState(Math.max(0,run.reviews.length-1));
  const review = run.reviews[index];
  return <div className="tiles">
    <section className="card" aria-label="Full exit scenario">
      <div className="card-head">
        <div>
          <div className="overline">{scenario.symbol} <span>/</span> {run.policy}</div>
          <h2><Icon name="line"/> {run.status==='Sold'?'Realised':'Final marked'} result · AUD</h2>
        </div>
        <span className={'exit-status '+run.status.toLowerCase()}>{run.status}</span>
      </div>
      <div className="hero"><strong className={colour(run.net)}>{aud(run.net)}</strong></div>
      <div className="caption">Full replay · {scenario.quantity} units · Entry cost {aud(scenario.basis)}</div>
      <ExitChart scenario={scenario} run={run} index={index} inspect={inspect}/>
      <div className="stats">
        <div>Fees paid<b>{aud(run.fees)}</b></div>
        <div>Peak if held<b>{aud(run.peak)}</b></div>
        <div>Peak captured<b>{percent(run.capture)}</b></div>
      </div>
      <p className="caption">The full peak is visible only in hindsight. Capture compares a completed sale with a positive peak.</p>
    </section>
    <section className="card exit-inspector" aria-label="Exit decision">
      <div className="card-head">
        <h2><Icon name="clock"/> Decision review</h2>
        {review && <select aria-label="Review time" value={index} onChange={e=>inspect(Number(e.target.value))}>
          {run.reviews.map((r,i)=><option key={r.at} value={i}>{seconds(r.at)} · {i+1} of {run.reviews.length}</option>)}
        </select>}
      </div>
      {review ? <div aria-live="polite">
        <div className="exit-reason">
          <strong>{review.action==='Sell'?'Request sale':review.action}</strong>
          <p>{review.reason}</p>
        </div>
        <dl className="facts">
          <div><dt>Net mark at {seconds(review.at-500)}</dt><dd>{aud(review.mark)}</dd></div>
          <div><dt>Change since {index===0?'entry':'last review'}</dt><dd>{aud(review.move)}</dd></div>
          <div><dt>Peak seen so far</dt><dd>{aud(review.peak)}</dd></div>
          <div><dt>Trailing floor</dt><dd>{review.floor===null?'Inactive':aud(review.floor)}</dd></div>
          <div><dt>Profit target</dt><dd>{review.target===null?'Inactive':aud(review.target)}</dd></div>
          <div><dt>Estimate from waiting</dt><dd>{aud(review.extra)}</dd></div>
          <div><dt>Risk of waiting</dt><dd>{review.prob===null?'Unavailable':percent(String(Number(review.prob)*100))}</dd></div>
        </dl>
        <p className="caption">Only the frozen model uses this risk estimate. It measures the chance that waiting one more review leaves less money, assuming both sales would fill.</p>
      </div> : null}
      <div className="hint"><Icon name="info"/>{explanations[run.policy]}</div>
      {run.status!=='Sold' && <div className="hint"><Icon name="info"/>
        {run.status==='Unfilled'?'The sale did not fill. ':''}The result includes an estimated resale. No profit or loss was realised.
      </div>}
    </section>
  </div>;
}

function MatchedResults({profile,policy}: {profile:Profile; policy:string}) {
  const ml=profile.ml;
  const selected=profile.summary.find(row=>row.policy===policy)!;
  return <div className="tiles">
    <section className="card" aria-label="Matched exit results">
      <h2><Icon name="compare"/> Matched results · {profile.name}</h2>
      <p>{policy} across {selected.cases} scenarios · Worst result {aud(selected.worst)}.
        {policy!=='Fixed 2s' && ' Against Fixed 2s, '+selected.ahead+' finished ahead and '+selected.behind+' behind.'}</p>
      <p className="caption">Wins count positive final results. Wins and means include estimated resale of open positions. Change compares each mean with the fixed two-second rule.</p>
      <p className="caption exit-scroll-cue">Scroll the table sideways for costs and drawdown.</p>
      <div className="scroll" tabIndex={0} role="region" aria-label="Exit policy comparison">
        <table>
          <thead><tr><th scope="col">Exit policy</th><th scope="col">Sold</th>
            <th scope="col">Wins</th><th scope="col">Mean AUD</th><th scope="col">Change</th>
            <th scope="col">Mean fees</th><th scope="col">Max drawdown</th></tr></thead>
          <tbody>{profile.summary.map(row=><tr key={row.policy}
            className={row.policy===policy?'chosen':''} aria-current={row.policy===policy?'true':undefined}>
            <th scope="row">{row.policy}</th><td>{row.sold}/{row.cases}</td><td>{row.wins}</td>
            <td className={colour(row.mean)}>{aud(row.mean)}</td>
            <td className={colour(row.delta)}>{aud(row.delta)}</td>
            <td>{aud(row.fees)}</td><td>{percent(row.drawdown)}</td>
          </tr>)}</tbody>
        </table>
      </div>
      <p className="caption exit-limit">The 0.5% limit applies to estimated loss at entry. Losses in these replays can exceed AUD 0.25.</p>
    </section>
    <section className="card exit-scores" aria-label="Frozen model evaluation">
      <h2><Icon name="learning"/> Frozen model</h2>
      <p>Fitted offline on {ml.train} examples. Waiting did worse in {ml.worse} of {ml.test} later comparisons where both sales would fill. {ml.unpaired} unpaired examples were excluded.</p>
      <h3>Prediction error</h3>
      <p className="caption">Lower Brier scores indicate smaller probability errors.</p>
      <dl className="facts">
        <div><dt>Frozen model</dt><dd>{ml.brier}</dd></div>
        <div><dt>Training rate ({percent(String(Number(ml.prior)*100))})</dt><dd>{ml.baseline}</dd></div>
        <div><dt>Constant 50%</dt><dd>{ml.neutral}</dd></div>
      </dl>
      <p className="caption">Overlapping examples share prices. These synthetic scores cannot establish future profitability.</p>
    </section>
  </div>;
}

export function ExitLab({data}: {data: Study}) {
  const [costs, setCosts]=useState('Baseline');
  const [name, setName]=useState('Rise and fade');
  const [policy, setPolicy]=useState('Hybrid');
  const profile=data.profiles.find(p=>p.name===costs)!;
  const scenario=profile.scenarios.find(s=>s.name===name)!;
  const run=scenario.runs.find(r=>r.policy===policy)!;
  return <div className="exit-lab">
    <div className="exit-tools">
      <div>
        <div className="overline">Synthetic <span>/</span> Offline</div>
        <h2>Exit comparison</h2>
        <p className="caption">AUD {data.initial} per run · No qualification credit or live trading</p>
      </div>
      <div className="actions">
        <Choice label="Scenario" value={name} options={profile.scenarios.map(s=>s.name)} choose={setName}/>
        <Choice label="Costs" value={costs} options={data.profiles.map(p=>p.name)} choose={setCosts}/>
        <Choice label="Exit policy" value={policy} options={scenario.runs.map(r=>r.policy)} choose={setPolicy}/>
      </div>
    </div>
    <ExitReplay key={[costs,name,policy].join('/')} scenario={scenario} run={run}/>
    <p className="caption">{profile.name} assumptions · {profile.feeBps/100}% exchange fee and {profile.feeBps/100}% currency conversion fee each way · {profile.latency} ms minimum order delay. The simulator checks fills every 500 ms. A sale request can go unfilled.</p>
    <MatchedResults profile={profile} policy={policy}/>
    <AdaptivePanel/>
  </div>;
}

export function ExitPanel() {
  const [data,setData]=useState<Study>();
  const [error,setError]=useState(false);
  useEffect(()=>{
    let active = true;
    exitStudy().then(result=>{if(active) setData(result)},()=>{if(active) setError(true)});
    return ()=>{active=false};
  },[]);
  if (error) return <p role="alert" className="error">The exit study could not be verified. Reopen a trusted local copy.</p>;
  return data ? <ExitLab data={data}/> : <p role="status">Checking the offline exit study…</p>;
}
