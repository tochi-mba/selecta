import { errorText } from '../errors';
import { DragEvent, KeyboardEvent, memo, MouseEvent, PointerEvent, RefObject, useContext, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { MixItem } from '../api';
import { useApi } from '../requestContext';
import { flagOn, useFlags } from '../flags';
import { cleanMoveName, clock, etaWords, seamStatusWords } from '../lib';
import { Action, announce, Menu } from '../ui/controls';
import { Icon } from '../ui/Icon';
import { SeamDiagram, SongMotif } from '../ui/MusicObjects';
import { useStickyClearance } from '../ui/useStickyClearance';
import { TransitionsWorkedOutLive } from './editorMode';
import { CloudPreparedTransitions, PlayedTransitions, playedKey, StemSurfacesContext } from './liveTransitions';
import { useMixPath } from './mixScope';
import { RequestTag, useRequestComing } from './Requests';
import { unfold } from './feelPieces';

/** What a row can ask the editor to do. The editor keeps this object in a ref, so its contents can
 * change every render without any row having to redraw. */
export type RowActions = {
  play: (item: MixItem) => void;
  move: (from: number, to: number, how: MoveHow) => Promise<void>;
  lock: (item: MixItem) => Promise<void>;
  remove: (item: MixItem, rowKey: string) => Promise<void>;
  selectSong: (rowKey: string) => void;
  selectSeam: (rowKey: string) => void;
  toggleSeam: (rowKey: string) => void;
  hearSeam: (rowKey: string) => void;
  dragOver: (rowKey: string | null) => void;
  /** CI-0173-02: which song is being carried, so the seams a drop would change can be marked. */
  dragFrom: (rowKey: string | null) => void;
  refresh: () => void;
};

export type MoveHow = 'up' | 'down' | 'handle' | 'drag';

/** Pressing a control in a row uses the control. Pressing anything else in it selects the row. */
const CONTROLS = 'button,a,input,select,textarea,summary,audio,[role="button"],[role="menu"]';
const pickedTheRow = (event: MouseEvent<HTMLElement>) => !(event.target as HTMLElement).closest(CONTROLS);

export function SeamUnlessReplaced(props: Parameters<typeof SeamRow>[0] & { inDraft: boolean }) {
  const { inDraft, ...row } = props;
  const replaced = useRequestComing(row.previous.song_id);
  return !inDraft && replaced ? null : <SeamRow {...row} />;
}

type SeamRowProps = {
  item: MixItem;
  previous: MixItem;
  rowKey: string;
  seamKey: string;
  open: boolean;
  names: Record<string, string>;
  guard: Record<string, string>;
  actions: RefObject<RowActions>;
  /** this transition would be replaced if the carried song were dropped where it is hovering */
  affected?: boolean;
  /** true when this transition leaves the currently playing song (highest render priority) */
  nextUp?: boolean;
};

/** A transition isn't a song, so it doesn't look like one: it hangs between two songs, with its own
 * state, and selecting it opens it beside the timeline. Nothing here plays unless Hear it is pressed. */
const SeamRow = memo(function SeamRow({ item, previous, rowKey, seamKey, open, names, guard, actions, affected = false, nextUp = false }: SeamRowProps) {
  const { post } = useApi();
  const seam = item.seam!;
  const state = seam.state;
  const chosen = seam.settings.move ?? 'auto';
  const at = useMixPath();
  const live = useContext(TransitionsWorkedOutLive) && state.status === 'none';
  const pairId = playedKey(previous.song_id, item.song_id);
  const cloudPrepared = useContext(CloudPreparedTransitions);
  const cloudStatus = state.status === 'none' ? cloudPrepared[pairId] : undefined;
  const rawLabel = state.status === 'ready' || live ? (state.label ?? names[chosen] ?? chosen) : (names[chosen] ?? chosen);
  const label = rawLabel.includes('_') ? cleanMoveName(rawLabel, names) : rawLabel;
  const rate = async (rating: string) => {
    await post(`/seams/${state.key}/rate`, { rating: state.rating === rating ? 'none' : rating });
    actions.current.refresh();
  };
  const on = useFlags();
  // without the inspector a transition is shown, not opened
  const inspect = on('seam_inspector');
  // a browser mix (cloud.browser_moves): the move is chosen right here, and the row says what
  // really played on this device this visit
  const played = useContext(PlayedTransitions)[pairId];
  const stems = useContext(StemSurfacesContext);
  const pickable: [string, string, string?][] = live && on('cloud.browser_moves')
    ? [
      ...Object.entries(names).filter(([move]) => move !== 'blend').map(([move, words]): [string, string] => [move, words]),
      ...(stems?.stemMoves ?? []).map((offered): [string, string, string?] => [offered.move, offered.label, offered.disabledReason]),
    ]
    : [];
  const blocked = pickable.find(([, , reason]) => reason)?.[2];
  const blockedId = `seam-move-why-${rowKey}`;
  const [choosing, setChoosing] = useState(false);
  const [problem, setProblem] = useState('');
  const choose = async (move: string) => {
    setChoosing(true);
    setProblem('');
    try {
      await post(at(`/mix/${item.position}/seam`), { move }, guard);
      actions.current.refresh();
    } catch (error) {
      setProblem(errorText(error));
    } finally {
      setChoosing(false);
    }
  };

  return (
    <li
      className={`seam ${open ? 'open' : ''} ${affected ? 'drop-affected' : ''}`}
      data-seam={seamKey}
      data-drop-affected={affected || undefined}
      onClick={(event) => { if (inspect && pickedTheRow(event)) actions.current.selectSeam(rowKey); }}
    >
      {seam.too_soon && (
        <p className="warn seam-too-soon">This leaves {previous.title} before the way into it has finished, so it would be missed. Pick a later place to leave it, or an earlier place to bring it in.</p>
      )}
      <div className="seam-line">
        {(() => {
          const pillStatus = live
            ? (cloudStatus === 'working' ? 'rendering'
              : cloudStatus === 'ready' ? 'ready'
              : played ? (played.fellBack ? 'ready warned' : 'ready')
              : state.status)
            : `${state.status}${state.status === 'ready' && !state.passed ? ' warned' : ''}`;
          const pillWords = live
            ? (cloudStatus === 'working' ? (nextUp ? 'Rendering next…' : 'Rendering…')
              : cloudStatus === 'ready' ? 'Ready'
              : played ? (played.fellBack ? 'Faded' : 'Ready')
              : nextUp ? 'Up next' : 'Live')
            : seamStatusWords(state.status, state.passed);
          const name = (
            <>
              <b>{label}</b>
              <span className={`pill ${pillStatus}`}>
                {pillWords}
                {!live && state.eta !== undefined && etaWords(state.eta) && `, ${etaWords(state.eta)}`}
              </span>
            </>
          );
          return inspect
            ? <button className="seam-name" onClick={() => actions.current.toggleSeam(rowKey)} aria-expanded={open}>{name}</button>
            : <span className="seam-name">{name}</span>;
        })()}
        <div className="seam-actions">
          {inspect && state.status === 'ready' && <button className="seam-hear" aria-description={`Plays only the transition from ${previous.title} into ${item.title}`} onClick={() => actions.current.hearSeam(rowKey)}><Icon name="play" size="compact" /> Hear it</button>}
          {!live && (state.status === 'none' || state.status === 'failed') && (
            <Action working="Asking…" run={async () => {
              await post(at(`/mix/${item.position}/render${state.status === 'failed' ? '?retry=true' : ''}`), undefined, guard);
              actions.current.refresh();
            }}>
              {state.status === 'failed' ? 'Try again' : 'Render it'}
            </Action>
          )}
          {on('ratings') && state.status === 'ready' && (
            <span className="pair" role="group" aria-label="Rate this seam">
              <Action aria-pressed={state.rating === 'good'} run={() => rate('good')}>Good</Action>
              <Action aria-pressed={state.rating === 'bad'} run={() => rate('bad')}>Bad</Action>
            </span>
          )}
          {inspect && <button onClick={() => actions.current.toggleSeam(rowKey)}>{open ? 'Close' : 'Change'}</button>}
          {pickable.length > 0 && (
            <label className="seam-move">
              <span>Move</span>
              <select
                value={pickable.some(([move]) => move === chosen) ? chosen : 'auto'}
                disabled={choosing}
                aria-busy={choosing || undefined}
                aria-label={`Move from ${previous.title} into ${item.title}`}
                aria-describedby={blocked ? blockedId : undefined}
                onChange={(event) => void choose(event.target.value)}
              >
                {pickable.map(([move, words, reason]) => (
                  <option key={move} value={move} disabled={!!reason} title={reason}>{reason ? `${words} (not on this device)` : words}</option>
                ))}
              </select>
            </label>
          )}
        </div>
      </div>
      {live && cloudStatus === 'working' && !played && (
        <p className="seam-played hint">
          {nextUp ? 'Rendering the next transition in your cloud library…' : 'Preparing in your cloud library…'}
        </p>
      )}
      {live && played && (
        <p className={`seam-played ${played.fellBack ? 'warn' : 'hint'}`}>
          <b>Scheduled here: {played.label}.</b>{played.detail && ` ${played.detail}`}
        </p>
      )}
      {live && blocked && <p className="hint" id={blockedId}>{blocked}</p>}
      {live && stems?.offer(chosen)}
      {live && !cloudStatus && stems?.readiness(playedKey(previous.song_id, item.song_id))}
      {problem && <p className="warn" role="alert">{problem}</p>}
      {affected && <p className="drop-affected-note">Changes if the song is dropped there</p>}
      {/* keyed by what is planned and made, so when the real re-plan lands the diagram is drawn anew
          and its lines draw themselves in (feel-library.css); unchanged, it stays as it is */}
      <SeamDiagram key={`${seam.settings.move ?? 'auto'}:${state.style ?? ''}:${state.key ?? ''}:${state.status}`} seam={seam} from={previous.title} into={item.title} names={names} live={live} compact />
      {state.status === 'failed' && <p className="warn">Remembered failed attempt: {state.error}</p>}
    </li>
  );
}, (before, after) => before.rowKey === after.rowKey
  && before.seamKey === after.seamKey
  && before.open === after.open
  && before.nextUp === after.nextUp
  && before.affected === after.affected
  && before.guard === after.guard
  && before.names === after.names
  && before.previous.title === after.previous.title
  && before.item.title === after.item.title
  && before.item.position === after.item.position
  && JSON.stringify(before.item.seam) === JSON.stringify(after.item.seam));

type SongRowProps = {
  item: MixItem;
  rowKey: string;
  total: number;
  playing: boolean;
  selected: boolean;
  over: boolean;
  /** SF-0243-02: this song's move has been sent and the server hasn't answered yet. The row stays
   * where it was, marked as moving, until the answer says where it really is. */
  moving?: boolean;
  actions: RefObject<RowActions>;
};

/** A private drag format stops arbitrary dropped text from becoming a song position. */
const SONG_DRAG_TYPE = 'application/x-selecta-song-position';

/** One song in the timeline. Only the handle starts a drag, so scrolling a long mix on a phone can't
 * pick a song up by accident. A mouse drags it the ordinary way, a finger or pen uses pointer events,
 * and the arrow keys and the Move buttons do the same job without dragging at all. */
export const SongLine = memo(function SongLine({ item, rowKey, total, playing, selected, over, moving = false, actions }: SongRowProps) {
  const holding = useRef<{ id: number; x: number; y: number; moved: boolean } | null>(null);
  const [grabbed, setGrabbed] = useState(false);
  // a removed row folds away (feel.css .feel-collapse-out); rows are keyed by occurrence, so this node
  // can be handed to the song that takes the removed one's place, which must not stay folded
  const rowRef = useRef<HTMLLIElement>(null);
  useLayoutEffect(() => unfold(rowRef.current), [item.song_id, item.position]);
  // MI-0138-08: a removal is marked on its row at once, and the row only goes when the server has removed it
  const [removing, setRemoving] = useState(false);
  const removeSong = async () => {
    setRemoving(true);
    try {
      await actions.current.remove(item, rowKey);
    } finally {
      setRemoving(false);
    }
  };
  const rowUnder = (event: PointerEvent<HTMLElement>) => document.elementFromPoint?.(event.clientX, event.clientY)?.closest<HTMLElement>('[data-song-key]') ?? null;
  const pressHandle = (event: PointerEvent<HTMLElement>) => {
    if (event.pointerType === 'mouse' || !event.isPrimary) return;
    event.preventDefault();
    event.currentTarget.setPointerCapture?.(event.pointerId);
    holding.current = { id: event.pointerId, x: event.clientX, y: event.clientY, moved: false };
  };
  const moveHandle = (event: PointerEvent<HTMLElement>) => {
    const started = holding.current;
    if (!started || started.id !== event.pointerId) return;
    // A tap is not a reorder. The handle only enters drag mode after an
    // intentional move of at least eight CSS pixels.
    if (!started.moved) {
      if (Math.hypot(event.clientX - started.x, event.clientY - started.y) < 8) return;
      started.moved = true;
      setDragging(true);
      actions.current.dragFrom(rowKey);
    }
    actions.current.dragOver(rowUnder(event)?.dataset.songKey ?? null);
    const margin = 90;
    if (event.clientY < margin) window.scrollBy?.(0, -14);
    else if (event.clientY > window.innerHeight - margin) window.scrollBy?.(0, 14);
  };
  const releaseHandle = (event: PointerEvent<HTMLElement>) => {
    const started = holding.current;
    if (!started || started.id !== event.pointerId) return;
    holding.current = null;
    setDragging(false);
    const target = started.moved ? rowUnder(event) : null;
    actions.current.dragOver(null);
    actions.current.dragFrom(null);
    if (target?.dataset.position && Number(target.dataset.position) !== item.position) {
      void actions.current.move(item.position, Number(target.dataset.position), 'drag');
    }
  };
  // SF-0243-03: Escape during a finger or pen drag drops nothing: the song stays where it was
  const [dragging, setDragging] = useState(false);
  useEffect(() => {
    if (!dragging) return;
    const escape = (event: globalThis.KeyboardEvent) => {
      if (event.key !== 'Escape' || !holding.current) return;
      event.preventDefault();
      event.stopPropagation();
      holding.current = null;
      setDragging(false);
      actions.current.dragOver(null);
      actions.current.dragFrom(null);
      announce(`Put ${item.title} back where it was.`);
    };
    window.addEventListener('keydown', escape, true);
    return () => window.removeEventListener('keydown', escape, true);
  }, [dragging, actions, item.title]);
  const handleKeys = (event: KeyboardEvent<HTMLElement>) => {
    if (event.key === ' ' || event.key === 'Enter') {
      event.preventDefault();
      event.stopPropagation();
      setGrabbed((was) => !was);
      announce(grabbed ? `Dropped ${item.title} at number ${item.position + 1}.` : `Picked up ${item.title}. Use the up and down arrows to move it. Press Space to drop.`);
      return;
    }
    if (event.key === 'Escape' && grabbed) {
      event.preventDefault();
      event.stopPropagation();
      setGrabbed(false);
      announce(`Finished moving ${item.title}.`);
      return;
    }
    if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return;
    event.preventDefault();
    event.stopPropagation();
    const to = item.position + (event.key === 'ArrowUp' ? -1 : 1);
    if (to >= 0 && to < total) void actions.current.move(item.position, to, 'handle');
  };
  return (
    <li
      ref={rowRef}
      data-dragging={dragging || undefined}
      className={`song ${over ? 'over' : ''} ${playing ? 'playing' : ''} ${selected ? 'selected' : ''} ${item.from_request ? 'requested' : ''} ${removing || moving ? 'pending' : ''}`}
      aria-busy={removing || moving || undefined}
      data-moving={moving || undefined}
      data-song-key={rowKey}
      data-position={item.position}
      onClick={(event) => { if (pickedTheRow(event)) actions.current.selectSong(rowKey); }}
      onDragStart={(event: DragEvent<HTMLLIElement>) => {
        if (!(event.target as HTMLElement).closest('[data-handle]')) {
          event.preventDefault();
          return;
        }
        event.dataTransfer.effectAllowed = 'move';
        event.dataTransfer.setData(SONG_DRAG_TYPE, String(item.position));
        event.dataTransfer.setDragImage?.(event.currentTarget, 24, 24);
        actions.current.dragFrom(rowKey);
        // the carried row floats and tilts while the mouse carries it (feel-library.css)
        setDragging(true);
      }}
      onDragOver={(event) => {
        if (!event.dataTransfer.types.includes(SONG_DRAG_TYPE)) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = 'move';
        actions.current.dragOver(rowKey);
      }}
      onDragLeave={() => actions.current.dragOver(null)}
      onDragEnd={() => { actions.current.dragOver(null); actions.current.dragFrom(null); setDragging(false); }}
      onDrop={(event) => {
        if (!event.dataTransfer.types.includes(SONG_DRAG_TYPE)) return;
        event.preventDefault();
        actions.current.dragOver(null);
        const raw = event.dataTransfer.getData(SONG_DRAG_TYPE);
        if (!/^\d+$/.test(raw)) return;
        const from = Number(raw);
        if (!Number.isSafeInteger(from) || from < 0 || from >= total) return;
        if (from !== item.position) void actions.current.move(from, item.position, 'drag');
      }}
    >
      <span
        className="grip"
        role="button"
        tabIndex={0}
        draggable
        data-handle
        aria-label={`Reorder ${item.title}`}
        aria-description={`Song occurrence ${item.position + 1} of ${total}`}
        aria-pressed={grabbed}
        aria-keyshortcuts="Space ArrowUp ArrowDown"
        title="Drag to move, or press Space and then use the arrow keys"
        onKeyDown={handleKeys}
        onPointerDown={pressHandle}
        onPointerMove={moveHandle}
        onPointerUp={releaseHandle}
        onPointerCancel={() => { holding.current = null; setDragging(false); actions.current.dragOver(null); actions.current.dragFrom(null); }}
        onLostPointerCapture={() => { holding.current = null; setDragging(false); actions.current.dragOver(null); actions.current.dragFrom(null); }}
      >
        <Icon name="grip" />
      </span>
      <span className="count">{item.position + 1}</span>
      <div className="song-name">
        <button className="song-select" aria-current={selected ? 'true' : undefined}
          aria-description={`Song occurrence ${item.position + 1} of ${total}`}
          onClick={() => actions.current.selectSong(rowKey)}>
          <SongMotif songId={item.song_id} /><b dir="auto" title={item.title}>{item.title}</b>
        </button>
        <span dir="auto" title={item.artist}>{item.artist}</span>
        <RequestTag item={item} />
        {playing && <span className="story-tag playing"><Icon name="play" size="compact" /> Playing now</span>}
        {item.locked && flagOn('editor.locks') && <span className="locked-badge"><Icon name="lock" size="compact" /> Locked</span>}
      </div>
      <small className="facts">
        {[item.bpm ? `${Math.round(item.bpm)} BPM` : '', item.key ?? '', clock(item.duration)].filter(Boolean).join(' · ')}
      </small>
      <div className="song-actions">
        <button onClick={() => actions.current.play(item)} aria-label={`Play from ${item.title}`}><Icon name="play" /> Play</button>
        <Action
          aria-label={`Move ${item.title} up`}
          title={`Move ${item.title} up`}
          data-move="up"
          disabled={item.position === 0}
          run={() => actions.current.move(item.position, item.position - 1, 'up')}
        >
          <Icon name="up" />
        </Action>
        <Action
          aria-label={`Move ${item.title} down`}
          title={`Move ${item.title} down`}
          data-move="down"
          disabled={item.position === total - 1}
          run={() => actions.current.move(item.position, item.position + 1, 'down')}
        >
          <Icon name="down" />
        </Action>
        <Menu className="song-more" title={`More for ${item.title}`} label={<><Icon name="more" /><span className="visually-hidden">More for {item.title}</span></>}>
          {flagOn('editor.locks') && (
            <Action role="menuitem" title="A locked song stays right here when the mix is rebuilt" run={() => actions.current.lock(item)}>
              <Icon name="lock" /> {item.locked ? 'Unlock' : 'Lock'}
            </Action>
          )}
          <Action role="menuitem" className="destructive" aria-label={`Remove ${item.title}`} run={removeSong}>
            <Icon name="trash" /> Remove
          </Action>
        </Menu>
      </div>
      {/* below the actions, so the status line never pushes the pressed control (MP-0277-03) */}
      {removing && <span className="status status-working song-status" role="status">Removing…</span>}
      {moving && !removing && <span className="status status-working song-status" role="status">Moving…</span>}
    </li>
  );
}, (before, after) => before.rowKey === after.rowKey
  && before.total === after.total
  && before.playing === after.playing
  && before.selected === after.selected
  && before.over === after.over
  && before.moving === after.moving
  && before.item.position === after.item.position
  && before.item.song_id === after.item.song_id
  && before.item.title === after.item.title
  && before.item.artist === after.item.artist
  && before.item.bpm === after.item.bpm
  && before.item.key === after.item.key
  && before.item.duration === after.item.duration
  && before.item.locked === after.item.locked
  && JSON.stringify(before.item.from_request) === JSON.stringify(after.item.from_request));

/** A real target between two songs, saying where a new song would land. Memoised (r8c): the editor
 * hands it a fresh onAdd each render, but that only ever opens the adder at this same row, whose key
 * is the row's own React key, so a title and place that haven't changed mean nothing to redraw. */
export const AddGap = memo(function AddGap({ title, landsAt, onAdd }: { title: string; landsAt: number; onAdd: () => void }) {
  return (
    <li className="add-gap">
      <button onClick={onAdd} aria-label={`Add a song after ${title}; Add a song as number ${landsAt}`} title={`Add a song here, as number ${landsAt}`}>
        <Icon name="plus" size="toolbar" /> Add a song <small aria-hidden="true">as number {landsAt}</small>
      </button>
    </li>
  );
}, (before, after) => before.title === after.title && before.landsAt === after.landsAt);

/** One song selected in the timeline: what's known about it, and what can be done from here. */
export function SongInspector(props: {
  item: MixItem;
  hasIn: boolean;
  hasOut: boolean;
  onPlay: () => void;
  onAddAfter: () => void;
  onSeamIn: () => void;
  onSeamOut: () => void;
}) {
  const { item, hasIn, hasOut, onPlay, onAddAfter, onSeamIn, onSeamOut } = props;
  const identity = useRef<HTMLDivElement>(null);
  useStickyClearance(identity);
  return (
    <div className="inspector" data-arrive="">
      <div className="inspector-identity" ref={identity}>
        <p className="inspector-pair"><b>{item.title}</b></p>
        <p className="song-detail-artist">{item.artist}</p>
        <RequestTag item={item} />
      </div>
      <dl className="song-facts">
        <div><dt>Place in the mix</dt><dd>{item.position + 1}</dd></div>
        <div><dt>Length</dt><dd>{clock(item.duration)}</dd></div>
        <div><dt>Tempo</dt><dd>{item.bpm ? `${Math.round(item.bpm)} BPM` : 'Not measured yet'}</dd></div>
        <div><dt>Key</dt><dd>{item.key ?? 'Not measured yet'}</dd></div>
        {flagOn('editor.locks') && <div><dt>Locked</dt><dd>{item.locked ? 'Yes, it stays here when the mix is rebuilt' : 'No'}</dd></div>}
      </dl>
      <div className="row wrap">
        <button className="primary" onClick={onPlay}><Icon name="play" /> Play from here</button>
        <button onClick={onAddAfter}><Icon name="plus" /> Add a song after this</button>
        {hasIn && flagOn('seam_inspector') && <button onClick={onSeamIn}>Transition into this song</button>}
        {hasOut && flagOn('seam_inspector') && <button onClick={onSeamOut}>Transition out of this song</button>}
      </div>
    </div>
  );
}
