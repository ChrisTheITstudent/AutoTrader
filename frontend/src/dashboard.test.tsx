import { renderToStaticMarkup as render } from 'react-dom/server';
import { expect, test } from 'vitest';
import { Progress, Timeline } from './Controls';
import { Curve } from './Curve';
import { Details, Learning } from './Panels';
import { accounts, defaults } from './layout';
import { evidence, snapshot } from './replay';

test('shows the same no-credit record on every account and separates the walkthrough', () => {
  for (const account of accounts) {
    const html = render(<Progress account={account} open={()=>{}}/>);
    expect(html).toContain('Not started');
    expect(html.match(/<progress /g)).toHaveLength(3);
    expect(html.match(/value="0"/g)).toHaveLength(3);
    expect(html).not.toContain('480');
  }
  const demo = render(<Timeline close={()=>{}}/>);
  expect(demo).toContain('Illustration only');
  expect(demo).toContain('480 / 500');
});

test('passive holdings default to day marks and show conservative value separately', async () => {
  const day = (await evidence()).windows[0]!;
  const s = snapshot(day,'btc',43);
  const html = render(<Curve s={s} precision={4}/>);
  expect(html).toContain('Hourly marks');
  expect(html).toContain('$50.1357');
  expect(html).toContain('$0.0000');
  const details = render(<Details id="research" s={s} layout={defaults()} select={()=>{}}/>);
  expect(details).toContain('0.060 BTC');
  expect(details).toContain('Estimated exit value');
});

test('an early replay mark has no future sale, full-day risk conclusion or weekly pace', async () => {
  const s = snapshot((await evidence()).windows[0]!,'primary',4);
  const panel = (id:'activity'|'risk'|'profit') =>
    render(<Details id={id} s={s} layout={defaults()} select={()=>{}}/>);
  expect(panel('activity')).toContain('buy');
  expect(panel('activity')).not.toContain('sell');
  expect(panel('risk')).toContain('At close');
  expect(panel('profit').match(/Unavailable/g)).toHaveLength(3);
});

test('learning shows fixed-choice cost comparison before refitting and no ledger', () => {
  const html = render(<Learning id="activity" n={8}/>);
  expect(html).toMatch(/0\.22459435.*0\.25172405.*0\.20453926/);
  expect(render(<Learning id="equity" n={4}/>)).toContain('no trading ledger');
});
