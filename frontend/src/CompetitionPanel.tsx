import { useEffect, useState } from 'react';
import { competition, standings, type Competition } from './competition';
import { CompetitionChart } from './CompetitionChart';
import { Decision, ForecastReview, Leaderboard } from './CompetitionReview';
import { aud } from './ExitChart';
import { Icon } from './Icon';
import './competition.css';

export function CompetitionLab({data}: {data: Competition}) {
  const [costs,setCosts] = useState('Baseline');
  const profile = data.profiles.find(p=>p.name===costs)!;
  const [uid,setUid] = useState(()=>profile.accounts.find(a=>a.role==='Selector')!.uid);
  const length = profile.accounts[0]!.cases.length;
  const [count,setCount] = useState(length);
  const [playing,setPlaying] = useState(false);

  // Playback moves the cursor over frozen records. It has no effect on decisions.
  useEffect(()=>{
    if (!playing) return;
    if (count>=length) { setPlaying(false); return; }
    const timer=window.setTimeout(()=>setCount(i=>Math.min(i+1,length)),1200);
    return ()=>window.clearTimeout(timer);
  },[playing,count,length]);
  function seek(n:number) {
    setPlaying(false);
    setCount(n);
  }
  function select(id:string) {
    setPlaying(false);
    setUid(id);
  }

  const rows = standings(profile,count);
  const primary = rows.find(a=>a.role==='Primary')!;
  const selected = rows.find(a=>a.uid===uid)!;
  const source = rows.find(a=>a.uid===selected.current.source)!;
  return <div className="ml-lab competition">
    <div className="ml-tools">
      <div>
        <div className="overline">Synthetic <span>/</span> Offline replay</div>
        <h2>Model competition</h2>
        <p className="caption">AUD {data.initial} per account per episode · Zero qualification credit · Live trading and autonomous learning off</p>
      </div>
      <div className="actions">
        <label>Model<select aria-label="Competition model" value={uid} onChange={e=>select(e.target.value)}>
          {profile.accounts.map(a=><option key={a.uid} value={a.uid}>{a.name} · {a.role}</option>)}
        </select></label>
        <label>Costs<select aria-label="Competition costs" value={costs} onChange={e=>{
          setPlaying(false);
          setCosts(e.target.value);
        }}>
          {data.profiles.map(p=><option key={p.name}>{p.name}</option>)}
        </select></label>
      </div>
    </div>
    <div className="replay">
      <div className="transport">
        <button onClick={()=>{
          if (count===length) setCount(1);
          setPlaying(!playing);
        }}>
          <Icon name={playing?'pause':'play'} size={15}/>
          {playing?'Pause':count===length?'Replay':'Play'}
        </button>
        <input type="range" aria-label="Competition episode" min={1} max={length} value={count}
          onChange={e=>seek(Number(e.target.value))}/>
        <button onClick={()=>seek(length)} disabled={count===length}><Icon name="end" size={15}/>End</button>
      </div>
      <span>Episode <b>{count} / {length}</b> · {costs} · Primary <b>{primary.name}</b></span>
    </div>
    <span role="status" className="race-announcement">{playing ? 'Competition replay playing' :
      costs+' · '+selected.name+' through episode '+count+' · Rank '+selected.rank+
      ' · Mean net '+aud(String(selected.mean))+' · Realised total '+aud(String(selected.realised))}</span>
    <div className="tiles">
      <CompetitionChart selected={selected} primary={primary} length={length} seek={seek}/>
      <Decision selected={selected} source={source}/>
    </div>
    <div className="hint"><Icon name="info"/><div><strong>{selected.name} · {selected.uid}</strong>
      <p className="caption">{selected.description}
        {selected.role==='Selector' && ' Only positive realised results qualify for scoring. The score gives extra weight to similar signals and penalises missed sales. The score is separate from profit.'}
      </p></div>
    </div>
    <Leaderboard rows={rows} selected={selected} select={select}/>
    <ForecastReview selected={selected} windowSize={data.window}/>
    <p className="caption">All accounts share the same synthetic episodes. A high rank cannot establish future profitability.
      Learning and qualification remain at zero. The selector can compare frozen rules and cannot change their weights.</p>
  </div>;
}

export default function CompetitionPanel() {
  const [data,setData]=useState<Competition>();
  const [error,setError]=useState(false);
  useEffect(()=>{
    let active=true;
    competition().then(result=>{if (active) setData(result)},()=>{if (active) setError(true)});
    return ()=>{active=false};
  },[]);
  if (error) return <p role="alert" className="error">The competition could not be verified. Reopen a trusted local copy.</p>;
  return data ? <CompetitionLab data={data}/> : <p role="status">Checking the offline competition…</p>;
}
