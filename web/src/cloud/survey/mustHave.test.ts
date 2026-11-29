import { describe, expect, it } from 'vitest';
import registry from '../../../../src/selecta/flags/cloud_admin.json' with { type: 'json' };
import {
  afterStanding, answersOf, BUSY_RETRY_MS, DRAFT_KEY, EMPTY_DRAFT, FEELING_QUESTION, FEELINGS, FIRST_LOOK_MS, keepDraft, MAX_ANSWER, mayAppear, mayStay,
  MEMORY_KEY, parseMemory, quietPage, readDraft, readMemory, RECHECK_MS, remember, settled, SURVEY_FLAG, WORDS, WRITTEN,
  type PageFacts, type Standing,
} from './mustHave';

const NOW = 50_000_000;
const facts = (change: Partial<PageFacts> = {}): PageFacts => ({
  now: NOW, openedAt: NOW - FIRST_LOOK_MS, visible: true, online: true, dialog: false, typing: false, quietPage: true, busy: false, ...change,
});
const standing = (state: Standing['state']): Standing => ({ survey: 'must_have', ask: state === 'due', state });

describe('the must-have survey: the questions', () => {
  it('asks the four questions as the method words them', () => {
    expect(FEELING_QUESTION).toBe('How would you feel if you could no longer use SelectaDJ?');
    expect(FEELINGS.map((one) => one.label)).toEqual(['Very disappointed', 'Somewhat disappointed', 'Not disappointed', 'I no longer use it']);
    expect(FEELINGS.map((one) => one.id)).toEqual(['very_disappointed', 'somewhat_disappointed', 'not_disappointed', 'no_longer_use']);
    expect(WRITTEN.map((one) => one.label)).toEqual([
      'What kind of person do you think would most benefit from SelectaDJ?',
      'What is the main benefit you get from SelectaDJ?',
      'How can we improve SelectaDJ for you?',
    ]);
  });

  it('uses the flag’s own registry word as its title, so the off sweep can look for it', () => {
    const flag = (registry.flags as Record<string, { words?: string[]; routes?: string[] }>)[SURVEY_FLAG];
    expect(flag.words).toEqual([WORDS.title]);
    expect(flag.routes).toEqual(['GET /api/account/survey', 'POST /api/account/survey', 'POST /api/account/survey/dismiss']);
  });

  it('never writes an em dash or "coming soon"', () => {
    const said = [...Object.values(WORDS), FEELING_QUESTION, ...WRITTEN.map((one) => one.label), ...FEELINGS.map((one) => one.label)].join(' ');
    expect(said).not.toMatch(/—|coming soon|not yet/i);
    expect(said).toContain('SelectaDJ');
  });
});

describe('the must-have survey: the quiet moment', () => {
  it('may wait on Home, Make a Mix, My Mixes, the Library and the Account page only', () => {
    for (const path of ['/', '', '/mixes', '/mixes/', '/mixes/mine', '/library', '/library?sort=title', '/account', '/account#settings-data']) expect(quietPage(path), path).toBe(true);
    for (const path of ['/listen', '/mix/current/edit', '/rooms', '/account/billing', '/account/devices', '/upload', '/workshop', '/discover', '/admin', '/admin/survey', '/b/acme', '/listening-room']) expect(quietPage(path), path).toBe(false);
  });

  it('appears only once the page has been open a minute, on screen, online, with no dialog and nobody typing', () => {
    expect(mayAppear(facts())).toBe(true);
    expect(mayAppear(facts({ openedAt: NOW - FIRST_LOOK_MS + 1 }))).toBe(false);
    expect(mayAppear(facts({ visible: false }))).toBe(false);
    expect(mayAppear(facts({ online: false }))).toBe(false);
    expect(mayAppear(facts({ dialog: true }))).toBe(false);
    expect(mayAppear(facts({ typing: true }))).toBe(false);
  });

  it('never appears, and does not stay, while this tab plays or hosts or the page is not a quiet one', () => {
    expect(mayAppear(facts({ busy: true }))).toBe(false);
    expect(mayAppear(facts({ quietPage: false }))).toBe(false);
    expect(mayStay({ quietPage: true, busy: true })).toBe(false);
    expect(mayStay({ quietPage: false, busy: false })).toBe(false);
    expect(mayStay({ quietPage: true, busy: false })).toBe(true);
  });

  it('reads the server’s answer: show, ask again later, or stop and remember', () => {
    expect(afterStanding(standing('due'))).toEqual({ show: true, retryInMs: null, remember: null });
    expect(afterStanding(standing('busy'))).toEqual({ show: false, retryInMs: BUSY_RETRY_MS, remember: null });
    expect(afterStanding(standing('answered'))).toEqual({ show: false, retryInMs: null, remember: 'done' });
    expect(afterStanding(standing('closed'))).toEqual({ show: false, retryInMs: null, remember: 'done' });
    expect(afterStanding(standing('later'))).toEqual({ show: false, retryInMs: null, remember: 'wait' });
    expect(afterStanding(standing('not_yet'))).toEqual({ show: false, retryInMs: null, remember: 'wait' });
  });
});

