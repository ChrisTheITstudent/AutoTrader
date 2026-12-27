import { decode, validCode } from './diagnostics';
import { ledgerPin, rules, type Evidence, type LedgerId } from './replay';

function check(value: unknown): asserts value {
  if (!value) throw Error('Invalid checkpoint');
}

export const staleAfter = 6000;
const timeout = 3000;
type History = {run:number; times:number[]; checked:number};

export function parseTracker(value: unknown, source: Evidence, prior?: History, now = Date.now()) {
  check(value && typeof value === 'object' && !Array.isArray(value));
  const fields = ['source','initial','qualification_credit','ledger','run','seq','window','index',
    'at','versions','journals','times','complete','checked','expires'];
  check(Object.keys(value).length === fields.length && fields.every(k => Object.hasOwn(value,k)));
  const obj = value as Record<string,unknown>;
  const {run,seq,checked,times,expires} = obj;
  const positive = (n:unknown): n is number => typeof n === 'number' && Number.isSafeInteger(n) && n > 0;
  check(obj.source === 'synthetic' && obj.initial === '50.00' && obj.qualification_credit === false &&
    obj.ledger === ledgerPin && positive(run) && positive(checked) && checked <= now &&
    now - checked < timeout && positive(expires) && expires <= 3600);
  check(typeof seq === 'number' && Number.isInteger(seq) && seq >= 0 && seq < 132 &&
    obj.complete === (seq === 131) && Array.isArray(times) && times.length === seq + 1);
  const index = seq % 44;
  const day = source.windows[Math.floor(seq / 44)]!;
  check(day.id === obj.window && index === obj.index && day.start + day.times[index]! === obj.at);
  const same = (a:unknown,b:string[]) => Array.isArray(a) && a.length === b.length &&
    b.every((s,i)=>a[i] === s);
  check(same(obj.versions,day.accounts.map(a=>rules[a.id as LedgerId])) &&
    same(obj.journals,day.accounts.map(a=>a.journal)));
  // A new run needs an explicit unlock. Never splice runs or revise an earlier observation.
  check(!prior || prior.run === run && prior.checked <= checked &&
    prior.times.length <= times.length && prior.times.every((t,i)=>t === times[i]));
  const pauses:number[] = [];
  const history:number[] = [];
  for (const t of times) {
    check(positive(t) && t <= checked);
    const last = history.at(-1);
    if (last !== undefined) {
      check(t-last >= 2000);
      if (t-last > staleAfter) pauses.push(history.length);
    }
    history.push(t);
  }
  return {run,day,index,seq,checked,expires,pauses,times:history,published:history[seq]!,complete:seq===131};
}

export type Frame = ReturnType<typeof parseTracker>;
export type Reading = {state:'waiting'|'denied'|'unavailable'|'invalid'} |
  {state:'following'|'complete'|'stale';frame:Frame};

// The code is confined to a cancellable read session. This session has no publisher controls.
export function follow(code:string, source:Evidence, show:(data:Reading)=>void) {
  check(validCode(code));
  let previous:Frame | undefined;
  let deadline = Date.now() + 3600000;
  let request:AbortController | undefined;
  let timer:ReturnType<typeof setTimeout>;
  let aging:ReturnType<typeof setTimeout>;
  let expiry = setTimeout(deny,3600000);
  const polling = setInterval(()=>{ if (!request) void poll(); },1000);
  function cancel() {
    clearTimeout(timer);
    request?.abort();
    request = undefined;
  }
  function stop() {
    code = '';
    cancel();
    clearInterval(polling);
    clearTimeout(aging);
    clearTimeout(expiry);
  }
  function deny() {
    stop();
    show({state:'denied'});
  }
  function unavailable() {
    clearTimeout(aging);
    cancel();
    show({state:'unavailable'});
  }
  async function poll() {
    const started = Date.now();
    if (!code) return;
    if (started >= deadline) return deny();
    const active = new AbortController();
    request = active;
    timer = setTimeout(()=>{ if (request === active) unavailable(); },timeout);
    let parsing = false;
    try {
      const reply = await fetch('/api/practice-tracker',{
        method:'GET', mode:'same-origin', credentials:'omit', cache:'no-store', redirect:'error',
        referrerPolicy:'no-referrer', signal:active.signal, headers:{Authorization:'Bearer '+code},
      });
      if (request !== active) return;
      if (reply.status === 403 || reply.status === 401) return deny();
      if (!reply.ok) return unavailable();
      parsing = true;
      const raw = await decode(reply);
      if (request !== active) return;
      if (Date.now()-started >= timeout) return unavailable();
      const frame = parseTracker(raw,source,previous);
      deadline = Math.min(deadline,started+frame.expires*1000);
      const remaining = deadline-Date.now();
      if (remaining <= 0) return deny();
      clearTimeout(expiry);
      expiry = setTimeout(deny,remaining);
      previous = frame;
      clearTimeout(aging);
      const fresh = frame.published + staleAfter - Date.now();
      if (!frame.complete && fresh > 0)
        aging = setTimeout(()=>show({state:'stale',frame}), fresh);
      show({state:frame.complete?'complete':fresh>0?'following':'stale',frame});
    } catch {
      if (request !== active) return;
      if (parsing) {
        stop();
        show({state:'invalid'});
        return;
      }
      unavailable();
    } finally {
      if (request === active) cancel();
    }
  }
  void poll();
  return stop;
}
