import { countOf } from '../ui/format';
import { useEffect, useId, useRef, useState, useSyncExternalStore } from 'react';
import { finishOnPage, heldFor, LOST_WORDS, needsPage, release, sendAccept, sendDecline, sendUndo, type Sent } from '../lucy/actions';
import type { ActionKind, ActionOption, ActionOptionId, ActionPreview, ActionSong, ActionStatus, ChatAction } from '../lucy/types';
import type { PlayerLike } from '../playerContract';
import { Action, Status, type StatusKind } from '../ui/controls';
import { shownNames } from '../media/songNames';
import '../styles/lucy-actions.css';

/** One of Lucy's one-click actions in her chat (lucy.actions, docs/engineering/lucy-actions.md §5).
 * Nothing happens until it is pressed; one press applies, with Undo after. The card says what the
 * server says: a press moves it on at once with the reply, and the action's events keep every open
 * page in step. A member without the right sees it read-only; offline, its buttons say they need a
 * connection. The Your mix pane stays the place to look a proposal over before applying it. */

export type ActionHandlers = {
  /** The player for the mix that plays: on a remote, the one that steers the speaker. */
  player: PlayerLike | null;
  /** The action as a reply just gave it, so the card moves on before its event arrives. */
  onUpdate: (action: ChatAction) => void;
  /** Send words to Lucy in this conversation (a stale card's "Ask Lucy to redo it"). */
  onAsk?: (text: string) => Promise<void>;
  /** The kinds this member may not act on, with the words shown instead of buttons (the snapshot's
   * `actions_read_only`). A refused press (403) still makes a card read-only on its own. */
  readOnly?: Partial<Record<ActionKind, string>>;
};

type Op = 'accept' | 'decline' | 'undo' | 'done';
type Local =
  | { state: 'sending'; op: Op; option?: ActionOptionId }
  | { state: 'lost'; op: Op; option?: ActionOptionId; message: string }
  | { state: 'refused'; code: string; message: string };

type Shown = ActionStatus | 'expired';

const STATE: Record<Shown, { kind: StatusKind; words: string }> = {
  pending: { kind: 'needs-action', words: 'Waiting for you' },
  applying: { kind: 'working', words: 'Applying…' },
  applied: { kind: 'ready', words: 'Done' },
  undone: { kind: 'unavailable', words: 'Undone' },
  declined: { kind: 'unavailable', words: 'Not now' },
  replaced: { kind: 'unavailable', words: 'Replaced' },
  stale: { kind: 'warning', words: 'Out of date' },
  failed: { kind: 'failed', words: 'Didn’t work' },
  expired: { kind: 'unavailable', words: 'Expired' },
};

const KIND_WORDS: Record<ActionKind, string> = {
  'mix.apply': 'Change your mix',
  'mix.playNew': 'Play a new mix',
  'mix.saveDraft': 'Save as a draft',
  'mix.playNext': 'Play a song next',
  'mix.skipTo': 'Skip to a song',
  'mix.steer': 'Steer the rest of the mix',
  'mix.transition': 'Change a transition',
  'mix.lock': 'Keep a song in place',
  'songs.neverPlay': 'Never play a song',
  'songs.favourite': 'Favourite a song',
  'transitions.rate': 'Rate a transition',
  'room.open': 'Open a room',
  'room.end': 'End the room',
  'room.requests': 'Answer requests',
  'playback.moveTo': 'Move the music',
};

/** A state line that says when it was reached ("Applied 16:14"), for a card whose state changed
 * after later messages: the card stays where it was offered, so the time puts it in order. */
const SETTLED_WORDS: Partial<Record<Shown, string>> = {
  applied: 'Applied', undone: 'Undone', declined: 'Declined', replaced: 'Replaced', failed: 'Didn’t work', expired: 'Expired',
};

function clockOf(seconds: number): string {
  const at = new Date(seconds * 1000);
  const today = new Date().toDateString() === at.toDateString();
  const time = at.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });
  return today ? time : `${at.toLocaleDateString(undefined, { day: 'numeric', month: 'short' })} ${time}`;
}

const MUTED: ReadonlySet<Shown> = new Set(['declined', 'replaced', 'undone', 'expired']);

