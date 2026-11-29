import { FormEvent, useCallback, useEffect, useId, useRef, useState } from 'react';
import { PLAYBACK_COMMAND_EVENT } from '../../devices/playbackWire';
import { ROOM_EVENT } from '../../rooms/useRoomSession';
import { useLocationText } from '../../router';
import { Drawer } from '../../ui/controls';
import { showToast } from '../../ui/toasts';
import { tabBusyHere } from '../accountTabs';
import type { Account, Api } from '../api';
import { isOnline } from '../connection';
import {
  afterStanding, answersOf, BUSY_RETRY_MS, EMPTY_DRAFT, FEELING_QUESTION, FEELINGS, keepDraft, LOOK_MS, MAX_ANSWER, mayAppear, mayStay,
  MEMORY_KEY, quietPage, readDraft, readMemory, remember, settled, SETTLE_MS, SURVEY_FLAG, SURVEY_PATH, WORDS, WRITTEN,
  type Draft, type Feeling, type PageFacts, type Standing,
} from './mustHave';

/** The must-have survey for a signed-in member (flag `account.must_have_survey`).
 *
 * Renders nothing until the server says this member is to be asked now and the page is at a quiet
 * moment (mustHave.ts); then one quiet line above the page with Answer now and Not now. Answer now
 * opens the four questions in a drawer (from the side on a wide screen, from the bottom on a
 * phone), which holds focus, closes on Escape and gives focus back. Not now is told to the
 * server, which asks once more two weeks later and never after a second Not now.
 *
 * The line goes away by itself when music starts in this tab, a room opens, a press arrives from
 * another device or the person moves to a page that is not a quiet one, and comes back when that
 * has passed. It never appears over a dialog or while someone is typing, and typing elsewhere
 * never takes it away. Nothing here moves: there is no animation to reduce.
 *
 * With the flag off for the account it renders nothing and asks the server nothing, so the page
 * around it is exactly as it was. */
