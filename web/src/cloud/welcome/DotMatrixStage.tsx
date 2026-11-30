import { ReactNode, RefObject, useEffect, useMemo, useRef, useState } from 'react';
import { DotMatrix } from '../../ui/DotMatrix';
import { STEADY_LANES, type DotMatrixDriver } from '../../ui/dotMatrixEngine';
import { useReducedMotion } from '../../ui/useReducedMotion';
import { BLEND_FROM, BLEND_TO, headProgress } from '../BlendArt';
import type { PlayProgress } from '../try/blendEngine';
import './landing.css';

/** The landing page's dot matrix (cloud.welcome_stage): a field of dots behind the hero that frames
 * the blend drawing (cloud/BlendArt.tsx). A column of light follows the drawing's playhead, lined
 * up with it, and the two lanes of dots cross over as the drawing's blend does.
 *
 * When a visitor plays a blend of two of their own songs (cloud/try/TryBlend.tsx), the matrix
 * follows that instead: the light moves with the blend on the music's own clock, the lanes cross
 * over through the blend window SelectaDJ measured, and one ring goes out at the measured blend
 * point. Nothing here listens to sound; it is told the playback's place in seconds.
 *
 * ADR-0477 rule 4: only measured music may move by itself. The drawing's playhead is a drawing, so
 * the words under it say "Preview" whenever that is what the dots follow, and say "Live" only while
 * the visitor's own blend plays. Under Still, reduced motion or low power the dots are one still
 * frame and the words say so. The canvas is decoration (ui/DotMatrix.tsx); the words carry it. */

/** Where the playhead line sits in the drawing's own units (cloud/BlendArt.tsx HEAD_FROM, HEAD_SPAN,
 * VIEW_WIDTH), so the light can stand exactly behind it. */
const HEAD_FROM = 12;
const HEAD_SPAN = 460;
const VIEW_WIDTH = 480;

/** The visitor's blend, passed from TryBlend to the stage without drawing the whole page again on
 * every progress report. */
export type PlaybackFeed = {
  tell: (progress: PlayProgress | null) => void;
  listen: (listener: (progress: PlayProgress | null) => void) => () => void;
};

export function usePlaybackFeed(): PlaybackFeed {
  return useMemo(() => {
    const listeners = new Set<(progress: PlayProgress | null) => void>();
    return {
      tell: (progress) => { for (const listener of Array.from(listeners)) listener(progress); },
      listen: (listener) => { listeners.add(listener); return () => { listeners.delete(listener); }; },
    };
  }, []);
}

const clamp = (value: number) => Math.min(1, Math.max(0, value));

/** How far the drawing's blend has gone at a share of its crossing: 0 before it, 1 after. */
export function drawingShare(head: number): number {
  return clamp((head - BLEND_FROM) / (BLEND_TO - BLEND_FROM));
}

/** How far the visitor's blend has gone: 0 before the measured blend point, 1 after its window. */
export function blendShare(progress: Pick<PlayProgress, 'elapsed' | 'mark' | 'window'>): number {
  if (progress.window <= 0) return progress.elapsed >= progress.mark ? 1 : 0;
  return clamp((progress.elapsed - progress.mark) / progress.window);
}

/** The words under the drawing: what the dots follow, said plainly. */
export function stageWords(state: { playing: boolean; still: boolean; tryOn: boolean }): string {
  if (state.playing) return 'Live: the dots follow your blend as it plays, and cross over at the blend point SelectaDJ measured.';
  if (state.still) return 'Preview: a still drawing of one song handing over to the next.';
  return state.tryOn
    ? 'Preview: the dots follow the drawing, not a song. Play a blend of your own below and they follow that.'
    : 'Preview: the dots follow the drawing, not a song.';
}

export function DotMatrixStage({ hero, feed, tryOn, children }: {
  /** The hero section: the dots fill it, and its pointer leaves ripples. */
  hero: RefObject<HTMLElement | null>;
  feed: PlaybackFeed;
  tryOn: boolean;
  /** The blend drawing. */
  children: ReactNode;
}) {
  const driver = useRef<DotMatrixDriver>(null);
  const dots = useRef<HTMLDivElement>(null);
  const art = useRef<HTMLDivElement>(null);
  const still = useReducedMotion();
  const [playing, setPlaying] = useState(false);

  useEffect(() => {
    const matrix = driver.current;
    if (!matrix) return undefined;
    // where a share of the drawing's crossing stands across the dots, from 0 to 1
    const across = (head: number): number | null => {
      const card = art.current?.querySelector('.welcome-art svg');
      const field = dots.current;
      if (!card || !field) return null;
      const box = card.getBoundingClientRect();
      const frame = field.getBoundingClientRect();
      if (!box.width || !frame.width) return null;
      return clamp((box.left - frame.left + ((HEAD_FROM + clamp(head) * HEAD_SPAN) / VIEW_WIDTH) * box.width) / frame.width);
    };
    const drawing = () => {
      const head = headProgress(art.current?.querySelector<HTMLElement>('.welcome-art') ?? null);
      if (head === null) return null;
      matrix.crossfade(drawingShare(head));
      return across(head);
    };
    let heard: { progress: PlayProgress; at: number } | null = null;
    let crossed = false;
    // between reports the music's clock is carried on by the real time passed, never past the end
    const blend = () => {
      if (!heard) return null;
      const { progress, at } = heard;
      const moved = progress.phase === 'playing' ? (performance.now() - at) / 1000 : 0;
      const elapsed = Math.min(progress.total, progress.elapsed + moved);
      matrix.crossfade(blendShare({ ...progress, elapsed }));
      return progress.total > 0 ? across(elapsed / progress.total) : null;
    };
    matrix.follow(drawing);
    let moving = false;
    const stop = feed.listen((progress) => {
      if (!progress) {
        heard = null;
        crossed = false;
        moving = false;
        setPlaying(false);
        matrix.follow(drawing);
        return;
      }
      if (!heard) setPlaying(true);
      heard = { progress, at: performance.now() };
      if (progress.phase === 'playing') {
        if (!moving) matrix.follow(blend);
        moving = true;
      } else {
        // loading or paused: the light rests where the music is, and no frame is drawn after it
        moving = false;
        matrix.crossfade(blendShare(progress));
        matrix.follow(progress.total > 0 ? across(progress.elapsed / progress.total) : null);
      }
      // one ring at the measured blend point, the first time the music reaches it
      if (!crossed && progress.elapsed >= progress.mark && progress.total > 0) {
        crossed = true;
        const x = across(progress.mark / progress.total);
        if (x !== null) matrix.pulse({ x, y: 0.5 });
      }
    });
    return () => {
      stop();
      matrix.follow(null);
    };
  }, [feed]);

  return (
    <>
      <div ref={dots} className="welcome-stage-dots">
        <DotMatrix lanes={STEADY_LANES} pointer={hero} driver={driver} restShare={0.5} />
      </div>
      <div ref={art} className="welcome-stage-art">
        {children}
        <p className="welcome-stage-note" data-live={playing ? '' : undefined}>{stageWords({ playing, still, tryOn })}</p>
      </div>
    </>
  );
}
