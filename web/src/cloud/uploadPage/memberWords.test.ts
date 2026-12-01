import { describe, expect, it } from 'vitest';
import { CONNECTION_LOST, memberWords, NOT_KEPT, RAN_OUT_OF_TIME } from './uploadPageWords';

// A song's trouble on the upload page is said in plain words: the service's own words when they
// are plain, and never an id, a reservation or a browser's network jargon.
describe('memberWords', () => {
  it('keeps the service’s plain words as they are', () => {
    for (const plain of [
      'This song is 42 minutes long, over your plan’s 30 minutes limit.',
      'That needs 0.1 GB, and 4.9 GB of 5.0 GB is in use.',
      'This file is not audio SelectaDJ can read.',
    ]) expect(memberWords(plain)).toBe(plain);
  });

  it('turns a lapsed reservation into words about time, without its id', () => {
    const said = memberWords('Reservation 01a21a79-2d94-7af0-b9b3-fd9faea737d3 was expired, so it can\'t be committed.');
    expect(said).toBe(RAN_OUT_OF_TIME);
    expect(said).not.toMatch(/reservation|01a21a79/i);
  });

  it('never shows an id, a session or an exception, whatever the words around it', () => {
    expect(memberWords('Upload session 0190f3a2-7c41-7d22-9a10-55aa77bb99cc failed')).toBe(NOT_KEPT);
    expect(memberWords('There is no asset 01HZX3K8Q9V2M4N6P7R8S9T0AB.')).toBe(NOT_KEPT);
    expect(memberWords('Traceback (most recent call last): ...')).toBe(NOT_KEPT);
    expect(memberWords('This upload took too long and expired; please upload the file again.')).toBe('This upload took too long and expired; please upload the file again.');
  });

  it('says a browser’s network failure as a dropped connection', () => {
    expect(memberWords('Failed to fetch')).toBe(CONNECTION_LOST);
    expect(memberWords('NetworkError when attempting to fetch resource.')).toBe(CONNECTION_LOST);
    expect(memberWords('Load failed')).toBe(CONNECTION_LOST);
  });

  it('leaves no detail as no detail', () => {
    expect(memberWords(undefined)).toBeUndefined();
    expect(memberWords('')).toBe('');
  });
});
