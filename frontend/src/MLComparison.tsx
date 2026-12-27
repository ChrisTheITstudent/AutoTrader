import { aud } from './ExitChart';
import { Icon } from './Icon';
import type { Account, Profile } from './ml';

function tone(value: string) {
  return Number(value)>0?'up':Number(value)<0?'down':'';
}

function BlockReview({account}: {account: Account}) {
  const maxError = Math.max(...account.blocks.map(block=>Number(block.mae)));
  return <section className="card" aria-label="Forecast checks by block">
    <h2><Icon name="pulse"/> Forecast checks · {account.name}</h2>
    <p className="caption">Four consecutive blocks of six episodes. Mean absolute error (MAE) measures the average size of a net forecast error in AUD.</p>
    <div className="ml-blocks">
      {account.blocks.map((block,i)=><div key={i} className={block.alert?'alert':''}>
        <span className="ml-range">{i*6+1}–{i*6+6}</span>
        <strong>{block.name}</strong>
        <div className="ml-meter" aria-hidden="true">{block.mae!==null &&
          <span style={{width:(maxError===0?0:100*Number(block.mae)/maxError)+'%'}}/>}</div>
        MAE<b>{aud(block.mae)}</b>
        Mean net<b className={tone(block.mean)}>{aud(block.mean)}</b>
        {block.alert && <span className="badge">Error alert</span>}
      </div>)}
    </div>
    {account.mae===null ? <p className="caption">This account has no comparable forecast error.</p> : <>
      <p className="caption">An alert marks a block above 1.5 times the reference MAE ({aud(account.reference)}) with an increase of at least AUD 0.01.</p>
      <p className="caption">Mean absolute error across the four blocks · Gain {aud(account.gainError)} · Loss {aud(account.lossError)}</p>
    </>}
  </section>;
}

function Correction({profile,train,calibration}: {profile:Profile; train:number; calibration:number}) {
  const pair = ['Ensemble','Corrected'].map(name=>profile.accounts.find(a=>a.name===name)!);
  return <section className="card" aria-label="Error correction comparison">
    <h2><Icon name="learning"/> Learning from earlier errors</h2>
    <p>After {train} training episodes, Corrected uses errors from the first half of {calibration} calibration episodes to adjust Ensemble. The second half sets the error reference. Both models stay frozen during evaluation.</p>
    <dl className="facts">
      {pair.map(a=><div key={a.name}>
        <dt>{a.name}</dt>
        <dd>MAE {aud(a.mae)}<br/>Mean net <strong className={tone(a.mean)}>{aud(a.mean)}</strong></dd>
      </div>)}
    </dl>
    <p className="caption">Compare both measures. Smaller forecast errors can still leave the account with less money.</p>
  </section>;
}

export function MLComparison({profile,selected,train,calibration}: {
  profile:Profile; selected:Account; train:number; calibration:number;
}) {
  return <>
    <div className="tiles">
      <BlockReview account={selected}/>
      <Correction profile={profile} train={train} calibration={calibration}/>
    </div>
    <section className="card ml-results" aria-label="Matched account comparison">
      <h2><Icon name="ledger"/> Account results · {profile.name}</h2>
      <p className="caption">Each account faces the same {selected.cases.length} episodes. Wins count positive net results including estimates for open positions.
        The fixed choices column shows the mean for Baseline decisions repriced at the selected costs.</p>
      <p className="caption ml-scroll-cue">Scroll sideways for fees, risk and prediction scores.</p>
      <div className="scroll" role="region" tabIndex={0} aria-label="Account results table">
        <table>
          <thead><tr>{['Account','Sold','Open','Wins','Mean net','Fixed choices','Worst','Mean fees','Max drawdown','MAE','Brier'].map(
            title=><th scope="col" key={title}>{title}</th>)}</tr></thead>
          <tbody>{profile.accounts.map(a=><tr key={a.name}
            className={a===selected?'chosen':''} aria-current={a===selected?'true':undefined}>
            <th scope="row">{a.name}</th><td>{a.sold}</td><td>{a.open}</td><td>{a.wins}</td>
            <td className={tone(a.mean)}>{aud(a.mean)}</td><td>{aud(a.fixed)}</td>
            <td className={tone(a.worst)}>{aud(a.worst)}</td><td>{aud(a.fees)}</td>
            <td>{Number(a.drawdown).toFixed(3)}%</td><td>{aud(a.mae)}</td>
            <td>{a.brier===null?'Unavailable':Number(a.brier).toFixed(6)}</td>
          </tr>)}</tbody>
        </table>
      </div>
      <p className="caption">MAE and Brier use {profile.matched} matched fills across both assets and all three sale times. They exclude {profile.unmatched} unmatched proposals. Brier measures error in the predicted chance of a positive net result. Lower scores are better. These synthetic results cannot establish future profitability.</p>
      <p className="caption">After a restart, a pending sale leaves the position open until a fill is confirmed. Missing evidence leaves a gap. The 0.5% entry limit applies to estimated loss. Actual losses can exceed AUD 0.25.</p>
    </section>
  </>;
}
