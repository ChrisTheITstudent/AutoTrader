import { expect, test } from 'vitest';
import { audVenueName, formatAud } from './format';

test('formats configured AUD capital', () => expect(formatAud('50.00')).toBe('$50.00'));

test('labels each AUD source without assuming Kraken', () => {
  expect(audVenueName('independent_reserve')).toBe('Independent Reserve');
  expect(audVenueName('btc_markets')).toBe('BTC Markets');
  expect(audVenueName('kraken_spot')).toBe('Kraken');
  expect(audVenueName('okx_spot')).toBe('OKX');
  expect(audVenueName('coinjar')).toBe('CoinJar');
  expect(audVenueName(null)).toBe('Unavailable');
});
