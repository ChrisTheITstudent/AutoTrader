import { Fragment, useEffect, useState } from 'react';
import { Icon } from './Icon';
import { comparison, type Comparison, type Instrument, type Observation } from './markets';
import './markets.css';

function utc(ms: number) {
  const iso = new Date(ms).toISOString();
  return <time dateTime={iso}>{iso.slice(0, 10)} {iso.slice(11, 23)} UTC</time>;
}

function status(row: Instrument) {
  switch (row.status) {
    case 'observed': return 'Priced only';
    case 'limited': return 'Limit reached';
    case 'closed': return 'Session closed';
    default: return 'Data gap';
  }
}

// Leave the source precision intact. Only the width of the comparison bars uses floats.
function aud(value: string) {
  const [whole, fraction = ''] = value.split('.');
  return '$' + whole + '.' + fraction.replace(/0+$/, '').padEnd(2, '0');
}

function Breakdown({row}: {row: Instrument}) {
  const p = row.pricing;
  return <article id="market-detail" className="market-detail" aria-label={row.label + ' details'}>
    <div className="overline">{row.venue} <span>/</span> {row.symbol}</div>
    <div className="card-head">
      <h3>{row.label}</h3>
      <span className={'market-state ' + row.status}>{status(row)}</span>
    </div>
    {row.reasons.map(reason => <p className="market-note" key={reason}>{reason}</p>)}
    {p ? <dl className="facts">
      <div><dt>Entry outlay</dt><dd>{aud(p.entry)}</dd></div>
      <div><dt>Net resale</dt><dd>{aud(p.exit)}</dd></div>
      <div><dt>Round trip</dt><dd>{aud(p.cost)}</dd></div>
      <div><dt>Fees included</dt><dd>{aud(p.fees)}</dd></div>
      <div><dt>Stressed loss</dt><dd>{aud(p.stress)}</dd></div>
      <div><dt>Exposure cap</dt><dd>{aud(p.cap)}</dd></div>
    </dl> : <p>Prices and costs unavailable at this observation.</p>}
    <dl className="facts market-terms">
      <div><dt>Test quantity</dt><dd>{row.lot}</dd></div>
      <div><dt>Quantity step</dt><dd>{row.step}</dd></div>
      <div><dt>Price step</dt><dd>{row.tick} {row.quote}</dd></div>
      <div><dt>Minimum value</dt><dd>{row.minimum} {row.quote}</dd></div>
      {p && <>
        <div><dt>Bid / ask ({row.quote})</dt><dd>{p.bid} / {p.ask}</dd></div>
        <div><dt>Quote time</dt><dd>{utc(p.observedAt)}</dd></div>
        {p.fxAt === null ? <div><dt>Conversion</dt><dd>Already AUD</dd></div> : <>
          <div><dt>AUD per {row.quote} (bid / ask)</dt><dd>{p.fxBid} / {p.fxAsk}</dd></div>
          <div><dt>Conversion time</dt><dd>{utc(p.fxAt)}</dd></div>
        </>}
      </>}
    </dl>
  </article>;
}

export function MarketTable({frame, selected, setSelected}: {
  frame: Observation; selected: string; setSelected: (id: string) => void;
}) {
  const row = frame.rows.find(r => r.id === selected)!;
  const scale = frame.rows.reduce((max, r) =>
    r.pricing && Number(r.pricing.stress) > Number(max) ? r.pricing.stress : max, '0.25');
  const percent = (value: string) => 100 * Number(value) / Number(scale) + '%';
  return <div className="market-grid">
    <div className="market-line market-head" aria-hidden="true">
      <span>Instrument</span><span>Status</span>
      <span>Entry</span><span>Round trip</span><span>Stressed loss</span>
    </div>
    {frame.rows.map(r => {
      const p = r.pricing;
      const current = row.id === r.id;
      const values = p ? 'Entry ' + aud(p.entry) + ', round trip ' + aud(p.cost) +
        ', stressed loss ' + aud(p.stress) + ' AUD' : 'Prices unavailable';
      return <Fragment key={r.id}>
        <button className="market-line" aria-pressed={current} aria-controls="market-detail"
          aria-label={[r.label, r.symbol, r.venue, status(r), values].join(', ')}
          onClick={() => setSelected(r.id)}>
          <span>{r.label}<small>{r.symbol} · {r.venue}</small></span>
          <span className={'market-state ' + r.status}>{status(r)}</span>
          {p ? <>
            <span>{aud(p.entry)}</span>
            <span>{aud(p.cost)}</span>
            <span>{aud(p.stress)}
              <span className="market-bar" aria-hidden="true">
                <span style={{width: percent(p.stress)}}/>
                <i style={{left: percent('0.25')}}/>
              </span>
            </span>
          </> : <span className="unpriced">Unavailable</span>}
        </button>
        {current && <Breakdown row={r}/>}
      </Fragment>;
    })}
    {frame.rows.some(r => r.pricing) ? <div className="market-legend">
      <span><i/> Stress scale $0.00 to {aud(scale)}</span>
      <span><i/> Initial loss limit $0.25</span>
    </div> : <p className="market-legend">No instruments can be priced at this observation.</p>}
  </div>;
}

function MarketCosts({data}: {data: Comparison}) {
  const [index, setIndex] = useState(0);
  const [selected, setSelected] = useState(data.frames[0]!.rows[0]!.id);
  const frame = data.frames[index]!;
  return <>
    <p>Compare one test quantity at a time against the same AUD {data.initial}. No orders, account changes or qualification credit.</p>
    <section className="card market-view" aria-label="Synthetic market comparison">
      <div className="card-head">
        <div>
          <div className="overline">Synthetic <span>/</span> Offline</div>
          <h2><Icon name="compare"/> Market costs · AUD</h2>
        </div>
        <div className="actions">
          {utc(frame.at)}
          <label className="picker"><Icon name="clock"/>
            <select aria-label="Observation" value={index} onChange={e => setIndex(Number(e.target.value))}>
              {data.frames.map((f, i) => <option key={f.at} value={i}>{f.name}</option>)}
            </select>
          </label>
        </div>
      </div>
      <MarketTable frame={frame} selected={selected} setSelected={setSelected}/>
      <p className="caption">Select an instrument for its price and limits. A round trip estimates the cost of buying and immediately selling, including fees. Stress cuts the bid by 1% on each applicable leg. A price grants no trading permission.</p>
    </section>
  </>;
}

export function MarketPanel() {
  const [data, setData] = useState<Comparison>();
  const [error, setError] = useState(false);
  useEffect(() => {
    let active = true;
    comparison().then(value => {if (active) setData(value)}, () => {if (active) setError(true)});
    return () => {active = false};
  }, []);
  if (error) return <p role="alert" className="error">The synthetic market comparison could not be verified. Reopen a trusted local copy.</p>;
  return data ? <MarketCosts data={data}/> : <p role="status">Checking the offline market comparison…</p>;
}
