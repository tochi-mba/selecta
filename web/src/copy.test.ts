import { afterEach, describe, expect, it } from 'vitest';
import { copy, copyPlace, musicHomeOf, setCopyPlace, setMusicHome, words, type MusicHome } from './copy';
import { setFlags } from './flags';
import { GLOSSARY, glossaryOn, type GlossaryTerm } from './ui/glossaryTerms';
import { THEMES } from './ui/ThemeChoice';

const MACHINE_WORDS = /this PC|this computer|File Explorer|Restart SelectaDJ/i;

afterEach(() => { setCopyPlace('desktop'); setMusicHome('cloud_library'); });

const HOMES: MusicHome[] = ['cloud_library', 'device', 'both'];

describe('the copy layer', () => {
  it('keeps the local words exactly as they were', () => {
    expect(copy.desktop).toMatchSnapshot();
  });

  it('has Cloud words for every Desktop sentence, wherever the music lives', () => {
    expect(copy.cloud).toMatchSnapshot();
    for (const home of HOMES) expect(Object.keys(copy.cloud[home]).sort()).toEqual(Object.keys(copy.desktop).sort());
  });

  it('never tells a Cloud listener about their PC, File Explorer or restarting SelectaDJ', () => {
    for (const home of HOMES) {
      for (const [key, text] of Object.entries(copy.cloud[home])) expect([key, text]).not.toEqual([key, expect.stringMatching(MACHINE_WORDS)]);
    }
  });

  it('never tells a member with music on this device that it is uploaded or done by SelectaDJ Cloud', () => {
    // only the sentences that differ by home: the shared privacy note rightly names uploads too
    const own = Object.entries(copy.cloud.device).filter(([key, text]) => text !== copy.cloud.cloud_library[key as keyof typeof copy.desktop]);
    expect(own.length).toBeGreaterThan(5);
    for (const [key, text] of own) expect([key, text]).not.toEqual([key, expect.stringMatching(/(?<!not )upload(?!ed)|SelectaDJ Cloud (does|separates|listening)|by SelectaDJ Cloud|in SelectaDJ Cloud\./)]);
  });

  it('never tells a member whose music is in the cloud library that nothing is prepared ahead', () => {
    for (const text of Object.values(copy.cloud.cloud_library)) expect(text).not.toMatch(/nothing is prepared/);
  });

  it('says what this device prepares ahead, for each of its two switches', () => {
    setCopyPlace('cloud');
    setMusicHome('device');
    const said = (features: Record<string, boolean>) => { setFlags(features); return words().libraryReadyMeaning; };
    try {
      const none = said({ 'cloud.device_analysis': false, 'cloud.device_render': false });
      const songs = said({ 'cloud.device_analysis': true, 'cloud.device_render': false });
      const transitions = said({ 'cloud.device_analysis': false, 'cloud.device_render': true });
      const all = said({ 'cloud.device_analysis': true, 'cloud.device_render': true });
      expect(none).toMatch(/nothing is prepared in advance/);
      expect(songs).toMatch(/prepares each song in the background/);
      expect(songs).not.toMatch(/ahead of time|nothing is prepared/);
      expect(transitions).toMatch(/next transitions on this device ahead of time/);
      expect(transitions).not.toMatch(/background|nothing is prepared/);
      expect(all).toMatch(/in the background.*ahead of time/);
      // a server that has not said leaves both off: nothing is claimed that may not happen
      expect(said({})).toBe(none);
      setMusicHome('both');
      expect(said({ 'cloud.device_analysis': true, 'cloud.device_render': true })).toMatch(/cloud library are prepared ahead of time; songs on this device are prepared in the background/);
      expect(said({})).toBe(copy.cloud.both.libraryReadyMeaning);
      for (const text of [none, songs, transitions, all]) expect(text).not.toMatch(/render|measure|flag/i);
    } finally {
      setFlags(null);
    }
  });

  it('starts on Desktop and follows the server’s place, then where the music lives', () => {
    expect(copyPlace()).toBe('desktop');
    expect(words().startAudioStays).toBe('Your audio stays on this PC.');
    setCopyPlace('cloud');
    expect(words().startAudioStays).toBe('Your audio stays private to your workspace.');
    setMusicHome('device');
    expect(words().startAudioStays).toBe('Your audio stays on this device.');
    setCopyPlace('desktop');
    expect(words().startAudioStays).toBe('Your audio stays on this PC.');
  });

  it('reads where the music lives from what the account holds', () => {
    expect(musicHomeOf(true, true)).toBe('both');
    expect(musicHomeOf(true, false)).toBe('device');
    expect(musicHomeOf(false, true)).toBe('cloud_library');
    expect(musicHomeOf(false, false)).toBe('none');
  });

  it('reaches the glossary and theme names after they were loaded', () => {
    const rendered = () => GLOSSARY.find((term) => term.id === 'rendered')!.plain;
    const system = () => THEMES.find((theme) => theme.id === 'system')!.label;
    expect(rendered()).toMatch(/on this PC/);
    expect(system()).toBe('Match this computer');
    setCopyPlace('cloud');
    expect(rendered()).toMatch(/SelectaDJ Cloud/);
    expect(system()).toBe('Match this device');
  });

  it('calls the privacy entry Local-only on the computer app only, and promises Cloud no more than is true', () => {
    const privacy = () => GLOSSARY.find((term) => term.id === 'local-only')!;
    expect(privacy().term).toBe('Local-only');
    setCopyPlace('cloud');
    // nothing in Cloud is local-only, so the entry is not called that there
    expect(privacy().term).toBe('Privacy');
    for (const home of ['cloud_library', 'device', 'both'] as const) {
      setMusicHome(home);
      for (const text of [words().glossaryPrivacy, words().glossaryPrivacyNoLyrics]) {
        // staff support, Lucy's AI provider and a room's guests can each be shown some details, and
        // a device song's row holds more than a title, an artist and a fingerprint
        expect(text).not.toMatch(/Only you can reach|only its title, artist and fingerprint/);
        expect(text).toMatch(/never the audio/);
      }
    }
  });
});

