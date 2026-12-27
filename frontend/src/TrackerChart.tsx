import { useState } from 'react';
import { money, stamp, start, titles, type Snapshot } from './replay';
import { observed, percent, posted, signed, type Metric } from './trackerMath';

interface ChartProps {
  selected: Snapshot;
  comparison?: Snapshot;
  cursor: number;
  gaps: number[];
  stops: number[];
  inspect: (i:number | null) => void;
}

function format(metric:Metric, value:number | null) {
  if (value === null) return 'Unavailable';
  if (metric === 'Drawdown') return percent(value);
  return metric === 'Equity' ? money(value) : signed(value);
}

export function TrackerChart({selected, comparison, cursor, gaps, stops, inspect}:ChartProps) {
  const [metric, setMetric] = useState<Metric>('Equity');
  const [range, setRange] = useState(0);
  const {day, index} = selected;
  const stampAt = (i:number) => stamp(day.times[i]!);
  // Keep a pinned point visible while the latest mark advances.
  const from = range ? Math.max(0, Math.min(cursor, index - range + 1)) : 0;
  const to = range ? Math.min(index, from + range - 1) : index;
  const marks = day.times.slice(from, to + 1).map((_, offset) => from + offset);
  const series = (comparison ? [selected, comparison] : [selected]).map(s => {
    const values = observed(s, gaps);
    return { id: s.id, points: marks.map(i => values[i]?.[metric] ?? null) };
  });
  const reference = metric === 'Equity' ? start : 0;
  const visible = series.flatMap(line => line.points.filter(value => value !== null));
  const low = Math.min(reference, ...visible);
  const high = Math.max(reference, ...visible);
  const span = high - low || (metric === 'Drawdown' ? 0.001 : start / 1000);
  const x = (i:number) => to === from ? 50 : 100 * (i - from) / (to - from);
  const y = (value:number) => 89 - 78 * (value - low) / span;
  const fills = posted(selected);
  const eventAt = (i:number) => {
    const fill = fills.find(f => f.i === i);
    const order = fills.find(f => f.request === i);
    return [
      gaps.includes(i) && 'Gap in market values',
      stops.includes(i) && 'Stop drill',
      order && order.side + ' request linked to a confirmed fill',
      fill && fill.side + ' fill · ' + fill.quantity + ' ' + fill.symbol + ' at ' + fill.price + ' USDT',
    ].filter(Boolean).join(' · ');
  };
  const pointLabel = (i:number) => [
    stampAt(i) + ' AEST', ...series.map(line =>
      titles[line.id] + ' ' + metric + ' ' + format(metric, line.points[i - from]!)), eventAt(i),
  ].filter(Boolean).join(' · ');

  return <>
    <div className="tv-tools">
      <div className="switcher" aria-label="Chart metric" role="group">
        {(['Equity', 'Net P&L', 'Drawdown'] as const).map(option =>
          <button key={option} aria-pressed={metric === option} onClick={() => setMetric(option)}>{option}</button>)}
      </div>
      <label>Chart range
        <select value={range} onChange={e => setRange(Number(e.target.value))}>
          <option value={0}>All observations</option>
          <option value={12}>12 observations</option>
          <option value={6}>6 observations</option>
        </select>
      </label>
    </div>
    <div className="tv-key">
      {series.map(line => <strong key={line.id}>
        {titles[line.id]} {format(metric, line.points[cursor - from]!)}
      </strong>)}
      <span>{stampAt(cursor)} AEST · {cursor === index ? 'Latest' : 'Historical point'}</span>
    </div>
    <div className="tv-chart">
      <span className="tv-axis" style={{top:'11%'}}>{format(metric, high === low ? low + span : high)}</span>
      <span className="tv-axis" style={{top:'89%'}}>{format(metric, low)}</span>
      <div className="tv-plot" role="img" aria-label={pointLabel(cursor)}
        onClick={e => {
          const rect = e.currentTarget.getBoundingClientRect();
          const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
          inspect(from + Math.round(ratio * (to - from)));
        }}>
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
          {[11, 37, 63, 89].map(t => <line key={t} x2="100" y1={t} y2={t} stroke="var(--edge)"/>)}
          <line x2="100" y1={y(reference)} y2={y(reference)} stroke="#a1afc1" strokeDasharray="4 4"/>
          {series.map(({id, points}, n) =>
            <path key={id} stroke={n ? '#bca4ff' : 'var(--brand)'} strokeWidth={n ? 2 : 2.75}
              strokeDasharray={n ? '6 4' : undefined} fill="none" strokeLinejoin="round"
              d={points.map((value, j) => value === null ? '' :
                (j === 0 || points[j - 1] === null ? 'M' : 'L') + x(from+j) + ' ' + y(value)).join(' ')} />)}
          <line x1={x(cursor)} x2={x(cursor)} y2="100" stroke="#eef4fa"/>
        </svg>
        {marks.map((i, j) => <div className="tv-mark" key={i} title={pointLabel(i)} style={{left:x(i)+'%'}}>
          {gaps.includes(i) && <span className="tv-gap">×</span>}
          {series.map(({id, points}, n) => {
            const value = points[j]!;
            return value === null ? null : <i key={id} className={n ? 'tv-secondary' : ''}
              data-selected={cursor === i} style={{top:y(value)+'%'}}/>;
          })}
          {fills.some(f => f.request === i) && <b>◇</b>}
          {fills.filter(f => f.i === i).map(f =>
            <b key={f.order} className={f.side === 'buy' ? 'up' : 'down'}>{f.side === 'buy' ? '▲' : '▼'}</b>)}
          {stops.includes(i) && <b className="tv-stop">■</b>}
        </div>)}
      </div>
    </div>
    <div className="tv-times"><span>{stampAt(from)}</span><span>AEST</span><span>{stampAt(to)}</span></div>
    <div className="tv-tools">
      <input type="range" aria-label="Inspect observation" aria-valuetext={pointLabel(cursor)}
        min={0} max={index} value={cursor} onChange={e => inspect(Number(e.target.value))}/>
      <button onClick={() => inspect(null)}>Follow latest</button>
    </div>
    {eventAt(cursor) && <p className="tv-event">{eventAt(cursor)}</p>}
    <p className="caption">Selected account · ◇ request once confirmed · <span className="up">▲ buy</span>
      {' · '}<span className="down">▼ sell</span> · ■ stop drill · × unavailable.
      {' '}{metric === 'Equity' ? 'Dashed reference at AUD $50.' : metric === 'Net P&L'
        ? 'Zero means AUD $50 equity.' : 'Zero means at the observed peak. Larger percentages mean deeper losses.'}
      {' '}Select a point or use arrow keys on the slider. Marks are evenly spaced by observation, with half-second samples then hourly checkpoints.</p>
  </>;
}
