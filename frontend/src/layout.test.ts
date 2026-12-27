import { afterEach, expect, test, vi } from 'vitest';
import { accounts, change, defaults, load, save, widgets } from './layout';
import type { Preferences } from './layout';

afterEach(() => vi.unstubAllGlobals());

function storage() {
  const records = new Map<string, string>();
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => records.get(key) ?? null,
    setItem: (key: string, text: string) => records.set(key, text),
  });
  return records;
}

test('creates a separate default layout for every account', () => {
  storage();
  const { account, window, layouts } = load();
  expect([account, window]).toEqual(['primary', 'continuation']);
  expect(Object.keys(layouts)).toEqual(accounts);
  expect(new Set(accounts.map(a => layouts[a].tiles[0])).size).toBe(accounts.length);
  const { tiles, precision, rows } = layouts.primary;
  expect(tiles.map(t => t.id)).toEqual(widgets);
  expect(tiles.filter(t => t.wide).map(t => t.id)).toEqual(['activity', 'comparison']);
  expect([precision, rows]).toEqual([4, 6]);
});

test('moves and resizes the chosen tile without changing earlier states', () => {
  const original = defaults();
  const moved = change(original, { type: 'moveUp', id: 'activity' });
  expect(moved.tiles.slice(0, 3).map(t => t.id)).toEqual(['equity', 'activity', 'progress']);
  const narrow = change(moved, { type: 'widen', id: 'activity' });
  expect(narrow.tiles[1]?.wide).toBe(false);
  expect(moved.tiles[1]?.wide).toBe(true);
  expect(change(narrow, { type: 'widen', id: 'activity' })).toEqual(moved);
  expect(change(moved, { type: 'moveDown', id: 'activity' })).toEqual(original);
  expect(change(original, { type: 'moveUp', id: 'equity' })).toBe(original);
  expect(change(original, { type: 'moveDown', id: 'market' })).toBe(original);
  expect(original).toEqual(defaults());
});

test('keeps at least one tile, ignores duplicates and restores a missing tile at the end', () => {
  let layout = defaults();
  for (const id of widgets) layout = change(layout, { type: 'remove', id });
  expect(layout.tiles).toEqual([{ id: 'market', wide: false }]);
  expect(change(layout, { type: 'add', id: 'market' })).toBe(layout);
  expect(change(layout, { type: 'widen', id: 'activity' })).toBe(layout);
  const restored = change(layout, { type: 'add', id: 'activity' });
  expect(restored.tiles[1]).toEqual({ id: 'activity', wide: true });
  expect(change(restored, { type: 'reset' })).toEqual(defaults());
});

test('persists only account views, keeps legacy keys separate and resets one layout', () => {
  const records = storage();
  records.set('autotrader.widgets.v2', '["configuration"]');
  const prefs = load();
  prefs.window = 'reversal';
  prefs.account = 'stress';
  prefs.layouts.stress = change(prefs.layouts.stress, { type: 'rows', value: 3 });
  prefs.layouts.primary = change(prefs.layouts.primary, { type: 'precision', value: 8 });
  expect(save(prefs)).toBe(true);
  const restored = load();
  expect(restored).toEqual(prefs);
  restored.layouts.stress = change(restored.layouts.stress, { type: 'reset' });
  expect(save(restored)).toBe(true);
  expect(load().layouts.stress).toEqual(defaults());
  expect(load().layouts.primary.precision).toBe(8);
  expect(load().layouts.challenger.precision).toBe(4);
  expect(records.get('autotrader.widgets.v2')).toBe('["configuration"]');
  expect(records.size).toBe(2);
  expect(JSON.parse(records.get('autotrader.dashboard.v1')!)).toEqual(restored);
});

test('rejects malformed or oversized saved views without trusting evidence or flags', () => {
  const records = storage();
  const fallback = load();
  const valid: Preferences = { ...fallback, account: 'learning', window: 'mixed' };
  const layout = valid.layouts.learning;
  const key = 'autotrader.dashboard.v1';
  for (const raw of ['[', 'null', '{}', ' '.repeat(4096) + JSON.stringify(valid)]) {
    records.set(key, raw);
    expect(load()).toEqual(fallback);
  }
  for (const bad of [
    { ...valid, account: '__proto__' }, { ...valid, window: 'unknown' },
    { ...valid, layouts: {} }, { ...valid, creditedTrades: 500 },
    ...[
      { tiles: [] }, { tiles: [layout.tiles[0], layout.tiles[0]] },
      { tiles: [...layout.tiles, layout.tiles[0]] }, { tiles: [null] },
      { tiles: [{ id: 'market', wide: 1 }] }, { tiles: [{ id: 'trade', wide: true }] },
      { tiles: [{ id: 'equity', wide: false, balance: 999 }] },
      { live: true }, { rows: '3' }, { precision: 1000 },
    ].map(fields => ({
      ...valid, layouts: { ...valid.layouts, learning: { ...layout, ...fields } },
    })),
  ]) {
    records.set(key, JSON.stringify(bad));
    expect(load()).toEqual(fallback);
    records.clear();
    expect(save(bad as Preferences)).toBe(false);
    expect(records.size).toBe(0);
  }
});

test('denied storage or quota exhaustion leaves in-memory views usable', () => {
  function refuse() { throw new Error('blocked'); }
  vi.stubGlobal('localStorage', { getItem: refuse, setItem: refuse });
  const session = load();
  session.layouts.btc = change(session.layouts.btc, { type: 'rows', value: 12 });
  expect(save(session)).toBe(false);
  expect(session.layouts.btc.rows).toBe(12);
  expect(load().layouts.btc).toEqual(defaults());
});