export function MustHaveSurvey({ api, account, now = Date.now }: { api: Api; account: Account; now?: () => number }) {
  // an explicit yes from the server: one too old to know the flag has no survey to ask about
  const on = account.features?.[SURVEY_FLAG] === true;
  const userId = account.user.id;
  const workspaceId = account.workspace.id;
  // a move to another page draws this again, so the quiet-page rule is read at once
  const place = useLocationText();
  const [due, setDue] = useState(false);
  const [quiet, setQuiet] = useState(false);
  const [open, setOpen] = useState(false);
  const live = useRef({ openedAt: now(), lastKey: 0, askAfter: 0, asking: false, over: false, due: false, open: false });
  live.current.open = open;
  const card = useRef<HTMLElement>(null);

  const facts = useCallback((): PageFacts => {
    const moment = now();
    const busy = tabBusyHere();
    return {
      now: moment,
      openedAt: live.current.openedAt,
      visible: document.visibilityState === 'visible',
      online: isOnline(),
      dialog: dialogOpen(),
      typing: typingNow(live.current.lastKey, moment),
      quietPage: quietPage(window.location.pathname),
      busy: busy.playing || busy.room || busy.importing || !!busy.uploading,
    };
  }, [now]);

  const show = useCallback((next: boolean) => { live.current.due = next; setDue(next); }, []);

  const look = useCallback(() => {
    const state = live.current;
    // answered, declined or not to be asked this visit, with nothing on the page: nothing to read
    if (state.over && !state.due) return;
    const seen = facts();
    setQuiet(mayStay(seen));
    if (state.over || state.due || state.asking || seen.now < state.askAfter || !mayAppear(seen)) return;
    if (settled(readMemory(userId), seen.now)) { state.over = true; return; }
    state.asking = true;
    api<Standing>(SURVEY_PATH, undefined, workspaceId).then((standing) => {
      const next = afterStanding(standing);
      if (next.remember) remember(userId, next.remember, now());
      if (next.retryInMs !== null) { state.askAfter = now() + next.retryInMs; return; }
      if (!next.show) { state.over = true; return; }
      // the answer took a moment: the page may no longer be quiet, so it is asked again later
      const after = facts();
      if (!mayAppear(after)) { state.askAfter = after.now + SETTLE_MS; return; }
      setQuiet(true);
      show(true);
    }).catch(() => {
      // a read that failed is tried again later and never said: nothing was asked of the person
      state.askAfter = now() + BUSY_RETRY_MS;
    }).finally(() => { state.asking = false; });
  }, [api, facts, now, show, userId, workspaceId]);

  useEffect(() => {
    if (!on) return undefined;
    const state = live.current;
    const key = () => { state.lastKey = now(); };
    // music or a room changed somewhere on the account: the question steps back at once, and the
    // server is asked again once things have settled
    const stirred = () => {
      if (state.open || state.over) return;
      state.askAfter = Math.max(state.askAfter, now() + SETTLE_MS);
      if (state.due) show(false);
    };
    // another tab of this browser answered or said Not now
    const stored = (event: StorageEvent) => {
      if (event.key !== MEMORY_KEY || !settled(readMemory(userId), now())) return;
      state.over = true;
      if (!state.open) show(false);
    };
    const visible = () => { if (document.visibilityState === 'visible') look(); };
    window.addEventListener('keydown', key, true);
    window.addEventListener(ROOM_EVENT, stirred);
    window.addEventListener(PLAYBACK_COMMAND_EVENT, stirred);
    window.addEventListener('storage', stored);
    document.addEventListener('visibilitychange', visible);
    // nothing more to look for once the member has answered, declined or is not to be asked
    const timer = window.setInterval(() => {
      look();
      if (state.over && !state.due) window.clearInterval(timer);
    }, LOOK_MS);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener('keydown', key, true);
      window.removeEventListener(ROOM_EVENT, stirred);
      window.removeEventListener(PLAYBACK_COMMAND_EVENT, stirred);
      window.removeEventListener('storage', stored);
      document.removeEventListener('visibilitychange', visible);
    };
  }, [on, look, now, show, userId]);
  // moving between pages is read at once, not at the next look
  useEffect(() => { if (on) setQuiet(mayStay(facts())); }, [on, place, facts]);

  /** The question leaves the page: focus goes to the page itself, never to nothing. */
  const leave = () => {
    const held = card.current?.contains(document.activeElement);
    live.current.over = true;
    show(false);
    if (held) window.setTimeout(() => document.getElementById('content')?.focus({ preventScroll: true }), 0);
  };

  const notNow = async () => {
    remember(userId, 'wait', now());
    leave();
    try {
      const told = await api<{ dismissals: number; ask_again: boolean }>(`${SURVEY_PATH}/dismiss`, { method: 'POST' }, workspaceId);
      if (!told.ask_again) remember(userId, 'done', now());
    } catch {
      // not counted, so the server may ask once more another day: the gentle way to be wrong
    }
  };

  const answered = () => {
    remember(userId, 'done', now());
    setOpen(false);
    leave();
    showToast(WORDS.thanks, { success: true });
  };

  if (!on || (!open && !(due && quiet))) return null;
  return (
    <section ref={card} className="cloud-feedback cloud-survey" aria-label={WORDS.title}>
      <p><strong>{WORDS.title}</strong></p>
      <p role="status">{WORDS.ask}</p>
      <div className="cloud-actions">
        <button type="button" onClick={() => setOpen(true)}>{WORDS.open}</button>
        <button type="button" className="quiet" onClick={() => void notNow()}>{WORDS.notNow}</button>
      </div>
      {open && <SurveyForm api={api} userId={userId} workspaceId={workspaceId} onClose={() => setOpen(false)} onAnswered={answered} />}
    </section>
  );
}

/** The four questions. The first is a group of four choices and must be answered; the other
 * three are text, each optional and at most `MAX_ANSWER` characters. What is typed is kept for
 * this visit, so a failed send or a closed drawer loses nothing. */
