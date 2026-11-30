// Listen's seek strip: the song's waveform with sections and the seam, the playhead and the
// drag-to-seek preview, plus its placeholder. Split out of Now.tsx (file length limit).
import { KeyboardEvent, PointerEvent, useEffect, useId, useMemo, useRef, useState } from 'react';
import type { SongDetail } from '../api';
import { clock } from '../lib';
import { transportClock } from '../audio/transportWords';
import { announce, Tooltip } from '../ui/controls';
import { tick } from '../feel/haptics';
import { useRevealed } from '../ui/Skeleton';
import { useFeelPart } from './feelBits';

const SECTION_WORDS: Record<string, string> = {
  intro: 'Intro',
  verse: 'Verse',
  chorus: 'Chorus',
  bridge: 'Bridge',
  break: 'Break',
  outro: 'Outro',
  instrumental: 'Band',
};

function mergedSections(detail: SongDetail) {
  const merged: { label: string; start: number; end: number }[] = [];
  for (const section of detail.sections) {
    const last = merged[merged.length - 1];
    if (last && last.label === section.label) last.end = section.end;
    else merged.push({ ...section });
  }
  return merged;
}

const WAVEFORM_BARS = 96;

/** Resample arbitrary peak arrays into balanced studio bars (max + RMS blend) so every song reads
 * cleanly from phone to ultrawide instead of collapsing into cramped 1px hairlines. */
function bucketPeaks(peaks: readonly number[], bars = WAVEFORM_BARS): number[] {
  if (!peaks.length) return [];
  const count = Math.min(bars, peaks.length);
  const out: number[] = new Array(count);
  for (let i = 0; i < count; i += 1) {
    const start = Math.floor((i * peaks.length) / count);
    const end = Math.max(start + 1, Math.floor(((i + 1) * peaks.length) / count));
    let max = 0;
    let sumSq = 0;
    for (let j = start; j < end; j += 1) {
      const v = Math.min(1, Math.max(0, peaks[j] ?? 0));
      if (v > max) max = v;
      sumSq += v * v;
    }
    const rms = Math.sqrt(sumSq / (end - start));
    out[i] = Math.min(1, Math.max(max * 0.72 + rms * 0.28, 0.05));
  }
  return out;
}

const CANT_SEEK = 'You can’t move around during a transition, because it plays as one finished piece. You can again once the next song has taken over.';

/** The whole song as one strip, with its sections named. Where the seam falls is marked. During a
 * transition it stays the same control, and says why it won't move rather than quietly becoming
 * something else. */
/** P0034: while this song's details load, the waveform's place is held at the strip's own height and
 * margins by one flat, even block: no peaks, no shape, nothing that could be read as this song's audio.
 * It appears only after the same short wait as every placeholder (P0038), and says nothing to a screen
 * reader; the lyric placeholder below carries the one "Loading this song" announcement. */
export function StripPlaceholder() {
  const revealed = useRevealed();
  // the empty note under the real strip keeps its line too, so nothing below moves when the song arrives
  return <><div className="skeleton-strip" aria-hidden="true" data-revealed={revealed} /><p className="hint seek-note" aria-hidden="true">{' '}</p></>;
}

