import { accounts, type Account } from './layout';
import data from './study.json';

// The bundled summary is an exhibit. No browser input can update model evidence.
function freeze(value: unknown): void {
  if (value && typeof value === 'object') {
    for (const child of Object.values(value)) freeze(child);
    Object.freeze(value);
  }
}

freeze(data);
export const study = data;

// Synthetic runs cannot start a clock or supply any part of a qualifying record.
export function progress(account: Account) {
  if (!accounts.includes(account)) throw new Error('Unknown simulation account');
  return Object.freeze({
    account, learning: 0, paper: 0, trades: 0,
    learningTarget: 30, paperTarget: 60, tradesTarget: 500,
  } as const);
}
