import { useState } from 'react';
import { Facts, Risk } from './Panels';
import { money, rules, snapshot, stamp, start, titles, type Day, type LedgerId, type Snapshot } from './replay';
import { TrackerBalance } from './TrackerBalance';
import { TrackerChart } from './TrackerChart';
import { closedStats, observed, percent, posted, signed } from './trackerMath';
import './trackerView.css';

interface TrackerProps {
  day: Day;
  index: number;
  gaps: number[];
  stops: number[];
  status: 'preview' | 'following' | 'complete' | 'stale';
}

const ids: LedgerId[] = ['primary', 'challenger', 'btc', 'eth', 'cash', 'stress'];
const unavailable = 'Unavailable';
const holding = (s:Snapshot) => s.holding ? s.holding.quantity + ' ' + s.holding.symbol.slice(0, 3) : 'None';

function Position({s, gaps, stopped}: {s:Snapshot, gaps:number[], stopped:boolean}) {
  const mark = observed(s, gaps).at(-1);
  const earlierGap = gaps.some(i => i <= s.index);
  const stats = closedStats(s);
  return <div className="tv-grid">
    <section className="card">
      <h2>Balance · AUD</h2>
      <Facts items={[
        ['Start', money(start, 2)], ['Available cash', money(s.cash)], ['Open quantity', holding(s)],
        ['Estimated exit value', mark ? money(s.inventory) : unavailable],
        ['Conservative equity', mark ? money(s.equity) : unavailable],
        ['Realised P&L', signed(s.realised)], ['Open P&L', mark ? signed(s.openChange) : unavailable],
        ['Net P&L', mark ? signed(s.net) : unavailable],
        ['Return', mark ? percent(s.net/start) : unavailable], ['Fees paid', money(s.fees, 6)],
      ]}/>
      <p className="caption">Open P&amp;L uses estimated sale proceeds after costs. Fees are already included.</p>
    </section>
    <section className="card">
      <h2>Closed trades</h2>
      <Facts items={[
        ['Completed', s.closed], ['Won / lost / flat', [stats.wins, stats.losses, stats.flat].join(' / ')],
        ['Win rate', stats.rate], ['Average after costs', stats.average], ['Profit factor', stats.factor],
      ]}/>
      <p className="caption">Profit factor needs a realised loss. Open holdings earn no win.</p>
      <h3>Realised P&amp;L · AUD</h3>
      <Facts items={[
        ['Last minute', signed(s.minute)], ['Last hour', signed(s.hour)],
        ['Last 24 hours', unavailable], ['Last week', signed(s.week)], ['Since start', signed(s.realised)],
      ]}/>
      <p className="caption">Posted cash flows only. Each independent run spans less than 24 hours. Short periods need full elapsed coverage.</p>
    </section>
    <section className="card">
      <Risk/>
      <Facts items={[
        ['Marked exposure', mark ? percent(s.inventory / s.equity) : unavailable],
        ['Observed drawdown', mark ? percent(mark.Drawdown) : unavailable],
        ['Worst observed', mark ? percent(mark.worst) : unavailable],
        ['Replay maximum', s.complete && !earlierGap ? Number(s.book.drawdown).toFixed(3) + '%' : unavailable],
        ['Replay stop state', !s.complete ? 'Reported at close' :
          s.book.stopped || s.book.suspended ? 'Triggered' : 'None recorded'],
        ['Stop drill', stopped ? 'Halted' : 'No stop observed'],
      ]}/>
      <p className="caption">Drawdown uses observed post-event marks only. A gap can hide a peak. The full replay also checks before fills.</p>
    </section>
  </div>;
}

function Journal({s}: {s:Snapshot}) {
  const fills = posted(s);
  const skipped = s.decisions.filter(d => !d.symbol);
  return <section className="card">
    <div className="card-head"><h2>Fill history</h2><span>{titles[s.id]} · {rules[s.id]}</span></div>
    {/* The pinned M7 projector rejects every partial, refused or unmatched order. */}
    <div className="tv-summary">
      <span>Confirmed orders {new Set(fills.map(f => f.order)).size}</span>
      <span>Fills {fills.length}</span><span>Abstentions {skipped.length}</span>
      <span>Partial fills {s.complete ? '0' : 'reported at close'}</span>
      <span>Refusals {s.complete ? '0' : 'reported at close'}</span>
      <span>Missed opportunities unscored</span><span>Qualifying trades 0</span>
    </div>
    {fills.length ? <div className="scroll" role="region" aria-label="Confirmed transactions" tabIndex={0}>
      <table aria-label="Fill history"><thead><tr>
        {['Request · AEST', 'Fill · AEST', 'Side', 'Market', 'Units', 'Price · USDT', 'Fee · AUD', 'Realised · AUD', 'Reason']
          .map(column => <th key={column}>{column}</th>)}
      </tr></thead><tbody>
        {[...fills].reverse().map(f => <tr key={f.order}>
          <td><details><summary>{stamp(s.day.times[f.request]!)}</summary><code>{f.order}</code></details></td>
          <td>{f.at}</td><td><span className={'side ' + f.side}>{f.side}</span></td>
          <td>{f.symbol}</td><td>{f.quantity}</td><td>{f.price}</td><td>{money(f.fee, 6)}</td>
          <td>{f.side === 'sell' ? signed(f.change) : 'Entry'}</td><td>{f.reason}</td>
        </tr>)}
      </tbody></table>
    </div> : <p>No fills posted through this point.</p>}
    <p className="caption">Request times appear once a fill confirms the order. Cash reflects posted fills. Pending reservations are unavailable.
      {' '}{s.id === 'stress' ? 'Higher costs · 0.15% per fee and 750 ms latency.'
        : s.id !== 'cash' && 'Baseline · 0.10% per fee and 250 ms latency.'}</p>
    {s.decisions.length > 0 && <Facts items={s.decisions.map(d =>
      [stamp(s.day.times[d.i]!) + ' AEST', d.symbol ? d.symbol + ' · positive entry estimate' : 'Abstained · no positive estimate'])}/>}
    <details><summary>Account journal</summary><code>{s.day.id} · {s.id} · {rules[s.id]} · {s.book.journal}</code></details>
  </section>;
}

