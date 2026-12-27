import type { Audit, AudReference, Candle, CandleCoverage, DepthFeed, MarketFeed,
  MicroFeed, ReferenceFeed, Status } from './types';

type Monitor = {
  database: 'ok'; audit: 'verified'; events: number; workers: 0;
  uptime_seconds: number; checked_at: string; expires_in_seconds: number;
};
export type Diagnostics = {
  status: Status; audit: Audit[]; feed: MarketFeed; candles: Candle[];
  micro: MicroFeed; depth: DepthFeed; aud: AudReference; coverage: CandleCoverage;
  reference: ReferenceFeed; monitor: Monitor;
};

export const symbols = ['BTCUSDT', 'ETHUSDT'] as const;
export type Instrument = typeof symbols[number];

class Invalid extends Error {}

function check(condition: unknown): asserts condition {
  if (!condition) throw new Invalid();
}

function record(value: unknown): Record<string, unknown> {
  check(value && typeof value === 'object' && !Array.isArray(value));
  return value as Record<string, unknown>;
}

function count(value: unknown, min = 0, max = Number.MAX_SAFE_INTEGER): number {
  check(typeof value === 'number' && Number.isSafeInteger(value) && value >= min && value <= max);
  return value;
}

function utc(value: unknown): string {
  check(typeof value === 'string' && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d{1,6})?(Z|\+00:00)$/.test(value));
  const time = Date.parse(value);
  check(Number.isFinite(time) && new Date(time).toISOString().slice(0, 19) === value.slice(0, 19));
  return value;
}

// Check every field used by the UI, including nested flags. Server-only
// diagnostics never enter React. Arrays must match in both order and length.
function verify(value: unknown, expected: unknown): void {
  if (Array.isArray(expected)) {
    check(Array.isArray(value) && value.length === expected.length);
    expected.forEach((item, i) => verify(value[i], item));
  } else if (expected && typeof expected === 'object') {
    const row = record(value);
    for (const [key, item] of Object.entries(expected)) verify(row[key], item);
  } else {
    check(value === expected);
  }
}

