import type { MusicHome } from '../copy';
import type { AccountProgress } from './deviceMusicDiscoveries';

/** What Harmonic matches says in Cloud, true for where the account's music lives: the cloud
 * library, this device, or both (copy.ts `MusicHome`). With cloud.harmonic_matches off (`whole`
 * false) the page says exactly what it said before: key profiles measured on this device. */

const count = (value: number, one: string, many: string) => `${value.toLocaleString('en-GB')} ${value === 1 ? one : many}`;

/** What an answer on a chord match does with cloud.harmonic_answers_shape_mixes on: the planner
 * pulls a Yes pair together when both songs are in a mix, and a No pair's keys stop counting for
 * them (planner_core/chord_answers.py). Never a song added to a mix. */
export const SHAPES_MIXES = 'A Yes brings the two songs together when both are in a mix, and a No stops SelectaDJ pairing them for harmony.';

/** The page's first paragraph: what SelectaDJ compares, and where the answers are kept. `shapes`:
 * the account's planner follows the answers on chord matches (cloud.harmonic_answers_shape_mixes). */
export function introWords({ whole, home, keyPairs, shapes = false }: { whole: boolean; home: MusicHome; keyPairs: boolean; shapes?: boolean }): string {
  if (!whole) {
    return 'SelectaDJ measures each song’s key across the whole song, here on this device, and pairs songs whose key profiles line up. It doesn’t follow the chords bar by bar the way SelectaDJ on a computer does, so treat each pair as a suggestion to check by ear. Your music never leaves this device, and your answers stay in this browser and never add anything to a mix.';
  }
  const songs = home === 'cloud_library' ? 'every song in your cloud library'
    : home === 'both' ? 'every song your account has measured, in your cloud library and on your devices'
      : 'every song your account has measured on your devices';
  const chords = `SelectaDJ follows the chords of ${songs} bar by bar, the way SelectaDJ on a computer does, and pairs songs that share a run of chords. It plays you the chords it heard, then each song with them underneath.`;
  if (!keyPairs || home === 'cloud_library') {
    return shapes
      ? `${chords} Your answers are kept with your account and shape the mixes SelectaDJ makes for you. ${SHAPES_MIXES}`
      : `${chords} Your answers are kept with your account, on every device, and never add anything to a mix.`;
  }
  const keys = 'Songs on this device that your account hasn’t measured yet are paired by their whole-song key instead, a looser suggestion.';
  return shapes
    ? `${chords} ${keys} Answers on chord matches are kept with your account and shape the mixes SelectaDJ makes for you. ${SHAPES_MIXES} Answers on key matches stay in this browser and never add anything to a mix.`
    : `${chords} ${keys} Answers on chord matches are kept with your account; answers on key matches stay in this browser. Neither adds anything to a mix.`;
}

/** How far the account's sweep has got, a line each: what is still being measured in the cloud
 * library, how many songs are compared, and anything that can't be. `deviceSongs`: songs this
 * device measures for their key, which count towards a library big enough for pairs. */
export function accountWords(account: AccountProgress, deviceSongs: number, background = false): string[] {
  const lines: string[] = [];
  const known = account.songs + account.measuring;
  if (known < 2 && deviceSongs < 2) {
    lines.push('Harmonic matches need at least two measured songs. Add more music, and pairs turn up as each song is measured.');
  }
  if (account.measuring > 0) {
    lines.push(`${count(account.measuring, 'song in your cloud library is', 'songs in your cloud library are')} still being measured. Matches with ${account.measuring === 1 ? 'it turn' : 'them turn'} up as each one finishes.`);
  }
  const failed = account.failed ?? 0;
  if (failed > 0) {
    lines.push(`${count(failed, 'song in your cloud library', 'songs in your cloud library')} couldn’t be measured, so ${failed === 1 ? 'it isn’t' : 'they aren’t'} compared until ${failed === 1 ? 'it is' : 'they are'} tried again.`);
  }
  const tooLong = account.too_long ?? 0;
  if (tooLong > 0) {
    lines.push(`${count(tooLong, 'song in your cloud library is', 'songs in your cloud library are')} longer than the cloud studio measures, so ${tooLong === 1 ? 'it isn’t' : 'they aren’t'} compared.`);
  }
  if (account.songs >= 2) {
    lines.push(account.swept + account.unreadable < account.songs
      ? `${count(account.swept, 'song', 'songs')} of ${account.songs.toLocaleString('en-GB')} compared with every other so far. The rest are compared ${background ? 'in the background, even with this page closed' : 'while this page is open'}, and more pairs can turn up.`
      : `All ${count(account.songs, 'measured song', 'measured songs')} compared with each other.`);
  }
  if (account.unreadable > 0) {
    lines.push(`${count(account.unreadable, 'measured song', 'measured songs')} couldn’t be read, so ${account.unreadable === 1 ? 'it isn’t' : 'they aren’t'} compared.`);
  }
  return lines;
}

/** Why a chord match can't be heard here (cloud.harmonic_elsewhere): its song, or both, is only
 * on another of the member's devices, named where the holdings say which. */
export function elsewhereWords(away: readonly { title: string; device: string | null }[]): string {
  const on = (device: string | null) => device ?? 'another of your devices';
  const open = (device: string | null) => (device ? `Open SelectaDJ on ${device}` : 'Open SelectaDJ on the device that holds it');
  if (away.length === 0) return '';
  if (away.length === 1) {
    return `${away[0].title} is only on ${on(away[0].device)}, so this match can’t be heard here. ${open(away[0].device)} to hear it, or answer from what you know of the two songs.`;
  }
  const [one, two] = away;
  if (one.device === two.device) {
    return `Both songs are only on ${on(one.device)}, so this match can’t be heard here. ${open(one.device)} to hear it, or answer from what you know of them.`;
  }
  return `${one.title} is only on ${on(one.device)} and ${two.title} only on ${on(two.device)}, so this match can’t be heard here. Answer from what you know of the two songs.`;
}

/** The empty list's words: why there is nothing to hear yet, and whether more can come. */
export function emptyWords({ whole, account, deviceSongs, deviceDone }: {
  whole: boolean; account: AccountProgress | null; deviceSongs: number; deviceDone: boolean;
}): string {
  if (!whole || !account) return 'No harmonic matches yet. They turn up as more of the songs on this device are measured.';
  const stillGoing = account.measuring > 0 || account.swept + account.unreadable < account.songs || (deviceSongs > 0 && !deviceDone);
  if (stillGoing) return 'No harmonic matches yet. They turn up as songs are measured and compared.';
  if (account.waiting > 0) {
    return `${count(account.waiting, 'match is', 'matches are')} between songs that don’t play from here. Open SelectaDJ on the device that holds them to hear ${account.waiting === 1 ? 'it' : 'them'}.`;
  }
  if (account.songs + deviceSongs < 2) return 'No harmonic matches yet.';
  return 'No two of your songs share a run of chords closely enough yet. More can turn up as you add music.';
}
