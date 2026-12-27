import { StrictMode, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Dashboard } from './Dashboard';
import { Profit } from './ProfitPanel';
import { System } from './System';
import { Icon } from './Icon';
import './style.css';
import './dashboard.css';

const pages={dashboard:'Accounts', lab:'Profit lab', system:'Local system'} as const;
type Page=keyof typeof pages;

function App() {
  const [page,setPage]=useState<Page>('dashboard');
  return <>
    <header className="bar"><div className="shell">
      <div className="logo">
        <svg width="32" height="32" viewBox="0 0 32 32" aria-hidden="true">
          <rect width="32" height="32" rx="9" fill="var(--brand)"/>
          <path d="M6 22 14 8h4l3.5 6M13 22l5-8 5 8h3" fill="none" stroke="#052520" strokeWidth="3" strokeLinejoin="round"/>
        </svg>AutoTrader <em>AI</em>
      </div>
      <nav aria-label="Workspace">
        {(Object.keys(pages) as Page[]).map(id=>
          <button key={id} aria-current={page===id?'page':undefined} onClick={()=>setPage(id)}>
            <Icon name={id}/>{pages[id]}
          </button>)}
      </nav>
      <span className="lock"><Icon name="shield" size={17}/>Live trading off</span>
    </div></header>
    <main className="shell">
      <div hidden={page!=='dashboard'}><Dashboard/></div>
      <div hidden={page!=='lab'}>
        <h1>Profit lab</h1>
        <p>Standalone calculator. Your inputs and reports stay in this tab and never affect the simulation accounts or their progress.</p>
        <Profit/>
      </div>
      {page==='system' && <System/>}
    </main>
  </>;
}
const root=document.getElementById('root');
if (!root) throw new Error('Missing application root');
createRoot(root).render(<StrictMode><App/></StrictMode>);
