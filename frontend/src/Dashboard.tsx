import { useEffect, useRef, useState } from 'react';
import { change, accounts, load, save, type Account, type Change, type Preferences } from './layout';
import { Icon, type Glyph } from './Icon';
import { Customise, Modal, Progress, Timeline } from './Controls';
import { Details, Learning } from './Panels';
import { Curve } from './Curve';
import { csv, evidence, money, report, rules, snapshot, stamp, titles, type Evidence, type Snapshot } from './replay';
import { Tracker } from './Tracker';
import { study } from './research';

const badges:Record<Account,Glyph> = {
  primary:'line', challenger:'switch', stress:'pulse', btc:'btc', eth:'eth', cash:'cash', learning:'learning',
};

function download(name:string, payload:string) {
  const url=URL.createObjectURL(new Blob([payload],{type:name.endsWith('.csv')?'text/csv':'application/json'}));
  const link=document.createElement('a');
  link.href=url;
  link.download='synthetic-'+name;
  link.click();
  window.setTimeout(()=>URL.revokeObjectURL(url),1000);
}

function Export({source,s,close}: {source:Evidence;s?:Snapshot;close:()=>void}) {
  const name=s ? s.id+'-'+s.day.id+'-'+s.index : 'learning';
  return <Modal title="Export synthetic evidence" close={close}>
    <p>{s?titles[s.id]+' · '+s.day.id+' · '+stamp(s.elapsed)+' AEST':'M9 learning study · no trades'}</p>
    <p>Local practice records only. These figures cannot be used for tax filing or qualification.</p>
    <div className="actions">
      <button className="primary" onClick={()=>download(name+'.json', s ? report(s,source) : JSON.stringify(study,null,2))}>
        <Icon name="export"/> {s?'Account JSON':'Study JSON'}
      </button>
      {s && <button disabled={!s.fills.length} onClick={()=>download(name+'.csv',csv(s))}>
        <Icon name="export"/> Fills CSV ({s.fills.length})
      </button>}
    </div>
    {s && <p>Through the selected mark only. CSV uses UTC timestamps, execution prices in USDT and cash, fees and realised changes in AUD.</p>}
  </Modal>;
}

