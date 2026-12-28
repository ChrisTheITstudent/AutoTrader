import { useEffect, useState } from 'react';
import { continuation, examples, type Interval, type IntervalPoint } from './continuation';
import type { Reply } from './late';
import { aud, brisbane } from './orders';
import './continuation.css';

const states = {
  marked: 'Verified valuation', gap: 'Missing evidence', emergency: 'Emergency stop',
  suspended: 'Daily suspension', drawdown: 'Drawdown stop',
};

function description(p: IntervalPoint) {
  return `Record ${p.seq}, ${brisbane(p.at)} AEST, ${states[p.status]}, equity ${aud(p.equity)}, peak ${aud(p.peak)} AUD`;
}

export function IntervalChart({row}: {row: Interval}) {
  const [index, select] = useState(0);
  const points = row.points;
  const point = points[index]!;
  const marks = points.map(p => p.equity === null ? null : Number(p.equity));
  const known = marks.filter(n => n !== null);
  const low = Math.min(50, ...known);
  const high = Math.max(50, ...known);
  const x = (i: number) => (i + 0.5) * 100 / points.length;
  const y = (n: number) => high === low ? 41 : 66 - 50 * (n - low) / (high - low);
  // Missing observations and the old six-second window never join the new marks.
  const line = marks.map((v, i) => v === null ? '' :
    (i > 0 && marks[i-1] !== null ? 'L' : 'M') + x(i) + ' ' + y(v)).join(' ');

  return <section className="interval-chart" aria-label="Next interval equity">
    <div className="interval-heading">
      <strong className={point.status === 'marked' ? 'up' : 'down'}>{states[point.status]}</strong>
      <span className="mono">{brisbane(point.at)} AEST</span>
      <span>Record {point.seq} of {points.length}</span>
    </div>
    <dl className="interval-values">
      <div><dt>Equity · AUD</dt><dd>{aud(point.equity)}</dd></div>
      <div><dt>Peak · AUD</dt><dd>{aud(point.peak)}</dd></div>
    </dl>
    <div className="interval-plot">
      <svg aria-hidden="true" viewBox="0 0 100 100" preserveAspectRatio="none">
        <line x2="100" y1={y(50)} y2={y(50)} stroke="var(--sub)" strokeDasharray="4 4"/>
        <path d={line} stroke="var(--brand)" fill="none" strokeWidth="2"/>
      </svg>
      {points.map((p, i) => <button key={p.seq} type="button" aria-label={description(p)}
        aria-pressed={i === index} onClick={() => select(i)}>
        <span className={p.status === 'marked' ? 'up' : 'down'}
          style={{top:(p.equity === null ? 41 : y(Number(p.equity)))+'%'}}>
          {p.equity === null ? '×' : '●'}
        </span>
        <small>{p.seq}</small>
      </button>)}
    </div>
    <input type="range" min="1" max={points.length} value={point.seq}
      aria-label="Inspect continuation record" aria-valuetext={description(point)}
      onChange={e => select(e.currentTarget.valueAsNumber - 1)}/>
    <p className="caption">Select a record or use the arrow keys. Marks are 500 ms apart.
      The dashed line shows AUD 50.{known.length < points.length && ' A cross marks a missing valuation.'}</p>
    <dl className="facts">
      <div><dt>Cash</dt><dd>{aud(row.cash)}</dd></div>
      <div><dt>Held</dt><dd>{row.quantity} {row.asset.slice(0,3)}</dd></div>
      <div><dt>Fees paid</dt><dd>{aud(row.fees)}</dd></div>
      <div><dt>Next interval change</dt><dd>{aud(row.net)}</dd></div>
    </dl>
    <p className="caption">{row.net === null
      ? 'The interval ended early. Its return is withheld.'
      : 'The change compares the first and last valuations. An open holding uses estimated sale proceeds.'}
      {' '}No new orders or qualification credit.</p>
  </section>;
}

export function IntervalLab({cases}: {cases: Interval[]}) {
  const [outcome, choose] = useState('filled');
  const [path, show] = useState('ordinary');
  const options = cases.filter(r => r.outcome === outcome);
  const row = options.find(r => r.path === path)!;
  return <>
    <p className="caption">The gap before the first fresh valuation remains. The original result stays unavailable.
      Each example follows one verified reply in a separate simulation.</p>
    <div className="interval-options">
      <label>Settlement outcome
        <select aria-label="Settlement outcome" value={outcome}
          onChange={e => {choose(e.currentTarget.value); show('ordinary');}}>
          <option value="filled">If filled</option>
          <option value="cancelled">If cancelled</option>
        </select>
      </label>
      <label>Continuation example
        <select aria-label="Continuation example" value={path} onChange={e => show(e.currentTarget.value)}>
          {options.map(r => <option key={r.path} value={r.path}>{examples[r.path]}</option>)}
        </select>
      </label>
    </div>
    <IntervalChart key={row.receipt} row={row}/>
  </>;
}

function VerifiedInterval({replies}: {replies: Reply[]}) {
  const [cases, setCases] = useState<Interval[]>();
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let active = true;
    continuation(replies).then(rows => { if (active) setCases(rows); }, () => { if (active) setFailed(true); });
    return () => { active = false; };
  }, [replies]);
  if (failed) return <p role="alert" className="error">The next interval could not be verified. Reopen a trusted local copy.</p>;
  return cases ? <IntervalLab cases={cases}/> : <p role="status">Checking the next interval…</p>;
}

export function ContinuationPanel({replies}: {replies: Reply[]}) {
  const [opened, setOpened] = useState(false);
  return <details className="continuation" onToggle={e => { if (e.currentTarget.open) setOpened(true); }}>
    <summary>Next interval</summary>
    {opened && <VerifiedInterval replies={replies}/>}
  </details>;
}
