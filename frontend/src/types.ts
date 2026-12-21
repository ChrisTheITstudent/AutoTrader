export type Status = {
  milestone: string; mode: 'paper'; live_execution_enabled: false;
  paper_execution_enabled: boolean; starting_capital_aud: string;
  capital_is_configured_not_funded: boolean; markets: string[];
  market_data_connected: boolean; learning_enabled: boolean;
};
export type Audit = { id: number; occurred_at: string; event_type: string; details: Record<string, unknown> };

export type MarketFeed = {
  source: string; enabled: boolean; state: string; connected: boolean;
  last_error: string | null; reconnects: number; history_gap_detected: boolean;
  repaired_candles_this_run: number;
  symbols: Array<{ symbol: string; price: string | null; event_ms: number | null;
    received_ms: number | null; fresh: boolean; latest_closed_open_ms: number | null }>;
};
export type Candle = {
  source: string; symbol: string; interval: string; open_ms: number; close_ms: number;
  open: string; high: string; low: string; close: string; volume: string;
  quote_volume: string; trades: number; ingested_ms: number; ingest_method: string;
};

export type MicroFeed = {
  enabled: boolean; connected: boolean; state: string; last_error: string | null; reconnects: number;
  unrepaired_gaps_this_run: number; repaired_trades_this_run: number;
  retention_hours: number; row_cap_per_symbol: number;
  symbols: Array<{
    symbol: string; trade_fresh: boolean; quote_fresh: boolean;
    trade: { price: string; quantity: string; trade_ms: number } | null;
    quote: { bid: string; ask: string; bid_quantity: string; ask_quantity: string; received_ms: number } | null;
  }>;
};

export type DepthObservation = {
  symbol: string; update_id: number; event_ms: number; received_ms: number;
  bids: [string, string][]; asks: [string, string][];
  known_bid_levels: number; known_ask_levels: number;
  snapshot_limit_per_side: number; display_levels_per_side: number;
};
export type DepthFeed = {
  enabled: boolean; connected: boolean; sample_seconds: number;
  retention_hours: number; row_cap_per_symbol: number;
  symbols: Array<{
    symbol: string; state: string; fresh: boolean; book: DepthObservation | null;
    last_error: string | null; resyncs: number; sequence_gaps_this_run: number;
    samples_this_run: number;
  }>;
};
export type CandleCoverage = {
  symbol: string; expected_candles: number; stored_candles: number; missing_candles: number;
  complete_in_window: boolean; window_start_ms: number; window_end_exclusive_ms: number;
  missing_ranges: Array<{ start_ms: number; end_exclusive_ms: number; missing_candles: number }>;
};

export type AudVenue = 'kraken_spot' | 'btc_markets' | 'independent_reserve' | 'coinjar' | 'okx_spot';

export type AudReference = {
  stream_state: string;
  trade_transport: 'rest' | 'stream' | null;
  detection: {
    updates: number; matched: number; stream_first: number;
    stream_age_p50_ms: number | null; stream_age_p95_ms: number | null;
    rest_minus_stream_p50_ms: number | null;
  };
  quote_source: 'kraken_spot' | 'independent_reserve' | null;
  quote_usable: boolean;
  book: { state: string; fresh: boolean; failures: number; recoveries: number; error: string | null };
  quote_recovery: { expired_snapshots: number; same_socket_recoveries: number; retries: number };
  selected_source: AudVenue | null;
  venues: Array<{
    failures: number; recoveries: number;
    source: AudVenue; state: string; fresh: boolean; last_error: string | null;
    trade: { trade_ms: number; aud_per_usdt: string; native_id: string } | null;
  }>;
  basis: 'last_trade' | 'quote_midpoint' | 'disagreement' | 'unavailable';
  selected_aud_per_usdt: string | null; selected_event_ms: number | null;
  trade_fresh: boolean; quote_fresh: boolean; quote_state: string;
  enabled: boolean; fresh: boolean; state: string; last_error: string | null;
  source: string; pair: string; rate: { aud_per_usdt: string; trade_ms: number; received_ms: number } | null;
  symbols: Array<{ symbol: string; indicative_aud: string | null; price_event_ms: number | null }>;
};

export type ReferenceFeed = {
  enabled: boolean; reference_available: boolean; redundancy_ready: boolean;
  execution_data_available_from_fallback: false;
  max_deviation_bps: number; agreement_ttl_seconds: number;
  transitions_this_run: number; fallback_entries_this_run: number;
  symbols: Array<{
    symbol: string; state: string; reason: string;
    selected: { source: string; venue_symbol: string; price: string; trade_ms: number; quote_asset: string } | null;
    backup_ready: boolean;
    backup_venues: Array<{
      source: string; state: string; fresh: boolean; eligible: boolean; qualification: string;
      last_agreement_ms: number | null; trade_ms: number | null; received_ms: number | null;
      price: string | null; venue_symbol: string | null; failures: number; error: string | null;
    }>;
    primary_fresh: boolean; secondary_fresh: boolean; secondary_state: string;
    secondary_error: string | null; secondary_failures: number;
    divergence_bps: string | null; last_agreement_ms: number | null;
  }>;
};
