import { lazy, Suspense, useRef, useState } from 'react';
import { ExitPanel } from './ExitPanel';
import { Icon } from './Icon';
import { MarketPanel } from './MarketPanel';
import { parseReport, periods, rate, scenario, weeklyGoal } from './profit';
import type { Period, Report } from './profit';
import './ml.css';

const MLPanel = lazy(() => import('./MLPanel').catch(()=>({
  default: ()=><p role="alert" className="error">The ML viewer could not load. Reopen a trusted local copy.</p>,
})));

const CompetitionPanel = lazy(() => import('./CompetitionPanel').catch(()=>({
  default: ()=><p role="alert" className="error">The competition viewer could not load. Reopen a trusted local copy.</p>,
})));

const MidnightPanel = lazy(() => import('./MidnightPanel').catch(()=>({
  default: ()=><p role="alert" className="error">The midnight viewer could not load. Reopen a trusted local copy.</p>,
})));

function money(amount: number | null) {
  if (amount === null) return 'Unavailable';
  return new Intl.NumberFormat('en-AU', { style: 'currency', currency: 'AUD',
    maximumFractionDigits: Math.abs(amount) < 1 ? 4 : 2 }).format(amount);
}

function saved(): Period | 'all' {
  try {
    const value = localStorage.getItem('autotrader.profit.period');
    return periods.find(p => p === value) ?? 'all';
  } catch { return 'all'; }
}

export function Profit() {
  const [tool, setTool] = useState<'calculator' | 'markets' | 'exits' | 'ml' | 'competition' | 'midnight'>('calculator');
  const [openedML, setOpenedML] = useState(false);
  const [openedMidnight, setOpenedMidnight] = useState(false);
  const [openedCompetition, setOpenedCompetition] = useState(false);
  return <>
    <div className="page-heading">
      <h1>Profit lab</h1>
      <div className="switcher lab-switch" role="group" aria-label="Profit lab tools">
        <button aria-pressed={tool==='calculator'} onClick={() => setTool('calculator')}>
          <Icon name="lab" size={16}/> Calculator
        </button>
        <button aria-pressed={tool==='markets'} onClick={() => setTool('markets')}>
          <Icon name="compare" size={16}/> Compare markets
        </button>
        <button aria-pressed={tool==='exits'} onClick={() => setTool('exits')}>
          <Icon name="target" size={16}/> Exit lab
        </button>
        <button aria-pressed={tool==='ml'} onClick={() => { setOpenedML(true); setTool('ml'); }}>
          <Icon name="learning" size={16}/> ML lab
        </button>
        <button aria-pressed={tool==='competition'} onClick={() => {
          setOpenedCompetition(true); setTool('competition');
        }}>
          <Icon name="switch" size={16}/> Competition
        </button>
        <button aria-pressed={tool==='midnight'} onClick={() => {
          setOpenedMidnight(true); setTool('midnight');
        }}>
          <Icon name="clock" size={16}/> Midnight
        </button>
      </div>
    </div>
    <div hidden={tool!=='calculator'}>
      <p>Standalone calculator. Your inputs and reports stay in this tab and never affect the simulation accounts or their progress.</p>
      <Calculator/>
    </div>
    <div hidden={tool!=='markets'}><MarketPanel/></div>
    <div hidden={tool!=='exits'}><ExitPanel/></div>
    <div hidden={tool!=='ml'}>
      {openedML && <Suspense fallback={<p role="status">Opening the offline ML viewer…</p>}><MLPanel/></Suspense>}
    </div>
    <div hidden={tool!=='competition'}>
      {openedCompetition && <Suspense fallback={<p role="status">Opening the offline comparison…</p>}><CompetitionPanel/></Suspense>}
    </div>
    <div hidden={tool!=='midnight'}>
      {openedMidnight && <Suspense fallback={<p role="status">Opening the midnight viewer…</p>}>
        <MidnightPanel/>
      </Suspense>}
    </div>
  </>;
}

function Calculator() {
  const [period, setPeriod] = useState(saved);
  const [gross, setGross] = useState('');
  const [cost, setCost] = useState('');
  const [report, setReport] = useState<Report>();
  const [error, setError] = useState('');
  const request = useRef(0);
  const potential = scenario(gross, cost);
  const shown = periods.filter(p => period === 'all' || p === period);
  const rows = [
    {name: 'Actual · realised paper', value: (p: Period) => report?.actual[p] ?? null},
    {name: 'Potential · your scenario', value: (p: Period) => potential === null ? null : rate(potential, p)},
    {name: 'Projected · historical pace', value: (p: Period) => report?.pace?.[p] ?? null},
    {name: 'Personal goal', value: (p: Period) => rate(weeklyGoal, p)},
  ];
  async function load(file?: File) {
    const id = ++request.current;
    setReport(undefined);
    setError('');
    if (!file) return;
    try {
      if (file.size > 16384) throw Error();
      const parsed = parseReport(await file.text());
      if (id === request.current) setReport(parsed);
    } catch {
      if (id === request.current) setError('Choose a valid paper replay profit report (up to 16 KB).');
    }
  }

  return <section className="profit" aria-label="Paper profit">
    <div className="profitHead"><div><h2>Net profit · AUD</h2>
      <span className="muted">Paper research / 24-hour markets</span></div>
      <div className="periods" role="group" aria-label="Reporting period">
        {(['all', ...periods] as const).map(p => <button key={p} aria-pressed={period === p}
          onClick={() => {
            setPeriod(p);
            try { localStorage.setItem('autotrader.profit.period', p); } catch { /* session only */ }
          }}>{p}</button>)}
      </div>
    </div>
    <div className="scroll"><table><thead><tr><th scope="col">Measure</th>
      {shown.map(p => <th scope="col" key={p}>Per {p}</th>)}</tr></thead>
      <tbody>{rows.map(row => <tr key={row.name}><th scope="row">{row.name}</th>
        {shown.map(p => <td key={p}>{money(row.value(p))}</td>)}</tr>)}</tbody>
    </table></div>
    <p className="goalNote">The $5,000 weekly goal requires a 10,000% gain on $50. It has no effect on trading or risk limits.</p>
    <div className="profitFields">
      <div><h3>Replay results</h3>
        <label className="upload">Open local report<input type="file" accept=".json" onChange={e => {
          void load(e.target.files?.[0]); e.target.value = '';
        }}/></label>
        {report && <button onClick={() => void load()}>Clear</button>}
        {error && <p role="alert">{error}</p>}
        <p className="muted">{report ? (report.synthetic ? 'Synthetic cost drill loaded. No strategy performance.' : 'Replay ending ' + new Date(report.end).toISOString()) : 'No report loaded. Files stay in this tab.'}
          {report?.open && ' Open inventory excluded.'}</p>
        <p className="muted">Actuals cover completed trailing periods after costs. A simple pace projection requires eight weeks with no inventory at weekly boundaries. Future returns may differ.</p>
      </div>
      <div><h3>Weekly scenario</h3>
        <label>Gross profit or loss ($)<input inputMode="decimal" value={gross} placeholder="Enter AUD" onChange={e => setGross(e.target.value)}/></label>
        <label>All trading costs ($)<input inputMode="decimal" value={cost} placeholder="Enter AUD" onChange={e => setCost(e.target.value)}/></label>
        {potential === null && (gross || cost) && <p role="status">Enter both amounts with up to two decimals and non-negative costs.</p>}
        <p className="muted">Include fees, spread, slippage and conversion costs once. Rates divide a weekly amount over 168 hours.</p>
      </div>
    </div>
  </section>;
}