describe('Music terms in Cloud (T-20261129-3eee)', () => {
  /** The computer app's claims that are untrue in Cloud, where the browser works most transitions
   * out as the mix plays, a song is one recording, and a request waits for Add next. */
  const COMPUTER_APP_ONLY = /rendered again|Not rendered yet|“In line”|can’t move around|finished piece|cleared to save space|only adds it once|One audio file|in this window|stems are kept|Let SelectaDJ decide|isn’t analysed or mixed/;
  const said = (term: GlossaryTerm) => [term.term, term.plain, term.effect ?? '', term.reversible ?? ''].join(' ');
  const shown = () => new Map(glossaryOn().map((term) => [term.id, term]));
  afterEach(() => setFlags(null));

  it('says only what is true in Cloud, wherever the music lives', () => {
    setFlags({ 'cloud.browser_harmonic': true });
    setCopyPlace('cloud');
    for (const home of HOMES) {
      setMusicHome(home);
      const terms = glossaryOn();
      expect(terms.length).toBeGreaterThan(30);
      for (const term of terms) expect([term.id, said(term)]).not.toEqual([term.id, expect.stringMatching(COMPUTER_APP_ONLY)]);
      for (const term of terms) expect([term.id, said(term)]).not.toEqual([term.id, expect.stringMatching(MACHINE_WORDS)]);
      const words = shown();
      expect(words.get('transition')!.effect).toBeUndefined();
      expect(words.get('request')!.plain).toMatch(/Add next plays it right after/);
      expect(words.get('song')!.plain).toMatch(/however many files of it you have/);
    }
  });

  it('keeps Priority where this device measures songs, and Set aside where a song can be marked', () => {
    setCopyPlace('cloud');
    setFlags({ 'cloud.browser_harmonic': true, 'library.corrections': true });
    setMusicHome('device');
    expect(shown().get('priority')!.plain).toBe('Songs on the priority list are measured first on this device, before the others still waiting.');
    expect(shown().get('set-aside')!.reversible).toBe('Choose This is music in its details.');
    setMusicHome('both');
    expect(shown().has('priority')).toBe(true);
    // a cloud library is measured by SelectaDJ Cloud, and without the browser's measuring nothing offers it
    setMusicHome('cloud_library');
    expect(shown().has('priority')).toBe(false);
    setMusicHome('device');
    setFlags({ 'cloud.browser_harmonic': false, 'library.corrections': false });
    expect(shown().has('priority')).toBe(false);
    expect(shown().has('set-aside')).toBe(false);
  });

  it('leaves the computer app’s entries word for word', () => {
    setFlags({ 'cloud.browser_harmonic': true, 'library.corrections': true });
    const desktop = new Map(GLOSSARY.map((term) => [term.id, said(term)]));
    for (const term of glossaryOn()) expect(said(term)).toBe(desktop.get(term.id));
    expect(shown().get('transition')!.effect).toMatch(/plays as one finished piece/);
    expect(shown().get('set-aside')!.reversible).toMatch(/Let SelectaDJ decide again/);
  });
});