describe('the must-have survey: what this browser remembers', () => {
  it('keeps an answer for good and a wait for a day, per person', () => {
    expect(settled(undefined, NOW)).toBe(false);
    expect(settled({ state: 'done', at: 0 }, NOW)).toBe(true);
    expect(settled({ state: 'wait', at: NOW - RECHECK_MS + 1 }, NOW)).toBe(true);
    expect(settled({ state: 'wait', at: NOW - RECHECK_MS }, NOW)).toBe(false);
    remember('ann', 'wait', NOW);
    expect(readMemory('ann')).toEqual({ state: 'wait', at: NOW });
    expect(readMemory('ben')).toBeUndefined();
    remember('ann', 'done', NOW + 5);
    remember('ann', 'wait', NOW + 9);
    expect(readMemory('ann')).toEqual({ state: 'done', at: NOW + 5 });
  });

  it('treats anything unreadable as nothing remembered', () => {
    expect(parseMemory(null)).toEqual({});
    expect(parseMemory('not json')).toEqual({});
    expect(parseMemory('[1,2]')).toEqual({});
    expect(parseMemory(JSON.stringify({ ann: { state: 'maybe', at: 1 }, ben: { state: 'done' }, cy: { state: 'wait', at: 7 } }))).toEqual({ cy: { state: 'wait', at: 7 } });
    localStorage.setItem(MEMORY_KEY, '{broken');
    expect(readMemory('ann')).toBeUndefined();
  });

  it('keeps a half-written answer for this person and this visit only', () => {
    expect(readDraft('ann')).toEqual(EMPTY_DRAFT);
    keepDraft('ann', { feeling: 'somewhat_disappointed', who_benefits: 'Hosts', main_benefit: '', improve: 'x'.repeat(MAX_ANSWER + 20) });
    expect(readDraft('ann')).toEqual({ feeling: 'somewhat_disappointed', who_benefits: 'Hosts', main_benefit: '', improve: 'x'.repeat(MAX_ANSWER) });
    expect(readDraft('ben')).toEqual(EMPTY_DRAFT);
    keepDraft('ann', EMPTY_DRAFT);
    expect(sessionStorage.getItem(DRAFT_KEY)).toBeNull();
    sessionStorage.setItem(DRAFT_KEY, JSON.stringify({ user: 'ann', draft: { feeling: 'thrilled', improve: 4 } }));
    expect(readDraft('ann')).toEqual(EMPTY_DRAFT);
  });

  it('sends the first answer with the others trimmed, and nothing without a first answer', () => {
    expect(answersOf(EMPTY_DRAFT)).toBeNull();
    expect(answersOf({ feeling: 'very_disappointed', who_benefits: '  Hosts ', main_benefit: '', improve: '\n more moves ' })).toEqual({
      feeling: 'very_disappointed', who_benefits: 'Hosts', main_benefit: '', improve: 'more moves',
    });
  });
});
