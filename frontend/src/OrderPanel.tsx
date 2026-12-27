import { useEffect, useState } from 'react';
import { Icon } from './Icon';
import { lateReplies } from './late';
import { orders, paths, type OrderCase, type OrderData, type OrderPoint } from './orders';
import './order-panel.css';

const events = {
  mark: 'Valuation', reserved: 'Reservation', pending: 'Awaiting confirmation',
  close: 'Midnight close', filled: 'Confirmed fill', partial: 'Partial fill',
  cancelled: 'Confirmed cancellation', unresolved: 'Unresolved order',
};

const reasons = {
  unknown: 'No fill or cancellation was confirmed. The cash reservation remains. Only the last recorded amounts are shown.',
  emergency: 'An emergency stop blocked settlement. The reservation remains in place.',
  drawdown: 'The fall from peak equity triggered the 10% stop. The sale remains unresolved.',
  suspension: 'The 2% daily loss limit suspended the account. The sale remains unresolved.',
};

// Keep the original decimal places, including fractions of a cent in fees.
function aud(value: string | null) {
  if (value === null) return 'Unavailable';
  if (Number(value) === 0) return '$0.00';
  return value.startsWith('-') ? '-$' + value.slice(1) : '$' + value;
}

function orderName(point: OrderPoint) {
  if (!point.order) return 'No order yet';
  return (point.order === 'opening' ? 'Opening ' : 'Overnight ') +
    (point.side === 'sell' ? 'sale' : 'purchase');
}

export function OrderRecord({item, point}: {item: OrderCase; point: OrderPoint}) {
  const qty = (n: string) => n + ' ' + item.asset;
  const sale = point.side === 'sell';
  return <div className="order-detail">
    <h3>{orderName(point)}</h3>
    {point.equity === null && <p className="caption">No current valuation. Cash and holdings show the last recorded amounts.</p>}
    {point.order && <dl className="order-quantities">
      <div><dt>Requested</dt><dd>{qty(point.requested)}</dd></div>
      <div><dt>Filled</dt><dd>{qty(point.filled)}</dd></div>
      <div><dt>Cancelled</dt><dd>{qty(point.cancelled)}</dd></div>
      <div><dt>{point.kind === 'unresolved' ? 'Unresolved' : 'Remaining'}</dt>
        <dd className={point.kind === 'unresolved' ? 'down' : ''}>{qty(point.remaining)}</dd></div>
    </dl>}
    <dl className="order-balances">
      <div><dt>Cash</dt><dd>{aud(point.cash)}</dd></div>
      <div><dt>{sale ? 'Reserved for sale' : 'Reserved cash'}</dt>
        <dd>{sale ? qty(point.remaining) : aud(point.reserved)}</dd></div>
      <div><dt>Available cash</dt><dd>{aud(point.available)}</dd></div>
      <div><dt>Held</dt><dd>{qty(point.held)}</dd></div>
      <div><dt>Fees paid</dt><dd>{aud(point.fees)}</dd></div>
      <div><dt>Realised profit</dt><dd>{aud(point.realised)}</dd></div>
    </dl>
  </div>;
}

// Simulated Brisbane time is UTC+10 regardless of the computer clock.
function brisbane(at: number) {
  return new Date(at + 36_000_000).toISOString().slice(11,23);
}

type Replies = Awaited<ReturnType<typeof lateReplies>>;

export function LateComparison({replies}: {replies: Replies}) {
  const first = replies[0]!;
  return <>
    <p className="caption">Two separate simulations of the same order. Never add their balances.
      The original order stays unresolved. Both simulations remain blocked. Equity and return are unavailable.</p>
    <dl className="late-times">
      <div><dt>Effective · AEST</dt><dd>{brisbane(first.effective_ms)}</dd></div>
      <div><dt>Received · AEST</dt><dd>{brisbane(first.received_ms)}</dd></div>
      <div><dt>Confirmed · AEST</dt><dd>{brisbane(first.confirmed_ms)}</dd></div>
    </dl>
    <div className="late-pair">
      {replies.map(r => <div key={r.status}>
        <b>{r.status === 'filled' ? 'If filled' : 'If cancelled'}</b>
        <dl className="facts">
          <div><dt>Cash</dt><dd>{aud(r.cash_aud)}</dd></div>
          <div><dt>Held</dt><dd>{r.quantity} {r.asset.slice(0,3)}</dd></div>
          <div><dt>Fees</dt><dd>{aud(r.fees_aud)}</dd></div>
        </dl>
      </div>)}
    </div>
  </>;
}

function VerifiedReplies({item}: {item: OrderCase}) {
  const [replies, setReplies] = useState<Replies>();
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let active = true;
    lateReplies(item).then(pair => { if (active) setReplies(pair); }, () => { if (active) setFailed(true); });
    return () => { active = false; };
  }, [item]);
  if (failed) return <p role="alert" className="error">The later evidence could not be verified. Reopen a trusted local copy.</p>;
  return replies ? <LateComparison replies={replies}/> : <p role="status">Checking the later evidence…</p>;
}

export function LaterEvidence({item, point}: {item: OrderCase; point: OrderPoint}) {
  const [opened, setOpened] = useState(false);
  if (item.path !== 'unknown' || point.seq !== 10 || point.kind !== 'unresolved') return null;
  return <details className="late-replies" onToggle={e => {if (e.currentTarget.open) setOpened(true)}}>
    <summary>Later evidence</summary>
    {opened && <VerifiedReplies item={item}/>}
  </details>;
}

