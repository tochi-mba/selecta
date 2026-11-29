import type { FlagId } from '../../flags';

// The must-have survey (flag `account.must_have_survey`): the questions, when the page may show
// them, and what this browser remembers. The rules are pure so the tests drive every branch;
// MustHaveSurvey.tsx is the one place that reads the page and talks to the server.
//
// The server decides who is asked (a member who has really used SelectaDJ, once, never while the
// account's music plays or a room is open: src/selecta/survey/must_have.py). The page adds what
// only it can know: it has been open a while, the tab is on screen, nobody is typing, no dialog
// is open, this tab is not playing, hosting, importing or uploading, and the page is a quiet one.

export const SURVEY_FLAG: FlagId = 'account.must_have_survey';
/** Cloud's request function adds `/api` itself. */
export const SURVEY_PATH = '/account/survey';
/** The most the server keeps for one answer in the member's own words. */
export const MAX_ANSWER = 1000;

export type Feeling = 'very_disappointed' | 'somewhat_disappointed' | 'not_disappointed' | 'no_longer_use';
export type WrittenQuestion = 'who_benefits' | 'main_benefit' | 'improve';

export const FEELING_QUESTION = 'How would you feel if you could no longer use SelectaDJ?';
export const FEELINGS: readonly { id: Feeling; label: string }[] = [
  { id: 'very_disappointed', label: 'Very disappointed' },
  { id: 'somewhat_disappointed', label: 'Somewhat disappointed' },
  { id: 'not_disappointed', label: 'Not disappointed' },
  { id: 'no_longer_use', label: 'I no longer use it' },
];
export const WRITTEN: readonly { id: WrittenQuestion; label: string }[] = [
  { id: 'who_benefits', label: 'What kind of person do you think would most benefit from SelectaDJ?' },
  { id: 'main_benefit', label: 'What is the main benefit you get from SelectaDJ?' },
  { id: 'improve', label: 'How can we improve SelectaDJ for you?' },
];

/** What the prompt and the form say. The title is the flag's registry word: with the flag off it
 * is nowhere on a page. */
export const WORDS = {
  title: 'Four questions about SelectaDJ',
  ask: 'Could you answer four short questions? What you say helps decide what SelectaDJ builds next.',
  open: 'Answer now',
  notNow: 'Not now',
  intro: 'Only the first needs an answer. The rest are yours to fill in or leave.',
  kept: 'Your answers are kept with your account and read by the SelectaDJ team. They are in Download my data, and they go if you delete your account.',
  optional: 'Optional',
  send: 'Send answers',
  sending: 'Sending…',
  close: 'Close',
  choose: 'Choose an answer to the first question.',
  failed: 'Your answers did not send. Nothing you wrote is lost. Try again in a moment.',
  thanks: 'Thank you. Your answers are in.',
} as const;

export type SurveyState = 'due' | 'answered' | 'closed' | 'later' | 'not_yet' | 'busy';
export type Standing = { survey: string; ask: boolean; state: SurveyState };
export type Draft = { feeling: Feeling | ''; who_benefits: string; main_benefit: string; improve: string };
export const EMPTY_DRAFT: Draft = { feeling: '', who_benefits: '', main_benefit: '', improve: '' };

/** Nothing is asked in the first minute a page is open. */
export const FIRST_LOOK_MS = 60_000;
/** How often the page looks for a quiet moment. It reads the page only: no request is made. */
export const LOOK_MS = 2_000;
/** After the server said the account is busy (music playing, a room open), or a press or a room
 * event arrived while the question was showing, how long before the server is asked again. */
export const BUSY_RETRY_MS = 5 * 60_000;
export const SETTLE_MS = 45_000;
/** How long this browser trusts "not yet" and "later" before asking the server again. */
export const RECHECK_MS = 24 * 60 * 60_000;

/** The pages where a question may wait quietly: Home, Make a Mix, My Mixes, the Library and the
 * Account page. Never Listen, the editor, a room, Plan & billing, adding music or the staff
 * console. */
