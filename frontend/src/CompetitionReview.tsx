import { deterioration, reliability, type Standing } from './competition';
import { signed } from './CompetitionChart';
import { aud } from './ExitChart';
import { Icon } from './Icon';

const pct = (p:number|null) => p===null ? 'No sample' : (100*p).toFixed(1)+'%';

export function Decision({selected,source}: {selected:Standing; source:Standing}) {
  const c = selected.current;
  const open = c.status==='Unfilled' || c.status==='Held';
  return <section className="card race-decision" aria-label="Model decision">
    <div className="card-head">
      <div>
        <div className="overline">Episode {c.id} <span>/</span> {selected.role}</div>
        <h2>{c.condition}</h2>
      </div>
      <span className={'ml-status '+c.status.toLowerCase()}>{c.status}</span>
    </div>
    <div className="ml-reason">
      {selected.role==='Selector' && <strong>Selected {source.name} · {c.source}</strong>}
      <p className="caption">{c.reason}</p>
    </div>
    <dl className="facts">
      <div><dt>Signal before entry</dt><dd>{c.regime}</dd></div>
      <div><dt>{c.status==='Skipped' && c.symbol?'Proposed asset':'Asset'}</dt><dd>{c.symbol ?? 'Cash'}</dd></div>
      {c.seconds!==null && <div><dt>Planned sale</dt><dd>After {c.seconds}s</dd></div>}
      {c.predicted!==null && <div><dt>Forecast net</dt><dd>{aud(c.predicted)}</dd></div>}
      {c.probability!==null && <div><dt>Profit chance if filled</dt><dd>{pct(Number(c.probability))}</dd></div>}
      <div><dt>Fees paid</dt><dd>{aud(c.fees)}</dd></div>
      <div><dt>{open?'Open estimate':c.status==='Sold'?'Realised net':'Account net'}</dt>
        <dd className={signed(Number(c.net))}>{aud(c.net)}</dd></div>
    </dl>
    {open && <p className="caption">{c.status==='Unfilled' && 'The sale did not fill. '}
      This position remains open at the end of the episode.</p>}
    {c.status==='Skipped' && <p className="caption">The account stayed in cash. No trade or profit was recorded.</p>}
    <p className="caption">The condition above describes the outcome. Only earlier signals were available before entry.</p>
  </section>;
}

export function ForecastReview({selected,windowSize}: {selected: Standing; windowSize: number}) {
  const bands = reliability(selected.cases);
  const recent = selected.cases.slice(-windowSize);
  const count = bands.reduce((n,b)=>n+b.count,0);
  const errors = deterioration(selected.cases,windowSize);
  return <div className="tiles race-diagnostics">
    <section className="card" aria-label="Forecast reliability">
      <h2><Icon name="target"/> Probability checks · {selected.name}</h2>
      <p className="caption">Compare the average predicted chance of profit with the fraction of profitable sales.
        Only completed sales with a forecast count ({count} of {selected.sold}). Small samples can mislead.</p>
      <div className="race-bands">
        {bands.map(b=><div key={b.label}>
          <strong>{b.label}</strong>
          <small>{b.wins} wins / {b.count} sales</small>
          <div className="race-rate">Predicted <b>{pct(b.estimate)}</b></div>
          <div className="race-meter">{b.estimate!==null && <span style={{width:b.estimate*100+'%'}}/>}</div>
          <div className="race-rate">Observed <b>{pct(b.observed)}</b></div>
          <div className="race-meter observed">{b.observed!==null && <span style={{width:b.observed*100+'%'}}/>}</div>
        </div>)}
      </div>
    </section>
    <section className="card" aria-label="Loss alert history">
      <div className="card-head">
        <h2><Icon name="pulse"/> Deterioration</h2>
        {selected.current.alert && <span className="badge">Loss alert</span>}
      </div>
      <div className="race-window">
        {recent.map(c=><span className={c.alert?'flag':''} key={c.id} role="img"
          aria-label={'Episode '+c.id+(c.alert?' alert':' no alert')}>{c.id}{c.alert?'!':''}</span>)}
      </div>
      <p className="caption">{recent.length<windowSize ? 'Waiting for the first full window.' :
        selected.current.alert ? 'This window ends on an alert.' : 'No alert at this episode.'}
        {' '}{selected.alerts} flagged episodes so far.</p>
      <p className="caption">A full window of {windowSize} episodes flags a realised loss across two or more sales.
        Flagged primary and challenger models sit out the next adaptive choice. The primary stays fixed.</p>
    </section>
    <section className="card full race-errors" aria-label="Forecast error by window">
      <div className="card-head">
        <h2><Icon name="line"/> Forecast error · {selected.name}</h2>
        {errors.alert===null ? <span className="caption">Insufficient evidence</span> :
          errors.alert ? <span className="badge">Forecast alert</span> :
            <span className="caption">No forecast alert</span>}
      </div>
      <div className="race-error-grid">
        {[errors.previous,errors.latest].map((w,i)=><div key={i}>
          <strong>{i===0?'Previous':'Latest'} · {w.length} / {windowSize} episodes</strong>
          <div className="race-rate">Mean absolute error <b>{aud(w.mae===null ? null : String(w.mae))}</b></div>
          <small>{w.count} scored {w.count===1?'sale':'sales'}</small>
        </div>)}
        <p className="caption">Each complete window needs at least two sales with a net forecast.
          An alert means the average absolute error exceeds 1.5 times the previous value and rose by at least AUD 0.01.
          This alert never changes model selection.</p>
      </div>
    </section>
  </div>;
}

export function Leaderboard({rows,selected,select}: {
  rows:Standing[]; selected:Standing; select:(uid:string)=>void;
}) {
  return <section className="card ml-results race-table" aria-label="Competition standings">
    <h2><Icon name="compare"/> Model rankings · Through episode {selected.current.id}</h2>
    <p className="caption">Select a version to inspect it. Rank uses mean net after costs including open estimates.
      Realised total, wins and profit factor use completed sales only. No promotion or qualification.</p>
    <p className="caption ml-scroll-cue">Scroll sideways for results, fees and risk.</p>
    <div className="scroll" role="region" tabIndex={0} aria-label="Ranked accounts">
      <table>
        <thead><tr>{['Model','Mean net','Realised total','Sold','Open','Wins','Profit factor','Fees paid',
          'Max drawdown','Loss alert'].map(h=><th key={h} scope="col">{h}</th>)}</tr></thead>
        <tbody>{rows.map(r=><tr key={r.uid} className={r===selected?'chosen':''}>
          <th scope="row">
            <button aria-pressed={r===selected} onClick={()=>select(r.uid)}>
              <span>{r.rank}</span><span>{r.name}<small>{r.uid}</small></span>
            </button>
          </th>
          <td className={signed(r.mean)}>{aud(String(r.mean))}</td>
          <td className={signed(r.realised)}>{aud(String(r.realised))}</td>
          <td>{r.sold}</td><td>{r.open}</td><td>{r.wins}</td>
          <td>{r.factor===null?'Undefined':r.factor.toFixed(2)}</td>
          <td>{aud(String(r.fees))}</td><td>{r.drawdown.toFixed(3)}%</td>
          <td>{r.current.alert?<span className="badge">Flagged</span>:'—'}</td>
        </tr>)}</tbody>
      </table>
    </div>
    <p className="caption">Profit factor divides total gains by the size of losses and is undefined without losses.
      Drawdown shows the largest decline from a peak within any single episode. Net already includes costs.</p>
  </section>;
}
