import type { Point, Run, Scenario } from './exits';

const currency = new Intl.NumberFormat('en-AU', {
  style:'currency', currency:'AUD', maximumFractionDigits:6,
});

export function aud(value: string | null) {
  return value === null ? 'Unavailable' : currency.format(Number(value));
}

export function seconds(at: number) {
  return at / 1000 + 's';
}

// An absent mark breaks the path. A floor only moves at a review.
export function trace(points: Point[], x: (at: number) => number, y: (net: string) => number,
  steps = false) {
  let connected = false;
  return points.map(({at,net}) => {
    if (net === null) {
      connected = false;
      return '';
    }
    const command = connected ? steps ? 'H' : 'L' : 'M';
    connected = true;
    return command + x(at) + (command==='H' ? 'V' : ' ') + y(net);
  }).join(' ');
}

export function ExitChart({scenario, run, index, inspect}: {
  scenario: Scenario; run: Run; index: number; inspect: (index: number)=>void;
}) {
  const {points, entry} = scenario;
  const {request, fill, reviews, realised} = run;
  const review = reviews[index];
  const floor = reviews.map(r=>({at:r.at, net:r.floor}));
  const visible = [...points, ...floor].flatMap(p=>p.net===null ? [] : [Number(p.net)]);
  const hi = Math.max(0,...visible,Number(realised)), lo = Math.min(0,...visible,Number(realised));
  const pad = Math.max((hi-lo)*.14,.01);
  const top = hi+pad, range = top-lo+pad;
  const x = (t: number) => 1000*(t-entry)/(points.at(-1)!.at-entry);
  const y = (n: string) => (top-Number(n))*200/range;
  const left = (at: number) => x(at)/10+'%';
  const position = (at: number, value: string) => ({left:left(at),top:y(value)/2+'%'});
  const end = fill ?? points.at(-1)!.at;
  const held = points.filter(p=>p.at<=end);
  const later = fill===null ? [] : points.filter(p=>p.at>=end);
  const first = points[0]!;
  const line = (marks: Point[], colour: string, dash?: string, stepped=false) =>
    <path d={trace(marks,x,y,stepped)} fill="none" stroke={colour} strokeDasharray={dash}
      strokeWidth={2.3} strokeLinejoin="round" vectorEffect="non-scaling-stroke"/>;
  return <>
    <div className="exit-key">
      <span>Net mark</span>
      {review?.mark!=null && <span className="observed">Mark used</span>}
      {floor.some(p=>p.net!==null) && <span className="floor">Trailing floor</span>}
      {later.length>1 && <span className="later">After sale · if held</span>}
    </div>
    <div className="plot exit-plot" {...(review ? {
      role:'slider', tabIndex:0, 'aria-label':'Inspect exit review', 'aria-valuemin':1,
      'aria-valuemax':reviews.length, 'aria-valuenow':index+1,
      'aria-valuetext':seconds(review.at)+' · '+review.action+' · '+aud(review.mark)+' at '+seconds(review.at-500),
      onKeyDown:(e:React.KeyboardEvent)=>{
        const keys: Record<string, number> = {ArrowLeft:index-1,ArrowRight:index+1,
          ArrowUp:index+1,ArrowDown:index-1,Home:0,End:reviews.length-1};
        if (Object.hasOwn(keys,e.key)) {
          e.preventDefault();
          inspect(Math.max(0, Math.min(keys[e.key]!,reviews.length-1)));
        }
      },
      onPointerDown:(e:React.PointerEvent<HTMLDivElement>)=>{
        const rect=e.currentTarget.getBoundingClientRect();
        const dx=(i:number)=>Math.abs(x(reviews[i]!.at)-(e.clientX-rect.left)*1000/rect.width);
        inspect(reviews.reduce((best,_,i)=>dx(i)<dx(best)?i:best,0));
      },
    } : {role:'img', 'aria-label':'Hold benchmark · net marks without sale requests'})}>
      {[0,1,2,3].map(i=><span key={i} className="ylabel" style={{top:i*100/3+'%'}}>
        {(top-range*i/3).toFixed(3)}</span>)}
      <svg viewBox="0 0 1000 200" aria-hidden="true" preserveAspectRatio="none">
        {[0,1,2,3].map(i=><path key={i} d={'M0 '+i*200/3+'h1000'} stroke="var(--edge)"/>)}
        <path d={'M0 '+y('0')+'h1000'} stroke="var(--sub)" opacity=".55" strokeDasharray="3 6"/>
        {line(held,'var(--brand)')}
        {line(later,'var(--sub)','5 5')}
        {line(floor,'var(--floor)',undefined,true)}
      </svg>
      {[entry,7000,12000,points.at(-1)!.at].map(t=>
        <span className="xlabel" key={t} style={{left:left(t)}}>{seconds(t)}</span>)}
      {review && review.at!==request && <div className="crosshair" style={{left:left(review.at)}}/>}
      {review?.mark!=null && <i className="observed" style={position(review.at-500, review.mark)}/>}
      {floor.map(p=>p.net===null ? null :
        <i key={p.at} className="floor" style={position(p.at,p.net)}/>)}
      {first.net!==null && <i className="bought" style={position(entry,first.net)}/>}
      {request!==null && <div className="exit-request" style={{left:left(request)}}/>}
      {fill!==null && realised!==null && <i className="sold" style={position(fill,realised)}/>}
    </div>
    <div className="exit-events">
      <span className="bought">Bought {seconds(entry)}</span>
      <span className={request===null?'':'requested'}>
        {request===null ? 'No sell request' : 'Requested '+seconds(request)}</span>
      <span className={fill===null?'':'sold'}>
        {fill===null ? 'No sale' : 'Sold '+seconds(fill)}</span>
    </div>
    <p className="caption">Seconds from scenario start. The net mark estimates profit after exit costs.
      {review && ' Select a chart point or use arrow keys to inspect reviews.'}</p>
  </>;
}
