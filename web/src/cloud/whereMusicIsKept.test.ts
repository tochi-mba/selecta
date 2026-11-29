import { afterEach, describe, expect, it } from 'vitest';
import { setAccountFeatures } from '../flags';
import { nothingLeftWords } from '../views/Adder';
import { PLAYS_HERE_REASONS, playsHereReason } from './deviceMusicMixes';
import { NOT_IN_YOUR_CLOUD_LIBRARY, NOT_ON_THIS_DEVICE } from './deviceMusicRequests';
import { footerWords } from './hosted/hostedWords';
import { NOT_IN_LIBRARY, NOWHERE, TOO_FEW, TOO_FEW_IN_LIBRARY } from './localExport';
import { CLOUD_ONLY_FOOTER, setShellHomes, type MusicHomes } from './musicHomes';

// One rule, checked across the small sentences the shell builds: an account whose songs play from
// its cloud library is never told they are "on this device", an account with no music on its
// devices is never told about a device or a folder, and an account with music only on its devices
// reads what it always read.

const open = (homes: MusicHomes | null) => { setAccountFeatures({ 'cloud.one_shell': true }); setShellHomes(homes); };
const DEVICES_ONLY: MusicHomes = { device: true, cloud: false };
const BOTH: MusicHomes = { device: true, cloud: true };
const CLOUD_ONLY: MusicHomes = { device: false, cloud: true };
const DEVICE_WORDS = /this device|this browser|folder|Connect/i;

afterEach(() => { setShellHomes(null); setAccountFeatures(null); });

describe('a song suggested because it can play', () => {
  it('is said to play on this device only while every song is on a device', () => {
    open(DEVICES_ONLY);
    expect(playsHereReason()).toBe('Plays on this device');
    open(BOTH);
    expect(playsHereReason()).toBe('Plays here');
    open(CLOUD_ONLY);
    expect(playsHereReason()).toBe('Plays here');
    // both are the plain "it can play" reason, so the adder still reads the list as unranked
    expect(PLAYS_HERE_REASONS).toEqual(['Plays on this device', 'Plays here']);
  });
});

describe('the adder with every playable song already in the mix', () => {
  it('sends each kind of account to the place it adds music from', () => {
    open(DEVICES_ONLY);
    expect(nothingLeftWords()).toBe('Every song that plays on this device is already in the mix. Connect more music in Library to add others.');
    open(BOTH);
    expect(nothingLeftWords()).toBe('Every song that can play here is already in the mix. Add more music in Library to add others.');
    open(CLOUD_ONLY);
    expect(nothingLeftWords()).toBe('Every song in your cloud library is already in the mix. Upload more music to add others.');
    expect(nothingLeftWords()).not.toMatch(DEVICE_WORDS);
  });

  it('outside the one shell is as it was', () => {
    setShellHomes(null);
    expect(nothingLeftWords()).toContain('plays on this device');
  });
});

describe('the words kept for an account with no music on its devices', () => {
  it('name the cloud library, never a device, a browser or a folder', () => {
    for (const words of [NOT_IN_YOUR_CLOUD_LIBRARY, NOT_IN_LIBRARY('Blue'), TOO_FEW_IN_LIBRARY, CLOUD_ONLY_FOOTER]) {
      expect(words).toContain('cloud library');
      expect(words.replace('all your devices', '')).not.toMatch(DEVICE_WORDS);
    }
  });

  it('stand beside the device words, which an account with music on its devices keeps', () => {
    expect(NOT_ON_THIS_DEVICE).toContain('isn’t on this device');
    expect(NOWHERE('Blue')).toContain('can’t be read on this device');
    expect(TOO_FEW).toContain('this device can read');
  });
});

describe('the name of where uploaded songs are kept', () => {
  it('is your cloud library in every footer, and never SelectaDJ storage', () => {
    for (const words of [footerWords(true), footerWords(true, true), CLOUD_ONLY_FOOTER]) {
      expect(words).toContain('your cloud library');
      expect(words).not.toMatch(/SelectaDJ storage|hosted|your storage/i);
    }
    // an account with nothing uploaded is told nothing about a cloud library
    expect(footerWords(false)).toBe('SelectaDJ Cloud. Your music files stay on your devices; your account keeps their details.');
  });
});