export function SurveyForm({ api, userId, workspaceId, onClose, onAnswered }: {
  api: Api;
  userId: string;
  workspaceId: string;
  onClose: () => void;
  onAnswered: () => void;
}) {
  const [draft, setDraftState] = useState<Draft>(() => readDraft(userId));
  const [problem, setProblem] = useState('');
  const [sending, setSending] = useState(false);
  const going = useRef(false);
  const first = useRef<HTMLInputElement>(null);
  const formId = useId();
  const problemId = useId();
  const setDraft = (next: Draft) => { setDraftState(next); keepDraft(userId, next); };

  const send = async (event?: FormEvent) => {
    event?.preventDefault();
    if (going.current) return;
    const body = answersOf(draft);
    if (!body) {
      setProblem(WORDS.choose);
      first.current?.focus();
      return;
    }
    going.current = true;
    setSending(true);
    setProblem('');
    try {
      await api(SURVEY_PATH, { method: 'POST', body: JSON.stringify(body) }, workspaceId);
      keepDraft(userId, null);
      setDraftState(EMPTY_DRAFT);
      onAnswered();
    } catch (error) {
      const said = (error as Error | null)?.message;
      setProblem(said ? `${said} What you wrote is still here.` : WORDS.failed);
    } finally {
      going.current = false;
      setSending(false);
    }
  };

  return (
    <Drawer
      title={WORDS.title}
      onClose={onClose}
      footer={(
        <div className="cloud-actions">
          <button type="submit" form={formId} className="primary" aria-disabled={sending || undefined} aria-busy={sending || undefined}>{sending ? WORDS.sending : WORDS.send}</button>
          <button type="button" className="quiet" onClick={onClose}>{WORDS.close}</button>
        </div>
      )}
    >
      <form id={formId} className="cloud-survey-form" noValidate onSubmit={(event) => void send(event)}>
        <p>{WORDS.intro}</p>
        <fieldset role="radiogroup" aria-required="true" aria-invalid={problem === WORDS.choose || undefined} aria-describedby={problem ? problemId : undefined}>
          <legend>{FEELING_QUESTION}</legend>
          {FEELINGS.map((feeling, index) => (
            <label key={feeling.id}>
              <input
                ref={index === 0 ? first : undefined}
                type="radio"
                name={`${formId}-feeling`}
                value={feeling.id}
                checked={draft.feeling === feeling.id}
                onChange={() => { setDraft({ ...draft, feeling: feeling.id as Feeling }); setProblem(''); }}
              />
              <span>{feeling.label}</span>
            </label>
          ))}
        </fieldset>
        {WRITTEN.map((question) => (
          <div key={question.id} className="cloud-survey-field">
            <label htmlFor={`${formId}-${question.id}`}>{question.label} <span className="cloud-hint">{WORDS.optional}</span></label>
            <textarea
              id={`${formId}-${question.id}`}
              rows={3}
              maxLength={MAX_ANSWER}
              value={draft[question.id]}
              onChange={(event) => setDraft({ ...draft, [question.id]: event.target.value })}
            />
          </div>
        ))}
        {problem && <p id={problemId} className="cloud-inline-error" role="alert">{problem}</p>}
        <p className="cloud-hint">{WORDS.kept}</p>
      </form>
    </Drawer>
  );
}

/** Anything open over the page: a native dialog, or the app's own dialogs, drawers and sheets. */
const OVER_THE_PAGE = ['dialog[open]', '[role=dialog]', '[role=alertdialog]', '[aria-modal=true]'].join(', ');
function dialogOpen(): boolean {
  return !!document.querySelector(OVER_THE_PAGE);
}

/** Typed in the last few seconds, or the cursor is in something to type in. */
const TYPING_QUIET_MS = 5_000;
function typingNow(lastKey: number, moment: number): boolean {
  if (moment - lastKey < TYPING_QUIET_MS) return true;
  const active = document.activeElement as HTMLElement | null;
  if (!active) return false;
  if (active.isContentEditable || active.tagName === 'TEXTAREA' || active.tagName === 'SELECT') return true;
  return active.tagName === 'INPUT' && !['button', 'checkbox', 'radio', 'range', 'submit', 'reset'].includes((active as HTMLInputElement).type);
}
