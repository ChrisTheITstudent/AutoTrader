import { aud } from './ExitChart';
import type { Episode, Study } from './ml';

// One symmetric scale across profiles and accounts. Round outwards to two cents.
export function netBound(data: Study) {
  const values=data.profiles.flatMap(p=>p.accounts).flatMap(a=>a.cases)
    .flatMap(e=>[e.net,e.predicted,e.actual]).filter(v=>v!==null);
  const peak=Math.max(...values.map(v=>Math.abs(Number(v))));
  return Math.max(1,Math.ceil(peak*1.1/0.02))*0.02;
}

// Each column is an independent trial. A skipped proposal can still have a
// matched outcome, but the account remains in cash. Never join adjacent trials.
export function MLChart({episodes,bound,index,inspect}: {
  episodes: Episode[]; bound: number; index: number; inspect: (index: number)=>void;
}) {
  const selected = episodes[index]!;
  const forecasts = episodes.some(e=>e.predicted!==null);
  const skipped = episodes.some(e=>e.status==='Skipped' && e.actual!==null);
  const open = episodes.some(e=>e.status==='Held' || e.status==='Unfilled');
  const y = (value: string) => (50 - 50*Number(value)/bound)+'%';
  const move = (i: number) => inspect(Math.max(0,Math.min(i,episodes.length-1)));
  return <>
    <div className="ml-key">
      <span>Account net</span>
      {open && <span className="marked">Open estimate</span>}
      {forecasts && <span className="estimate">Forecast</span>}
      {skipped && <span className="skipped">If taken</span>}
    </div>
    <div className="plot ml-plot" role="slider" tabIndex={0} aria-label="Inspect ML episode"
      aria-valuemin={1} aria-valuemax={episodes.length} aria-valuenow={selected.id}
      aria-valuetext={'Episode '+selected.id+' · '+selected.status+' · Net '+aud(selected.net)
        +(selected.predicted===null?'':' · Forecast '+aud(selected.predicted))
        +(selected.status==='Skipped' && selected.symbol!==null?' · If taken '+aud(selected.actual):'')}
      onKeyDown={e=>{
        const keys: Record<string,number> = {
          ArrowLeft:index-1, ArrowRight:index+1, ArrowDown:index-1, ArrowUp:index+1,
          Home:0, End:episodes.length-1, PageUp:index+6, PageDown:index-6,
        };
        if (Object.hasOwn(keys,e.key)) {
          e.preventDefault();
          move(keys[e.key]!);
        }
      }}
      onPointerDown={e=>{
        const rect=e.currentTarget.getBoundingClientRect();
        move(Math.floor((e.clientX-rect.left)*episodes.length/rect.width));
      }}>
      {[0,1,2,3,4].map(i=><div key={i} className={'ml-gridline'+(i===2?' zero':'')} style={{top:i*25+'%'}}>
        <span className="ylabel">{(bound*(1-i/2)).toFixed(2)}</span>
      </div>)}
      {episodes.map((e,i)=><div key={e.id} className={'ml-column'+(index===i?' selected':'')}>
        <span className={'ml-bar '+(Number(e.net)>0?'up':Number(e.net)<0?'down':'')
          +(e.status==='Held' || e.status==='Unfilled'?' marked':'')}
          style={{top:Number(e.net)>0 ? y(e.net) : '50%', height:50*Math.abs(Number(e.net))/bound+'%'}}/>
        {e.predicted!==null && <span className="estimate" style={{top:y(e.predicted)}}/>}
        {e.status==='Skipped' && e.actual!==null && <span className="skipped" style={{top:y(e.actual)}}/>}
        {(i===0 || e.id%6===0) && <span className="xlabel">{e.id}</span>}
      </div>)}
    </div>
    <p className="caption">Select an episode or use the arrow keys. Each bar starts from a fresh AUD 50.
      {skipped && ' Diamonds show the matched result of taking a skipped proposal.'}</p>
  </>;
}
