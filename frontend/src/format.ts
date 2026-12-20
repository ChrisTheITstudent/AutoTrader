import type { AudVenue } from './types';

const venues: Record<AudVenue, string> = {
  kraken_spot: 'Kraken', independent_reserve: 'Independent Reserve', btc_markets: 'BTC Markets', coinjar: 'CoinJar', okx_spot: 'OKX',
};

export function audVenueName(source: AudVenue | null): string {
  return source ? venues[source] : 'Unavailable';
}

export function formatAud(value: string): string {
  return new Intl.NumberFormat('en-AU', { style: 'currency', currency: 'AUD' }).format(Number(value));
}
