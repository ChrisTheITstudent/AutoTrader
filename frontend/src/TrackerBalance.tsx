import { money, snapshot, stamp, start, titles, type Snapshot } from './replay';

interface BalanceProps {
  selected: Snapshot;
  cursor: number;
  gaps: number[];
  halted: boolean;
  status: 'preview' | 'following' | 'complete';
  inspect: (i:number | null) => void;
}

const labels = {preview:'Preview', following:'Follow local', complete:'Completed history'};

// Snapshot values come from the checked synthetic ledger. A missing market
// mark hides both estimates even when the previous position was empty.
export function balances(selected:Snapshot, gaps:readonly number[]) {
  const {day, id, index} = selected;
  return day.times.slice(0, index + 1).map((_, i) => {
    const s = snapshot(day, id, i);
    const missing = gaps.includes(i);
    return {worth:missing ? null : s.equity, cash:s.cash, asset:missing ? null : s.inventory};
  });
}

const lines = [
  {id:'worth', label:'Net worth', dash:undefined},
  {id:'cash', label:'Available AUD', dash:'8 5'},
  {id:'asset', label:'Asset value', dash:'1 5'},
] as const;

export function TrackerBalance({selected, cursor, gaps, halted, status, inspect}:BalanceProps) {
  const {index, day, id} = selected;
  const points = balances(selected, gaps);
  const at = points[cursor]!;
  const historical = cursor < index;
  const time = stamp(day.times[cursor]!) + ' AEST';
  const mode = historical ? 'Historical' : 'Latest';
  const text = (value:number | null) => value === null ? 'Unavailable' : money(value);
  // All six pinned AUD 50 accounts fit on this fixed scale. Never rescale a
  // line independently or shift overlapping values away from their true level.
  const high = start * 6 / 5;
  const x = (i:number) => index ? 100*i/index : 50;
  const y = (value:number) => 100*(1-value/high);
  const pointLabel = [mode, time, ...lines.map(line => line.label+' '+text(at[line.id]))].join(' · ');

  return <section className="tv-balance" aria-label="Account value in AUD">
    <div className="tv-balance-head">
      <h2>{titles[id]} · AUD</h2>
      <span>Synthetic · {labels[status]}</span>
      {halted && <b>Drill halted</b>}
      {at.worth === null && <b>Market gap</b>}
      <span className="tv-balance-time" data-history={historical}>{mode} · {time}</span>
      {historical && <button onClick={() => inspect(null)}>Return to latest</button>}
    </div>
    <div className="tv-balance-body">
      <dl>
        {lines.map(({id:key, label}) => <div key={key} className={'tv-balance-'+key}>
          <dt>{label}</dt><dd>{text(at[key])}</dd>
        </div>)}
      </dl>
      <div className="tv-balance-plot">
        {[high, high/2, 0].map(value =>
          <span key={value} style={{top:y(value)+'%'}}>{money(value, 0)}</span>)}
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
          {[0, 50, 100].map(t => <line key={t} x2="100" y1={t} y2={t} stroke="var(--edge)"/>)}
          {points.map((point, i) => point.worth === null &&
            <line key={i} x1={x(i)} x2={x(i)} y2="100" stroke="#ff948e45" strokeWidth="6"/>)}
          <line x1={x(cursor)} x2={x(cursor)} y2="100" stroke="var(--sub)"/>
          {lines.map(({id:key, dash}) => <path key={key} className={'tv-balance-'+key}
            fill="none" stroke="currentColor" strokeDasharray={dash}
            strokeWidth={key === 'worth' ? 3.5 : 2.5} strokeLinejoin="round"
            strokeLinecap={key === 'asset' ? 'round' : 'butt'}
            d={points.map((point, i) => {
              const value = point[key];
              if (value === null) return '';
              return (i && points[i-1]![key] !== null ? 'L' : 'M') + x(i) + ' ' + y(value);
            }).join(' ')}/>)}
        </svg>
        {lines.map(({id:key}) => points.map((point, i) => {
          const value = point[key];
          // Keep isolated marks on either side of gaps visible, even at the first sample.
          if (value === null || (i !== cursor && i !== index &&
            (points[i-1]?.[key] != null || points[i+1]?.[key] != null))) return null;
          return <i key={key+i} className={'tv-balance-'+key} aria-hidden="true"
            style={{left:x(i)+'%', top:y(value)+'%'}}/>;
        }))}
        <input type="range" aria-label="Inspect account value" aria-valuetext={pointLabel}
          min={0} max={index} value={cursor} disabled={!index}
          onChange={e => inspect(Number(e.target.value))}/>
        <div className="tv-balance-axis"><span>Observation {cursor + 1} of {index + 1}</span>
          <span>{index ? 'Select a point' : 'First point'}</span></div>
      </div>
    </div>
    <p className="caption">Available AUD is posted cash. Asset value estimates sale proceeds after costs. Together they make up net worth.</p>
  </section>;
}