export function Strip({ detail, time, seamAt, onSeek, seekBlocked }: { detail: SongDetail; time: number; seamAt: number | null; onSeek: (seconds: number) => void; seekBlocked?: boolean }) {
  const noteId = useId();
  const duration = Number.isFinite(detail.duration) && detail.duration > 0 ? detail.duration : 0;
  const safeTime = Math.min(Math.max(Number.isFinite(time) ? time : 0, 0), duration);
  const unavailable = duration === 0;
  const locked = !!seekBlocked || unavailable;
  const unavailableWords = 'The duration of this song is not known yet, so seeking is unavailable.';
  // A pointer drag is a proposal, not an actual seek. Keep the real playhead
  // anchored to the audio clock until the pointer is released and the player accepts it.
  const [seekPreview, setSeekPreview] = useState<number | null>(null);
  const dragging = useRef<number | null>(null);
  // While the slider has focus, its spoken value holds still and moves only when the listener seeks:
  // a value that ticks with the music makes a screen reader read the clock aloud twice a second.
  const [heldAt, setHeldAt] = useState<number | null>(null);
  const spokenTime = heldAt === null ? safeTime : Math.min(heldAt, duration);
  useEffect(() => {
    dragging.current = null;
    setSeekPreview(null);
  }, [detail.id, seekBlocked]);
  // A new song starts from its beginning, even for a slider that kept focus across the change.
  useEffect(() => setHeldAt((held) => (held === null ? null : 0)), [detail.id]);
  const percent = (seconds: number) =>
    100 * Math.min(Math.max(Number.isFinite(seconds) ? seconds : 0, 0), duration) / Math.max(duration, 1);
  const { upperShape, lowerShape } = useMemo(() => {
    const sampled = bucketPeaks(detail.peaks);
    const count = Math.max(sampled.length, 1);
    const step = 100 / count;
    const upper: string[] = [];
    const lower: string[] = [];
    for (let index = 0; index < sampled.length; index += 1) {
      const x = ((index + 0.5) * step).toFixed(2);
      const energy = sampled[index];
      // Asymmetric pro-DJ silhouette: upper body rises from horizon (y=62), softer mirror below (y=65)
      const up = Math.max(energy * 56, 4.5);
      const down = Math.max(energy * 30, 2.5);
      upper.push(`M${x} ${(62 - up).toFixed(1)}V62`);
      lower.push(`M${x} 65V${(65 + down).toFixed(1)}`);
    }
    return { upperShape: upper.join(''), lowerShape: lower.join('') };
  }, [detail.peaks]);
  const sections = useMemo(() => mergedSections(detail), [detail]);
  const barTimes = detail.bar_times ?? [];
  const clip = `played-${detail.id}`;
  const pointAt = (event: PointerEvent<HTMLDivElement>) => {
    const box = event.currentTarget.getBoundingClientRect();
    if (!box.width || unavailable) return null;
    return Math.min(Math.max((event.clientX - box.left) / box.width, 0), 1) * duration;
  };
  const beginSeek = (event: PointerEvent<HTMLDivElement>) => {
    // Real browsers expose isPrimary; tolerate older PointerEvent shims that omit it.
    if (event.isPrimary === false || (event.button !== undefined && event.button !== 0)) return;
    if (locked) {
      announce(unavailable ? unavailableWords : CANT_SEEK);
      return;
    }
    const target = pointAt(event);
    if (target === null) return;
    dragging.current = event.pointerId;
    event.currentTarget.setPointerCapture?.(event.pointerId);
    setSeekPreview(target);
    if (event.pointerType === 'touch') {
      tick();
      if (lensOn) showLens(event);
    }
  };
  // The magnifier: where the pointer is, as a time and the section it falls in. Written straight on
  // its element so following the pointer never re-renders the strip. Works on mouse hover and touch drag.
  const lensOn = useFeelPart('depth');
  // A seek by key (5 seconds either way) answers with one small ring where it landed (feel motion).
  const skipping = useFeelPart('motion');
  const [skip, setSkip] = useState<{ n: number; at: number } | null>(null);
  const lens = useRef<HTMLSpanElement>(null);
  const showLens = (event: PointerEvent<HTMLDivElement>) => {
    const element = lens.current;
    if (!element) return;
    if (event.pointerType !== 'mouse' && dragging.current !== event.pointerId) return;
    const at = pointAt(event);
    if (at === null) {
      element.hidden = true;
      return;
    }
    const section = sections.find((part) => part.start <= at && at < part.end);
    const name = section ? SECTION_WORDS[section.label] ?? section.label : '';
    element.textContent = name ? `${transportClock(at)} · ${name}` : transportClock(at);
    element.hidden = false;
    // centred on the pointer, but kept whole inside the strip at either end, so near the last second
    // it never pokes past the page's edge
    const width = event.currentTarget.clientWidth;
    const half = element.offsetWidth / 2;
    const x = (percent(at) / 100) * width;
    element.style.left = width > half * 2 ? `${Math.min(Math.max(x, half), width - half)}px` : `${percent(at)}%`;
  };
  const hideLens = () => { if (lens.current) lens.current.hidden = true; };
  const moveSeek = (event: PointerEvent<HTMLDivElement>) => {
    if (lensOn) showLens(event);
    if (dragging.current !== event.pointerId) return;
    const target = pointAt(event);
    if (target !== null) setSeekPreview(target);
  };
  const endSeek = (event: PointerEvent<HTMLDivElement>) => {
    if (dragging.current !== event.pointerId) return;
    dragging.current = null;
    if (event.pointerType !== 'mouse') hideLens();
    const target = pointAt(event);
    setSeekPreview(null);
    if (!locked && target !== null) {
      // Focus freezes the spoken slider value; update that snapshot on pointer seek too.
      setHeldAt(target);
      onSeek(target);
    }
  };
  const cancelSeek = () => {
    dragging.current = null;
    hideLens();
    setSeekPreview(null);
  };
  const keys = (event: KeyboardEvent<HTMLDivElement>) => {
    const moves: Record<string, number> = { ArrowLeft: safeTime - 5, ArrowDown: safeTime - 5, ArrowRight: safeTime + 5, ArrowUp: safeTime + 5, Home: 0, End: Math.max(duration - 1, 0), PageDown: safeTime - 30, PageUp: safeTime + 30 };
    if (moves[event.key] === undefined) return;
    event.preventDefault();
    event.stopPropagation();
    if (locked) announce(unavailable ? unavailableWords : CANT_SEEK);
    else {
      const target = Math.min(Math.max(moves[event.key], 0), duration);
      setHeldAt(target);
      onSeek(target);
      if (skipping && event.key.startsWith('Arrow')) setSkip((was) => ({ n: (was?.n ?? 0) + 1, at: target }));
    }
  };
  return (
    <>
    <div
      className={`strip ${locked ? 'seek-blocked' : 'can-seek'}`}
      role="slider"
      tabIndex={0}
      aria-label="Where in the song"
      aria-valuemin={0}
      aria-valuemax={Math.round(duration)}
      aria-valuenow={Math.round(spokenTime)}
      aria-valuetext={unavailable ? 'Duration unknown' : `${transportClock(spokenTime)} of ${transportClock(duration)}, ${transportClock(duration - spokenTime)} left`}
      aria-disabled={locked || undefined}
      aria-describedby={locked ? noteId : undefined}
      onPointerDown={beginSeek}
      onPointerMove={moveSeek}
      onPointerUp={endSeek}
      onPointerCancel={cancelSeek}
      onLostPointerCapture={cancelSeek}
      onPointerLeave={lensOn ? hideLens : undefined}
      onKeyDown={keys}
      onFocus={() => setHeldAt(safeTime)}
      onBlur={() => setHeldAt(null)}
    >
      <svg className="peaks" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        <defs>
          <clipPath id={clip}>
            <rect x="0" y="0" width={percent(time)} height="100" />
          </clipPath>
        </defs>
        <path d={upperShape} className="unplayed" vectorEffect="non-scaling-stroke" />
        <path d={lowerShape} className="unplayed wave-reflect" vectorEffect="non-scaling-stroke" />
        <path d={upperShape} className="played" clipPath={`url(#${clip})`} vectorEffect="non-scaling-stroke" />
        <path d={lowerShape} className="played wave-reflect" clipPath={`url(#${clip})`} vectorEffect="non-scaling-stroke" />
      </svg>
      <div className="bar-ticks" aria-hidden="true">
        {barTimes
          .filter((_, index) => index % Math.max(1, Math.ceil(barTimes.length / 24)) === 0)
          .map((bar, index) => (
            <i key={index} style={{ left: `${percent(bar)}%` }} />
          ))}
      </div>
      <div className="sections">
        {sections.map((section, index) => {
          const width = percent(section.end - section.start);
          return (
            <span key={index} style={{ left: `${percent(section.start)}%`, width: `${width}%` }}>
              {width > 9 ? (SECTION_WORDS[section.label] ?? section.label) : ''}
            </span>
          );
        })}
      </div>
      {seamAt !== null && <b className="seam-mark" style={{ left: `${percent(seamAt)}%` }} title={`Seam at ${clock(seamAt)}`} />}
      <b className="playhead" style={{ left: `${percent(time)}%` }} aria-hidden="true" />
      {lensOn && <span ref={lens} className="strip-lens" aria-hidden="true" hidden />}
      {skipping && skip && <i key={skip.n} className="strip-skip" style={{ left: `${percent(skip.at)}%` }} aria-hidden="true" onAnimationEnd={() => setSkip(null)} />}
      {seekPreview !== null && (
        <b className="scrub-ghost" style={{ left: `${percent(seekPreview)}%` }} aria-hidden="true" />
      )}
      {/* MP-0274-03: room for the longest reading this song can show, "duration / duration", so the clock
          never widens and nudges the separator when 9:59 becomes 10:00 */}
      <span className="time" style={{ minWidth: `${(unavailable ? 0 : clock(duration).length * 2) + 3}ch` }}>
        {seekPreview === null ? transportClock(safeTime) : `Seek to ${transportClock(seekPreview)}`} / {unavailable ? 'unknown duration' : transportClock(duration)}
      </span>
    </div>
    <p className="hint seek-note" id={noteId}>{unavailable ? unavailableWords : seekBlocked ? CANT_SEEK : ' '}</p>
    </>
  );
}
