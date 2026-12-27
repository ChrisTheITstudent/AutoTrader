import { useState, type PointerEvent } from 'react';
import { Icon } from './Icon';
import type { MidnightCase, MidnightPoint } from './midnight';
import './midnight-chart.css';

const actions = {
  request: 'Buy requested', pending: 'Awaiting fill', fill: 'Purchase filled',
  partial: 'Partial fill', mark: 'Valuation', refusal: 'Evidence refused', close: 'Day close',
};

// The synthetic clock uses Brisbane (UTC+10), independent of the device time zone.
function timestamp(point: MidnightPoint) {
  const local = new Date(point.at + 36_000_000).toISOString().slice(0, 23).replace('T', ' ');
  return (point.kind === 'refusal' ? 'Expected ' : '') + local + ' AEST';
}

function status(points: MidnightPoint[], i: number) {
  const p = points[i]!;
  if (p.stop) return p.stop === 'emergency' ? 'Emergency stop' : 'Drawdown stop';
  if (p.suspended) return 'Daily suspension';
  if (p.kind === 'close') return 'Day ' + points.slice(0, i+1).filter(q => q.kind === 'close').length + ' close';
  if (p.kind === 'mark' && points[i-1]?.kind === 'close' && points[i-1]?.at === p.at) {
    return 'New-day price';
  }
  return actions[p.kind];
}

export function MidnightChart({item}: {item: MidnightCase}) {
  const {points, asset} = item;
  const last = points.length - 1;
  const [cursor, setCursor] = useState(() =>
    item.complete ? points.findIndex(p => p.kind === 'close') : last);
  const index = cursor >= 0 && cursor <= last ? cursor : last;
  const point = points[index]!;
  const seek = (i: number) => setCursor(Math.min(last, Math.max(0, i)));
  const inspect = (e: PointerEvent<HTMLDivElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    if (rect.width) seek(Math.round((e.clientX - rect.left) / rect.width * last));
  };
  const values = points.map(p => p.kind === 'refusal' || p.equity === null ? null : Number(p.equity));
  const known = values.filter(n => n !== null);
  const low = Math.min(50, ...known);
  const high = Math.max(50, ...known);
  const span = high - low || 0.01;
  const x = (i: number) => 100 * i / Math.max(last, 1);
  const y = (v: number) => 90 - 80 * (v - low) / span;
  const line = values.map((v, i) => {
    if (v === null) return '';
    const joined = i > 0 && values[i-1] !== null && points[i-1]!.seq + 1 === points[i]!.seq;
    return (joined ? 'L' : 'M') + x(i) + ' ' + y(v);
  }).join(' ');
  const equity = values[index] === null ? 'Unavailable' : '$' + point.equity;
  const label = status(points, index);
  const ticks = new Set([0, 1, 2, 3, 4].map(n => Math.round(n * last / 4)));
  const details = [
    [point.kind === 'close' ? 'Next opening' : 'Day opening', '$' + point.opening],
    ['Cash', '$' + point.cash], ['Fees paid', '$' + point.fees],
    ['Held', point.held + ' ' + asset], ['Peak', '$' + point.peak],
  ];

  return <section className="card mn-chart" aria-label="Midnight equity chart">
    <div className="card-head">
      <h2><Icon name="line"/>Equity by record</h2>
      <span className="mono">M4 record {point.seq} of {points[last]!.seq}</span>
    </div>
    <div className="mn-readout">
      <strong>{equity}</strong>
      <span className={point.stop || point.suspended || values[index] === null ? 'down' : ''}>{label}</span>
    </div>
    <p className="caption">{timestamp(point)} · Brisbane</p>
    <div className="mn-plot" role="slider" tabIndex={0} aria-label="Inspect midnight record"
      aria-valuemin={points[0]!.seq} aria-valuemax={points[last]!.seq} aria-valuenow={point.seq}
      aria-valuetext={`M4 record ${point.seq}, ${label}, ${timestamp(point)}, equity ${equity} AUD`}
      onKeyDown={e => {
        const keys: Record<string, number> = {
          ArrowLeft: index-1, ArrowDown: index-1, ArrowRight: index+1, ArrowUp: index+1,
          Home: 0, End: last, PageUp: index+5, PageDown: index-5,
        };
        if (Object.hasOwn(keys, e.key)) {
          e.preventDefault();
          seek(keys[e.key]!);
        }
      }}
      onPointerDown={e => {
        e.currentTarget.focus({preventScroll:true});
        e.currentTarget.setPointerCapture(e.pointerId);
        inspect(e);
      }}
      onPointerMove={e => {
        if (e.currentTarget.hasPointerCapture(e.pointerId)) inspect(e);
      }}>
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        {[10, 30, 50, 70, 90].map(t => <line key={t} x2="100" y1={t} y2={t} stroke="var(--edge)"/>)}
        <line y1={y(50)} y2={y(50)} x2="100" stroke="var(--sub)" strokeDasharray="4 5"/>
        <path d={line} fill="none" stroke="var(--brand)" strokeWidth="2.5" strokeLinejoin="round"/>
        <line x1={x(index)} x2={x(index)} y2="100" stroke="var(--ink)"/>
      </svg>
      {[0, 1, 2].map(i => <span className="ylabel" key={i} style={{top:(10+i*40)+'%'}}>
        {(low + span * (1 - i/2)).toFixed(3)}</span>)}
      {[...ticks].map(i => <span key={i} className="xlabel" style={{left:x(i)+'%'}}>{points[i]!.seq}</span>)}
      {values.map((v, i) => {
        const p = points[i]!;
        const marker = p.stop || p.suspended ? 'stop' : p.kind === 'close' ? 'close' :
          points[i-1]?.kind === 'close' ? 'price' : 'mark';
        return v === null
          ? <span key={p.seq} className="mn-gap" style={{left:x(i)+'%'}}>×</span>
          : <i key={p.seq} data-marker={marker} data-selected={i === index}
              style={{left:x(i)+'%',top:y(v)+'%'}}/>;
      })}
    </div>
    <div className="mn-jump" role="group" aria-label="Inspect key records">
      {points.map((p, i) => {
        if (p.kind !== 'close' && points[i-1]?.kind !== 'close' && i !== last) return null;
        return <button key={p.seq} type="button" aria-pressed={index === i}
          onClick={() => seek(i)}>
          <i data-marker={p.stop || p.suspended || p.kind === 'refusal' ? 'stop' :
            p.kind === 'close' ? 'close' : 'price'}/>
          {p.seq} · {status(points, i)}
        </button>;
      })}
    </div>
    <p className="caption">Tap a point or use the arrow keys. Spacing follows the M4 record sequence.
      The dashed line marks AUD 50.</p>
    <dl className="mn-facts">
      {details.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}
    </dl>
    <p className="caption">Synthetic AUD values. Equity includes the estimated sale of any open position.
      No real funds are used.</p>
  </section>;
}
