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
