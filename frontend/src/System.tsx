import { useEffect, useState } from 'react';
import type { Audit, AudReference, Candle, CandleCoverage, DepthFeed, MarketFeed, MicroFeed, ReferenceFeed, Status } from './types';
import { audVenueName, formatAud } from './format';

async function read<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(path, { signal, cache: 'no-store' });
  if (!response.ok) throw new Error(`Request failed (${response.status})`);
  return await response.json() as T;
}

const widgets = ['configuration', 'markets', 'feed', 'audit'] as const;
type Widget = typeof widgets[number];
function initialWidgets(): Widget[] {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem('autotrader.widgets.v2') ?? 'null');
    if (Array.isArray(saved)) return widgets.filter(w => saved.includes(w));
  } catch { /* defaults are safe */ }
  return [...widgets];
}

export function System() {
  const [status, setStatus] = useState<Status>();
  const [audit, setAudit] = useState<Audit[]>([]);
  const [feed, setFeed] = useState<MarketFeed>();
  const [micro, setMicro] = useState<MicroFeed>();
  const [depth, setDepth] = useState<DepthFeed>();
  const [aud, setAud] = useState<AudReference>();
  const [reference, setReference] = useState<ReferenceFeed>();
  const [coverage, setCoverage] = useState<CandleCoverage>();
  const [candles, setCandles] = useState<Candle[]>([]);
  const [symbol, setSymbol] = useState('BTCUSDT');
  const [error, setError] = useState('');
  const [visible, setVisible] = useState<Widget[]>(initialWidgets);
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    let loading = false;
    async function load() {
      if (loading) return;
      loading = true;
      const request = new AbortController();
      const cancel = () => request.abort();
      const timeout = window.setTimeout(cancel, 5000);
      controller.signal.addEventListener('abort', cancel);
      try {
        const [s, a, f, c, m, d, fx, q, r] = await Promise.all([
          read<Status>('/api/status', request.signal), read<Audit[]>('/api/audit', request.signal),
          read<MarketFeed>('/api/market-data/status', request.signal),
          read<Candle[]>(`/api/market-data/candles?symbol=${encodeURIComponent(symbol)}&limit=20`, request.signal),
          read<MicroFeed>('/api/market-data/micro/status', request.signal),
          read<DepthFeed>('/api/market-data/depth/status', request.signal),
          read<AudReference>('/api/market-data/aud/status', request.signal),
          read<CandleCoverage>(`/api/market-data/coverage?symbol=${encodeURIComponent(symbol)}&minutes=240`, request.signal),
          read<ReferenceFeed>('/api/market-data/reference/status', request.signal),
        ]);
        if (!controller.signal.aborted) { setStatus(s); setAudit(a); setFeed(f); setCandles(c); setMicro(m); setDepth(d); setCoverage(q); setAud(fx); setReference(r); setError(''); }
      } catch {
        if (!controller.signal.aborted) { setError('API unavailable. System data hidden.'); setStatus(undefined); setAudit([]); setCandles([]); setFeed(undefined); setMicro(undefined); setDepth(undefined); setCoverage(undefined); setAud(undefined); setReference(undefined); }
      } finally {
        request.abort();
        window.clearTimeout(timeout);
        controller.signal.removeEventListener('abort', cancel);
        loading = false;
      }
    }
    void load();
    const timer = window.setInterval(() => { void load(); }, 3000);
    return () => { window.clearInterval(timer); controller.abort(); };
  }, [refresh, symbol]);
  useEffect(() => {
    try { localStorage.setItem('autotrader.widgets.v2', JSON.stringify(visible)); } catch { /* optional */ }
  }, [visible]);
  const activeDepth = depth?.symbols.find(item => item.symbol === symbol);
  return <div className="system">
    <h1>Local system</h1>
    <p className="notice">Local API diagnostics only. Separate from the synthetic accounts. Keep collection, execution and learning disabled.</p>
    {status && (status.live_execution_enabled !== false || status.paper_execution_enabled !== false || status.learning_enabled !== false || status.mode !== 'paper' || Number(status.starting_capital_aud) !== 50 || status.market_data_connected !== false || feed?.enabled || micro?.enabled || depth?.enabled || aud?.enabled || reference?.enabled) && <p role="alert" className="error">Unexpected configuration. Stop and review the local services.</p>}
    {error && <p role="alert" className="error">{error}</p>}
    <div className="toolbar"><button onClick={() => setRefresh(n => n + 1)}>Refresh</button><fieldset><legend>Visible widgets</legend>{widgets.map(w => <label key={w}><input type="checkbox" checked={visible.includes(w)} onChange={e => setVisible(old => e.target.checked ? [...old, w] : old.filter(x => x !== w))}/>{w}</label>)}</fieldset></div>
    {!status && !error && <p role="status">Loading API status...</p>}
    {status && <div className="grid">
      {visible.includes('configuration') && <section><h2>Configuration</h2><p className="muted">Configured paper capital (not funded)</p><strong className="amount">{formatAud(status.starting_capital_aud)}</strong><dl><dt>Mode</dt><dd>{status.mode}</dd><dt>Market feed</dt><dd>{status.market_data_connected ? 'Connected' : 'Not connected'}</dd><dt>Learning</dt><dd>{status.learning_enabled ? 'Enabled' : 'Disabled'}</dd></dl></section>}
      {visible.includes('markets') && <section><h2>Market scope</h2><p className="muted">Planned integrations, not active markets.</p><ul>{status.markets.map(m => <li key={m}>{m.replaceAll('_', ' ')}</li>)}</ul></section>}
      {visible.includes('feed') && <section className="wide"><h2>Market feed</h2>
        {!feed ? <p>Feed status unavailable.</p> : <>
          <p>Binance Spot • {feed.connected ? 'Fresh data' : feed.state} • Reconnects: {feed.reconnects}</p>
          {!feed.enabled && <p className="muted">Collection is off. Leave it disabled.</p>}
          {feed.last_error && <p role="status">Last issue: {feed.last_error}</p>}
          {feed.repaired_candles_this_run > 0 && <p>Recovered candles this run: {feed.repaired_candles_this_run}</p>}
          {feed.history_gap_detected && <p role="alert">A historical gap exceeds the automatic recovery window. Do not assume continuous coverage.</p>}
          <div className="grid">{feed.symbols.map(item => <div key={item.symbol}>
            <h3>{item.symbol}</h3><p>{item.price ?? 'No data'} <span className="muted">{item.fresh ? 'Fresh' : 'Not fresh'}</span></p>
            <p className="muted">{item.event_ms ? new Date(item.event_ms).toISOString() : 'Awaiting data'}</p>
            <button onClick={() => setSymbol(item.symbol)}>Show history</button>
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
                <button onClick={() => setSymbol(item.symbol)}>Show depth</button>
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
      </section>}
      {visible.includes('audit') && <section className="wide"><h2>System audit</h2>{audit.length === 0 ? <p>No recorded events.</p> : <div className="scroll"><table><thead><tr><th>UTC timestamp</th><th>Event</th><th>Details</th></tr></thead><tbody>{audit.map(a => <tr key={a.id}><td>{a.occurred_at}</td><td>{a.event_type}</td><td><code>{JSON.stringify(a.details)}</code></td></tr>)}</tbody></table></div>}</section>}
    </div>}
  </div>;
}
