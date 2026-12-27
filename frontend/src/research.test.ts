import { expect, test } from 'vitest';
import { accounts, type Account } from './layout';
import { progress, study } from './research';

test('matches the complete static projection of the pinned M9 report', async () => {
  const bytes = new TextEncoder().encode(JSON.stringify(study));
  const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes));
  const hex = Array.from(digest, n => n.toString(16).padStart(2, '0')).join('');
  expect(hex).toBe('e47c8408489933bb69d91bf5cb08fd587d1ee954b5bac5c6b7c2e1f3c2aa9930');
  expect(study.source).toBe('synthetic');
  expect(study.sha256).toBe('157e6abaa87ae78129a0740731d96d9a20c10019605fccadb29f5cd9733bb51b');
  expect(study.lock).toBe('265af806807cdb71f566ae65480b952d20970367213575f6e5789cdd41c971b9');
  expect(() => Object.assign(study.final.baseline, { full: 0 })).toThrow();
  expect(() => study.trials.pop()).toThrow();
});

test('retains the reference and separates weights from the final comparison', () => {
  expect(study.selected).toBe('prior');
  expect(study.trials).toHaveLength(7);
  const [prior, ...challengers] = study.trials;
  if (prior?.id !== 'prior') throw new Error('Missing reference');
  for (const trial of challengers) {
    for (const metric of ['baseline', 'stress', 'worst'] as const) {
      expect(trial[metric]).toBeGreaterThan(prior[metric]);
    }
  }
  expect(study.trained + study.heldOut).toBe(study.samples);
  expect(study.weights.map(w => w.seen)).toEqual([72, 96, 120, 144]);
  expect(study.weights.map(w => w.brier)).toEqual([
    0.088195550740, 0.621162023183, 0.427330594225, study.final.baseline.full,
  ]);
  expect(study.final.baseline.prior).toBeLessThan(study.final.baseline.full);
  expect(study.final.stress.prior).toBeLessThan(study.final.stress.full);
});

test('separates repriced and refitted hypothetical quotes from the accounts', () => {
  expect(study.counts).toEqual({ baseline: 24, same: 24, refit: 20 });
  expect(study.quotes).toEqual({
    baseline: '0.22459435', same: '-0.25172405', refit: '-0.20453926',
  });
  expect(study.signReversal).toBe(true);
});

test('each synthetic account has an immutable, independent zero-credit record', () => {
  for (const account of accounts) {
    const record = progress(account);
    expect(() => Object.assign(record, { learning: 30, paper: 60, trades: 500 })).toThrow();
    expect(record).toEqual({
      account, learning: 0, paper: 0, trades: 0,
      learningTarget: 30, paperTarget: 60, tradesTarget: 500,
    });
    expect(record).not.toBe(progress(account));
  }
  for (const invalid of ['live', '__proto__', null, { learning: 30 }]) {
    expect(() => progress(invalid as Account)).toThrow();
  }
});
