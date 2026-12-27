import { useEffect, useRef, useState } from 'react';
import { validCode } from './diagnostics';
import type { Evidence } from './replay';
import { follow, type Reading } from './trackerFeed';
import { TrackerView } from './TrackerView';
import { Icon } from './Icon';
import './tracker.css';

const names = ['Continuation','Reversal','Mixed'];
const scenarios = ['Uninterrupted','Market gap','Emergency stop'];
const messages = {
  waiting:'Waiting for the local publisher.',
  denied:'Locked. Check the temporary code or restart Local system if it expired.',
  invalid:'Locked. The run changed or the reply failed verification. Check the journal before reconnecting.',
  unavailable:'No verified update. Check the local service and publisher. Retrying automatically.',
};

function Preview({source}:{source:Evidence}) {
  const [series,select] = useState(0);
  const [drill,choose] = useState(0);
  const [index,seek] = useState(0);
  const [playing,play] = useState(false);
  const [speed,setSpeed] = useState(600);
  const last = drill === 2 ? 16 : 43;
  useEffect(()=>{
    if (!playing) return;
    if (index === last) { play(false); return; }
    const timer = setTimeout(()=>seek(index+1),speed);
    return ()=>clearTimeout(timer);
  },[playing,index,last,speed]);
  function move(i:number) { play(false); seek(i); }
  return <>
    <div className="track-tools">
      <select aria-label="Practice window" value={series} onChange={e=>{select(+e.target.value);move(0)}}>
        {names.map((v,i)=><option key={v} value={i}>{v}</option>)}
      </select>
      <select aria-label="Practice interruption" value={drill} onChange={e=>{choose(+e.target.value);move(0)}}>
        {scenarios.map((v,i)=><option key={v} value={i}>{v}</option>)}
      </select>
      <select aria-label="Playback interval" value={speed} onChange={e=>setSpeed(+e.target.value)}>
        <option value="2000">2 s</option><option value="600">0.6 s</option><option value="200">0.2 s</option>
      </select>
      <button className="primary" onClick={()=>{ if(index===last) seek(0); play(!playing) }}>
        <Icon name={playing?'pause':'play'}/>{playing?'Pause':index===last?'Restart':'Play'}
      </button>
      <input aria-label="Preview observation" type="range" min={0} max={last} value={index}
        onChange={e=>move(+e.target.value)}/>
      <strong>{index+1} / {last+1}</strong>
    </div>
    <TrackerView key={drill} day={source.windows[series]!} index={index} status="preview"
      gaps={drill===1?[6,7].filter(i=>i<=index):[]} stops={drill===2 && index===last?[last]:[]}/>
  </>;
}

function Local({source}:{source:Evidence}) {
  const input = useRef<HTMLInputElement>(null);
  const stop = useRef<(() => void) | undefined>(undefined);
  const [view,show] = useState<Reading>();
  function lock() {
    if (input.current) input.current.value = '';
    stop.current?.();
    stop.current = undefined;
    show(undefined);
  }
  useEffect(()=>{
    const hide = ()=>{ if (document.hidden) lock(); };
    document.addEventListener('visibilitychange',hide);
    window.addEventListener('pagehide',lock);
    return ()=>{
      document.removeEventListener('visibilitychange',hide);
      window.removeEventListener('pagehide',lock);
      stop.current?.();
    };
  },[]);
  function unlock() {
      const code = input.current!.value;
      lock();
      if (!validCode(code) || document.hidden) return show({state:'denied'});
      show({state:'waiting'});
      stop.current = follow(code,source,show);
  }
  if (!view || view.state==='denied' || view.state==='invalid') return <section className="card tracker-lock">
    <h2>Follow a local synthetic replay</h2>
    <p>Start the separate practice publisher and Local system first. Use the private one-hour code on this computer.
      Keep it out of messages and screenshots. Switching workspace or hiding this tab locks the tracker.</p>
    <div className="track-tools">
      <input type="password" autoComplete="off" aria-label="Tracker access code" placeholder="Temporary code"
        spellCheck={false} ref={input} onKeyDown={e=>{ if(e.key==='Enter') unlock(); }}/>
      <button className="primary" onClick={unlock}>Unlock tracker</button>
    </div>
    {view && <p className="error" role="alert">{messages[view.state]}</p>}
  </section>;
  const f = 'frame' in view ? view.frame : null;
  return <>
    <div className="track-tools">
      <button onClick={lock}><Icon name="shield"/>Lock tracker</button>
      {f && <><strong>{f.complete?'Completed history':view.state==='stale'?'Stale publisher':'Following'} · Run {f.run}</strong>
        <span>{names[Math.floor(f.seq/44)]} · {f.index+1}/44 · {f.seq+1}/132 total</span>
        <span>Published {new Date(f.published).toLocaleTimeString('en-AU')} local · {Math.floor((f.checked-f.published)/1000)}s ago at check</span></>}
    </div>
    {'frame' in view ? <>
      <p className="caption">Each window starts again at AUD $50. Publication pauses over 6s are separate from synthetic market time.
        {view.frame.pauses.length ? ' Resumed at record '+view.frame.pauses.map(i=>i+1).join(', ')+'.' : ' No pauses recorded.'}</p>
      <TrackerView day={view.frame.day} index={view.frame.index} status={view.state} gaps={[]} stops={[]}/>
    </> : <p role="status">{messages[view.state]}</p>}
  </>;
}

export function Tracker({source,back}:{source:Evidence;back:()=>void}) {
  const [local,setLocal] = useState(false);
  return <>
    <div className="page-heading">
      <div><div className="overline"><i/>Synthetic only <span>/</span> AUD</div><h1>Account tracker</h1></div>
      <div className="actions">
        <button onClick={back}>Back to accounts</button>
        <button aria-pressed={!local} className={!local?'primary':''} onClick={()=>setLocal(false)}>Preview</button>
        <button aria-pressed={local} className={local?'primary':''} onClick={()=>setLocal(true)}>Follow local</button>
      </div>
    </div>
    <p className="track-credit">Forward trial unstarted · 0/30 learning days · 0/60 paper days · 0/500 qualifying trades</p>
    {local?<Local source={source}/>:<Preview source={source}/>}
    <footer>Read only · No collection, orders, autonomous learning or qualification credit.</footer>
  </>;
}
