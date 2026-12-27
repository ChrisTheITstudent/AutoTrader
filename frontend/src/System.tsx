import { useEffect, useRef, useState } from 'react';
import { audVenueName, formatAud } from './format';
import { monitorSession, symbols, validCode, type Diagnostics, type Display, type Instrument } from './diagnostics';
import { Icon } from './Icon';
import './diagnostics.css';

const widgets = ['configuration', 'markets', 'feed', 'audit'] as const;
type Widget = typeof widgets[number];
function initialWidgets(): Widget[] {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem('autotrader.widgets.v2') ?? 'null');
    if (Array.isArray(saved)) return widgets.filter(w => saved.includes(w));
  } catch { /* defaults are safe */ }
  return [...widgets];
}

const warnings = {
  denied: 'Access denied or expired. Enter a valid code.',
  invalid: 'Verification failed. System data hidden.',
  unavailable: 'API unavailable. System data hidden.',
};

function duration(seconds: number) {
  const pad = (n: number) => String(n).padStart(2, '0');
  return [Math.floor(seconds/3600), Math.floor(seconds/60)%60, seconds%60].map(pad).join(':');
}

function Checks({monitor}: {monitor: Diagnostics['monitor']}) {
  return <section className="checks">
    <div className="card-head">
      <h2><Icon name="shield"/>Local diagnostics</h2>
      <span className="delta up">Verified · Offline</span>
    </div>
    <dl>
      <div><dt>Last verified (UTC)</dt><dd>{monitor.checked_at.slice(0,19).replace('T',' ')}</dd></div>
      <div><dt>Database</dt><dd>OK</dd></div>
      <div><dt>Audit</dt><dd>Verified · {monitor.events} {monitor.events === 1 ? 'event' : 'events'}</dd></div>
      <div><dt>Feed workers</dt><dd>{monitor.workers}</dd></div>
      <div><dt>Uptime</dt><dd>{duration(monitor.uptime_seconds)}</dd></div>
      <div><dt>Access remaining</dt><dd>{duration(monitor.expires_in_seconds)}</dd></div>
    </dl>
    <p className="caption">Checked every 3 seconds. Times describe this local service only. Collection, execution and learning are disabled.</p>
  </section>;
}

type Session = ReturnType<typeof monitorSession>;

export function System() {
  const entry = useRef<HTMLInputElement>(null);
  const session = useRef<Session | null>(null);
  const [view, setView] = useState<Display>();
  const [visible, setVisible] = useState<Widget[]>(initialWidgets);

  function lock() {
    session.current?.stop();
    session.current = null;
    if (entry.current) entry.current.value = '';
    setView(undefined);
  }
  function unlock() {
    const code = entry.current?.value ?? '';
    if (entry.current) entry.current.value = '';
    if (!validCode(code) || !['127.0.0.1', 'localhost'].includes(location.hostname)) {
      setView({state:'denied'});
      return;
    }
    session.current?.stop();
    session.current = monitorSession(code, next => {
      if (next.state === 'denied') session.current = null;
      setView(next);
    });
  }
  useEffect(() => {
    const visibility = () => session.current?.suspend(document.hidden);
    const restore = (event: PageTransitionEvent) => { if (event.persisted) lock(); };
    window.addEventListener('pagehide',lock);
    window.addEventListener('pageshow',restore);
    document.addEventListener('visibilitychange',visibility);
    return () => {
      window.removeEventListener('pagehide',lock);
      window.removeEventListener('pageshow',restore);
      document.removeEventListener('visibilitychange',visibility);
      session.current?.stop();
      session.current = null;
    };
  }, []);
  useEffect(() => {
    try { localStorage.setItem('autotrader.widgets.v2', JSON.stringify(visible)); } catch { /* optional */ }
  }, [visible]);

  const locked = !view || view.state === 'denied';
  const refresh = (symbol?: Instrument) => session.current?.refresh(symbol);
  return <div className="system">
    <div className="page-heading">
      <div><div className="overline"><Icon name="system" size={16}/>Read only · This computer</div>
        <h1>Local system</h1></div>
      {!locked && <div className="actions">
        <button onClick={() => refresh()}>Refresh</button>
        <button onClick={lock}><Icon name="shield" size={16}/>Lock</button>
      </div>}
    </div>
    {locked ? <section className="unlock">
      <h2><Icon name="shield"/>Unlock local diagnostics</h2>
      <p id="code-help">Enter the 43-character code from the local backend. Never share or save it.</p>
      <label htmlFor="local-code">Access code</label>
      <div className="actions">
        <input ref={entry} id="local-code" type="password" autoComplete="off"
          autoCapitalize="none" spellCheck={false} aria-describedby="code-help"
          onKeyDown={event => { if (event.key === 'Enter') unlock(); }}/>
        <button className="primary" onClick={unlock}>Unlock</button>
      </div>
      {view?.state === 'denied' && <p role="alert" className="error">{warnings.denied}</p>}
      <div className="hint"><Icon name="info"/><span>Accounts and Profit lab work without a code. Lock or leave Local system to forget the code here. The backend code remains valid until expiry or restart.</span></div>
    </section> : <>
      {view.state === 'loading' ? <p role="status">Checking the local service...</p> :
        view.state === 'verified' ? <Checks monitor={view.data.monitor}/> :
        <section className="problem">
          <h2><Icon name="info"/>Diagnostics interrupted</h2>
          <p role="alert" className="error">{warnings[view.state]}</p>
          <p>Automatic checks will retry. If this continues, lock this view and review the local backend. Preserve all records.</p>
        </section>}
      <div className="toolbar"><fieldset><legend>Visible widgets</legend>{widgets.map(w =>
        <label key={w}><input type="checkbox" checked={visible.includes(w)} onChange={e =>
          setVisible(old => e.target.checked ? [...old, w] : old.filter(x => x !== w))}/>{w}</label>
      )}</fieldset></div>
      {view.state === 'verified' && <Widgets data={view.data} visible={visible} refresh={refresh}/>}
    </>}
  </div>;
}

