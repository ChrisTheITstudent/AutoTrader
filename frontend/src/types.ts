export type Status = {
  milestone: string; mode: 'paper'; live_execution_enabled: false;
  paper_execution_enabled: boolean; starting_capital_aud: string;
  capital_is_configured_not_funded: boolean; markets: string[];
  market_data_connected: boolean; learning_enabled: boolean;
};
export type Audit = { id: number; occurred_at: string; event_type: string; details: Record<string, unknown> };
