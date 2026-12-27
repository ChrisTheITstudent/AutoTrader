import { afterEach, beforeEach, expect, test, vi } from 'vitest';
import { evidence, ledgerPin, rules, type Evidence, type LedgerId } from './replay';
import { follow, parseTracker, type Reading } from './trackerFeed';

const start = 1800000000000;
const code = 't'.repeat(43);
const transport = vi.fn<typeof fetch>();
const show = vi.fn<(state:Reading)=>void>();
const state = ()=>show.mock.calls.at(-1)?.[0].state;
const tick = (ms=0)=>vi.advanceTimersByTimeAsync(ms);
const response = (data:unknown)=>new Response(JSON.stringify(data),{headers:{'Content-Type':'application/json'}});
let source:Evidence;

beforeEach(async()=>{
  source = await evidence();
  vi.useFakeTimers();
  vi.setSystemTime(start);
  vi.stubGlobal('fetch',transport);
});
afterEach(()=>{
  transport.mockReset();
  show.mockReset();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

function frame(seq=0,run=1) {
  const day=source.windows[Math.floor(seq/44)]!;
  const index=seq%44;
  return {run,seq,index,source:'synthetic',initial:'50.00',qualification_credit:false,ledger:ledgerPin,
    checked:Date.now(),expires:3600,window:day.id,at:day.start+day.times[index]!,complete:seq===131,
    versions:day.accounts.map(a=>rules[a.id as LedgerId]),journals:day.accounts.map(a=>a.journal),
    times:Array.from({length:seq+1},(_,i)=>start+i*2000)};
}

test('slower polling, repeated reads and skipped polls recover the same six-account prefixes',()=>{
  for (const sampling of [1,2,7,44,131]) {
    let prev;
    for (let n=0;n<132;n+=sampling) {
      vi.setSystemTime(start+n*2000);
      const data = frame(n);
      const f = parseTracker(data,source,prev);
      expect(f.day.accounts).toHaveLength(6);
      expect(f.pauses).toEqual([]);
      expect(f.index).toBe(n%44);
      expect(parseTracker(data,source,f)).toEqual(f);
      prev=f;
    }
    vi.setSystemTime(start+131*2000);
    expect(parseTracker(frame(131),source,prev)).toMatchObject({complete:true,index:43});
  }
});

test('binds to verified evidence, timestamps, versions and complete unrevised history',()=>{
  vi.setSystemTime(start+8000);
  const prev=parseTracker(frame(1),source);
  const f=frame(2);
  for (const changes of [
    {extra:true},{source:'market'},{initial:'51.00'},{qualification_credit:true},{ledger:'other'},
    {seq:132},{seq:1.5},{run:2},{run:0},{window:'mixed'},{index:7},{at:f.at+1},{complete:true},
    {versions:[...f.versions].reverse()},{journals:f.journals.slice(1)},{times:[]},
    {times:[start-1,start+2000,start+4000]},{times:[start,start+2000,start+3999]},
    {times:[start,start+2000,Date.now()+1]},{checked:Date.now()-1},{checked:Date.now()+10},
    {expires:0},{expires:3601},{expires:1.1},
  ]) expect(()=>parseTracker({...f,...changes},source,prev)).toThrow();
  expect(()=>parseTracker(frame(),source,prev)).toThrow();
  expect(()=>parseTracker(f,source,undefined,f.checked+3000)).toThrow();
});

test('a pause is visible even when the browser last read several records ago',()=>{
  vi.setSystemTime(start+20000);
  const f=frame(2);
  f.times[2]=Date.now();
  expect(parseTracker(f,source).pauses).toEqual([2]);
});

test('private reads use an ephemeral header, clear stale figures and lock on run change',async()=>{
  expect(()=>follow('invalid',source,show)).toThrow();
  expect(transport).not.toHaveBeenCalled();
  transport.mockImplementation(async()=>response(frame()));
  follow(code,source,show);
  await tick();
  expect(state()).toBe('following');
  expect(transport).toHaveBeenCalledWith('/api/practice-tracker',expect.objectContaining({
    method:'GET',mode:'same-origin',credentials:'omit',cache:'no-store',redirect:'error',
    headers:{Authorization:'Bearer '+code},
  }));
  await tick(6000);
  expect(state()).toBe('stale');
  transport.mockImplementation(async()=>response({...frame(1),times:[start,Date.now()]}));
  await tick(1000);
  expect(state()).toBe('following');
  transport.mockImplementation(async()=>response(frame(2,2)));
  await tick(1000);
  expect(state()).toBe('invalid');
  expect(JSON.stringify(show.mock.calls)).not.toContain(code);
  expect(vi.getTimerCount()).toBe(0);
});

test('timeout hides the data, a late response cannot overwrite recovery or unlock a stopped session',async()=>{
  let resolve!:(value:Response)=>void;
  transport.mockImplementationOnce(()=>new Promise(r=>{resolve=r}))
    .mockImplementation(async()=>Date.now()<start+4000?new Response('',{status:503}):response(frame(2)));
  const stop=follow(code,source,show);
  await tick(3000);
  expect(state()).toBe('unavailable');
  await tick(1000);
  expect(state()).toBe('following');
  resolve(response(frame(0)));
  await tick();
  expect(state()).toBe('following');
  transport.mockImplementationOnce(()=>new Promise(r=>{resolve=r}));
  await tick(1000);
  stop();
  show.mockClear();
  resolve(response(frame(0)));
  await tick(5000);
  expect(show).not.toHaveBeenCalled();
  expect(vi.getTimerCount()).toBe(0);
});

test('service outages retry while denied access and malformed responses lock',async()=>{
  for (const [reply,expected] of [
    [new Response('',{status:401}),'denied'], [new Response('',{status:403}),'denied'],
    [response('x'.repeat(66000)),'invalid'],[response(null),'invalid'],
    [new Response('{"truncated"',{headers:{'content-type':'application/json'}}),'invalid'],
  ] as const) {
    transport.mockResolvedValueOnce(new Response('',{status:503})).mockResolvedValueOnce(reply);
    follow(code,source,show);
    await tick();
    expect(state()).toBe('unavailable');
    await tick(1000);
    expect(state()).toBe(expected);
    expect(vi.getTimerCount()).toBe(0);
  }
});

test('a completed historical run still locks at the earliest code deadline',async()=>{
  vi.setSystemTime(start+1000000);
  transport.mockResolvedValueOnce(response({...frame(131),expires:2}))
    .mockImplementation(async()=>response(frame(131)));
  follow(code,source,show);
  await tick();
  expect(state()).toBe('complete');
  await tick(2000);
  expect(state()).toBe('denied');
  expect(vi.getTimerCount()).toBe(0);
});