export function TrackerView({day, index, gaps, stops, status}:TrackerProps) {
  const [id, setId] = useState<LedgerId>('primary');
  const [compare, setCompare] = useState<LedgerId | ''>('challenger');
  const [pinned, setPinned] = useState<{window:string, mark:number} | null>(null);
  const stale = status === 'stale';
  const gap = gaps.includes(index);
  const halted = stops.some(i => i <= index);
  // Carry display preferences across windows. Never transfer ledger history.
  const historical = pinned && pinned.window === day.id && pinned.mark < index;
  if (pinned && !historical) setPinned(null);
  const cursor = historical ? pinned.mark : index;
  const at = snapshot(day, id, cursor);
  const latest = snapshot(day, id, index);
  const lastMark = (through:number) => {
    const ms = day.times.slice(0, through + 1).filter((_, i) => !gaps.includes(i)).at(-1);
    return ms === undefined ? unavailable : stamp(ms) + ' AEST';
  };
  const inspect = (i:number | null) => setPinned(i === null || i === index ? null : {window:day.id, mark:i});
  return <div className="tv">
    {!stale && <TrackerBalance selected={latest} cursor={cursor} gaps={gaps}
      halted={halted} status={status} inspect={inspect}/>}
    <div className="tv-tools">
      <h2>Account overview</h2>
      <span>{stale ? 'Stale · last record' : 'Latest record'} · {stamp(latest.elapsed)} AEST
        {gap && ' · Last market mark ' + lastMark(index)}</span>
    </div>
    <div className="tv-accounts" role="group" aria-label="Choose tracker account">
      {ids.map(account => {
        const s = snapshot(day, account, index);
        return <button key={account} aria-pressed={account === id}
          onClick={() => {
            if (account === compare) setCompare(id);
            setId(account);
          }}>
          <span>{titles[account]}{account === 'stress' && ' · higher costs'}</span>
          <strong>{gap || stale ? unavailable : money(s.equity)}</strong>
          {stale ? <span>Stale</span> : <>
            {gap ? <span className="down">Market gap</span> :
              <span className={s.net > 0 ? 'up' : s.net < 0 ? 'down' : ''}>Net {signed(s.net)}</span>}
            <small>{s.holding ? holding(s) : 'No position'} · {s.closed} closed</small>
          </>}
          {halted && <span className="down">Drill halted</span>}
        </button>;
      })}
    </div>
    <p className="caption">Each account starts with its own AUD $50. The Learning tab shows a separate M9 study with no synchronised trading ledger or qualification credit.</p>
    {stale ? <p className="tv-notice" role="status">Current account values unavailable. Await a verified update before inspecting the tracker.</p> : <>
      <section className="card">
        <div className="card-head">
          <h2>{titles[id]} · {rules[id]}</h2>
          <label>Compare with
            <select value={compare} onChange={e => setCompare(e.target.value as LedgerId | '')}>
              <option value="">No overlay</option>
              {ids.filter(a => a !== id).map(a =>
                <option value={a} key={a}>{titles[a]}{a === 'stress' && ' · higher costs'}</option>)}
            </select>
          </label>
        </div>
        <TrackerChart selected={latest} comparison={compare ? snapshot(day, compare, index) : undefined}
          cursor={cursor} gaps={gaps} stops={stops} inspect={inspect}/>
      </section>
      <div className="tv-tools">
        <h2>{titles[id]} · {cursor < index ? 'Historical details' : 'Latest details'}</h2>
        <span>{stamp(at.elapsed)} AEST · Observation {cursor + 1}</span>
      </div>
      {gaps.includes(cursor) && <p className="tv-notice">Market gap at this point. Last market mark {lastMark(cursor)}.
        Posted fills, cash and quantities remain available.</p>}
      <Position s={at} gaps={gaps} stopped={stops.some(i => i <= cursor)}/>
      <Journal s={at}/>
    </>}
  </div>;
}
