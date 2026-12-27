import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import example from './diagnostics.fixture.json';
import { monitorSession, parseDiagnostics, validCode, type Display } from './diagnostics';
import { System } from './System';

const code = '_-' + 'x'.repeat(41);
const now = Date.parse(example.monitor.checked_at);
const transport = vi.fn<typeof fetch>();
const display = vi.fn<(view: Display) => void>();
const session = () => monitorSession(code, display);
const last = () => display.mock.calls.at(-1)?.[0];
const wait = (ms = 0) => vi.advanceTimersByTimeAsync(ms);

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(now);
  vi.stubGlobal('fetch', transport);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
  transport.mockReset();
  display.mockClear();
});

test('starts locked without a request or a credential-bearing form', () => {
  const html = renderToStaticMarkup(<System/>);
  expect(html).toContain('type="password"');
  expect(html).toContain('autoComplete="off"');
  expect(html).not.toContain('<form');
  expect(html).not.toContain('System audit');
  for (const bad of ['', code.slice(1), code+'a', ' '+code.slice(1), code.slice(1)+'+', code.slice(1)+'\n']) {
    expect(validCode(bad)).toBe(false);
    expect(() => monitorSession(bad, display)).toThrow();
  }
  expect(transport).not.toHaveBeenCalled();
});

test('limits the verified view to offline fields, UTC timestamps and the selected symbol', () => {
  const data = parseDiagnostics({...example, other: 'private'}, 'BTCUSDT');
  expect(data).not.toHaveProperty('other');
  expect(data.monitor).toEqual(example.monitor);
  expect(data.audit).toEqual(example.audit);
  expect(() => parseDiagnostics(example, 'ETHUSDT')).toThrow();
  const prior = example.audit[0]!;
  const interrupted = {...example, monitor:{...example.monitor, events:2}, audit:[{...prior,id:3}, prior]};
  expect(parseDiagnostics(interrupted, 'BTCUSDT').audit.map(a => a.id)).toEqual([3,1]);
  expect(() => parseDiagnostics({...interrupted, audit:[prior,prior]},'BTCUSDT')).toThrow();
  expect(() => parseDiagnostics(example, 'BTCUSDT', now+10_001)).toThrow();
  expect(() => parseDiagnostics(example, 'BTCUSDT', now-10_001)).toThrow();
});

test('rejects an unsafe or incomplete response instead of repairing it with defaults', () => {
  for (const bad of [
    null, {}, {audit: []}, {candles:[{}]}, {monitor:{...example.monitor, events:0}},
    {monitor:{...example.monitor, workers:1}}, {monitor:{...example.monitor, database:'offline'}},
    {monitor:{...example.monitor, audit:'failed'}}, {monitor:{...example.monitor, expires_in_seconds:0}},
    {monitor:{...example.monitor, expires_in_seconds:3601}}, {monitor:{...example.monitor, uptime_seconds:-1}},
    {monitor:{...example.monitor, checked_at:'2026-01-01T00:00:02'}},
    {status:{...example.status,mode:'live'}}, {status:{...example.status, starting_capital_aud:'100'}},
    {status:{...example.status,learning_enabled:true}}, {status:{...example.status,live_execution_enabled:true}},
    {status:{...example.status,paper_execution_enabled:true}}, {status:{...example.status,markets:null}},
    {coverage:{...example.coverage,stored_candles:1}}, {coverage:{...example.coverage,missing_ranges:[]}},
    {audit:[{...example.audit[0],event_type:'unexpected'}]},
    {audit:[{...example.audit[0],details:{...example.audit[0]!.details,private:'hidden'}}]},
    {feed:{...example.feed,connected:true}}, {depth:{...example.depth,sample_seconds:'5'}},
    {micro:{...example.micro,enabled:true}}, {aud:{...example.aud,quote_usable:true}},
    {aud:{...example.aud,trade_state:'observing'}}, {aud:{...example.aud,quote:{}}},
    {coverage:{...example.coverage,source:'unknown'}},
    {reference:{...example.reference,execution_data_available_from_fallback:true}},
  ]) {
    const body = bad && Object.keys(bad).length ? {...example,...bad} : bad;
    expect(() => parseDiagnostics(body,'BTCUSDT')).toThrow();
  }
});

