import { expect, test } from 'vitest';
import { accounts } from './layout';
import { rehearse } from './rehearsal';
import { progress } from './research';

test('learning ends before the first frozen paper observation', () => {
  expect(rehearse(0)).toMatchObject({ learning: 0, paper: 0, remainingLearning: 30, trades: 0 });
  expect(rehearse(29)).toMatchObject({ remainingLearning: 1, paper: 0, trades: 0 });
  expect(rehearse(30)).toMatchObject({ learning: 30, remainingLearning: 0, paper: 0, trades: 0 });
  expect(rehearse(31)).toMatchObject({ learning: 30, paper: 1, remainingPaper: 59, trades: 7 });
});

test('excludes duplicate, other account, changed version and pending order in turn', () => {
  expect([31, 32, 33, 34, 35].map(day => {
    const { trades, ignored } = rehearse(day);
    return [trades, ignored];
  })).toEqual([[7, 0], [18, 1], [18, 2], [33, 3], [41, 4]]);
});

test('the illustration can pass 60 paper days with too few closed trades', () => {
  expect(rehearse(89)).toMatchObject({ remainingPaper: 1, trades: 472 });
  expect(rehearse(90)).toMatchObject({ paper: 60, remainingPaper: 0, trades: 480, remainingTrades: 20 });
  expect([91, 92, 93, 94, 95].map(d => rehearse(d).trades)).toEqual([480, 488, 490, 497, 500]);
  expect(rehearse(95)).toEqual({
    example: true, credited: false, learning: 30, paper: 65, trades: 500, ignored: 4,
    remainingLearning: 0, remainingPaper: 0, remainingTrades: 0,
  });
});

test('rewinding never changes account records or awards credit', () => {
  const before = accounts.map(progress);
  for (let day = 95; day >= 0; day--) {
    const example = rehearse(day);
    expect(example.learning + example.paper).toBe(day);
    expect(example.credited).toBe(false);
    expect(example.example).toBe(true);
  }
  expect(rehearse(0).trades).toBe(0);
  expect(accounts.map(progress)).toEqual(before);
});

test('rejects input outside the complete scripted days', () => {
  for (const value of [-1, 3.5, 96, NaN, Infinity, '30', undefined, null, true, {}]) {
    expect(() => rehearse(value as number)).toThrow(RangeError);
  }
});