export function parseDiagnostics(value: unknown, symbol: Instrument, now = Date.now()): Diagnostics {
  const raw = record(value);
  const m = record(raw.monitor);
  const checked = utc(m.checked_at);
  const checkedMs = Date.parse(checked);
  check(Math.abs(now - checkedMs) <= 10_000);
  const events = count(m.events, 1, 4096);
  const micro = record(raw.micro);
  const depth = record(raw.depth);
  const reference = record(raw.reference);
  const sample = depth.sample_seconds;
  check(typeof sample === 'number' && sample >= 0.25 && sample <= 5);
  const end = count(record(raw.coverage).window_end_exclusive_ms, 14_400_000);
  check(end % 60_000 === 0 && end <= checkedMs && checkedMs - end <= 70_000);
  const start = end - 240 * 60_000;

  check(Array.isArray(raw.audit) && raw.audit.length === Math.min(events, 20));
  // Database sequences may skip numbers after a rolled back transaction.
  let previousId = Infinity;
  const audit = raw.audit.map((entry: unknown) => {
    const row = record(entry);
    const id = count(row.id, 1);
    check(id < previousId);
    previousId = id;
    const occurred_at = utc(row.occurred_at);
    check(Date.parse(occurred_at) <= checkedMs);
    check(Object.keys(record(row.details)).length === 2);
    return {id, occurred_at, event_type: 'system.started',
      details: {mode: 'paper', live_execution: false}};
  });

  // Construct only the permitted offline state. Reject the whole snapshot
  // on any mismatch, instead of displaying defaults for missing fields.
  const expected: Diagnostics = {
    status: {
      milestone: 'M13', mode: 'paper', live_execution_enabled: false, paper_execution_enabled: false,
      starting_capital_aud: '50.00', capital_is_configured_not_funded: true,
      markets: ['crypto','us_equities','asx','etf','forex','commodities'],
      market_data_connected: false, learning_enabled: false,
    },
    monitor: {database: 'ok', audit: 'verified', events, workers: 0,
      uptime_seconds: count(m.uptime_seconds), checked_at: checked,
      expires_in_seconds: count(m.expires_in_seconds, 1, 3600)},
    audit, candles: [],
    coverage: {
      symbol, expected_candles: 240, stored_candles: 0, missing_candles: 240, complete_in_window: false,
      window_start_ms: start, window_end_exclusive_ms: end,
      missing_ranges: [{start_ms:start, end_exclusive_ms:end, missing_candles:240}],
    },
    feed: {
      source:'binance_spot', enabled:false, state:'disabled', connected:false, last_error:null,
      reconnects:0, history_gap_detected:false, repaired_candles_this_run:0,
      symbols:symbols.map(symbol => ({symbol, price:null, event_ms:null, received_ms:null,
        fresh:false, latest_closed_open_ms:null})),
    },
    micro: {
      enabled:false, connected:false, state:'disabled', last_error:null, reconnects:0,
      unrepaired_gaps_this_run:0, repaired_trades_this_run:0,
      retention_hours:count(micro.retention_hours,1,168), row_cap_per_symbol:count(micro.row_cap_per_symbol,1000,250000),
      symbols:symbols.map(symbol => ({symbol, trade:null, quote:null, trade_fresh:false, quote_fresh:false})),
    },
    depth: {
      enabled:false, connected:false, sample_seconds:sample,
      retention_hours:count(depth.retention_hours,1,168), row_cap_per_symbol:count(depth.row_cap_per_symbol,1000,50000),
      symbols:symbols.map(symbol => ({symbol, state:'disabled', fresh:false, book:null,
        last_error:null, resyncs:0, sequence_gaps_this_run:0, samples_this_run:0})),
    },
    aud: {
      enabled:false, fresh:false, state:'disabled', selected_source:null, venues:[],
      trade_fresh:false, trade_transport:null, stream_state:'disabled',
      detection:{updates:0, matched:0, stream_first:0, stream_age_p50_ms:null,
        stream_age_p95_ms:null, rest_minus_stream_p50_ms:null},
      quote_recovery:{expired_snapshots:0, same_socket_recoveries:0, retries:0},
      quote_source:null, quote_usable:false,
      book:{fresh:false, state:'disabled', failures:0, recoveries:0, error:null},
      quote_fresh:false, quote_state:'disabled', basis:'unavailable',
      selected_aud_per_usdt:null, selected_event_ms:null, last_error:null, source:'kraken_spot',
      pair:'USDTAUD', rate:null,
      symbols:symbols.map(symbol => ({symbol, indicative_aud:null, price_event_ms:null})),
    },
    reference: {
      enabled:false, reference_available:false, redundancy_ready:false,
      execution_data_available_from_fallback:false,
      max_deviation_bps:count(reference.max_deviation_bps,10,100), agreement_ttl_seconds:120,
      transitions_this_run:0, fallback_entries_this_run:0,
      symbols:symbols.map(symbol => ({
        symbol, state:'disabled', reason:'opt_in_required', selected:null, primary_fresh:false,
        secondary_fresh:false, backup_ready:false, secondary_state:'disabled', secondary_error:null,
        secondary_failures:0, divergence_bps:null, last_agreement_ms:null,
        backup_venues:['kraken_spot','okx_spot'].map(source => ({
          source, state:'disabled', fresh:false, qualification:'disabled', eligible:false,
          last_agreement_ms:null, trade_ms:null, received_ms:null, price:null, venue_symbol:null,
          failures:0, error:null,
        })),
      })),
    },
  };
  verify(raw, expected);
  // The API carries these provider fields even though the legacy display
  // omits them. An active source would contradict an offline reading.
  verify(raw.coverage, {source:'binance_spot', interval:'1m'});
  verify(raw.aud, {trade_state:'disabled', quote:null, conflict_key:null, conflict_detail:null,
    book:{quote:null}, quote_diagnostics:{phase:'idle'}});
  verify(reference.symbols, symbols.map(() => ({
    secondary:null, backup_venues:[{trade_id:null},{trade_id:null}],
  })));
  return expected;
}

