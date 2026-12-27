import { useId, useState } from 'react';
import { Icon } from './Icon';
import { money, stamp, start, units, type Snapshot } from './replay';

export function Curve({s, precision}: {s: Snapshot; precision: number}) {
  const [daily, setDaily] = useState(s.id==='btc' || s.id==='eth');
  const [hover, setHover] = useState<number>();
  const uid = useId();
  const indexes = daily ? [0, ...Array.from({length: 24}, (_,i) => i+20)]
    : Array.from({length:20}, (_,i)=>i);
  const known = indexes.filter(i=>i <= s.index);
  const values = known.map(i=>units(s.book.points[i]!));
  const lo = Math.min(...values, start);
  const hi = Math.max(...values, start);
  const pad = Math.max((hi-lo)*0.16, start/5000);
  const top = hi+pad, range = top-lo+pad;
  const x = (i:number) => i*1000/(indexes.length-1);
  const y = (v:number) => (top-v)*180/range;
  const line = values.map((v,i) => (i ? 'L':'M') + x(i) + ' ' + y(v)).join(' ');
  const last = values.length-1;
  const mark = Math.min(hover ?? last,last);
  const selected = known[mark]!;
  const value = values[mark]!;
  const colour = values[last]! < start ? 'down' : 'up';
  const tickLabels = daily ? ['0h','6h','12h','18h','24h'] : ['0s','2s','4s','6s','8s','9.5s'];
  const pos = (i:number) => daily ? i*6 : Math.min(19,i*4);
  const percent = (n:number) => String(n) + '%';
  return <>
    <div className="card-head">
      <h2><Icon name="line"/> Account equity</h2>
      <div className="switcher" aria-label="Chart range" role="group">
        <button aria-pressed={!daily} onClick={()=>{setHover(undefined); setDaily(false)}}>Opening</button>
        <button aria-pressed={daily} onClick={()=>{setHover(undefined); setDaily(true)}}>Day</button>
      </div>
    </div>
    <div className="hero">
      <strong>{money(s.equity,precision)}</strong>
      <span className={'delta '+(s.net < 0 ? 'down' : 'up')}>{money(s.net,precision,true)} · {(100*s.net/start).toFixed(2)}%</span>
    </div>
    <div className="caption">AUD at replay mark · Started at $50.00 · Includes estimated exit value</div>
    <div className={'plot '+colour} role="slider" tabIndex={0} aria-label="Inspect recorded equity marks"
      aria-valuemin={0} aria-valuemax={last} aria-valuenow={mark}
      aria-valuetext={stamp(s.day.times[selected]!)+' '+money(value,precision)}
      onKeyDown={e=>{
        if (['ArrowLeft','ArrowRight','Home','End'].includes(e.key)) {
          e.preventDefault();
          setHover(e.key==='Home' ? 0 : e.key==='End' ? last : Math.max(0, Math.min(last,mark+(e.key==='ArrowRight'?1:-1))));
        }
      }}
      onBlur={()=>setHover(undefined)} onPointerLeave={()=>setHover(undefined)}
      onPointerMove={e=>{const rect=e.currentTarget.getBoundingClientRect();
        setHover(Math.max(0,Math.round((indexes.length-1)*(e.clientX-rect.left)/rect.width)))}}>
      {[0,1,2,3].map(i=><span key={i} className="ylabel" style={{top:percent(i*100/3)}}>
        {money(Math.round(top-range*i/3),3)}</span>)}
      <svg viewBox="0 0 1000 180" aria-hidden="true" preserveAspectRatio="none">
        <defs><linearGradient id={uid} x1="0" x2="0" y1="0" y2="1">
          <stop offset="0%" stopColor="currentColor" stopOpacity=".26"/>
          <stop offset="100%" stopColor="currentColor" stopOpacity=".015"/>
        </linearGradient></defs>
        {[0,60,120,180].map(n=><path key={n} d={'M0 '+n+'h1000'} stroke="var(--edge)"/>)}
        <path d={'M0 '+y(start)+'h1000'} stroke="var(--sub)" strokeDasharray="4 6" opacity=".7"/>
        <path d={line+' L'+x(last)+' 180 H0 Z'} fill={'url(#'+uid+')'}/>
        <path d={line} stroke="currentColor" fill="none" strokeWidth="2.5" vectorEffect="non-scaling-stroke" strokeLinejoin="round"/>
      </svg>
      {tickLabels.map((t,i)=><span key={t} className="xlabel" style={{left:percent(x(pos(i))/10)}}>{t}</span>)}
      {hover !== undefined && <div className="crosshair" style={{left:percent(x(mark)/10)}}>
        <b className={x(mark)>510?'left':''}>{stamp(s.day.times[selected]!)} · {money(value,precision)}</b>
      </div>}
      <i style={{left:percent(x(mark)/10), top:percent(y(value)*100/180)}}/>
    </div>
    {selected !== s.index && hover===undefined && values[last]!==s.equity &&
      <p className="caption">Chart ends at {stamp(s.day.times[selected]!)} · {money(values[last]!,precision)}</p>}
    <p className="caption">{daily ? 'Hourly marks plus close. Intrahour swings are omitted.' :
      'First 9.5 seconds · Half-second marks'} · {hover===undefined?'Hover or use arrow keys':'Inspecting recorded marks'}</p>
    <div className="stats">
      <div>Realised P&amp;L<b className={s.realised < 0?'down':s.realised>0?'up':''}>{money(s.realised,precision,true)}</b></div>
      <div>Fees paid<b>{money(s.fees,precision)}</b></div>
      <div>Max drawdown<b>{s.complete ? Number(s.book.drawdown).toFixed(3)+'%' : 'At close'}</b></div>
    </div>
  </>;
}
