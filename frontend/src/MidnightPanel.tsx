import { lazy, Suspense, useEffect, useState } from 'react';
import { Icon } from './Icon';
import { midnight, type MidnightCase, type MidnightData } from './midnight';
import { MidnightChart } from './MidnightChart';
import './midnight.css';

const Orders = lazy(() => import('./OrderPanel').catch(() => ({
  default: () => <p role="alert" className="error">The order viewer could not load. Reopen a trusted local copy.</p>,
})));

const refusals: Record<string, [string, string]> = {
  suspension: ['Daily suspension', 'The account reached its 2% daily loss limit. The review ended before the first close.'],
  drawdown: ['Drawdown stop', 'The fall from the peak reached the 10% stop. The daily suspension also applies.'],
  emergency: ['Emergency stop', 'An emergency stop ended the review at the first update of day 2.'],
  unknown_order: ['Unknown order', 'The opening fill is known. A later check could not confirm the order status.'],
  late_close: ['Late close', 'The first closing record arrived too late to verify the account at midnight.'],
  missing_close: ['Missing close', 'The second closing record is missing. The first close cannot supply the final balance.'],
};

// Preserve the exact decimal text. The open lot has no realised sale.
function money(value: string | null) {
  if (value === null) return 'Unavailable';
  if (Number(value) === 0) return '$0.00';
  return value.startsWith('-') ? '-$' + value.slice(1) : '$' + value;
}

function percent(value: string | null) {
  return value === null ? 'Unavailable' : value.replace(/(\.\d*?[1-9])0+$/, '$1') + '%';
}

function tone(value: string | null) {
  return Number(value) > 0 ? 'up' : Number(value) < 0 ? 'down' : '';
}

function example(item: MidnightCase) {
  if (!item.complete) return item.asset + ' · ' + refusals[item.id]![0];
  return [item.asset, item.partial ? 'Partial fill' : 'Full fill', item.stress ? 'Higher costs' : 'Baseline'].join(' · ');
}

function Summary({item}: {item: MidnightCase}) {
  const last = item.points.at(-1)!;
  const earlier = item.points.find(point => point.kind === 'close');
  const fee = item.stress ? '0.15%' : '0.10%';
  return <section className="card midnight-result" aria-label="Account result">
    <div className="card-head">
      <h2>Two-day change · AUD</h2>
      <span className={item.complete ? 'ml-status sold' : 'badge'}>{item.complete ? 'Verified' : 'Withheld'}</span>
    </div>
    <div className="hero" role="status" aria-atomic="true">
      <strong className={tone(item.net)}>{money(item.net)}</strong>
    </div>
    {item.complete
      ? <p className="caption">Equity includes estimated sale proceeds after costs. The position remains open.</p>
      : <div className="midnight-reason" role="status">
        <strong>{refusals[item.id]![0]}</strong>
        <p>{refusals[item.id]![1]}</p>
      </div>}
    <dl className="facts">
      <div><dt>Two-day return</dt><dd className={tone(item.net)}>{percent(item.returnPct)}</dd></div>
      <div><dt>Maximum drawdown</dt><dd>{percent(item.drawdown)}</dd></div>
      <div><dt>{item.complete ? 'Closing equity' : 'Equity at last record'}</dt><dd>{money(last.equity)}</dd></div>
      {!item.complete && earlier && <div><dt>Earlier close · day 1</dt><dd>{money(earlier.equity)}</dd></div>}
      <div><dt>Realised profit</dt><dd>{money(item.realised)}</dd></div>
      <div><dt>Open position</dt><dd>{item.filled} {item.asset}</dd></div>
    </dl>
    <p className="caption">{item.partial ? 'Partial fill · ' + item.cancelled + ' ' + item.asset + ' cancelled.' : 'Full fill.'} No sale occurred.</p>
    <p className="caption">{item.stress ? 'Higher costs' : 'Baseline'} · {fee} exchange fee and {fee} conversion fee each way · {item.stress ? 750 : 250} ms order delay.</p>
  </section>;
}

function DailyBalances({item}: {item: MidnightCase}) {
  return <section className="card full midnight-days" aria-label="Daily balances">
    <h2><Icon name="calendar"/>Daily balances · AUD</h2>
    <p className="caption">At Brisbane midnight, the closing value becomes the next day's opening balance. The new price applies after the close.</p>
    {item.days.map((day, index) => <div className="midnight-day" key={index}>
      <h3>Day {index + 1}</h3>
      <dl>
        <div><dt>Opening</dt><dd>{money(day.opening)}</dd></div>
        <div><dt>Closing</dt><dd>{money(day.closing)}</dd></div>
        <div><dt>Change after costs</dt><dd className={tone(day.net)}>{money(day.net)}</dd></div>
        <div><dt>Return</dt><dd className={tone(day.net)}>{percent(day.returnPct)}</dd></div>
      </dl>
    </div>)}
  </section>;
}

export function MidnightLab({data}: {data: MidnightData}) {
  const [id, setId] = useState(data.cases[0]!.id);
  const item = data.cases.find(entry => entry.id === id)!;
  return <div className="ml-lab midnight-lab">
    <div className="ml-tools">
      <div>
        <div className="overline">Synthetic <span>/</span> Offline replay</div>
        <h2>Brisbane midnight</h2>
        <p className="caption">AUD {data.initial} per independent account · Zero qualification credit · Live trading and autonomous learning off</p>
      </div>
      <label>Example
        <select aria-label="Midnight example" value={id} onChange={event => setId(event.target.value)}>
          {[true, false].map(complete => <optgroup key={String(complete)} label={complete ? 'Verified results' : 'Withheld results'}>
            {data.cases.filter(c => c.complete === complete).map(c =>
              <option key={c.id} value={c.id}>{example(c)}</option>)}
          </optgroup>)}
        </select>
      </label>
    </div>
    <div className="tiles">
      <MidnightChart key={item.id} item={item}/>
      <Summary item={item}/>
      {item.complete && <DailyBalances item={item}/>}
    </div>
    <p className="caption">
      {!item.complete && 'Daily results require two verified closes and a complete review. Earlier values describe only their recorded time. '}
      Saved examples only. This view cannot change the Tracker or establish profitability.
    </p>
  </div>;
}

function FixedPosition() {
  const [data, setData] = useState<MidnightData>();
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let active = true;
    midnight().then(result => { if (active) setData(result); }, () => { if (active) setFailed(true); });
    return () => { active = false; };
  }, []);
  if (failed) return <p role="alert" className="error">The midnight evidence could not be verified. Reopen a trusted local copy.</p>;
  return data ? <MidnightLab data={data}/> : <p role="status">Checking the saved midnight examples…</p>;
}

export default function MidnightPanel() {
  const [orders, setOrders] = useState(false);
  const [opened, setOpened] = useState(false);
  return <>
    <div className="switcher midnight-switch" role="group" aria-label="Midnight studies">
      <button aria-pressed={!orders} onClick={() => setOrders(false)}>Fixed position</button>
      <button aria-pressed={orders} onClick={() => { setOpened(true); setOrders(true); }}>Orders</button>
    </div>
    <div hidden={orders}><FixedPosition/></div>
    <div hidden={!orders}>
      {opened && <Suspense fallback={<p role="status">Opening the order examples…</p>}><Orders/></Suspense>}
    </div>
  </>;
}