function Inspector({item}: {item: OrderCase}) {
  const {points} = item;
  const close = points.findIndex(p => p.kind === 'close');
  const last = points.length - 1;
  const [cursor, setCursor] = useState(close);
  const point = points[cursor]!;
  const label = events[point.kind];
  const time = brisbane(point.at) + ' AEST';
  const jumps: [number, string][] = [
    [close - 1, 'Reservation'], [close, 'Midnight close'], [close + 1, 'First update'],
  ];
  if (last > close + 1) jumps.push([last, 'Last record']);
  return <section className="card order-inspector" aria-label="Order record">
    <div className="card-head">
      <h2><Icon name="ledger"/>Selected record · AUD</h2>
      <span className="mono">M4 record {point.seq} of {points.length}</span>
    </div>
    <div className="order-readout" role="status" aria-atomic="true">
      <strong className={point.kind === 'unresolved' ? 'down' : ''}>{label}</strong>
      <span className="mono">{time}</span>
      <span>Equity <b>{aud(point.equity)}</b></span>
    </div>
    <input type="range" min="1" max={points.length} value={point.seq}
      aria-label="Inspect order record"
      aria-valuetext={`Record ${point.seq}, ${time}, ${label}, ${orderName(point)}, equity ${aud(point.equity)} AUD`}
      onChange={e => setCursor(e.currentTarget.valueAsNumber - 1)}/>
    <div className="order-jumps" role="group" aria-label="Key order records">
      {jumps.map(([index, name]) => <button key={index} type="button"
        aria-pressed={cursor === index} onClick={() => setCursor(index)}>
        {points[index]!.seq} · {name}
      </button>)}
    </div>
    <p className="caption">Use the arrow keys to inspect each record. The close comes before the first update at the same time.</p>
    <OrderRecord item={item} point={point}/>
    <LaterEvidence key={point.seq} item={item} point={point}/>
  </section>;
}

function Result({item}: {item: OrderCase}) {
  const last = item.points.at(-1)!;
  const qty = (n: string) => n + ' ' + item.asset;
  const negative = Number(item.net) < 0;
  return <section className="card order-result" aria-label="Order example result">
    <div className="card-head">
      <h2>Six-second change · AUD</h2>
      <span className={item.complete ? 'ml-status sold' : 'badge'}>{item.complete ? 'Verified' : 'Withheld'}</span>
    </div>
    <div className="hero" role="status">
      <strong className={negative ? 'down' : Number(item.net) > 0 ? 'up' : ''}>{aud(item.net)}</strong>
    </div>
    {item.reason
      ? <div className="order-warning"><strong>{paths[item.reason]}</strong> · {reasons[item.reason]}</div>
      : <>
        <p className="caption">Change in equity after costs. An open position uses estimated sale proceeds.</p>
        <dl className="order-windows">
          {item.windows.map(part => <div key={part.label}>
            <dt>{part.label === 'before' ? '4 s before midnight' : '2 s from midnight'}</dt>
            <dd>{aud(part.net_aud)}</dd>
          </div>)}
        </dl>
      </>}
    <h3>Overnight {last.side === 'sell' ? 'sale' : 'purchase'} · Outcome</h3>
    <dl className="facts">
      <div><dt>Confirmed fill</dt><dd>{qty(last.filled)}</dd></div>
      <div><dt>Confirmed cancellation</dt><dd>{qty(last.cancelled)}</dd></div>
      <div><dt>Unresolved</dt><dd className={item.reason ? 'down' : ''}>{qty(last.remaining)}</dd></div>
      <div><dt>Total fees paid</dt><dd>{aud(item.fees)}</dd></div>
      <div><dt>Realised profit</dt><dd>{aud(item.realised)}</dd></div>
    </dl>
    <p className="caption">{item.stress ? 'Higher costs · 0.15%' : 'Baseline · 0.10%'} each for exchange and conversion · {item.stress ? 750 : 250} ms order delay.</p>
  </section>;
}

export function OrderLab({data}: {data: OrderData}) {
  const first = data.cases[0]!;
  const [path, setPath] = useState<string>(first.path);
  const [asset, setAsset] = useState<string>(first.asset);
  const [stress, setStress] = useState(first.stress);
  const item = data.cases.find(c => c.path === path && c.asset === asset && c.stress === stress)!;
  return <div className="ml-lab order-lab">
    <div className="ml-tools">
      <div>
        <div className="overline">Synthetic <span>/</span> Offline replay</div>
        <h2>Orders across midnight</h2>
        <p className="caption">Brisbane · AUD {data.initial} per independent account · Zero qualification credit</p>
      </div>
      <div className="actions">
        <label>Order example
          <select aria-label="Order example" value={path} onChange={e => setPath(e.target.value)}>
            {Object.entries(paths).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
          </select>
        </label>
        <label>Asset
          <select aria-label="Asset" value={asset} onChange={e => setAsset(e.target.value)}>
            <option value="BTC">BTC</option><option value="ETH">ETH</option>
          </select>
        </label>
        <label>Costs
          <select aria-label="Costs" value={stress ? 'higher' : 'baseline'}
            onChange={e => setStress(e.target.value === 'higher')}>
            <option value="baseline">Baseline</option><option value="higher">Higher costs</option>
          </select>
        </label>
      </div>
    </div>
    <div className="tiles">
      <Inspector key={item.id} item={item}/>
      <Result item={item}/>
    </div>
    <p className="caption">Six seconds cannot establish a daily return. Read-only examples · No orders can be placed · Live trading and autonomous learning off</p>
  </div>;
}

export default function OrderPanel() {
  const [data, setData] = useState<OrderData>();
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let active = true;
    orders().then(result => { if (active) setData(result); }, () => { if (active) setFailed(true); });
    return () => { active = false; };
  }, []);
  if (failed) return <p role="alert" className="error">The order evidence could not be verified. Reopen a trusted local copy.</p>;
  return data ? <OrderLab data={data}/> : <p role="status">Checking the saved order examples…</p>;
}
