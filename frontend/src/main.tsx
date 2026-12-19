import { StrictMode, useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import type { Audit, Candle, MarketFeed, MicroFeed, Status } from './types';
import { formatAud } from './format';
import './style.css';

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

function App() {
  const [status, setStatus] = useState<Status>();
  const [audit, setAudit] = useState<Audit[]>([]);
  const [feed, setFeed] = useState<MarketFeed>();
  const [micro, setMicro] = useState<MicroFeed>();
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
      try {
        const [s, a, f, c, m] = await Promise.all([
          read<Status>('/api/status', controller.signal), read<Audit[]>('/api/audit', controller.signal),
          read<MarketFeed>('/api/market-data/status', controller.signal),
          read<Candle[]>(`/api/market-data/candles?symbol=${encodeURIComponent(symbol)}&limit=20`, controller.signal),
          read<MicroFeed>('/api/market-data/micro/status', controller.signal),
        ]);
        if (!controller.signal.aborted) { setStatus(s); setAudit(a); setFeed(f); setCandles(c); setMicro(m); setError(''); }
      } catch {
        if (!controller.signal.aborted) { setError('API unavailable. Displayed data may be stale.'); setFeed(undefined); setMicro(undefined); }
      } finally { loading = false; }
    }
    void load();
    const timer = window.setInterval(() => { void load(); }, 3000);
    return () => { window.clearInterval(timer); controller.abort(); };
  }, [refresh, symbol]);
  useEffect(() => {
    try { localStorage.setItem('autotrader.widgets.v2', JSON.stringify(visible)); } catch { /* optional */ }
  }, [visible]);
  return <main>
    <header><div><p className="eyebrow">PRIVATE WORKSPACE / M2</p><h1>AutoTrader AI</h1></div><span className="pill">PAPER RESEARCH</span></header>
    <p className="notice">Live trading, simulated execution and learning disabled. Public data collection only.</p>
    {error && <p role="alert" className="error">{error}</p>}
    <div className="toolbar"><button onClick={() => setRefresh(n => n + 1)}>Refresh</button><fieldset><legend>Visible widgets</legend>{widgets.map(w => <label key={w}><input type="checkbox" checked={visible.includes(w)} onChange={e => setVisible(old => e.target.checked ? [...old, w] : old.filter(x => x !== w))}/>{w}</label>)}</fieldset></div>
    {!status && !error && <p role="status">Loading API status...</p>}
    {status && <div className="grid">
      {visible.includes('configuration') && <section><h2>Configuration</h2><p className="muted">Configured paper capital (not funded)</p><strong className="amount">{formatAud(status.starting_capital_aud)}</strong><dl><dt>Mode</dt><dd>{status.mode}</dd><dt>Market feed</dt><dd>{status.market_data_connected ? 'Connected' : 'Not connected'}</dd><dt>Learning</dt><dd>{status.learning_enabled ? 'Enabled' : 'Disabled'}</dd></dl></section>}
      {visible.includes('markets') && <section><h2>Market scope</h2><p className="muted">Planned integrations, not active markets.</p><ul>{status.markets.map(m => <li key={m}>{m.replaceAll('_', ' ')}</li>)}</ul></section>}
      {visible.includes('feed') && <section className="wide"><h2>Market feed</h2>
        {!feed ? <p>Feed status unavailable.</p> : <>
          <p>Binance Spot • {feed.connected ? 'Fresh data' : feed.state} • Reconnects: {feed.reconnects}</p>
          {!feed.enabled && <p className="muted">Enable the read-only collector in local configuration.</p>}
          {feed.last_error && <p role="status">Last issue: {feed.last_error}</p>}
          {feed.repaired_candles_this_run > 0 && <p>Recovered candles this run: {feed.repaired_candles_this_run}</p>}
          {feed.history_gap_detected && <p role="alert">A historical gap exceeds the automatic recovery window. Do not assume continuous coverage.</p>}
          <div className="grid">{feed.symbols.map(item => <div key={item.symbol}>
            <h3>{item.symbol}</h3><p>{item.price ?? 'No data'} <span className="muted">{item.fresh ? 'Fresh' : 'Not fresh'}</span></p>
            <p className="muted">{item.event_ms ? new Date(item.event_ms).toISOString() : 'Awaiting data'}</p>
            <button onClick={() => setSymbol(item.symbol)}>Show history</button>
          </div>)}</div>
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
          <h3>{symbol} - recent closed 1-minute candles</h3><p className="muted">Prices are in the instrument quote asset, not converted to AUD.</p>
          {candles.filter(c => c.symbol === symbol).length === 0 ? <p>No stored candles.</p> :
            <div className="scroll"><table><thead><tr><th>Open time (UTC)</th><th>Open</th><th>High</th><th>Low</th><th>Close</th><th>Base volume</th></tr></thead>
              <tbody>{candles.filter(c => c.symbol === symbol).map(c => <tr key={c.open_ms}><td>{new Date(c.open_ms).toISOString()}</td><td>{c.open}</td><td>{c.high}</td><td>{c.low}</td><td>{c.close}</td><td>{c.volume}</td></tr>)}</tbody>
            </table></div>}
        </>}
      </section>}
      {visible.includes('audit') && <section className="wide"><h2>System audit</h2>{audit.length === 0 ? <p>No recorded events.</p> : <div className="scroll"><table><thead><tr><th>UTC timestamp</th><th>Event</th><th>Details</th></tr></thead><tbody>{audit.map(a => <tr key={a.id}><td>{a.occurred_at}</td><td>{a.event_type}</td><td><code>{JSON.stringify(a.details)}</code></td></tr>)}</tbody></table></div>}</section>}
    </div>}
  </main>;
}
const root = document.getElementById('root');
if (!root) throw new Error('Missing application root');
createRoot(root).render(<StrictMode><App /></StrictMode>);
