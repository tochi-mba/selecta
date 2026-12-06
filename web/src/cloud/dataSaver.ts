import { flagListed } from '../flags';

/** cloud.data_saver (T-20261125-5dc9): on a phone plan or a slow connection, the songs next to a
 * cloud library transition and the transition itself play from compressed copies (Opus at
 * 160 kb/s, about 1.2 MB a minute, src/selecta/hosted_lite.py) rather than their lossless files
 * (about 12 MB a minute). Lossless stays on Wi-Fi, and every export is made from the lossless
 * files. The member's choice is kept on this device (Settings, DataSaverSetting.tsx). */
export const dataSaverOn = (): boolean => flagListed('cloud.data_saver');

export type DataSaverChoice = 'auto' | 'always' | 'never';
export const DATA_SAVER_KEY = 'selecta.data-saver';

export const DATA_SAVER_CHOICES: readonly { value: DataSaverChoice; label: string; about: string }[] = [
  { value: 'auto', label: 'On mobile data and slow connections', about: 'Where this browser can tell: Chrome on Android can, Safari on iPhone cannot.' },
  { value: 'always', label: 'Always', about: 'Smaller copies on every connection on this device.' },
  { value: 'never', label: 'Never', about: 'Lossless files on every connection.' },
];

export function dataSaverChoice(): DataSaverChoice {
  try {
    const kept = localStorage.getItem(DATA_SAVER_KEY);
    return kept === 'always' || kept === 'never' ? kept : 'auto';
  } catch {
    return 'auto';
  }
}

export function setDataSaverChoice(choice: DataSaverChoice): void {
  try {
    if (choice === 'auto') localStorage.removeItem(DATA_SAVER_KEY);
    else localStorage.setItem(DATA_SAVER_KEY, choice);
  } catch {
    // storage refused (a private window): the choice lasts this visit
  }
}

/** What the browser says of its connection (the Network Information API, which Chrome has and
 * Safari and Firefox do not). */
export type ConnectionInfo = { saveData?: boolean; effectiveType?: string; type?: string };
const SLOW = new Set(['slow-2g', '2g', '3g']);

/** A connection to save data on: the browser's own data saver, mobile data, or a slow link. */
export function metered(connection: ConnectionInfo | null | undefined): boolean {
  if (!connection) return false;
  return connection.saveData === true || connection.type === 'cellular' || SLOW.has(connection.effectiveType ?? '');
}

const connectionNow = (): ConnectionInfo | null => (
  typeof navigator === 'undefined' ? null : (navigator as Navigator & { connection?: ConnectionInfo }).connection ?? null
);

/** Whether the player should play compressed copies now: the flag on, and the member's choice
 * (always, or automatic on a connection to save data on). */
export function dataSaverNow(connection: ConnectionInfo | null = connectionNow()): boolean {
  if (!dataSaverOn()) return false;
  const choice = dataSaverChoice();
  return choice === 'always' || (choice === 'auto' && metered(connection));
}