const QUIET_PAGES = ['/', '/mixes', '/mixes/mine', '/library', '/account'];
export function quietPage(pathname: string): boolean {
  const path = pathname.split(/[?#]/)[0].replace(/\/+$/, '') || '/';
  return QUIET_PAGES.includes(path);
}

export type PageFacts = {
  now: number;
  /** when this page was opened */
  openedAt: number;
  visible: boolean;
  online: boolean;
  /** a dialog, drawer or sheet is open */
  dialog: boolean;
  typing: boolean;
  quietPage: boolean;
  /** this tab is playing, hosting a room, adding music or uploading */
  busy: boolean;
};

/** Whether the question may appear now. */
export function mayAppear(facts: PageFacts): boolean {
  return facts.now - facts.openedAt >= FIRST_LOOK_MS && facts.visible && facts.online && !facts.dialog && !facts.typing && mayStay(facts);
}

/** Whether a question already on the page may stay. Typing somewhere else or a dialog never
 * takes it away (the page would jump under the person's hands); music starting or leaving for a
 * page that is not quiet does. */
export function mayStay(facts: Pick<PageFacts, 'quietPage' | 'busy'>): boolean {
  return facts.quietPage && !facts.busy;
}

/** What to do with the server's answer: show the question, ask again after a wait, or stop for
 * this visit (and remember it, so the next visits do not ask the server needlessly). */
export function afterStanding(standing: Standing): { show: boolean; retryInMs: number | null; remember: Remembered['state'] | null } {
  if (standing.ask) return { show: true, retryInMs: null, remember: null };
  if (standing.state === 'busy') return { show: false, retryInMs: BUSY_RETRY_MS, remember: null };
  if (standing.state === 'answered' || standing.state === 'closed') return { show: false, retryInMs: null, remember: 'done' };
  return { show: false, retryInMs: null, remember: 'wait' };
}

// What this browser remembers per person, so a member who has answered is never asked about again
// from here, and a second tab hides its question when the first one answers. The server stays
// the authority: forgetting this only costs one small request.
export type Remembered = { state: 'done' | 'wait'; at: number };
export const MEMORY_KEY = 'selecta.survey.must_have';
export const DRAFT_KEY = 'selecta.survey.must_have.draft';

export function parseMemory(raw: string | null): Record<string, Remembered> {
  try {
    const parsed = raw ? JSON.parse(raw) as unknown : null;
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return {};
    const kept: Record<string, Remembered> = {};
    for (const [user, value] of Object.entries(parsed as Record<string, unknown>)) {
      const one = value as Partial<Remembered> | null;
      if (one && (one.state === 'done' || one.state === 'wait') && typeof one.at === 'number') kept[user] = { state: one.state, at: one.at };
    }
    return kept;
  } catch { return {}; }
}

/** Whether what is remembered for this person means the server need not be asked now. */
export function settled(memory: Remembered | undefined, now: number): boolean {
  if (!memory) return false;
  return memory.state === 'done' || now - memory.at < RECHECK_MS;
}

export function readMemory(userId: string): Remembered | undefined {
  try { return parseMemory(localStorage.getItem(MEMORY_KEY))[userId]; } catch { return undefined; }
}

export function remember(userId: string, state: Remembered['state'], now = Date.now()): void {
  try {
    const all = parseMemory(localStorage.getItem(MEMORY_KEY));
    // an answer is never forgotten in favour of a wait
    if (all[userId]?.state === 'done' && state !== 'done') return;
    all[userId] = { state, at: now };
    localStorage.setItem(MEMORY_KEY, JSON.stringify(all));
  } catch { /* no storage: the server is asked again next visit */ }
}

/** A half-written answer survives a failed send and a reload, for this visit and this person. */
export function readDraft(userId: string): Draft {
  try {
    const parsed = JSON.parse(sessionStorage.getItem(DRAFT_KEY) ?? 'null') as { user?: string; draft?: Partial<Draft> } | null;
    if (!parsed || parsed.user !== userId || !parsed.draft) return EMPTY_DRAFT;
    const text = (value: unknown) => (typeof value === 'string' ? value.slice(0, MAX_ANSWER) : '');
    const feeling = FEELINGS.some((one) => one.id === parsed.draft?.feeling) ? parsed.draft.feeling as Feeling : '';
    return { feeling, who_benefits: text(parsed.draft.who_benefits), main_benefit: text(parsed.draft.main_benefit), improve: text(parsed.draft.improve) };
  } catch { return EMPTY_DRAFT; }
}

export function keepDraft(userId: string, draft: Draft | null): void {
  try {
    if (draft && (draft.feeling || draft.who_benefits || draft.main_benefit || draft.improve)) sessionStorage.setItem(DRAFT_KEY, JSON.stringify({ user: userId, draft }));
    else sessionStorage.removeItem(DRAFT_KEY);
  } catch { /* this visit only */ }
}

/** The body the server takes: the first answer, and the others trimmed. */
export function answersOf(draft: Draft): { feeling: Feeling; who_benefits: string; main_benefit: string; improve: string } | null {
  if (!draft.feeling) return null;
  return { feeling: draft.feeling, who_benefits: draft.who_benefits.trim(), main_benefit: draft.main_benefit.trim(), improve: draft.improve.trim() };
}