export type Display =
  | {state: 'loading' | 'unavailable' | 'invalid' | 'denied'}
  | {state: 'verified'; data: Diagnostics};

export function validCode(code: string) {
  return code.length === 43 && /^[A-Za-z0-9_-]+$/.test(code);
}

export async function decode(response: Response): Promise<unknown> {
  check(response.status === 200 && !response.redirected &&
    response.headers.get('content-type')?.split(';')[0]?.trim() === 'application/json');
  const reader = response.body?.getReader();
  check(reader);
  const decoder = new TextDecoder('utf-8', {fatal:true});
  let bytes = 0, text = '';
  try {
    while (true) {
      const chunk = await reader.read();
      if (chunk.done) break;
      bytes += chunk.value.byteLength;
      check(bytes <= 64 * 1024);
      text += decoder.decode(chunk.value, {stream:true});
    }
    return JSON.parse(text + decoder.decode());
  } catch {
    throw new Invalid();
  } finally {
    reader.releaseLock();
  }
}

// A session owns the only in-memory credential. Never put it in React
// state, persistent storage, URLs, logs or the data passed to the view.
export function monitorSession(code: string, display: (view: Display) => void) {
  check(validCode(code));
  let symbol: Instrument = 'BTCUSDT';
  let request: AbortController | undefined;
  let deadline = Date.now() + 3_600_000;
  let timeout: ReturnType<typeof setTimeout>;
  let paused = false;
  let expires = setTimeout(deny, 3_600_000);
  const polling = setInterval(() => { if (!request) void poll(); }, 3000);

  function cancel() {
    clearTimeout(timeout);
    request?.abort();
    request = undefined;
  }
  function stop() {
    code = '';
    cancel();
    clearTimeout(expires);
    clearInterval(polling);
  }
  function deny() {
    stop();
    display({state:'denied'});
  }
  async function poll() {
    if (!code || paused) return;
    const started = Date.now();
    if (started >= deadline) return deny();
    const target = symbol;
    const active = new AbortController();
    request = active;
    // Hide stale data even if the transport ignores cancellation.
    timeout = setTimeout(() => {
      if (request !== active) return;
      cancel();
      display({state:'unavailable'});
    }, 5000);
    try {
      const response = await fetch('/api/diagnostics?symbol=' + target, {
        method:'GET', mode:'same-origin', cache:'no-store', redirect:'error',
        credentials:'omit', referrerPolicy:'no-referrer', signal:active.signal,
        headers:{Authorization:'Bearer ' + code},
      });
      if (request !== active) return;
      if (response.status === 401 || response.status === 403) return deny();
      if (response.status === 503) throw new Invalid();
      if (!response.ok) throw new Error();
      const raw = await decode(response);
      if (request !== active) return;
      if (Date.now() - started >= 5000) throw new Error();
      const data = parseDiagnostics(raw, target);
      deadline = Math.min(deadline, started + data.monitor.expires_in_seconds * 1000);
      const remaining = deadline - Date.now();
      if (remaining <= 0) return deny();
      clearTimeout(expires);
      expires = setTimeout(deny, remaining);
      display({state:'verified', data});
    } catch (error) {
      if (request === active) display({state:error instanceof Invalid ? 'invalid' : 'unavailable'});
    } finally {
      if (request === active) cancel();
    }
  }
  function refresh(next = symbol) {
    check(symbols.includes(next));
    if (!code) return;
    cancel();
    symbol = next;
    display({state:'loading'});
    void poll();
  }
  function suspend(hidden: boolean) {
    paused = hidden;
    refresh();
  }
  refresh();
  return {stop, refresh, suspend};
}
