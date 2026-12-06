import { afterEach, describe, expect, it } from 'vitest';
import { CloudError, type Api } from '../api';
import { SAME_IN_LIST } from './uploadPageWords';
import { windowOf, EVERY_ROW } from './UploadEvery';
import { askReadiness, bookOf, forgetReadiness, noteReadiness, waitingAssets } from './uploadReadiness';
import type { UploadItem } from './uploadRunState';
import {
  albumsOf, duplicatesOf, duplicateWords, goingIn, initialsOf, labelOf, nowSending, pipelineChipRest, pipelineHeadline, problemsOf, readyCount, readyWords, runBytesOf,
  stagesOf, timeLeftWords, type Readiness, type ReadyBook,
} from './uploadStages';

let next = 1;
const item = (change: Partial<UploadItem> = {}): UploadItem => ({ id: next++, name: `song ${next}.mp3`, size: 100, state: 'waiting', sent: 0, resumed: false, held: false, ...change });
const added = (asset: string, change: Partial<UploadItem> = {}) => item({ state: 'added', sent: 100, asset, ...change });
const book = (entries: Record<string, Readiness>): ReadyBook => new Map(Object.entries(entries));

afterEach(() => forgetReadiness());

describe('the strip of stages (cloud.upload_pipeline)', () => {
  it('counts the songs going in, sent, checked and ready to mix, against one whole', () => {
    const items = [
      added('a'), added('b'), added('c'),
      item({ state: 'verifying', sent: 100 }),
      item({ state: 'uploading', sent: 40 }),
      item({ state: 'waiting' }),
      // refused by the check after every byte was sent: sent, never checked
      item({ state: 'skipped', sent: 100, code: 'not_audio' }),
      // refused before a byte went, and one the library had: not going in at all
      item({ state: 'skipped', sent: 0, code: 'file_too_large' }),
      item({ state: 'already' }),
    ];
    const stages = stagesOf(items, book({ a: { state: 'ready' }, b: { state: 'working' } }));
    expect(stages.map((stage) => [stage.label, stage.count, stage.of])).toEqual([['Sent', 5, 7], ['Checked', 3, 7], ['Ready to mix', 1, 7]]);
    expect(goingIn(items[7])).toBe(false);
    expect(goingIn(items[8])).toBe(false);
  });

  it('has no ready stage without the cloud studio, so it never invents one', () => {
    expect(stagesOf([added('a')], null).map((stage) => stage.key)).toEqual(['sent', 'checked']);
    expect(readyCount([added('a')], null)).toBe(0);
  });

  it('says the headline, the time left by bytes, and what is being sent now', () => {
    const items = [item({ state: 'uploading', name: 'a.mp3' }), item({ state: 'uploading', name: 'b.mp3', asset: 'x' }), item({ state: 'uploading', name: 'c.mp3' })];
    const stages = stagesOf([...items, ...Array.from({ length: 1237 }, () => item())], null);
    const running = { running: true, halt: null, offline: false, waitReason: null, tally: { toGo: 1240, stopped: 0 } } as unknown as Parameters<typeof pipelineHeadline>[0];
    expect(pipelineHeadline(running, stages)).toBe('Adding 1,240 songs to your cloud library');
    expect(pipelineHeadline({ ...running, running: false, halt: 'member' }, stages)).toBe('Paused. 0 of 1,240 sent.');
    // a big file left weighs what it weighs: 840 MB at 1 MB a second
    expect(timeLeftWords({ bytes: 1_000_000_000, doneBytes: 160_000_000 }, 1_000_000)).toBe('About 14 minutes left to send.');
    expect(timeLeftWords({ bytes: 10, doneBytes: 5 }, null)).toBeNull();
    expect(nowSending(items, null)).toBe('Now sending: a.mp3, b.mp3 and 1 more');
    expect(nowSending([item()], null)).toBeNull();
  });

  it('names a song by its tags when the server has read them, else by its file', () => {
    const tagged = added('t', { name: '01 track.flac' });
    expect(labelOf(tagged, book({ t: { state: 'ready', artist: 'Tems', title: 'Free Mind' } }))).toBe('Tems - Free Mind');
    expect(labelOf(tagged, book({ t: { state: 'ready', title: 'Free Mind' } }))).toBe('Free Mind');
    expect(labelOf(tagged, null)).toBe('01 track.flac');
  });

  it('counts sent and ready for the line above other pages, and what this upload adds', () => {
    const items = [added('a'), added('b'), item({ state: 'uploading', sent: 30 }), item({ state: 'already' })];
    expect(pipelineChipRest(stagesOf(items, book({ a: { state: 'ready' } })))).toBe('2 of 3 sent, 1 ready to mix');
    expect(pipelineChipRest(stagesOf(items, book({})))).toBe('2 of 3 sent');
    expect(runBytesOf(items)).toEqual({ added: 200, toCome: 70 });
  });
});