function Widgets({data,visible,refresh}: {data: Diagnostics; visible: Widget[]; refresh: (symbol: Instrument)=>void}) {
  const {status, audit} = data;
  return <div className="grid">
    {visible.includes('configuration') && <section>
      <h2><Icon name="sliders"/>Configuration</h2>
      <p className="muted">Configured paper capital (not funded)</p>
      <strong className="amount">{formatAud(status.starting_capital_aud)}</strong>
      <dl><dt>Mode</dt><dd>{status.mode}</dd><dt>Market feed</dt><dd>Not connected</dd><dt>Learning</dt><dd>Disabled</dd></dl>
    </section>}
    {visible.includes('markets') && <section>
      <h2>Market scope</h2>
      <p className="muted">Planned integrations, not active markets.</p>
      <ul>{status.markets.map(m => <li key={m}>{m.replaceAll('_', ' ')}</li>)}</ul>
    </section>}
    {visible.includes('feed') && <Feed data={data} refresh={refresh}/>}
    {visible.includes('audit') && <section className="wide">
      <h2><Icon name="ledger"/>System audit</h2>
      <div className="scroll"><table><thead><tr><th>UTC timestamp</th><th>Event</th><th>Details</th></tr></thead>
        <tbody>{audit.map(a => <tr key={a.id}><td>{a.occurred_at}</td><td>{a.event_type}</td>
          <td><code>{JSON.stringify(a.details)}</code></td></tr>)}</tbody>
      </table></div>
    </section>}
  </div>;
}

