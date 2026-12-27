import { useEffect, useState } from 'react';
import { adaptive, type AdaptiveData, type Comparison, type Profile, type Summary } from './adaptive';
import { aud } from './ExitChart';
import { Icon } from './Icon';
import './adaptive.css';

const groups = {
  original: ['Original paths', 'The eight original exit scenarios.'],
  delayed: ['Delayed moves', 'The same eight paths with price moves delayed by 0.5, 1 or 1.5 seconds.'],
  timing: ['All timings', 'The original paths and their delayed versions share prices. These tests overlap.'],
  paired: ['Paired pullbacks', 'Ten pairs start with the same dip. One path recovers and the other keeps falling.'],
};
const rules = {
  Trailing: 'The floor follows the peak by 2 cents or 30% of the peak, whichever is greater.',
  Volatility: 'The floor adjusts to the size of the previous four changes in net value once enough history is available.',
  Confirmation: 'The result must reach or cross the trailing floor at two consecutive reviews.',
  Reversal: 'This experiment requires two consecutive declines totalling at least 2 cents. In the earlier study above, Reversal uses one fall of at least 2 cents immediately after a gain.',
  Combined: 'Two consecutive breaches of the volatility floor or two consecutive declines totalling at least 2 cents trigger a request.',
};

function Reference({comparison, step}: {comparison: Comparison; step: number}) {
  const {better, worse, same, changed_requests, mean_delta_aud} = comparison;
  return <div className="adaptive-reference">
    <strong>Against Trailing · {step} ms</strong>
    <p>Mean change <b>{aud(mean_delta_aud)}</b></p>
    <p>{better} better · {worse} worse · {same} equal</p>
    <p className="caption">Sale request time changed on {changed_requests} of {better + worse + same} paths.</p>
  </div>;
}

export function AdaptiveResults({profile, row}: {profile: Profile; row: Summary}) {
  const rows = profile.summary.filter(r => r.group === row.group && r.step_ms === row.step_ms);
  const scale = Math.max(...rows.map(r => Math.abs(Number(r.mean_aud)))) || 1;
  return <div className="tiles">
    <section className="card" aria-label="Adaptive exit results">
      <h2><Icon name="line"/> Mean after costs · AUD</h2>
      <p>{row.paths} paths · {profile.name} · {row.step_ms} ms reviews</p>
      <p className="caption">{groups[row.group][1]} Open positions use an estimated resale value. Only filled sales count as sold.</p>
      <ul className="adaptive-bars">
        {rows.map(r => {
          const mean = Number(r.mean_aud);
          return <li key={r.rule} aria-current={r === row ? 'true' : undefined}>
            <div><b>{r.rule}</b><span>{r.sold} sold · {r.paths - r.sold} open</span></div>
            <div aria-hidden="true" className="adaptive-track">
              <i style={{width: Math.abs(mean) / scale * 50 + '%'}}
                className={mean < 0 ? 'down' : 'up'}/>
            </div>
            <strong className={mean > 0 ? 'up' : mean < 0 ? 'down' : ''}>{aud(r.mean_aud)}</strong>
          </li>;
        })}
      </ul>
      <p className="caption">The centre line is zero. Bars share a scale within this selection.
        Each review uses data up to 500 ms earlier.</p>
    </section>
    <section className="card" aria-label="Selected exit rule" aria-live="polite">
      <h2><Icon name="compare"/> {row.rule} · {row.step_ms} ms</h2>
      <p className="caption">{rules[row.rule]} Early exits require a peak gain of 5 cents. Otherwise the last review requests a sale.</p>
      <dl className="facts">
        <div><dt>Worst result</dt><dd>{aud(row.worst_aud)}</dd></div>
        <div><dt>Maximum drawdown</dt><dd>{Number(row.max_drawdown_pct).toFixed(2)}%</dd></div>
      </dl>
      <Reference comparison={row.vs_control} step={2000}/>
      {row.step_ms !== 2000 && <Reference comparison={row.vs_cadence} step={row.step_ms}/>}
      <p className="caption">Better and worse compare net results on the same path. An earlier request can still leave a position open.</p>
    </section>
  </div>;
}

export function AdaptiveLab({data}: {data: AdaptiveData}) {
  const [group, setGroup] = useState('original');
  const [costs, setCosts] = useState('Baseline');
  const [step, setStep] = useState(500);
  const [rule, setRule] = useState('Combined');
  const fee = costs === 'Baseline' ? '0.10%' : '0.15%';
  const profile = data.profiles.find(p => p.name === costs)!;
  const row = profile.summary.find(r => r.group === group && r.step_ms === step && r.rule === rule)!;
  return <>
    <div className="exit-tools">
      <div>
        <div className="overline">Synthetic <span>/</span> Offline</div>
        <p className="caption">AUD {data.initial_aud} per account · No active rule or qualification credit</p>
      </div>
      <div className="actions">
        <label>Path group
          <select aria-label="Path group" value={group} onChange={e => setGroup(e.target.value)}>
            {Object.entries(groups).map(([id, [title]]) => <option key={id} value={id}>{title}</option>)}
          </select>
        </label>
        <label>Adaptive costs
          <select aria-label="Adaptive costs" value={costs} onChange={e => setCosts(e.target.value)}>
            {data.profiles.map(p => <option key={p.name}>{p.name}</option>)}
          </select>
        </label>
        <label>Review interval
          <select aria-label="Review interval" value={step} onChange={e => setStep(Number(e.target.value))}>
            {[2000, 1000, 500].map(ms => <option key={ms} value={ms}>{ms} ms</option>)}
          </select>
        </label>
        <label>Rule
          <select aria-label="Rule" value={rule} onChange={e => setRule(e.target.value)}>
            {Object.keys(rules).map(name => <option key={name}>{name}</option>)}
          </select>
        </label>
      </div>
    </div>
    <AdaptiveResults profile={profile} row={row}/>
    <p className="caption">{costs} · {fee} exchange fee and {fee} currency conversion fee each way.
      Minimum order delay is {costs === 'Baseline' ? 250 : 750} ms. Synthetic results cannot establish future profitability.</p>
  </>;
}

function VerifiedComparison() {
  const [data, setData] = useState<AdaptiveData>();
  const [error, setError] = useState(false);
  useEffect(() => {
    let active = true;
    adaptive().then(result => {if (active) setData(result)}, () => {if (active) setError(true)});
    return () => {active = false};
  }, []);
  if (error) return <p role="alert" className="error">The adaptive exit comparison could not be verified. Reopen a trusted local copy.</p>;
  return data ? <AdaptiveLab data={data}/> : <p role="status">Checking the adaptive exit comparison…</p>;
}

export function AdaptivePanel() {
  const [opened, setOpened] = useState(false);
  return <details className="adaptive-study" onToggle={e => {if (e.currentTarget.open) setOpened(true)}}>
    <summary>Adaptive exit comparison</summary>
    {opened && <VerifiedComparison/>}
  </details>;
}