describe('problems, one card a reason', () => {
  it('groups by the reason the run recorded, in the order they want doing', () => {
    const items = [
      ...Array.from({ length: 25 }, () => item({ state: 'skipped', sent: 100, code: 'not_audio' })),
      item({ state: 'skipped', sent: 100, code: 'corrupt' }),
      item({ state: 'skipped', sent: 0, code: 'file_too_large', detail: 'This file is 612.0 MB, over the 500 MB limit per file.' }),
      item({ state: 'failed', why: 'connection', detail: 'The connection dropped.' }),
      item({ state: 'failed', why: 'room' }),
      ...Array.from({ length: 12 }, (_unused, index) => added(`long-${index}`)),
      added('bad'),
      item({ state: 'skipped', sent: 100, detail: 'Something else.' }),
      added('fine'),
    ];
    const known = new Map<string, { state: 'too_long' | 'failed' | 'ready' }>([['bad', { state: 'failed' }], ['fine', { state: 'ready' }]]);
    for (let index = 0; index < 12; index += 1) known.set(`long-${index}`, { state: 'too_long' });
    const problems = problemsOf(items, known);
    expect(problems.map((problem) => [problem.kind, problem.items.length])).toEqual([
      ['retry', 1], ['no_room', 1], ['not_audio', 26], ['too_big', 1], ['over_limit', 12], ['not_analysed', 1], ['other', 1],
    ]);
    expect(problems[2].title).toBe('26 files are not audio SelectaDJ can read');
    expect(problems[3].lead).toBe('This file is 612.0 MB, over the 500 MB limit per file.');
    expect(problems[4].title).toBe('12 songs are over 30 minutes');
    expect(problemsOf([added('fine')], known)).toEqual([]);
  });

  it('puts songs longer than the plan takes in their own card, by the server code (T-20261130-cf49)', () => {
    const long = (minutes: number) => item({ state: 'skipped', sent: 100, code: 'plan_duration', detail: `This song is ${minutes} minutes long, over your plan's 20 minutes limit.` });
    const items = [long(25), long(31), item({ state: 'skipped', sent: 100, code: 'not_audio' })];
    const problems = problemsOf(items, null);
    expect(problems.map((problem) => [problem.kind, problem.items.length])).toEqual([['not_audio', 1], ['plan_length', 2]]);
    expect(problems[1].title).toBe('2 songs are longer than your plan allows');
    expect(problems[1].lead).toBe('They were not added and use none of your Cloud storage. A plan that takes longer songs can add them.');
    // one song says its own length and the plan's
    expect(problemsOf([long(25)], null)[0].lead).toBe("This song is 25 minutes long, over your plan's 20 minutes limit.");
  });

  it('makes songs the library had one card, apart from songs listed twice', () => {
    const items = [item({ state: 'already', held: true }), item({ state: 'already' }), item({ state: 'already', detail: SAME_IN_LIST })];
    const found = duplicatesOf(items);
    expect(found).toEqual({ library: 2, twice: 1, held: 1 });
    expect(duplicateWords(found)).toBe('2 are already in your library and 1 was in this list twice');
    expect(duplicateWords({ library: 40, twice: 0 })).toBe('40 are already in your library');
  });
});