const isCount = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value) && value >= 0;

/** A song as the card names it: "Rihanna - Umbrella". */
function songWords(song: ActionSong | null | undefined): string {
  if (!song) return '';
  // `library.clean_titles`: a song stored with its file's clutter reads clean here too
  const { title, artist } = shownNames((song.title ?? '').trim(), (song.artist ?? '').trim());
  return artist && title ? `${artist} - ${title}` : title || artist;
}

/** The result's words without their closing "Next up: A - T." when the card says the next song
 * on its own line, so it is named once (`cloud_actions_run._said_next` ends a message with it,
 * for the model). */
function withoutNextUp(message: string | null | undefined, next: string): string {
  const said = (message ?? '').trim();
  if (!next) return said;
  const tail = ` Next up: ${next}.`;
  return said.endsWith(tail) ? said.slice(0, -tail.length).trim() : said;
}

/** The change in one line: "82 to 61 songs, 21 removed, next up: Rihanna - Umbrella". */
export function previewWords(preview: ActionPreview | null | undefined): string {
  if (!preview) return '';
  const parts: string[] = [];
  if (isCount(preview.before) && isCount(preview.after)) parts.push(`${preview.before} to ${preview.after} songs`);
  else if (isCount(preview.after)) parts.push(countOf(preview.after, 'song'));
  if (isCount(preview.removed) && preview.removed > 0) parts.push(`${preview.removed} removed`);
  if (isCount(preview.added) && preview.added > 0) parts.push(`${preview.added} added`);
  if (isCount(preview.minutes) && preview.minutes > 0) parts.push(`${Math.round(preview.minutes)} min`);
  const next = songWords(preview.next_up);
  if (next) parts.push(`next up: ${next}`);
  const line = parts.join(', ');
  return line ? line[0].toUpperCase() + line.slice(1) : '';
}

/** What a stale card sends Lucy when the person asks her to do it again. */
export function redoWords(action: ChatAction): string {
  const what = action.title || KIND_WORDS[action.kind] || 'your last suggestion';
  return `My mix changed since you suggested this. Please redo it for my mix as it is now: ${what}`;
}

const onlineNow = () => typeof navigator === 'undefined' || navigator.onLine !== false;
function listenOnline(changed: () => void) {
  window.addEventListener('online', changed);
  window.addEventListener('offline', changed);
  return () => {
    window.removeEventListener('online', changed);
    window.removeEventListener('offline', changed);
  };
}
const useOnline = () => useSyncExternalStore(listenOnline, onlineNow, () => true);

/** The options in the order shown: the main one first, then the others. */
function ordered(options: ActionOption[]): ActionOption[] {
  const given = options.length ? options : [{ id: 'accept' as const, label: 'Accept', primary: true }];
  const main = given.find((option) => option.primary) ?? given[0];
  return [main, ...given.filter((option) => option !== main)];
}

/** A press left waiting from an earlier visit (its reply never came) is offered again under its key. */
function waitingFrom(action: ChatAction): Local | null {
  const held = heldFor(action.id);
  if (!held) return null;
  if (held.op === 'accept' && action.status === 'pending') return { state: 'lost', op: 'accept', option: held.option, message: LOST_WORDS };
  if (held.op === 'accept' && needsPage(action)) return { state: 'lost', op: 'done', option: held.option, message: LOST_WORDS };
  if (held.op === 'undo' && action.status === 'applied') return { state: 'lost', op: 'undo', message: LOST_WORDS };
  return null;
}

/** Whether a held key's press has been answered, by what the server now says. */
function answered(action: ChatAction): boolean {
  const held = heldFor(action.id);
  if (!held) return false;
  return held.op === 'accept' ? action.status !== 'pending' && !needsPage(action) : action.status !== 'applied';
}

