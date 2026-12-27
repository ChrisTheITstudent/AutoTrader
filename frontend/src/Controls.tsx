import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Icon, type Glyph } from './Icon';
import { widgets, type Account, type Change, type Layout, type Widget } from './layout';
import { progress } from './research';
import { rehearse } from './rehearsal';
import { titles } from './replay';

export const names: Record<Widget,string> = {
  equity:'Account equity',progress:'Qualification',activity:'Activity',comparison:'Compare accounts',
  risk:'Risk controls',profit:'Profit by period',research:'Account record',market:'Market snapshot',
};
export const studyNames: Record<Widget,string> = {
  ...names, equity:'Learning study',activity:'Cost sensitivity',comparison:'Forecast comparison',
  profit:'Held-out errors',research:'Study record',market:'Model history',
};
export function Head({icon, label, children}: {icon:Glyph;label:string;children?:ReactNode}) {
  return <div className="card-head"><h2><Icon name={icon}/>{label}</h2>{children}</div>;
}

export function Modal({title, close, children}: {title:string;close:()=>void;children:ReactNode}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(()=>{
    const node=dialog.current!;
    node.showModal();
    return ()=>node.close();
  },[]);
  return <dialog ref={dialog} aria-label={title} onCancel={close}>
    <div className="card-head"><h2>{title}</h2>
      <button aria-label="Close" onClick={close}><Icon name="close"/></button>
    </div>{children}
  </dialog>;
}

export function Customise({layout, account, edit, close}: {
  layout:Layout;account:Account;edit:(action:Change)=>void;close:()=>void;
}) {
  const labels = account==='learning' ? studyNames : names;
  return <Modal title={'Customise · '+titles[account]} close={close}>
    <p>Changes apply to this tab only. Move widgets up or down, change their width or hide them.</p>
    <div className="editor">
      {layout.tiles.map(({id,wide},i)=><div key={id}>
        <strong>{labels[id]}</strong>
        <button disabled={!i} aria-label={'Move '+labels[id]+' up'} onClick={()=>edit({type:'moveUp',id})}><Icon name="up"/></button>
        <button disabled={i===layout.tiles.length-1} aria-label={'Move '+labels[id]+' down'} onClick={()=>edit({type:'moveDown',id})}><Icon name="down"/></button>
        <button className="width" aria-label={'Full width for '+labels[id]} aria-pressed={wide}
          onClick={()=>edit({type:'widen',id})}>{wide?'Full':'Split'}</button>
        <button disabled={layout.tiles.length===1} aria-label={'Hide '+labels[id]}
          onClick={()=>edit({type:'remove',id})}><Icon name="close"/></button>
      </div>)}
    </div>
    <div className="restore">
      {widgets.filter(id=>!layout.tiles.some(t=>t.id===id)).map(id=>
        <button key={id} onClick={()=>edit({type:'add',id})}>+ Add {labels[id]}</button>)}
    </div>
    <div className="options">
      <label>AUD decimals<select value={layout.precision} onChange={e=>edit({type:'precision',value:Number(e.target.value) as Layout['precision']})}>
        {[2,4,8].map(n=><option key={n}>{n}</option>)}
      </select></label>
      {account!=='learning' && <label>Activity rows<select value={layout.rows} onChange={e=>edit({type:'rows',value:Number(e.target.value) as Layout['rows']})}>
        {[3,6,12].map(n=><option key={n}>{n}</option>)}
      </select></label>}
    </div>
    <p>Split widgets share a row on wide screens. Narrow screens use one column. At least one widget stays visible.</p>
    <div className="actions"><button onClick={()=>edit({type:'reset'})}>Reset layout</button>
      <button className="primary" onClick={close}>Done</button></div>
  </Modal>;
}

export function Progress({account, open}: {account:Account;open:()=>void}) {
  const p = progress(account);
  return <>
    <Head icon="target" label="Qualification"><span className="badge">Not started</span></Head>
    <div className="tracks">
      {[
        ['Learning',p.learning,p.learningTarget,'days'],
        ['Forward paper trading',p.paper,p.paperTarget,'days'],
        ['Qualifying trades',p.trades,p.tradesTarget,'trades'],
      ].map(([label,value,target,unit],i)=><div key={label}>
        <div><strong>{label}</strong><span><b>{value}</b> / {target} {unit}</span></div>
        <progress aria-label={String(label)} value={Number(value)} max={Number(target)}/>
        {i===0 && <small>Complete before freezing a candidate.</small>}
      </div>)}
    </div>
    <div className="hint"><Icon name="info"/><span>Synthetic runs earn no credit. Each version needs its own forward record.</span></div>
    <button className="link" onClick={open}>Explore the M13 timeline <Icon name="arrow" size={16}/></button>
  </>;
}

export function Timeline({close}: {close:()=>void}) {
  const [day, setDay] = useState(90);
  const demo = rehearse(day);
  return <Modal title="How qualification works in M13" close={close}>
    <div className="hint"><Icon name="info"/>Illustration only. Nothing here starts a timer or changes your record.</div>
    <p>First complete 30 learning days. Freeze one version, then observe it for at least 60 further paper days and 500 legitimate simulated trades. Keep separate accounts separate.</p>
    <label className="ruler">Example day {day} of 95
      <input type="range" min="0" max="95" value={day} onChange={e=>setDay(Number(e.target.value))}/>
    </label>
    <div className="restore">{[0,30,60,90,95].map(i=>
      <button key={i} aria-pressed={i===day} onClick={()=>setDay(i)}>Day {i}</button>)}</div>
    <div className="stats"><div>Learning days<b>{demo.learning} / 30</b></div>
      <div>Paper days<b>{demo.paper} / 60</b></div><div>Trades<b>{demo.trades} / 500</b></div></div>
    <p>{demo.remainingLearning ? 'Still learning. Qualification has not begun.' :
      demo.remainingPaper ? 'The frozen version needs more paper evidence.' :
      demo.remainingTrades ? 'The time minimum is met. Wait for legitimate trades. Never force activity.' :
      'The example meets the count minimums. All performance, safety and approval checks remain.'}</p>
    {demo.ignored===4 && <p>Excluded one duplicate, another account, a changed version and a pending order.</p>}
    <p>These invented counts are illustrative. Do not trade to a schedule. Positive net results after costs, profit factor of at least 1.3, benchmarks, risk, recovery and the other safety checks still apply. Live trading always requires explicit approval.</p>
  </Modal>;
}
