// Scripted counts for one frozen example after 30 fully observed learning days.
// These are invented observations, never a trading pace or a target per day.
const closes = [
  7, 11, 0, 15, 8, 6, 13, 4, 8, 8,
  4, 9, 16, 8, 0, 12, 5, 8, 10, 8,
  11, 2, 7, 0, 13, 14, 9, 6, 10, 8,
  0, 10, 4, 5, 16, 14, 11, 12, 5, 3,
  16, 0, 0, 12, 4, 13, 10, 9, 8, 8,
  3, 4, 7, 13, 12, 11, 10, 5, 7, 8,
  0, 8, 2, 7, 3,
];

const entries = closes.flatMap((count, i) =>
  Array.from({ length: count }, (_, j) => ({
    day: 31 + i, id: `${i}-${j}`, account: 'A', version: 1, kind: 'close',
  })),
);
entries.push(
  { day: 32, id: '0-0', account: 'A', version: 1, kind: 'close' }, // duplicate after restart
  { day: 33, id: 'other', account: 'B', version: 1, kind: 'close' },
  { day: 34, id: 'changed', account: 'A', version: 2, kind: 'close' },
  { day: 35, id: 'pending', account: 'A', version: 1, kind: 'order' },
);

// The slider selects a prefix of this complete example. It cannot advance an account.
export function rehearse(day: number) {
  if (!Number.isInteger(day) || day < 0 || day > 30 + closes.length) {
    throw new RangeError('Choose an example day from 0 to 95');
  }
  const learning = Math.min(day, 30);
  const paper = day - learning;
  const seen = new Set<string>();
  let ignored = 0;
  for (const entry of entries) {
    if (entry.day > day) continue;
    if (entry.account !== 'A' || entry.version !== 1 || entry.kind !== 'close' || seen.has(entry.id)) {
      ignored++;
    } else {
      seen.add(entry.id);
    }
  }
  return Object.freeze({
    example: true, credited: false, learning, paper, trades: seen.size, ignored,
    remainingLearning: 30 - learning, remainingPaper: Math.max(0, 60 - paper),
    remainingTrades: Math.max(0, 500 - seen.size),
  } as const);
}