export function ActionCard({ action, handlers, inBooth = false, changedLater = false }: {
  action: ChatAction;
  handlers: ActionHandlers;
  inBooth?: boolean;
  /** The card's state changed after a later message in the chat: its state line says when. */
  changedLater?: boolean;
}) {
  const headingId = useId();
  const offlineId = useId();
  const online = useOnline();
  const [local, setLocal] = useState<Local | null>(() => waitingFrom(action));
  const [refusedHere, setReadOnly] = useState<string | null>(null);
  const readOnly = refusedHere ?? handlers.readOnly?.[action.kind] ?? null;
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => { alive.current = false; };
  }, []);
  // the server spoke again (an event, or another page): what it says now stands over a note here
  const seen = useRef(action.updated_at);
  useEffect(() => {
    if (answered(action)) release(action.id);
    if (seen.current === action.updated_at) return;
    seen.current = action.updated_at;
    setLocal((was) => (was?.state === 'sending' ? was : waitingFrom(action)));
  }, [action]);

  const settle = (sent: Sent, op: Op, option?: ActionOptionId): ChatAction | null => {
    if (!alive.current) return null;
    if (sent.kind === 'done') {
      handlers.onUpdate(sent.action);
      setLocal(null);
      return sent.action;
    }
    if (sent.kind === 'refused') {
      // 403: not this member's to change (or Lucy or her actions are off): shown, never pressed
      if (sent.status === 403) {
        setReadOnly(sent.message);
        setLocal(null);
      } else setLocal({ state: 'refused', code: sent.code, message: sent.message });
      return null;
    }
    setLocal({ state: 'lost', op, option, message: sent.message });
    return null;
  };

  const finish = async (accepted: ChatAction, option?: ActionOptionId) => {
    setLocal({ state: 'sending', op: 'done', option });
    settle(await finishOnPage(accepted, handlers.player), 'done', option);
  };
  const accept = async (option?: ActionOptionId, fresh = false) => {
    setLocal({ state: 'sending', op: 'accept', option });
    const accepted = settle(await sendAccept(action, option, fresh), 'accept', option);
    // playback kinds: this page does the last part with its own player, then says how it went
    if (accepted && needsPage(accepted)) await finish(accepted, option);
  };
  const decline = async () => {
    setLocal({ state: 'sending', op: 'decline' });
    settle(await sendDecline(action), 'decline');
  };
  const undo = async () => {
    setLocal({ state: 'sending', op: 'undo' });
    const undoing = settle(await sendUndo(action), 'undo');
    // a move back: this page asks the device that was playing to take the music again
    if (undoing && needsPage(undoing)) await finish(undoing);
  };
  const again = async () => {
    if (local?.state !== 'lost') return;
    if (local.op === 'accept') return accept(local.option);
    if (local.op === 'done') return finish(action, local.option);
    if (local.op === 'undo') return undo();
    return decline();
  };

  const refused = local?.state === 'refused' ? local : null;
  const shown: Shown = refused?.code === 'stale' ? 'stale' : refused?.code === 'expired' ? 'expired' : action.status in STATE ? action.status : 'pending';
  const sending = local?.state === 'sending' ? local : null;
  const lost = local?.state === 'lost' ? local : null;
  const working = shown === 'applying' || (sending !== null && sending.op !== 'decline' && sending.op !== 'undo');
  const state = working ? STATE.applying : STATE[shown];
  const settled = !working && changedLater ? SETTLED_WORDS[shown] : undefined;
  const stateWords = settled && Number.isFinite(action.updated_at) && action.updated_at > 0 ? `${settled} ${clockOf(action.updated_at)}` : state.words;
  const blocked = !online || !!sending || shown === 'applying';
  const preview = previewWords(action.preview);
  const nextUp = songWords(action.result?.next_up);
  const title = action.title || KIND_WORDS[action.kind] || 'Lucy asks';
  const options = ordered(action.options);
  const chosen = sending?.option ?? lost?.option ?? options[0].id;
  // a press that may not have arrived, or the server saying no in words: the buttons wait for Try again
  const buttons = !readOnly && !lost && !(refused && shown !== 'stale' && shown !== 'expired');
  const describedBy = online ? undefined : offlineId;

  return (
    <article
      className={`lucy-action is-${working ? 'applying' : shown}${MUTED.has(shown) ? ' is-muted' : ''}${inBooth ? ' is-booth' : ''}`}
      aria-labelledby={headingId}
      aria-busy={working || undefined}
    >
      <header className="lucy-action-head">
        <Status kind={state.kind}>{stateWords}</Status>
        <h4 id={headingId} className="lucy-action-title" dir="auto">{title}</h4>
      </header>
      {action.summary && <p className="lucy-action-summary" dir="auto">{action.summary}</p>}
      {preview && (shown === 'pending' || shown === 'applying' || shown === 'stale') && <p className="lucy-action-preview" dir="auto">{preview}</p>}

      {(shown === 'pending' || shown === 'applying') && buttons && (
        <div className="lucy-action-buttons">
          {options.map((option, index) => (
            <Action
              key={option.id}
              className={index === 0 ? 'primary' : undefined}
              disabled={blocked}
              busy={working && option.id === chosen}
              working="Applying…"
              aria-describedby={describedBy}
              run={() => accept(option.id)}
            >
              {option.label}
            </Action>
          ))}
          <Action className="quiet" disabled={blocked} busy={sending?.op === 'decline'} working="Saying no…" aria-describedby={describedBy} run={decline}>Not now</Action>
          {!online && <span id={offlineId} className="lucy-action-offline" role="status">Needs a connection</span>}
        </div>
      )}

      {shown === 'applied' && (
        <>
          <p className="lucy-action-result" dir="auto">{withoutNextUp(action.result?.message, nextUp) || 'Done.'}</p>
          {nextUp && <p className="lucy-action-next">Next up: <b dir="auto">{nextUp}</b></p>}
          {action.undo.available && buttons ? (
            <div className="lucy-action-buttons">
              <Action disabled={!online || !!sending} busy={sending?.op === 'undo'} working="Undoing…" aria-describedby={describedBy} run={undo}>Undo</Action>
              {!online && <span id={offlineId} className="lucy-action-offline" role="status">Needs a connection</span>}
            </div>
          ) : !action.undo.available && action.undo.reason ? <p className="hint" dir="auto">{action.undo.reason}</p> : null}
        </>
      )}
      {shown === 'undone' && <p className="lucy-action-result" dir="auto">{action.result?.message || 'You undid this.'}</p>}
      {shown === 'declined' && <p className="lucy-action-result">You said not now.</p>}
      {shown === 'replaced' && <p className="lucy-action-result">Lucy replaced this with a newer suggestion.</p>}

      {(shown === 'stale' || shown === 'expired') && (
        <>
          <p className="lucy-action-result">{shown === 'stale' ? 'Your mix changed since. Ask Lucy to redo it.' : 'This has run out. Ask Lucy to redo it.'}</p>
          {handlers.onAsk && !readOnly && (
            <div className="lucy-action-buttons">
              <Action disabled={!online} working="Asking…" aria-describedby={describedBy} run={() => handlers.onAsk!(redoWords(action))}>Ask Lucy to redo it</Action>
              {!online && <span id={offlineId} className="lucy-action-offline" role="status">Needs a connection</span>}
            </div>
          )}
        </>
      )}

      {shown === 'failed' && !lost && (
        <>
          <p className="warn" dir="auto">{action.error || 'That didn’t work. Nothing was changed.'}</p>
          {!readOnly && !refused && (
            <div className="lucy-action-buttons">
              <Action disabled={!online || !!sending} busy={sending?.op === 'accept'} working="Trying again…" aria-describedby={describedBy} run={() => accept(chosen, true)}>Try again</Action>
              {!online && <span id={offlineId} className="lucy-action-offline" role="status">Needs a connection</span>}
            </div>
          )}
        </>
      )}

      {lost && !readOnly && (
        <div className="lucy-action-lost" role="alert">
          <p className="warn">{lost.message}</p>
          <div className="lucy-action-buttons">
            <Action disabled={!online} working="Trying again…" aria-describedby={describedBy} run={again}>Try again</Action>
            {!online && <span id={offlineId} className="lucy-action-offline" role="status">Needs a connection</span>}
          </div>
        </div>
      )}
      {refused && shown !== 'stale' && shown !== 'expired' && <p className="hint" role="status" dir="auto">{refused.code === 'not_waiting' ? 'This was already answered, maybe on another device.' : refused.message}</p>}
      {readOnly && <p className="hint" role="status" dir="auto">{readOnly}</p>}
    </article>
  );
}
