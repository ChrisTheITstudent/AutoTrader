import { expect, test } from 'vitest';
import { formatAud } from './format';

test('formats configured AUD capital', () => expect(formatAud('50.00')).toBe('$50.00'));
