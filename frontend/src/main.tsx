import { StrictMode, useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import type { Audit, Status } from './types';
import { formatAud } from './format';
import './style.css';

async function read<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(path, { signal, cache: 'no-store' });
  if (!response.ok) throw new Error(`Request failed (${response.status})`);
  return await response.json() as T;
}

const widgets = ['configuration', 'markets', 'audit'] as const;
type Widget = typeof widgets[number];
function initialWidgets(): Widget[] {
  try {
    const saved: unknown = JSON.parse(localStorage.getItem('autotrader.widgets') ?? 'null');
    if (Array.isArray(saved)) return widgets.filter(w => saved.includes(w));
  } catch { /* defaults are safe */ }
  return [...widgets];
}

function App() {
  const [status, setStatus] = useState<Status>();
  const [audit, setAudit] = useState<Audit[]>([]);
  const [error, setError] = useState('');
  const [visible, setVisible] = useState<Widget[]>(initialWidgets);
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const [s, a] = await Promise.all([
          read<Status>('/api/status', controller.signal), read<Audit[]>('/api/audit', controller.signal),
        ]);
        if (!controller.signal.aborted) { setStatus(s); setAudit(a); setError(''); }
      } catch {
        if (!controller.signal.aborted) { setError('API unavailable. Displayed data may be stale.'); }
      }
    }
    void load();
    return () => controller.abort();
  }, [refresh]);
  useEffect(() => {
    try { localStorage.setItem('autotrader.widgets', JSON.stringify(visible)); } catch { /* optional */ }
  }, [visible]);
  return <main>
    <header><div><p className="eyebrow">PRIVATE WORKSPACE / M1</p><h1>AutoTrader AI</h1></div><span className="pill">PAPER FOUNDATION</span></header>
    <p className="notice">Live trading disabled. No orders, market data or learning are connected.</p>
    {error && <p role="alert" className="error">{error}</p>}
    <div className="toolbar"><button onClick={() => setRefresh(n => n + 1)}>Refresh</button><fieldset><legend>Visible widgets</legend>{widgets.map(w => <label key={w}><input type="checkbox" checked={visible.includes(w)} onChange={e => setVisible(old => e.target.checked ? [...old, w] : old.filter(x => x !== w))}/>{w}</label>)}</fieldset></div>
    {!status && !error && <p role="status">Loading API status...</p>}
    {status && <div className="grid">
      {visible.includes('configuration') && <section><h2>Configuration</h2><p className="muted">Configured paper capital (not funded)</p><strong className="amount">{formatAud(status.starting_capital_aud)}</strong><dl><dt>Mode</dt><dd>{status.mode}</dd><dt>Market feed</dt><dd>{status.market_data_connected ? 'Connected' : 'Not connected'}</dd><dt>Learning</dt><dd>{status.learning_enabled ? 'Enabled' : 'Disabled'}</dd></dl></section>}
      {visible.includes('markets') && <section><h2>Market scope</h2><p className="muted">Planned integrations, not active markets.</p><ul>{status.markets.map(m => <li key={m}>{m.replaceAll('_', ' ')}</li>)}</ul></section>}
      {visible.includes('audit') && <section className="wide"><h2>System audit</h2>{audit.length === 0 ? <p>No recorded events.</p> : <div className="scroll"><table><thead><tr><th>UTC timestamp</th><th>Event</th><th>Details</th></tr></thead><tbody>{audit.map(a => <tr key={a.id}><td>{a.occurred_at}</td><td>{a.event_type}</td><td><code>{JSON.stringify(a.details)}</code></td></tr>)}</tbody></table></div>}</section>}
    </div>}
  </main>;
}
const root = document.getElementById('root');
if (!root) throw new Error('Missing application root');
createRoot(root).render(<StrictMode><App /></StrictMode>);