describe('ready now, and what just became ready', () => {
  it('says the ready ones can be mixed without waiting for the rest', () => {
    expect(readyWords(980, 1240)).toEqual({ title: '980 songs are ready now', lead: 'No need to wait for the rest.' });
    expect(readyWords(3, 3).title).toBe('All 3 songs are ready to mix');
    // one over 30 minutes is never waited for: its own card says why
    expect(readyWords(36, 37, 0).title).toBe('36 songs are ready to mix');
  });

  it('groups ready songs by album tag, else folder, else artist, newest first', () => {
    const items = [
      added('a1', { folder: 'Rips' }), added('a2'), added('f1', { folder: 'Lagos Nights' }), added('r1'), added('o1'), added('w1'),
    ];
    const albums = albumsOf(items, book({
      a1: { state: 'ready', album: 'Made in Lagos', artist: 'Wizkid', songId: 7, at: 10 },
      a2: { state: 'ready', album: 'made in lagos', artist: 'Wizkid', at: 50 },
      f1: { state: 'ready', at: 40 },
      r1: { state: 'ready', artist: 'Tems', at: 30 },
      o1: { state: 'ready', at: 20 },
      w1: { state: 'working', album: 'Not yet counted' },
    }));
    expect(albums.map((album) => [album.title, album.by, album.count, album.songId])).toEqual([
      ['Made in Lagos', 'Wizkid', 2, 7], ['Lagos Nights', null, 1, null], ['Tems', null, 1, null], ['Other songs', null, 1, null],
    ]);
    expect(albumsOf(items, null)).toEqual([]);
  });

  it('gives a tile without a cover up to two initials', () => {
    expect(initialsOf('Made in Lagos')).toBe('ML');
    expect(initialsOf('Rave & Roses')).toBe('RR');
    expect(initialsOf('Essence')).toBe('E');
    expect(initialsOf('!!!')).toBe('#');
  });
});

describe('following added songs until they are ready', () => {
  it('asks only about songs still being analysed, and keeps when each first became ready', async () => {
    const asked: string[][] = [];
    const api = (async (_path: string, init?: RequestInit) => {
      const { ids } = JSON.parse(String(init?.body)) as { ids: string[] };
      asked.push(ids);
      return { songs: ids.map((id) => ({ id, state: id === 'a' ? 'ready' : 'working', title: `T ${id}`, song_id: 1 })) };
    }) as Api;
    const items = [added('a'), added('b'), item({ state: 'uploading' })];
    expect(waitingAssets(items, bookOf('ws'))).toEqual(['a', 'b']);
    await askReadiness(api, 'ws', 'ws', waitingAssets(items, bookOf('ws')));
    expect(asked).toEqual([['a', 'b']]);
    const first = bookOf('ws').get('a');
    expect(first).toMatchObject({ state: 'ready', title: 'T a', songId: 1 });
    expect(waitingAssets(items, bookOf('ws'))).toEqual(['b']);
    noteReadiness('ws', [{ id: 'a', state: 'ready', title: 'T a', song_id: 1 }], (first?.at ?? 0) + 5_000);
    expect(bookOf('ws').get('a')?.at).toBe(first?.at);
  });

  it('stops asking a server with no cloud studio', async () => {
    let asked = 0;
    const api = (async () => { asked += 1; throw new CloudError('Not found', 404, 'not_found'); }) as unknown as Api;
    await askReadiness(api, 'ws', 'ws', ['a']);
    await askReadiness(api, 'ws', 'ws', ['a']);
    expect(asked).toBe(1);
  });
});

describe('every song, a screenful at a time', () => {
  it('draws only the rows in view and a few either side, however long the list', () => {
    expect(windowOf(5000, 0, EVERY_ROW * 8)).toEqual({ first: 0, last: 16 });
    const deep = windowOf(5000, EVERY_ROW * 3000, EVERY_ROW * 8);
    expect(deep).toEqual({ first: 2992, last: 3016 });
    expect(windowOf(5000, EVERY_ROW * 5000, EVERY_ROW * 8).last).toBe(5000);
    expect(windowOf(3, 0, EVERY_ROW * 8)).toEqual({ first: 0, last: 3 });
  });
});