test('requests one snapshot per poll and never forwards the credential in the URL or view', async () => {
  transport.mockImplementation(async () => Response.json(example));
  const access = session();
  await wait();
  expect(transport).toHaveBeenCalledTimes(1);
  expect(transport).toHaveBeenCalledWith('/api/diagnostics?symbol=BTCUSDT', expect.objectContaining({
    mode:'same-origin', credentials:'omit', method:'GET', redirect:'error', cache:'no-store',
    referrerPolicy:'no-referrer', headers:{Authorization:'Bearer '+code},
  }));
  expect(last()?.state).toBe('verified');
  await wait(2999);
  expect(transport).toHaveBeenCalledTimes(1);
  await wait(1);
  expect(transport).toHaveBeenCalledTimes(2);
  access.refresh('ETHUSDT');
  expect(last()).toEqual({state:'loading'});
  await wait();
  expect(transport.mock.calls.at(-1)?.[0]).toBe('/api/diagnostics?symbol=ETHUSDT');
  expect(last()).toEqual({state:'invalid'});
  expect(JSON.stringify(display.mock.calls)).not.toContain(code);
  access.stop();
  await wait(6000);
  expect(transport).toHaveBeenCalledTimes(3);
});

test('clears verified data during outages and validation failures, then recovers', async () => {
  transport.mockResolvedValueOnce(Response.json(example))
    .mockRejectedValueOnce(new Error(code))
    .mockResolvedValueOnce(new Response(code,{status:503}))
    .mockResolvedValueOnce(Response.json({}))
    .mockResolvedValueOnce(new Response('{', {headers:{'Content-Type':'application/json'}}))
    .mockResolvedValueOnce(new Response(JSON.stringify(example)))
    .mockResolvedValueOnce(new Response(' '.repeat(65537)+JSON.stringify(example),
      {headers:{'Content-Type':'application/json'}}))
    .mockResolvedValueOnce(Response.json({...example, monitor:{...example.monitor,checked_at:new Date(now+21000).toISOString()}}));
  const access = session();
  await wait();
  expect(last()?.state).toBe('verified');
  for (const state of ['unavailable','invalid','invalid','invalid','invalid','invalid']) {
    await wait(3000);
    expect(last()).toEqual({state});
  }
  await wait(3000);
  expect(last()?.state).toBe('verified');
  expect(JSON.stringify(display.mock.calls)).not.toContain(code);
  access.stop();
});

test('a stalled request expires even if the transport ignores abort. Late completions stay ignored', async () => {
  let resolve!: (r: Response) => void;
  transport.mockResolvedValueOnce(Response.json(example))
    .mockImplementationOnce(() => new Promise(done => { resolve = done; }))
    .mockResolvedValueOnce(Response.json(example));
  const access = session();
  await wait(7999);
  expect(last()?.state).toBe('verified');
  expect(transport).toHaveBeenCalledTimes(2);
  await wait(1);
  expect(transport.mock.calls[1]?.[1]?.signal?.aborted).toBe(true);
  expect(last()).toEqual({state:'unavailable'});
  await wait(1000);
  expect(last()?.state).toBe('verified');
  resolve(new Response(null, {status:401}));
  await wait();
  expect(last()?.state).toBe('verified');
  access.stop();
});

test('refresh supersedes stalled work and hiding the document suspends reads until rechecked', async () => {
  let finish!: (r: Response) => void;
  transport.mockImplementationOnce(() => new Promise(done => { finish = done; }))
    .mockResolvedValueOnce(Response.json(example))
    .mockResolvedValueOnce(new Response(null,{status:503}));
  const access = session();
  access.refresh();
  expect(transport.mock.calls[0]?.[1]?.signal?.aborted).toBe(true);
  await wait();
  expect(last()?.state).toBe('verified');
  access.suspend(true);
  finish(Response.json(example));
  await wait(6100);
  expect(last()).toEqual({state:'loading'});
  expect(transport).toHaveBeenCalledTimes(2);
  access.suspend(false);
  await wait();
  expect(last()).toEqual({state:'invalid'});
  access.stop();
});

test('denial, expiry and lock prevent any further requests, including manual refresh', async () => {
  for (const status of [401,403,200]) {
    const body = {...example,monitor:{...example.monitor, checked_at:new Date().toISOString(), expires_in_seconds:1}};
    transport.mockResolvedValueOnce(Response.json(body,{status}));
    const access = session();
    await wait();
    if (status===200) {
      expect(last()?.state).toBe('verified');
      await wait(1000);
    }
    expect(last()).toEqual({state:'denied'});
    const n = transport.mock.calls.length;
    access.refresh();
    await wait(3100);
    expect(transport).toHaveBeenCalledTimes(n);
  }
  let finish!: (r:Response) => void;
  transport.mockImplementationOnce(() => new Promise(done => { finish=done; }));
  const access = session();
  display.mockClear();
  access.stop();
  finish(Response.json(example));
  await wait(6000);
  expect(display).not.toHaveBeenCalled();
});
