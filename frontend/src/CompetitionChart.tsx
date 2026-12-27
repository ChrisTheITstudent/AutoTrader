import type { Standing } from './competition';
import { aud } from './ExitChart';
import { Icon } from './Icon';

export function signed(n: number) {
  return n>0 ? 'up' : n<0 ? 'down' : '';
}

type Props = { selected: Standing; primary: Standing; length: number; seek: (count: number)=>void };

export function CompetitionChart({selected,primary,length,seek}: Props) {
  const count = selected.curve.length;
  const same = selected.uid===primary.uid;
  // Scale and both traces use only observations at or before the cursor.
  const peak = Math.max(...[...selected.curve,...primary.curve].map(Math.abs));
  const bound = Math.max(1,Math.ceil(peak*1.1/.01))*.01;
  const x = (i:number) => i/Math.max(length-1,1)*100;
  const y = (n:number) => 50-50*n/bound;
  const line = (row:Standing) => row.curve.map((v,i)=>x(i)+','+y(v)).join(' ');
  const left = x(count-1)+'%';
  const labels = new Set([0,1,2,3,4].map(i=>Math.round((length-1)*i/4)));
  return <section className="card race-chart" aria-label="Running mean comparison">
    <div className="card-head">
      <div>
        <div className="overline">Running mean <span>/</span> AUD per episode</div>
        <h2><Icon name="line"/>{selected.name}</h2>
      </div>
      <span className="race-rank">Rank {selected.rank}</span>
    </div>
    <div className="hero">
      <strong className={signed(selected.mean)}>{aud(String(selected.mean))}</strong>
      {!same && <span className="caption">vs primary {aud(String(primary.mean))}</span>}
    </div>
    <div className="race-key">
      <span>{same ? 'Primary' : selected.name}</span>
      {!same && <span className="race-primary">Primary</span>}
      <span className="race-zero">Cash · $0</span>
      {selected.alerts>0 && <span className="race-alert">Loss alert</span>}
    </div>
    <div className="plot race-plot" role="slider" tabIndex={0}
      aria-label="Inspect competition episode" aria-valuemin={1} aria-valuemax={length}
      aria-valuenow={count} aria-valuetext={'Through episode '+count+' · '+selected.name+' mean net '+aud(String(selected.mean))}
      onKeyDown={e=>{
        const keys:Record<string,number> = {
          ArrowLeft:count-1,ArrowRight:count+1,ArrowDown:count-1,ArrowUp:count+1,
          Home:1,End:length,PageDown:count-6,PageUp:count+6,
        };
        if (Object.hasOwn(keys,e.key)) {
          e.preventDefault();
          seek(Math.min(length,Math.max(1,keys[e.key]!)));
        }
      }}
      onPointerDown={e=>{
        const rect=e.currentTarget.getBoundingClientRect();
        const ratio = Math.min(1,Math.max(0,(e.clientX-rect.left)/rect.width));
        seek(1+Math.round(ratio*(length-1)));
      }}>
      {[0,1,2,3,4].map(i=><span key={i} className="ylabel" style={{top:i*25+'%'}}>
        {(bound*(1-i/2)).toFixed(3)}</span>)}
      <svg viewBox="0 0 100 100" aria-hidden="true" preserveAspectRatio="none">
        {[0,25,75,100].map(at=><path key={at} d={'M0 '+at+'h100'} stroke="var(--edge)"
          vectorEffect="non-scaling-stroke"/>)}
        <path d="M0 50h100" stroke="var(--sub)" strokeDasharray="2 4" vectorEffect="non-scaling-stroke"/>
        <polyline points={line(selected)} fill="none" stroke="var(--brand)" strokeWidth="2.5"
          strokeLinejoin="round" vectorEffect="non-scaling-stroke"/>
        {!same && <polyline points={line(primary)} fill="none" stroke="var(--against)" strokeWidth="2"
          strokeDasharray="6 5" vectorEffect="non-scaling-stroke"/>}
      </svg>
      {[...labels].map(i=><span className="xlabel" key={i} style={{left:x(i)+'%'}}>{i+1}</span>)}
      <div className="crosshair" style={{left}}/>
      {!same && <i className="race-primary" style={{left,top:y(primary.mean)+'%'}}/>}
      <i style={{left,top:y(selected.mean)+'%'}}/>
      {selected.cases.map((c,i)=>c.alert &&
        <span className="race-alert" key={c.id} style={{left:x(i)+'%'}}/>)}
    </div>
    <p className="caption">Select a point or use the arrow keys. Each episode starts with a fresh AUD 50.
      The line averages results including open estimates. There is no compounding.</p>
    <div className="stats">
      <div>Realised total<b className={signed(selected.realised)}>{aud(String(selected.realised))}</b></div>
      <div>Sold / open<b>{selected.sold} / {selected.open}</b></div>
      <div>Profit factor<b>{selected.factor===null ? 'Undefined' : selected.factor.toFixed(2)}</b></div>
    </div>
  </section>;
}
