export const widgets = [
  'equity', 'progress', 'activity', 'comparison', 'risk', 'profit', 'research', 'market',
] as const;
export type Widget = typeof widgets[number];
export type Tile = { id: Widget, wide: boolean };
export type Layout = { tiles: Tile[], precision: 2 | 4 | 8, rows: 3 | 6 | 12 };
export type Change =
  | { type: 'add' | 'remove' | 'widen' | 'moveUp' | 'moveDown', id: Widget }
  | { type: 'reset' }
  | { type: 'precision', value: Layout['precision'] }
  | { type: 'rows', value: Layout['rows'] };

export const accounts = ['primary', 'challenger', 'stress', 'btc', 'eth', 'cash', 'learning'] as const;
export type Account = typeof accounts[number];
export type Preferences = {
  account: Account,
  window: 'continuation' | 'reversal' | 'mixed',
  layouts: Record<Account, Layout>,
};

function tile(id: Widget): Tile {
  return { id, wide: id === 'activity' || id === 'comparison' };
}

export function defaults(): Layout {
  return { tiles: widgets.map(tile), precision: 4, rows: 6 };
}

export function change(layout: Layout, action: Change): Layout {
  switch (action.type) {
    case 'reset': return defaults();
    case 'precision': return { ...layout, precision: action.value };
    case 'rows': return { ...layout, rows: action.value };
  }
  if (!widgets.includes(action.id)) return layout;
  const tiles = layout.tiles.slice();
  const index = tiles.findIndex(t => t.id === action.id);
  const current = tiles[index];
  if (action.type === 'add') {
    return current ? layout : { ...layout, tiles: [...tiles, tile(action.id)] };
  }
  if (!current) return layout;
  if (action.type === 'remove') {
    if (tiles.length === 1) return layout;
    tiles.splice(index, 1);
  } else if (action.type === 'widen') {
    tiles[index] = { ...current, wide: !current.wide };
  } else {
    const target = index + (action.type === 'moveUp' ? -1 : 1);
    if (target < 0 || target >= tiles.length) return layout;
    tiles.splice(index, 1);
    tiles.splice(target, 0, current);
  }
  return { ...layout, tiles };
}

const key = 'autotrader.dashboard.v1';
const maxLength = 4096;

function fields(value: unknown, keys: readonly string[]): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
    && Object.keys(value).length === keys.length && keys.every(k => Object.hasOwn(value, k));
}

// Copy only recognised display settings, even when saving an object supplied by the UI.
function display(value: unknown): Preferences | null {
  if (!fields(value, ['account', 'window', 'layouts'])) return null;
  const { account, window, layouts } = value;
  const selected = accounts.find(a => a === account);
  if (!selected || !fields(layouts, accounts)
    || (window !== 'continuation' && window !== 'reversal' && window !== 'mixed')) return null;
  const clean = {} as Record<Account, Layout>;
  for (const name of accounts) {
    const layout = layouts[name];
    if (!fields(layout, ['tiles', 'precision', 'rows'])) return null;
    const { tiles, precision, rows } = layout;
    if (!Array.isArray(tiles) || !tiles.length || tiles.length > widgets.length
      || (precision !== 2 && precision !== 4 && precision !== 8)
      || (rows !== 3 && rows !== 6 && rows !== 12)) return null;
    const checked: Tile[] = [];
    for (const item of tiles) {
      if (!fields(item, ['id', 'wide']) || typeof item.wide !== 'boolean') return null;
      const id = widgets.find(w => w === item.id);
      if (!id || checked.some(t => t.id === id)) return null;
      checked.push({ id, wide: item.wide });
    }
    clean[name] = { tiles: checked, precision, rows };
  }
  return { account: selected, window, layouts: clean };
}

export function load(): Preferences {
  try {
    const raw = localStorage.getItem(key);
    if (raw && raw.length <= maxLength) {
      const value = display(JSON.parse(raw));
      if (value) return value;
    }
  } catch { /* Storage can be unavailable in a private browser session. */ }
  const layouts = {} as Record<Account, Layout>;
  for (const name of accounts) layouts[name] = defaults();
  return { account: 'primary', window: 'continuation', layouts };
}

export function save(preferences: Preferences): boolean {
  try {
    const value = display(preferences);
    if (!value) return false;
    localStorage.setItem(key, JSON.stringify(value));
    return true;
  } catch {
    return false;
  }
}