// The existing market display is retained. M11 admits offline readings only.
function Feed({data,refresh}: {data: Diagnostics; refresh:(symbol: Instrument)=>void}) {
  const {feed, micro, depth, aud, reference, coverage, candles} = data;
  const symbol = coverage.symbol;
  const activeDepth = depth.symbols.find(item => item.symbol === symbol);
  function select(name:string) {
    const next = symbols.find(item => item === name);
    if (next) refresh(next);
  }
  return <section className="wide"><h2>Market feed</h2>
        {!feed ? <p>Feed status unavailable.</p> : <>
          <p>Binance Spot • {feed.connected ? 'Fresh data' : feed.state} • Reconnects: {feed.reconnects}</p>
          {!feed.enabled && <p className="muted">Collection is off. Leave it disabled.</p>}
          {feed.last_error && <p role="status">Last issue: {feed.last_error}</p>}
          {feed.repaired_candles_this_run > 0 && <p>Recovered candles this run: {feed.repaired_candles_this_run}</p>}
          {feed.history_gap_detected && <p role="alert">A historical gap exceeds the automatic recovery window. Do not assume continuous coverage.</p>}
          <div className="grid">{feed.symbols.map(item => <div key={item.symbol}>
            <h3>{item.symbol}</h3><p>{item.price ?? 'No data'} <span className="muted">{item.fresh ? 'Fresh' : 'Not fresh'}</span></p>
            <p className="muted">{item.event_ms ? new Date(item.event_ms).toISOString() : 'Awaiting data'}</p>
            <button onClick={() => select(item.symbol)}>Show history</button>
          </div>)}</div>
          {aud && <div><h3>Indicative AUD reference</h3>
            <p>{aud.enabled ? aud.fresh && aud.selected_aud_per_usdt ? `1 USDT ≈ ${aud.selected_aud_per_usdt} AUD · ${audVenueName(aud.selected_source)} ${aud.basis === 'last_trade' ? 'last trade' : 'bid/ask midpoint (indicative only)'}` : aud.state : 'Disabled by default'}</p>
            {aud.last_error && <p role="status">{aud.last_error}</p>}
            {aud.enabled && aud.selected_event_ms !== null && <p className="muted">Exchange time {new Date(aud.selected_event_ms).toISOString()}</p>}
            {aud.enabled && aud.stream_state !== 'disabled' && <>
              <p className="muted">Kraken stream {aud.stream_state} · Latest fresh Kraken receipt {aud.trade_transport?.toUpperCase() ?? '--'}</p>
              <p className="muted">Stream age at receipt (median / p95) {aud.detection.stream_age_p50_ms ?? '--'} / {aud.detection.stream_age_p95_ms ?? '--'} ms · {aud.detection.updates} updates</p>
              <p className="muted">Stream arrived first for {aud.detection.stream_first} of {aud.detection.matched} matched trades · Median stream lead {aud.detection.rest_minus_stream_p50_ms ?? '--'} ms</p>
            </>}
            {aud.enabled && <p className="muted">Kraken last trade {aud.trade_fresh ? 'fresh' : 'unavailable'} · Quote {aud.quote_fresh ? 'fresh' : aud.quote_state === 'observing' ? 'stale' : aud.quote_state === 'awaiting_update' ? 'waiting for a fresh update' : aud.quote_state}</p>}
            {aud.enabled && aud.quote_state !== 'disabled' && <p className="muted">
              Quote retries this session {aud.quote_recovery.retries} · Expired opening quotes {aud.quote_recovery.expired_snapshots} · Recovered without reconnecting {aud.quote_recovery.same_socket_recoveries}
            </p>}
            {aud.enabled && aud.book.state !== 'disabled' && <div>
              <p>USDT/AUD quote · {aud.quote_usable ? audVenueName(aud.quote_source) : 'Unavailable'}</p>
              <p className="muted">Independent Reserve book · {aud.book.fresh ? 'Fresh' : aud.book.state === 'observing' ? 'Stale' : aud.book.state} · Failed polls {aud.book.failures} · Recoveries {aud.book.recoveries}</p>
              {aud.book.error && <p role="status">{aud.book.error}</p>}
            </div>}
            {aud.enabled && aud.venues.length > 0 && <ul>{aud.venues.map(venue =>
              <li key={venue.source}>
                {audVenueName(venue.source)} · {venue.fresh ? 'Fresh' : venue.state === 'observing' ? 'Stale' : venue.state}
                {venue.trade && <span className="muted"> · {venue.trade.aud_per_usdt} AUD at {new Date(venue.trade.trade_ms).toISOString()}</span>}
                {venue.failures > 0 && <span className="muted"> · Failed polls {venue.failures} · Recoveries {venue.recoveries}</span>}
                {venue.last_error && <span role="status"> · {venue.last_error}</span>}
              </li>
            )}</ul>}
            {aud.enabled && aud.basis === 'disagreement' && <p role="status">Fresh rates disagree. AUD conversion suspended.</p>}
            {aud.enabled && <ul>{aud.symbols.map(item => <li key={item.symbol}>{item.symbol}: {item.indicative_aud === null ? 'Unavailable (stale or unsupported reference)' : formatAud(item.indicative_aud)}</li>)}</ul>}
            <p className="muted">Cross-venue approximation, not a tradable price or broker conversion rate. Suppressed when either input is stale.</p>
          </div>}
          {reference && <div><h3>Independent price reference</h3>
            <p>{reference.enabled ? reference.reference_available ? 'References available' : 'Not all references available' : 'Disabled by default'}</p>
            <p className="muted">Reference only, never an execution price. Kraken and OKX fallback does not replace Binance candles, trades, quotes or depth.</p>
            {reference.enabled && <>
              <p>{reference.redundancy_ready ? "All symbols have a qualified backup" : "Redundancy degraded"}</p>
              <p>Maximum deviation: {reference.max_deviation_bps} bps · Fallback entries: {reference.fallback_entries_this_run}</p>
              <div className="grid">{reference.symbols.map(item => <div key={item.symbol}>
                <h4>{item.symbol}</h4><p>{item.state} · {item.reason.replaceAll('_', ' ')}</p>
                {item.selected && <p>{item.selected.price} {item.selected.quote_asset} · {item.selected.source} ({item.selected.venue_symbol}) · {new Date(item.selected.trade_ms).toISOString()}</p>}
                <p>Binance: {item.primary_fresh ? 'Fresh' : 'Not fresh'} · Backup: {item.backup_ready ? "Ready" : "Not qualified"}</p>
                <p className="muted">Last agreement: {item.last_agreement_ms === null ? 'None' : new Date(item.last_agreement_ms).toISOString()} · Difference: {item.divergence_bps ?? 'Unavailable'} bps</p>
                <ul>{item.backup_venues.map(venue => <li key={venue.source}>
                  {venue.source}: {venue.eligible ? 'Qualified' : venue.qualification.replaceAll('_', ' ')} · failures: {venue.failures}
                  {venue.error && <span role="status"> · {venue.error}</span>}
                </li>)}</ul>
              </div>)}</div>
            </>}
          </div>}
          {micro && <div><h3>Higher-resolution market data</h3>
            <p>{micro.enabled ? micro.state : 'Disabled by default'} · Reconnects: {micro.reconnects}</p>
            {micro.last_error && <p role="status">Last issue: {micro.last_error}</p>}
            <p className="muted">Archive retention target: {micro.retention_hours} hours and {micro.row_cap_per_symbol.toLocaleString()} rows per symbol per data type; pruned periodically. Quote freshness is local receipt time.</p>
            {micro.unrepaired_gaps_this_run > 0 && <p role="alert">Unrepaired aggregate-trade gaps this run: {micro.unrepaired_gaps_this_run}</p>}
            <p>Recovered trades this run: {micro.repaired_trades_this_run}</p>
            {micro.enabled && <div className="scroll"><table><thead><tr><th>Symbol</th><th>Bid</th><th>Ask</th><th>Quote receipt</th><th>Latest trade</th></tr></thead><tbody>
              {micro.symbols.map(item => <tr key={item.symbol}><td>{item.symbol}</td><td>{item.quote?.bid ?? '—'}</td><td>{item.quote?.ask ?? '—'}</td><td>{item.quote_fresh ? 'Fresh' : 'Not fresh'}</td><td>{item.trade?.price ?? '—'} ({item.trade_fresh ? 'Fresh' : 'Not fresh'})</td></tr>)}
            </tbody></table></div>}
          </div>}
          {depth && <div><h3>Sequence-validated order book</h3>
            <p>{depth.enabled ? depth.connected ? 'All symbols fresh' : 'Not all symbols fresh' : 'Disabled by default'}</p>
            <p className="muted">Only the known snapshot region is tracked. Top 20 levels per side are sampled about every {depth.sample_seconds} seconds; not a complete order book or execution quote.</p>
            {depth.enabled && <>
              <div className="grid">{depth.symbols.map(item => <div key={item.symbol}>
                <h4>{item.symbol}</h4><p>{item.state} · Resyncs: {item.resyncs} · Sequence gaps: {item.sequence_gaps_this_run}</p>
                {item.last_error && <p role="status">{item.last_error}</p>}
                <button onClick={() => select(item.symbol)}>Show depth</button>
              </div>)}</div>
              {activeDepth?.book && activeDepth.fresh ? <div className="scroll">
                <h4>{symbol} - known best levels</h4><p className="muted">Exchange event: {new Date(activeDepth.book.event_ms).toISOString()}</p>
                <table><thead><tr><th>Bid price</th><th>Bid quantity</th><th>Ask price</th><th>Ask quantity</th></tr></thead>
                <tbody>{activeDepth.book.bids.map((bid, i) => <tr key={bid[0]}><td>{bid[0]}</td><td>{bid[1]}</td><td>{activeDepth.book?.asks[i]?.[0] ?? '—'}</td><td>{activeDepth.book?.asks[i]?.[1] ?? '—'}</td></tr>)}</tbody></table>
              </div> : <p>No fresh sequence-validated order book for {symbol}.</p>}
            </>}
          </div>}
          {coverage?.symbol === symbol && <div><h3>{symbol} - stored candle coverage (last 4 hours)</h3>
            <p>{coverage.stored_candles} / {coverage.expected_candles} closed candles stored · {coverage.missing_candles} missing.</p>
            {!coverage.complete_in_window && <p role="status">Incomplete window; missing intervals can include periods before collection started. Do not assume uninterrupted history.</p>}
            {coverage.missing_ranges.slice(0, 5).map(range => <p className="muted" key={range.start_ms}>{new Date(range.start_ms).toISOString()} to {new Date(range.end_exclusive_ms).toISOString()} (exclusive): {range.missing_candles} missing</p>)}
          </div>}
          <h3>{symbol} - recent closed 1-minute candles</h3><p className="muted">Stored candles are in the original quote asset. AUD reference above is indicative only.</p>
          {candles.filter(c => c.symbol === symbol).length === 0 ? <p>No stored candles.</p> :
            <div className="scroll"><table><thead><tr><th>Open time (UTC)</th><th>Open</th><th>High</th><th>Low</th><th>Close</th><th>Base volume</th></tr></thead>
              <tbody>{candles.filter(c => c.symbol === symbol).map(c => <tr key={c.open_ms}><td>{new Date(c.open_ms).toISOString()}</td><td>{c.open}</td><td>{c.high}</td><td>{c.low}</td><td>{c.close}</td><td>{c.volume}</td></tr>)}</tbody>
            </table></div>}
        </>}
      </section>;
}