function Accounts({source, active}: {source: Evidence;active:boolean}) {
  const [tracking,setTracking] = useState(false);
  useEffect(()=>{ if (!active) setTracking(false); },[active]);
  const [prefs, setPrefs] = useState(load);
  const [saved, setSaved] = useState(true);
  const [modal, setModal] = useState<'layout'|'export'|'timeline'>();
  const [index, setIndex] = useState(43);
  const [playing, setPlaying] = useState(false);
  const refs = useRef<(HTMLButtonElement|null)[]>([]);
  const selected = prefs.account;
  const day=source.windows.find(w=>w.id===prefs.window)!;
  const last=day.times.length-1;
  const current=selected==='learning' ? undefined : snapshot(day,selected,index);
  const layout=prefs.layouts[selected];
  const close=()=>setModal(undefined);
  // A split tile needs a neighbour before the next full-width tile.
  const spanning = new Set<string>();
  for (let i=0;i<layout.tiles.length;i++) {
    const tile=layout.tiles[i]!;
    if (tile.wide || !layout.tiles[i+1] || layout.tiles[i+1]!.wide) spanning.add(tile.id);
    else i++;
  }
  useEffect(()=>{
    const el=refs.current[accounts.indexOf(selected)];
    if (el?.parentElement) {
      const row=el.parentElement;
      row.scrollLeft=el.offsetLeft - row.offsetLeft - (row.clientWidth-el.offsetWidth)/2;
    }
  },[selected]);
  useEffect(()=>{setSaved(save(prefs))},[prefs]);
  useEffect(()=>{
    if (!playing) return;
    if (index===last) { setPlaying(false); return; }
    const timer=window.setTimeout(()=>setIndex(i=>Math.min(i+1,last)),600);
    return ()=>window.clearTimeout(timer);
  },[playing,index,last]);
  function select(account:Account) {
    setPrefs(old=>({...old,account}));
  }
  function edit(action:Change) {
    setPrefs(old=>({...old,layouts:{...old.layouts,[selected]:change(old.layouts[selected],action)}}));
  }
  function seek(i:number) {
    setPlaying(false);
    setIndex(i);
  }
  if (tracking && active) return <Tracker source={source} back={()=>setTracking(false)}/>;
  return <>
    <div className="page-heading">
      <div><div className="overline"><i/> Synthetic replay <span>/</span> AUD</div>
        <h1>Simulation accounts</h1></div>
      <div className="actions">
        {current && <label className="picker"><Icon name="calendar"/>
          <select aria-label="Synthetic window" value={prefs.window} onChange={e=>{
            setPrefs({...prefs,window:e.target.value as Preferences['window']});seek(last);
          }}>
            <option value="continuation">Continuation</option>
            <option value="reversal">Reversal</option>
            <option value="mixed">Mixed</option>
          </select>
        </label>}
        <button onClick={()=>{setPlaying(false);setTracking(true)}}><Icon name="pulse"/>Tracker</button>
        <button onClick={()=>{setPlaying(false);setModal('export')}}><Icon name="export"/>Export</button>
        <button className="primary" onClick={()=>setModal('layout')}><Icon name="sliders"/>Customise</button>
      </div>
    </div>
    {!saved && <p role="status" className="error">Browser storage unavailable. Layout changes last only in this session.</p>}
    <div className="accounts" role="tablist" aria-label="Simulation accounts">
      {accounts.map((account,i)=>{
        const record=account==='learning'?null:snapshot(day,account,index);
        return <button role="tab" id={'tab-'+account} key={account} aria-controls="account" aria-label={titles[account]}
          ref={el=>{refs.current[i]=el}} aria-selected={selected===account} tabIndex={selected===account?0:-1}
          onClick={()=>select(account)}
          onKeyDown={e=>{
            const move={ArrowLeft:i-1,ArrowRight:i+1,Home:0,End:accounts.length-1}[e.key];
            if (move===undefined) return;
            e.preventDefault();
            const next=(move+accounts.length)%accounts.length;
            select(accounts[next]!);
            refs.current[next]?.focus();
          }}>
          <Icon name={badges[account]} size={19}/>
          <span>{titles[account]}<small>{record?money(record.equity,4):'M9 study'}</small></span>
        </button>;
      })}
    </div>
    <div role="tabpanel" id="account" aria-labelledby={'tab-'+selected}>
      <div className="replay">
        <span><b>{titles[selected]}</b> <span className="sep">/</span> {rules[selected]}</span>
        {current ? <div className="transport">
          <button aria-label={playing?'Pause replay':'Play replay'} title={playing?'Pause replay':'Play 44 recorded marks'}
            onClick={()=>{if(index===last)setIndex(0);setPlaying(!playing)}}>
            <Icon name={playing?'pause':'play'} size={16}/>{playing?'Pause':'Replay'}
          </button>
          <input aria-label="Replay mark" aria-valuetext={stamp(current.elapsed)+' AEST'} type="range" min="0" max={last}
            value={index} onChange={e=>seek(Number(e.target.value))}/>
          <button aria-label="Go to close" title="Go to close" disabled={index===last} onClick={()=>seek(last)}><Icon name="end" size={16}/></button>
          <span className="mono">{stamp(current.elapsed)} AEST</span>
        </div> : <span>Separate experiment · No trading ledger</span>}
      </div>
      <div className="tiles">
        {layout.tiles.map(({id})=><section key={selected+'-'+id} className={'card '+id+(spanning.has(id)?' full':'')}>
          {id==='progress'? <Progress account={selected} open={()=>setModal('timeline')}/> :
            !current ? <Learning id={id} n={layout.precision}/> :
            id==='equity'? <Curve s={current} precision={layout.precision}/> :
            <Details id={id} layout={layout} select={id=>{select(id);refs.current[accounts.indexOf(id)]?.focus()}} s={current}/>}
        </section>)}
      </div>
    </div>
    <footer><span>Read only · Execution, collection and autonomous learning disabled in this replay.</span>
      <button className="link" onClick={()=>setModal('timeline')}>M13 guide <Icon name="arrow"/></button>
    </footer>
    {modal==='layout' && <Customise account={selected} layout={layout} edit={edit} close={close}/>}
    {modal==='timeline' && <Timeline close={close}/>}
    {modal==='export' && <Export s={current} source={source} close={close}/>}
  </>;
}

export function Dashboard({active=true}:{active?:boolean}) {
  const [data,setData]=useState<Evidence>();
  const [failed,setFailed]=useState(false);
  useEffect(()=>{
    let active=true;
    evidence().then(d=>{if(active)setData(d)}).catch(()=>{if(active)setFailed(true)});
    return ()=>{active=false};
  },[]);
  if (failed) return <p className="error" role="alert">Unable to verify local examples. Accounts hidden. Reopen a clean, reviewed copy on localhost.</p>;
  if (!data) return <p role="status">Checking synthetic evidence...</p>;
  return <Accounts source={data} active={active}/>;
}
