import { errorText } from '../errors';
import { ReactElement, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { ApiError, MixData, SongDetail, SongGrid } from '../api';
import { useApi } from '../requestContext';
import { useFlags } from '../flags';
import { listed } from '../shell/manifest';
import { cleanMoveName, clock } from '../lib';
import { VolumeControl } from '../shell/Shell';
import { playLabel, SEAM_LABEL, songArtist, songTitle, transportClock } from '../audio/transportWords';
import { orderOf } from '../state/readiness';
import { Action, Problem, Status, Tooltip } from '../ui/controls';
import { Skeleton } from '../ui/Skeleton';
import { useShownTheme } from '../state/prefs';
import { TermHint } from '../ui/Glossary';
import { Icon } from '../ui/Icon';
import { useReducedMotion } from '../ui/useReducedMotion';
import { seamFacts } from '../ui/seam';
import { seamFamily, SongMotif } from '../ui/MusicObjects';
import { RequestsContext, RequestTag } from './Requests';
import { waitingRequestCount } from './requestWords';
import { clearVisualState, createVisualState, migrateSpectrumShape, paintVisualFrame, SPECTRUM_MODES, type SpectrumShape } from './spectrumVisuals';
import { createFeatureTracker, createFrameSource, gridOf } from '../feel/musicFeatures';
import { ViewProps } from './shared';
import { CloudPreparedTransitions, PlayedTransitions, playedKey, StemSurfacesContext } from './liveTransitions';
import { FirstHandoff } from './FirstHandoff';
import { Strip, StripPlaceholder } from './NowStrip';
import { CoverArt } from './CoverArt';
import { setBeatGrid } from '../feel/beatBus';
import { handoverProgress } from '../feel/hue';
import { outputDelayMs } from '../feel/outputDelay';
import { tick } from '../feel/haptics';
import { followPlaying, type WakeLockHold } from '../devices/wakeLock';
import { ListenHero } from './ListenHero';
import { LiveBlend, nearSeam } from './LiveBlend';
import { BeatSpot, PlayingBars, PlayMorph } from './feelBits';
import { LucyPageHooks } from './LucyHookButton';
import { Lyrics } from './ListenLyrics';
import { WhyThisTransition } from './WhyThisTransition';
import { FirstListenRecap } from './FirstListenRecap';
import { blendsThisVisit, FIRST_BLENDS_OPEN, noteBlendRated, useBlendsHeard, watchFirstListen } from './firstListen';
import { MixRecapCard } from './MixRecapCard';

// counted from the moment the app loads, before any mix is made in this visit (firstListen.ts)
watchFirstListen();

/** Fit the complete music title to its actual column, not the viewport.
 * Keep it in the accessibility tree and allow more lines at extreme zoom. */
function TrackTitle({ title, songId, stage }: { title: string; songId?: number; stage: boolean }) {
  const heading = useRef<HTMLHeadingElement>(null);
  useLayoutEffect(() => {
    const node = heading.current;
    const container = node?.parentElement;
    if (!node || !container) return;
    const fit = () => {
      const width = node.clientWidth;
      if (!width) return;
      // MP-0275-03: a complete title wins over shrinking. The floor is a token (--title-floor, 24px),
      // so a long title wraps onto more lines at a readable size instead of being squeezed smaller.
      const minimum = Number.parseFloat(getComputedStyle(node).getPropertyValue('--title-floor')) || 24;
      const maximum = Math.max(minimum, Math.min(stage ? 32 : 52, Math.max(stage ? 24 : 28, width * (stage ? 0.055 : 0.095))));
      let low = minimum;
      let high = maximum;
      node.style.paddingBlockStart = '';
      // GP-0248-02: the large song motif sits on the first line and can be taller than it. It isn't a
      // line of text, so it must not count against the line budget and drive every title to the floor.
      const motif = node.querySelector('.song-motif')?.getBoundingClientRect().height ?? 0;
      const line = (size: number) => size * (Number.parseFloat(getComputedStyle(node).lineHeight) / size || 1.08);
      // GP-0248-03/05: on Listen the title owns a fixed slot, two lines at the largest size, so a
      // three-line title is set smaller instead of dominating, and Play/Pause and the seek bar stay in
      // the same place as songs change. Stage keeps its three-line budget. Titles too long for the
      // slot at the floor stay whole and simply take more room.
      node.style.fontSize = `${maximum}px`;
      const slot = stage ? null : line(maximum) * 2 + Math.max(0, motif - line(maximum));
      for (let index = 0; index < 9; index += 1) {
        const size = (low + high) / 2;
        node.style.fontSize = `${size}px`;
        const height = node.getBoundingClientRect().height;
        const fits = slot === null ? height - Math.max(0, motif - line(size)) <= size * 3.4 : height <= slot; // not a hair over, or Play and the seek bar slip a pixel (GP-0248-05)
        if (fits || !height) low = size;
        else high = size;
      }
      node.style.fontSize = `${low}px`;
      if (slot !== null) {
        const used = node.getBoundingClientRect().height;
        if (used && used < slot) node.style.paddingBlockStart = `${slot - used}px`;
      }
    };
    fit();
    // r8c: each fit is about twenty forced layouts, so a resize runs it once: the observer already
    // sees the container change, and the window listener is only for browsers without one
    const observer = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(fit) : null;
    observer?.observe(container);
    if (!observer) window.addEventListener('resize', fit);
    let live = true;
    document.fonts?.ready.then(() => { if (live) fit(); }).catch(() => { /* fonts that never load leave the first fit in place */ });
    return () => { live = false; observer?.disconnect(); window.removeEventListener('resize', fit); };
  }, [title, stage]);
  return <h1 ref={heading} className="display track-title" dir="auto">
    {songId !== undefined && <SongMotif songId={songId} large />}{title}
  </h1>;
}

const VIEW_KEY = 'selecta.listen';

type ListenView = { lyrics: boolean; spectrum: boolean; timing: boolean; intensity: 'quiet' | 'standard' | 'focused'; spectrumShape: SpectrumShape };

function savedView(): ListenView {
  const defaults: ListenView = { lyrics: false, spectrum: true, timing: true, intensity: 'standard', spectrumShape: 'bars' };
  try {
    const saved = JSON.parse(window.localStorage.getItem(VIEW_KEY) ?? '{}') as Partial<ListenView>;
    return { ...defaults, ...saved, intensity: ['quiet', 'standard', 'focused'].includes(saved.intensity ?? '') ? saved.intensity! : 'standard', spectrumShape: migrateSpectrumShape(saved.spectrumShape) };
  } catch {
    return defaults;
  }
}

/** Sections as a person would name them: neighbours with the same name are one section. */
function upperBound(points: number[], value: number) {
  let low = 0;
  let high = points.length;
  while (low < high) {
    const middle = (low + high) >>> 1;
    if (points[middle] <= value) low = middle + 1;
    else high = middle;
  }
  return low;
}

function lowerBound(points: number[], value: number) {
  let low = 0;
  let high = points.length;
  while (low < high) {
    const middle = (low + high) >>> 1;
    if (points[middle] < value) low = middle + 1;
    else high = middle;
  }
  return low;
}

export function transitionCount(detail: SongDetail, time: number, seamAt: number) {
  const barTimes = detail.bar_times ?? [];
  const beatTimes = detail.beat_times ?? [];
  if (barTimes.length < 2 || beatTimes.length === 0) return null;
  const currentBar = Math.max(0, upperBound(barTimes, time) - 1);
  const currentBeat = Math.max(0, upperBound(beatTimes, time) - 1);
  const targetBeat = Math.min(lowerBound(beatTimes, seamAt), beatTimes.length - 1);
  const barAt = lowerBound(barTimes, seamAt);
  const candidate = Math.min(barAt, barTimes.length - 1);
  const previous = Math.max(candidate - 1, 0);
  const targetBar = Math.abs(barTimes[previous] - seamAt) <= Math.abs(barTimes[candidate] - seamAt)
    ? previous
    : candidate;
  const aligned = Math.abs(barTimes[targetBar] - seamAt) <= 0.12;
  const nextBarTime = barTimes[currentBar + 1] ?? detail.duration;
  const barProgress = Math.max(0, Math.min(1, (time - barTimes[currentBar]) / (nextBarTime - barTimes[currentBar])));
  const currentBarBeat = Math.max(0, upperBound(beatTimes, barTimes[currentBar] + 1e-4) - 1);
  const beatInBar = Math.min(detail.beats_per_bar ?? 4, Math.max(1, currentBeat - currentBarBeat + 1));
  return {
    aligned,
    bars: Math.max(0, targetBar - currentBar),
    beats: Math.max(0, targetBeat - currentBeat),
    barNumber: currentBar + 1,
    beatInBar,
    barProgress,
  };
}

function TransitionCountdown({
  detail,
  time,
  seamAt,
  nextTitle,
  currentTitle,
  ready,
  inSeam,
  switchAt,
  phrase,
  moveLabel,
}: {
  detail: SongDetail;
  time: number;
  seamAt: number | null;
  nextTitle?: string;
  currentTitle?: string;
  ready: boolean;
  inSeam: boolean;
  switchAt?: number;
  /** The shared phrase, passed only when the rendered move really is a word hand-off on it (SF-0213-05). */
  phrase?: string;
  /** The live transition technique name (e.g. Bass swap, Filter blend) shown alongside the handoff header. */
  moveLabel?: string;
}) {
  const beatsPerBar = detail.beats_per_bar ?? 4;
  if (!nextTitle) {
    return <section className="handoff end-of-set"><span className="eyebrow">Set flow</span><b>Last track</b><span>No transition queued</span></section>;
  }
  if (!ready || seamAt === null) {
    return <section className="handoff pending"><span className="eyebrow">Next transition</span><b>Preparing the hand-off</b><span>{nextTitle}</span><i className="pending-line" /></section>;
  }
  if (inSeam) {
    // as heard: on Bluetooth or AirPlay the clock runs ahead of the speakers (0 where unreported)
    const progress = handoverProgress(time - outputDelayMs() / 1000, seamAt, switchAt);
    return (
      <section className="handoff active" aria-label={`Transition into ${nextTitle} is playing`}>
        <div className="handoff-title">
          <span className="eyebrow">Transition in progress</span>
          {moveLabel && <span className="handoff-move">{moveLabel}</span>}
          <b>{nextTitle}</b>
        </div>
        {currentTitle && <p className="handoff-pair" dir="auto"><span>From <b>{currentTitle}</b></span><span>Into <b>{nextTitle}</b></span></p>}
        {switchAt !== undefined && switchAt > 0 && <div className="handoff-progress"><i style={{ transform: `scaleX(${Math.max(0, Math.min(1, progress))})` }} /></div>}
        {phrase && <p className="handoff-phrase" dir="auto">On the shared words “{phrase}”</p>}
        <span className="handoff-caption">The next song is entering</span>
      </section>
    );
  }
  if (!detail.bar_times?.length || !detail.beat_times?.length) {
    return <section className="handoff pending" aria-label="Time to the next transition">
      <span className="eyebrow">Next transition</span>
      <b>{clock(Math.max(0, seamAt - time))} until the hand-off</b>
      <span>{nextTitle} · Beat grid unavailable, so time is shown in minutes and seconds.</span>
    </section>;
  }
  const countdown = transitionCount(detail, time, seamAt);
  if (!countdown) return null;
  const shownBars = Math.min(countdown.bars, 8);
  return (
    <section
      className="handoff countdown"
      role="timer"
      aria-live="off"
      aria-label={countdown.aligned
        ? `${countdown.bars} bars until the transition; beat ${countdown.beatInBar} of ${beatsPerBar}`
        : `${countdown.beats} beats until the transition`}
    >
      <div className="countdown-number">
        <strong>{countdown.aligned ? String(countdown.bars).padStart(2, '0') : String(countdown.beats).padStart(2, '0')}</strong>
        <span>{countdown.aligned ? 'bars to transition' : 'beats to transition'}</span>
      </div>
      <div className="countdown-track" aria-hidden="true">
        {countdown.aligned ? Array.from({ length: shownBars }, (_, index) => (
          <span className={index === 0 ? 'current-bar' : undefined} key={index}>
            {index === 0 && <i style={{ transform: `scaleX(${Math.max(0, Math.min(1, countdown.barProgress))})` }} />}
          </span>
        )) : (
          <span className="current-bar">
            <i style={{ transform: `scaleX(${Math.max(0, Math.min(1, (countdown.beatInBar - 1 + countdown.barProgress) / Math.max(1, beatsPerBar)))})` }} />
          </span>
        )}
        <i className="countdown-end" />
      </div>
      <div className="countdown-meta">
        {countdown.aligned && <span>Bar {countdown.barNumber} · </span>}
        <span>Beat {countdown.beatInBar} / {beatsPerBar}</span>
        <div className="beat-pips" aria-hidden="true">
          {Array.from({ length: beatsPerBar }, (_, index) => <i className={index + 1 === countdown.beatInBar ? 'on' : undefined} key={index} />)}
        </div>
      </div>
      <div className="handoff-next"><span>Next</span><b>{nextTitle}</b></div>
    </section>
  );
}

/** SF-0212-07: below this every level counts as silence, so a still visualizer looks again (up to
 * MAX_STILL_RETRIES times, STILL_RETRY_MS apart) for a frame with sound in it before holding one. */
const SILENT_LEVEL = 0.02;
const STILL_RETRY_MS = 250;
const MAX_STILL_RETRIES = 40;
/** Owner feedback 2026-11-12 ("I can't actually see the visualizer reacting to the music well
 * enough") raised the cap from 15 to 30 frames a second, so a kick shows within one 33 ms frame.
 * A device whose measured script cost per frame passes FRAME_BUDGET_MS drops back to 15. */
const FRAME_MS = 1000 / 30;
const SLOW_FRAME_MS = 1000 / 15;
const FRAME_BUDGET_MS = 4;
/** Styles drawn from hits alone hold a calm spectrum as their still frame under reduced motion. */
const EVENT_ONLY: SpectrumShape[] = ['sparkle', 'bursts', 'lanes', 'shock', 'grid'];

/** Exported only so its frame use can be measured (GP-0257-05). */
export function MusicVisualizer({ player, active, stage, intensity, spectrumShape, detail }: { player: ViewProps['player']; active: boolean; stage: boolean; intensity: ListenView['intensity']; spectrumShape: ListenView['spectrumShape']; detail?: SongDetail | null }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const reduceMotion = useReducedMotion();
  // Its colours come from the page; theme and forced-colour changes repaint real analyser data.
  const theme = useShownTheme();
  const [paletteRevision, setPaletteRevision] = useState(0);
  // the song's analysed beat grid and sections, read each frame without restarting the loop
  const songGrid = useMemo(() => gridOf(detail), [detail]);
  const grid = useRef(songGrid);
  grid.current = songGrid;
  useEffect(() => {
    const contrast = window.matchMedia?.('(forced-colors: active)');
    const changed = () => setPaletteRevision((revision) => revision + 1);
    contrast?.addEventListener?.('change', changed);
    return () => contrast?.removeEventListener?.('change', changed);
  }, []);
  useEffect(() => {
    if (typeof CanvasRenderingContext2D === 'undefined') return;
    const node = canvas.current;
    const context = node?.getContext('2d');
    if (!node || !context) return;
    let frame = 0;
    let visible = true;
    const style = getComputedStyle(node);
    // Canvas cannot resolve CSS custom properties inside a fillStyle. Read
    // the theme's rendered tokens instead; system high-contrast foreground
    // colour is the safe fallback when a token is missing.
    const fallback = style.color;
    const forced = window.matchMedia?.('(forced-colors: active)').matches ?? false;
    const accent = forced ? fallback : style.getPropertyValue('--accent').trim() || fallback;
    const soft = forced ? 'Highlight' : style.getPropertyValue('--ok').trim() || fallback;
    const cool = forced ? 'Highlight' : style.getPropertyValue('--request').trim() || soft;
    const warm = forced ? fallback : style.getPropertyValue('--warn').trim() || accent;
    let gradient: CanvasGradient | null = null;
    let gradientHeight = 0;
    const source = createFrameSource(player);
    const tracker = createFeatureTracker();
    const state = createVisualState(spectrumShape);
    const shape: SpectrumShape = reduceMotion && EVENT_ONLY.includes(spectrumShape) ? 'bars' : spectrumShape;
    let lastDraw = -Infinity;
    let interval = FRAME_MS;
    let cost = 0;
    let costFrames = 0;
    let drewReducedFrame = false;
    delete node.dataset.frozen;
    let reducedRetries = 0;
    let retry = 0;
    const forget = () => { tracker.reset(); clearVisualState(state); };
    const draw = (timestamp = 0) => {
      // nothing to look at while the tab is hidden, and the music mustn't pay for it
      if (document.hidden || !visible) {
        forget();
        frame = 0;
        return;
      }
      // ResizeObserver and visibility wakes can arrive more than once after
      // reduced motion is enabled. Paint one real analyser frame, then keep
      // that exact bitmap until a meaningful dependency (theme, mode, size)
      // recreates this effect. Otherwise those wakes make a supposedly still
      // visualizer sample fresh analyser data and visibly animate it.
      if (reduceMotion && drewReducedFrame) {
        frame = 0;
        return;
      }
      if (active && !reduceMotion && timestamp - lastDraw < interval - 1) {
        frame = window.requestAnimationFrame(draw);
        return;
      }
      lastDraw = timestamp;
      const started = performance.now();
      const rect = node.getBoundingClientRect();
      const ratio = Math.min(window.devicePixelRatio || 1, 2);
      const width = Math.max(1, Math.round(rect.width * ratio));
      const height = Math.max(1, Math.round(rect.height * ratio));
      if (node.width !== width || node.height !== height) {
        node.width = width;
        node.height = height;
      }
      context.clearRect(0, 0, width, height);
      if (!gradient || height !== gradientHeight) {
        gradientHeight = height;
        gradient = context.createLinearGradient(0, height, 0, 0);
        gradient.addColorStop(0, accent);
        gradient.addColorStop(1, soft);
      }
      const input = active ? source.read(started, grid.current) : null;
      if (!input) {
        forget();
        // No analyzer bins means there are no measurements. Keep the surface
        // still; do not draw decorative "frequency levels" in their place.
        // Continue the visibility-limited sampling loop so a late-starting
        // audio context can begin drawing as soon as real data is available.
        if (active && !reduceMotion) frame = window.requestAnimationFrame(draw);
        else if (active && reduceMotion && reducedRetries < MAX_STILL_RETRIES) {
          reducedRetries += 1;
          retry = window.setTimeout(() => { retry = 0; wake(); }, STILL_RETRY_MS);
        }
        return;
      }
      const features = tracker.update(input);
      paintVisualFrame(context, width, height, features, shape, { accent, soft, cool, warm, gradient }, state);
      // the measured script cost of this frame; a device that can't afford 30 fps gets 15
      cost = cost * 0.9 + (performance.now() - started) * 0.1;
      costFrames += 1;
      if (costFrames % 30 === 0) {
        interval = cost > FRAME_BUDGET_MS ? SLOW_FRAME_MS : FRAME_MS;
        node.dataset.frameMs = cost.toFixed(2);
      }
      // SF-0212-07: a still visualizer keeps one frame with sound in it. Play starts on silence, so a frame
      // taken then was blank and stayed blank for the whole song (2026-11-12 reduced-motion review); until
      // real levels arrive it looks again a few times a second, then holds that frame as before.
      const heard = !features.silent && features.levels.some((level) => level > SILENT_LEVEL);
      if (reduceMotion && heard) {
        drewReducedFrame = true;
        node.dataset.frozen = 'true';
      } else if (reduceMotion && reducedRetries < MAX_STILL_RETRIES) {
        reducedRetries += 1;
        retry = window.setTimeout(() => { retry = 0; wake(); }, STILL_RETRY_MS);
      }
      if (active && !reduceMotion) frame = window.requestAnimationFrame(draw);
    };
    const wake = () => {
      if (!document.hidden && visible && !frame) draw(performance.now());
    };
    const intersection = typeof IntersectionObserver === 'undefined' ? null : new IntersectionObserver(([entry]) => {
      visible = entry?.isIntersecting ?? false;
      if (!visible) {
        window.cancelAnimationFrame(frame);
        forget();
        frame = 0;
      } else wake();
    });
    intersection?.observe(node);
    document.addEventListener('visibilitychange', wake);
    window.addEventListener('resize', wake);
    // An inactive or reduced-motion canvas still needs to redraw when its
    // actual size changes, without keeping a frame loop alive for no reason.
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(wake);
    observer?.observe(node);
    draw();
    return () => {
      document.removeEventListener('visibilitychange', wake);
      window.removeEventListener('resize', wake);
      observer?.disconnect();
      intersection?.disconnect();
      window.cancelAnimationFrame(frame);
      window.clearTimeout(retry);
      forget();
    };
  }, [player, active, stage, reduceMotion, theme, paletteRevision, spectrumShape]);
  return <canvas ref={canvas} className={`music-visualizer ${stage ? 'large' : ''} ${intensity === 'focused' ? 'focused' : ''}`} data-active={active ? 'on' : 'off'} role="img" aria-label={active ? `${SPECTRUM_MODES.find((mode) => mode.id === spectrumShape)?.label ?? 'Frequency'} - actual mixed-audio frequency levels` : 'Audio frequency visualizer paused'} />;
}

const CLOUD_MADE_WORDS = 'Made ahead by SelectaDJ from both songs in your cloud library, and ready to play as one finished piece.';
export const CLOUD_MAKING_WORDS = 'SelectaDJ is making it from both songs in your cloud library. If it is not ready in time, it is worked out in your browser.';

/** What's coming, what was asked for, and what will really play, kept apart. Whether it exists as
 * audio yet comes from the render, not from the plan. */
function TransitionTruth({ seam, ready, names, live = false, pair }: { seam: ViewProps['mix'][number]['seam']; ready: boolean; names: Record<string, string>; live?: boolean; pair?: string }) {
  const facts = seamFacts(seam, names);
  const state = seam?.state;
  const rendered = state?.status === 'ready';
  const scheduled = useContext(PlayedTransitions)[pair ?? ''];
  // cloud.studio_seams: a transition the cloud studio made, or is making, for these two songs
  const prepared = useContext(CloudPreparedTransitions)[pair ?? ''];
  const stems = useContext(StemSurfacesContext);
  // a browser mix renders nothing ahead: it says what this device has scheduled, or what it will pick
  if (live && state?.status === 'none') {
    return (
      <div className="transition-truth">
        {scheduled ? (
          <>
            <p><Status kind={scheduled.fellBack ? 'warning' : 'ready'}>Scheduled here: {scheduled.label}</Status><TermHint term="transition" /></p>
            {scheduled.detail && <p className="hint">{scheduled.detail}</p>}
          </>
        ) : prepared ? (
          <>
            <p><Status kind={prepared === 'ready' ? 'ready' : 'working'}>{prepared === 'ready' ? 'Made in your cloud library' : 'Being made in your cloud library'}</Status><TermHint term="transition" /></p>
            <p className="hint">{prepared === 'ready' ? CLOUD_MADE_WORDS : CLOUD_MAKING_WORDS}</p>
          </>
        ) : (
          <>
            <p><Status kind="planned">{state.label ?? 'Worked out as it plays'}</Status><TermHint term="transition" /></p>
            {state.why && <p className="hint">{state.why}</p>}
          </>
        )}
        {/* a transition the cloud library makes splits its own stems there: this device's are beside the point */}
        {pair && !prepared && stems?.readiness(pair)}
        {stems?.listenNotice}
      </div>
    );
  }
  return (
    <div className="transition-truth">
      <p><Status kind={facts.kind}>{facts.words}</Status><TermHint term="transition" /></p>
      {rendered && facts.asked && state?.label && facts.asked !== state.label && <p className="hint">You asked for {facts.asked}. What will play is {state.label}.</p>}
      {!rendered && state?.status !== 'failed' && <p className="hint">Planned: {facts.asked ?? 'SelectaDJ’s choice'}. It hasn’t been made yet, so what plays can still change.<TermHint term="planned" /></p>}
      {!ready && !rendered && <p className="hint">If it isn’t ready in time, this song plays on and the next one fades in, so the music doesn’t stop.</p>}
      {state?.status === 'failed' && <p className="hint">If it can’t be made, SelectaDJ falls back to its own pick. You can choose another in Edit.</p>}
    </div>
  );
}

export function Now(props: ViewProps) {
  const { mix, mixName, now, player, setView, refreshMix, setMixData, notify, stage, stageFallback, toggleStage, status, openRequests, request, analysisAvailable, visualizerAvailable, waveformOf, gridOf: cloudGridOf, noticeAction, listenQueue } = props;
  // ADR-0462: the song detail read and the rating/swap writes go through the injected request.
  const { get, post } = useApi(request);
  const requests = useContext(RequestsContext);
  const item = mix[now.position];
  const next = mix[now.position + 1];
  // UF-0374-04: after the switch point the transition into the current song is still playing
  const tail = now.inSeam && !!now.seamTail;
  const entering = tail ? item : next;
  const leaving = tail ? mix[now.position - 1] : item;
  const [detail, setDetail] = useState<SongDetail | null>(null);
  const [detailFailed, setDetailFailed] = useState(false);
  const [detailAttempt, setDetailAttempt] = useState(0);
  const [rated, setRated] = useState('');
  const [slowLoad, setSlowLoad] = useState(false);
  useEffect(() => {
    if (now.phase !== 'loading') { setSlowLoad(false); return; }
    const timer = window.setTimeout(() => setSlowLoad(true), 150);
    return () => window.clearTimeout(timer);
  }, [now.phase]);
  const [problem, setProblem] = useState('');
  const swapInFlight = useRef(false);
  const [swapBusy, setSwapBusy] = useState(false);
  const rateInFlight = useRef(false);
  const latestSeamForRating = useRef(now.lastSeamKey);
  latestSeamForRating.current = now.lastSeamKey;
  const [rateBusy, setRateBusy] = useState(false);
  const [changed, setChanged] = useState<{ from: string; to: string; id: number } | null>(null);
  const [view, setViewChoice] = useState<ListenView>(savedView);
  // Kept here because Stage takes the controls away. Returning should restore the listener's
  // chosen level of detail without making expert controls compete with Play and Up Next.
  const [djControlsOpen, setDjControlsOpen] = useState(false);
  // GP-0249-06: steering lives in DJ controls, so Up Next offers a way straight to it while they're closed
  const steeringHeading = useRef<HTMLHeadingElement>(null);
  const [steerFocus, setSteerFocus] = useState(false);
  useEffect(() => {
    if (!steerFocus || !djControlsOpen) return;
    steeringHeading.current?.focus({ preventScroll: false });
    setSteerFocus(false);
  }, [steerFocus, djControlsOpen]);
  const page = useRef<HTMLElement>(null);
  const stageWasOpen = useRef(stage);
  // which launcher opened the Stage: the hero's icon or the display options' "Fullscreen lyrics"
  const launchedFrom = useRef<'hero' | 'view'>('hero');
  const launchStage = (from: 'hero' | 'view') => () => { launchedFrom.current = from; toggleStage(); };
  // Stage removes the launching button while fullscreen. Put focus on a
  // stable landmark while entering, then restore the recreated launcher on
  // exit so a keyboard listener doesn't restart at the top of the page:
  // the one that was pressed, else whichever launcher is showing.
  useEffect(() => {
    if (stage) {
      page.current?.focus({ preventScroll: true });
    } else if (stageWasOpen.current) {
      const launchers = [...(page.current?.querySelectorAll<HTMLButtonElement>('[data-stage-launcher]') ?? [])]
        .filter((launcher) => launcher.offsetParent !== null);
      const pressed = launchers.find((launcher) => launcher.dataset.stageLauncher === launchedFrom.current);
      (pressed ?? launchers[0] ?? page.current)?.focus({ preventScroll: true });
    }
    stageWasOpen.current = stage;
  }, [stage]);
  const choose = (change: Partial<ListenView>) => {
    const chosen = { ...view, ...change };
    setViewChoice(chosen);
    try {
      window.localStorage.setItem(VIEW_KEY, JSON.stringify(chosen));
    } catch {
      // it just won't be remembered next time
    }
  };

  const cloudPreparedMap = useContext(CloudPreparedTransitions);
  const nextPrepared = item && next ? cloudPreparedMap[playedKey(item.song_id, next.song_id)] : undefined;
  void nextPrepared;
  useEffect(() => {
    // endpoint. Don't request `/songs/{id}` there: the adapter correctly refuses that route, and
    // treating this expected capability gap as a load error produces a permanent warning on Listen.
    if (!item || analysisAvailable === false) {
      setDetail(null);
      setDetailFailed(false);
      if (!item || !waveformOf) return;
      // no analysis here: the strip is the song's own waveform, with no sections claimed, and
      // (cloud.listen_grid) the beat grid the cloud studio measured, when it measured one
      let live = true;
      let peaks: number[] | null = null;
      let grid: SongGrid | null = null;
      const show = () => {
        if (!live || !peaks) return;
        setDetail({
          id: item.song_id, artist: item.artist, title: item.title, duration: item.duration, bpm: grid?.bpm ?? 0, key: '', peaks, sections: grid?.sections ?? [], lines: [],
          ...(grid ? { bar_times: grid.bar_times, beat_times: grid.beat_times, beats_per_bar: grid.beats_per_bar } : {}),
        });
      };
      void waveformOf(item.song_id).then((found) => { peaks = found; show(); }).catch(() => undefined); // no peaks: the song shows without a waveform
      void cloudGridOf?.(item.song_id).then((found) => { grid = found; show(); }).catch(() => undefined); // no grid: the waveform shows without beat marks
      return () => { live = false; };
    }
    let live = true;
    setDetail(null);
    setDetailFailed(false);
    get<SongDetail>(`/songs/${item.song_id}`).then((data) => live && setDetail(data)).catch(() => { if (live) setDetailFailed(true); });
    return () => {
      live = false;
    };
  }, [item?.song_id, detailAttempt, analysisAvailable, waveformOf, cloudGridOf]);

  useEffect(() => setRated(''), [now.lastSeamKey]);

  const rate = async (rating: string) => {
    if (!now.lastSeamKey || rateInFlight.current) return;
    const forKey = now.lastSeamKey;
    rateInFlight.current = true;
    setRateBusy(true);
    try {
      await post(`/seams/${forKey}/rate`, { rating });
      refreshMix();
      // The listener may have moved through another transition while the
      // rating was saving. Never apply this old result to the new pair.
      // the first-listen recap names a blend the member liked (firstListen.ts)
      noteBlendRated(forKey, rating);
      if (latestSeamForRating.current === forKey) {
        setRated(rating);
        notify(rating === 'good' ? 'Noted. More like that.' : 'Noted. Less like that.');
      }
    } finally {
      rateInFlight.current = false;
      setRateBusy(false);
    }
  };

  // The place it means is the one on screen when pressed, whatever has played by the time it answers,
  // and if the mix has moved on since, it stops rather than swapping a different song.
  const swap = async (direction: number) => {
    // These are three separate buttons for one planned song. A slow reply from
    // Bigger must not race a Calmer press into an unknown final mix order.
    if (swapInFlight.current) return;
    swapInFlight.current = true;
    setSwapBusy(true);
    setProblem('');
    const place = now.position + 1;
    const before = mix[place]?.title;
    try {
      const data = await post<MixData>(`/mix/${place}/swap?direction=${direction}`, undefined, { 'x-mix-order': orderOf(mix) });
      setMixData(data);
      const after = data.mix[place];
      const swapped = !!(after && before && after.title !== before);
      setChanged(swapped ? { from: before, to: after.title, id: after.song_id } : null);
      // S4-0098-07: the server taking the request is not the same as a different song being chosen.
      notify(swapped ? `Next up: ${after?.title}.` : `Nothing else fits there, so ${before ?? 'the next song'} stays next.`, true);
    } catch (error) {
      if (error instanceof ApiError && error.code === 'mix_changed') refreshMix();
      setProblem(errorText(error));
    } finally {
      swapInFlight.current = false;
      setSwapBusy(false);
    }
  };

  const seam = next?.seam?.state;
  // SF-0213-05: a shared phrase is shown only for a finished word move that didn't fall back, so a
  // planned or substituted transition never claims wordplay it doesn't have.
  const provenPhrase = next?.seam && seam?.status === 'ready' && !seam.fell_back && seamFamily(seam.style) === 'words'
    ? next.seam.settings.phrase || undefined
    : undefined;
  const idle = now.phase === 'idle';
  const resumable = idle && now.songTime > 1;
  const names = status.moves ?? {};
  const activeMoveLabel = !tail && seam?.status === 'ready'
    ? (seam.label && !seam.label.includes('_') ? seam.label : (seam.style ? cleanMoveName(seam.style, names) : undefined))
    : undefined;
  // Keep the screen awake while Stage Mode is actively playing, and gently dim floating Stage
  // controls + cursor after 4s of inactivity so TV/projector views stay uncluttered.
  const stageWake = useRef<WakeLockHold | null>(null);
  useEffect(() => {
    stageWake.current = followPlaying(stageWake.current, stage && now.phase === 'playing');
  }, [stage, now.phase]);
  useEffect(() => () => { stageWake.current?.release(); stageWake.current = null; }, []);
  const [stageIdle, setStageIdle] = useState(false);
  useEffect(() => {
    if (!stage) { setStageIdle(false); return; }
    let timer = 0;
    const arm = () => {
      setStageIdle(false);
      window.clearTimeout(timer);
      timer = window.setTimeout(() => setStageIdle(true), 4000);
    };
    arm();
    window.addEventListener('pointermove', arm, { passive: true });
    window.addEventListener('touchstart', arm, { passive: true });
    window.addEventListener('keydown', arm);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener('pointermove', arm);
      window.removeEventListener('touchstart', arm);
      window.removeEventListener('keydown', arm);
      setStageIdle(false);
    };
  }, [stage]);
  const eyebrow =
    now.phase === 'loading'
      ? 'Loading'
      : now.inSeam
        ? `${SEAM_LABEL}, mixing into ${entering?.title ?? 'the next song'}`
        : now.phase === 'paused'
          ? `Paused · ${mixName}`
          : mixName;
  // a song the catalogue has no length for takes the one the engine decoded (T-20261125-8ab8)
  const known = detail && detail.id === item?.song_id ? detail : null;
  const shown = useMemo(() => (known && !(known.duration > 0) && now.duration > 0 ? { ...known, duration: now.duration } : known), [known, now.duration]);
  useEffect(() => { setBeatGrid(gridOf(shown)); return () => setBeatGrid(null); }, [shown]);
  const waiting = waitingRequestCount(requests?.requests);

  const showChanged = changed && changed.id === next?.song_id ? changed : null;
  const on = useFlags();
  const keys = on('app.shortcuts');
  const hasLyrics = analysisAvailable !== false && on('listen.lyrics');
  const lyricFocus = view.lyrics && hasLyrics;
  const spectrum = visualizerAvailable !== false && view.spectrum && on('listen.visualizers');
  const timing = analysisAvailable !== false && view.timing && on('listen.beat_countdown');
  const editing = on('editor');
  // the display choices there are, so the row of them closes up around any that aren't
  const toggles = [hasLyrics && 'lyrics', visualizerAvailable !== false && on('listen.visualizers') && 'spectrum', analysisAvailable !== false && on('listen.beat_countdown') && 'timing'].filter(Boolean);
  const display = toggles.length > 0 || (visualizerAvailable !== false && on('listen.visualizers')) || on('listen.stage');
  const thumbs = on('ratings') && !!now.lastSeamKey && !rated;
  const steering = !!next && on('listen.steering');
  const why = !!next && on('listen.why_transition');
  // T-20261126-7a23: for a device's first blends the reason sits open under Up Next, then folds
  // away into DJ controls as before (listen.why_first_blends)
  const blendsHeard = useBlendsHeard();
  const whyOpen = why && on('listen.why_first_blends') && blendsHeard < FIRST_BLENDS_OPEN;
  // T-20261129-0765 (mixes.first_peak): someone who has heard no blend yet is offered their first as
  // soon as it is ready, on the same button, which only ever jumps when pressed
  const firstBlend = on('mixes.first_peak') && blendsHeard === 0 && now.seamAt !== null && now.songTime < now.seamAt;
  const controls = on('requests') || display || thumbs || steering || (why && !whyOpen);
  const controlsHint = `${listed([
    steering && 'Shape what comes next',
    on('ratings') && 'rate transitions',
    on('requests') && 'request a song',
    display && 'change the listening display',
  ]).replace(/^./, (first) => first.toUpperCase())}.`;
  const withKey = (text: string, button: ReactElement<{ 'aria-describedby'?: string }>) => (keys ? <Tooltip text={text}>{button}</Tooltip> : button);
  const showVisualizer = visualizerAvailable !== false && on('listen.visualizers') && view.intensity !== 'quiet' && (stage || (spectrum && !lyricFocus));
  const currentSpectrumMode = SPECTRUM_MODES.find((mode) => mode.id === view.spectrumShape) ?? SPECTRUM_MODES[0];
  const cycleSpectrumShape = () => {
    const index = SPECTRUM_MODES.findIndex((mode) => mode.id === view.spectrumShape);
    const nextMode = SPECTRUM_MODES[(index + 1) % SPECTRUM_MODES.length];
    if (nextMode) choose({ spectrumShape: nextMode.id });
  };
  const [arcOpen, setArcOpen] = useState(false);
  const heroVisualizer = !stage && showVisualizer ? (
    <MusicVisualizer player={player} active={now.phase === 'playing'} stage={false} intensity={view.intensity} spectrumShape={view.spectrumShape} detail={shown} />
  ) : undefined;
  const heroActions = !stage && (mix.length > 1 || showVisualizer || on('listen.stage')) ? (
    <>
      {mix.length > 1 && (
        <button
          type="button"
          className="icon-button listen-hero-tool"
          aria-label="View mix arc and upcoming transitions"
          aria-pressed={arcOpen}
          title="Mix arc"
          onClick={() => setArcOpen((was) => !was)}
        >
          <Icon name="mixes" size="toolbar" />
        </button>
      )}
      {showVisualizer && (
        <button
          type="button"
          className="icon-button listen-hero-tool"
          aria-label={`Visualizer: ${currentSpectrumMode.label}. Switch style`}
          title={`Visualizer: ${currentSpectrumMode.label} (click to switch)`}
          onClick={cycleSpectrumShape}
        >
          <Icon name="thread" size="toolbar" />
        </button>
      )}
      {on('listen.stage') && withKey('Fullscreen stage (F)', (
        <button
          type="button"
          className="icon-button listen-hero-tool"
          data-stage-launcher="hero"
          aria-label="Open fullscreen stage"
          title={keys ? undefined : 'Fullscreen stage'}
          onClick={launchStage('hero')}
        >
          <Icon name="expand" size="toolbar" />
        </button>
      ))}
    </>
  ) : undefined;
  return (
    <main ref={page} tabIndex={-1} className={`page now ${now.inSeam ? 'in-seam' : ''} ${stage ? 'stage' : ''} ${stage && stageIdle ? 'stage-idle' : ''} ${lyricFocus && !stage ? 'lyric-focus' : ''}`} data-playing={now.phase === 'playing' ? 'on' : undefined} id="main">
      <div className="listen-layout">
        <div className="listen-main">
          <ListenHero
            item={item}
            mix={mix}
            currentIndex={now.position}
            arcOpen={arcOpen}
            onCloseArc={() => setArcOpen(false)}
            onJumpToSong={(idx) => void player.playFrom(idx)}
            stage={stage}
            visualizer={heroVisualizer}
            visualizerActions={heroActions}
          >
            <p className="eyebrow">{eyebrow}{now.phase === 'playing' && !stage && <PlayingBars />}</p>
            <TrackTitle title={songTitle(item)} songId={item?.song_id} stage={stage} />
            {item && <RequestTag item={item} />}
            <p className="artist" dir="auto">{songArtist(item)}</p>
          </ListenHero>

          {!stage && (
            <>
              {/* SF-0209-02: Previous, Play/Pause and Next are one named group; Play/Pause is its one primary */}
              <div className="transport" role="group" aria-label="Song controls">
                {withKey('Previous song (P)', <button aria-label="Previous song" title={keys ? undefined : 'Previous song'} disabled={idle} data-nudge="back" onClick={() => void player.previous()}><Icon name="previous" /></button>)}
                <button
                  className="primary big"
                  aria-busy={now.phase === 'loading' || undefined}
                  data-working={(now.phase === 'loading' && slowLoad) || undefined}
                  onClick={() => void player.togglePause()}
                >
                  <PlayMorph playing={now.phase === 'playing'} />
                  {resumable ? `Resume from ${transportClock(now.songTime)}` : playLabel(now.phase)}
                  <BeatSpot kind="ring" />
                </button>
                {withKey('Go straight to the next song (Shift+N)', <button aria-label="Next song" title={keys ? undefined : 'Next song'} aria-keyshortcuts={keys ? 'Shift+N' : undefined} disabled={idle || !next} data-nudge="forward" onClick={() => void player.next()}><Icon name="next" /></button>)}
              </div>
              <div className="transport-more">
                {withKey('Shortcut: N', (
                  <button aria-keyshortcuts={keys ? 'N' : undefined} onClick={() => void player.skip()} disabled={idle || !next}>
                    {firstBlend ? 'Jump to your first blend' : 'Jump to the transition'}
                  </button>
                ))}
                <VolumeControl player={player} now={now} />
              </div>
              {now.notice && <p className="notice" role="status">{now.notice}</p>}
              {noticeAction}
              <FirstHandoff now={now} mix={mix} />
              <FirstListenRecap now={now} mix={mix} player={player} setView={setView} />
              {/* listen.mix_recap: the set's numbers once the music stops; nothing drawn until a blend was heard */}
              {now.phase === 'idle' && <MixRecapCard kind="set" mix={mix} heard={blendsThisVisit()} />}
            </>
          )}

          {shown && !stage && <Strip detail={shown} time={now.songTime} seamAt={now.seamAt} seekBlocked={now.inSeam} onSeek={(seconds) => void player.seek(seconds)} />}
          {!shown && item && (analysisAvailable !== false || !!waveformOf) && !detailFailed && !stage && <StripPlaceholder />}
          {stage && showVisualizer && <MusicVisualizer player={player} active={now.phase === 'playing'} stage intensity={view.intensity} spectrumShape={view.spectrumShape} detail={shown} />}
          {detailFailed && !shown && <Problem retry={() => setDetailAttempt((attempt) => attempt + 1)}>{hasLyrics ? 'Couldn’t load lyrics and song details.' : 'Couldn’t load this song’s details.'} Playback controls are still available.</Problem>}
          {hasLyrics && (shown ? <Lyrics detail={shown} time={now.songTime} focus={lyricFocus && !stage} canBrowse /> : item && !detailFailed && <Skeleton variant="listen" lines={2} label="Loading this song" retry={() => setDetailAttempt((attempt) => attempt + 1)} />)}
        </div>

        <aside className="listen-side" aria-label="Coming up">
          {/* lucy.page_hooks: what is playing, for Lucy and her Ask Lucy buttons */}
          {!stage && item && <LucyPageHooks context={{ surface: 'listen', label: `Listening: ${item.title}`, playingSongId: item.song_id, playingIndex: now.position, nextSongTitle: next?.title }} />}
          {/* a browser mix has no beat grid here, so it counts the scheduled hand-off in minutes and seconds */}
          {shown && on('listen.beat_countdown') && (stage || (timing && !lyricFocus) || analysisAvailable === false) && (
            <TransitionCountdown
              detail={shown}
              time={now.songTime}
              seamAt={now.seamAt}
              nextTitle={entering?.title}
              currentTitle={leaving?.title}
              ready={now.nextReady}
              inSeam={now.inSeam}
              switchAt={tail ? undefined : seam?.switch_at ?? now.blend?.window}
              phrase={on('listen.handoff_phrase') && !tail ? provenPhrase : undefined}
              moveLabel={activeMoveLabel}
            />
          )}
          <LiveBlend now={now} leaving={leaving} entering={entering} detail={shown}
            peaksOf={analysisAvailable === false ? waveformOf : (id) => get<SongDetail>(`/songs/${id}`).then((data) => data.peaks)} />

          {!stage && (next ? (
            <section className="next-up" data-blend-near={nearSeam(now) || undefined}>
              <p className="eyebrow">Up Next</p>
              {editing ? (
                <button className="next-song" onClick={() => setView('Edit')}>
                  <CoverArt seed={next.song_id} songId={next.song_id} />
                  <b>{next.title}</b>
                  <span>{next.artist}</span>
                  <RequestTag item={next} />
                  <small className="next-edit-hint">Edit upcoming song and transition</small>
                </button>
              ) : (
                <div className="next-song">
                  <CoverArt seed={next.song_id} songId={next.song_id} />
                  <b>{next.title}</b>
                  <span>{next.artist}</span>
                  <RequestTag item={next} />
                </div>
              )}
              <TransitionTruth seam={next.seam} ready={now.nextReady} names={names} live={analysisAvailable === false} pair={item ? playedKey(item.song_id, next.song_id) : undefined} />
              {whyOpen && <WhyThisTransition key={next.song_id} from={item} into={next} names={names} firstBlends />}
              {steering && controls && !djControlsOpen && (
                <button type="button" className="quiet next-steer-open" aria-describedby="next-steer-open-hint"
                  onClick={() => { setDjControlsOpen(true); setSteerFocus(true); }}>
                  Change the next song
                </button>
              )}
              {steering && controls && !djControlsOpen && <span id="next-steer-open-hint" className="visually-hidden">Opens DJ controls at Bigger, Calmer and Something else</span>}
            </section>
          ) : (
            <section className="next-up">
              <p className="eyebrow">Next</p>
              <p className="soft">This is the last song in the mix.</p>
              {editing && <button onClick={() => setView('Edit')}>Add more songs</button>}
            </section>
          ))}
          {!stage && listenQueue}

          {!stage && controls && (
            <details className="dj-controls view-options" open={djControlsOpen} onToggle={(event) => setDjControlsOpen(event.currentTarget.open)}>
              <summary>DJ controls</summary>
              <p className="hint">{controlsHint}</p>
              {on('requests') && (
                <div className="listen-request-action">
                  {withKey('Shortcut: R', (
                    <button onClick={() => openRequests?.()}>
                      Request a song{waiting ? ` (${waiting} waiting)` : ''}
                    </button>
                  ))}
                </div>
              )}
              {display && (
              <fieldset className="listen-view" aria-label="What to show">
                <legend>Display options</legend>
                {toggles.length > 0 && (
                  <div className="listen-display-toggles" role="group" aria-label="Visible listening panels" data-count={toggles.length}>
                    {hasLyrics && <button type="button" aria-pressed={view.lyrics} onClick={() => choose({ lyrics: !view.lyrics })}>Lyrics focus</button>}
                    {on('listen.visualizers') && <button type="button" aria-pressed={view.spectrum} onClick={() => choose({ spectrum: !view.spectrum })}>Spectrum</button>}
                    {on('listen.beat_countdown') && <button type="button" aria-pressed={view.timing} onClick={() => choose({ timing: !view.timing })}>Beat countdown</button>}
                  </div>
                )}
                {lyricFocus && toggles.length > 1 && (
                  <p className="hint listen-display-note" role="status">
                    Lyrics focus temporarily hides the {listed([on('listen.visualizers') && 'spectrum', on('listen.beat_countdown') && 'countdown'])}. Your choices are remembered.
                  </p>
                )}
                {on('listen.visualizers') && (
                <>
                <div className="listen-spectrum-settings">
                  <label className="spectrum-choice">
                    <span>Audio visualizer style</span>
                    <select aria-label="Audio visualizer style" value={view.spectrumShape}
                      onChange={(event) => choose({ spectrumShape: event.target.value as SpectrumShape })}>
                      {SPECTRUM_MODES.map((mode) => <option key={mode.id} value={mode.id}>{mode.label}</option>)}
                    </select>
                    <small className="hint">{SPECTRUM_MODES.find((mode) => mode.id === view.spectrumShape)?.description}</small>
                  </label>
                  <div className="listen-intensity" role="group" aria-label="Visual intensity">
                    <span className="listen-setting-label">Visual intensity</span>
                    <div className="listen-intensity-choices">
                      {(['quiet', 'standard', 'focused'] as const).map((intensity) => (
                        <button key={intensity} type="button" aria-label={`${intensity[0].toUpperCase()}${intensity.slice(1)} visuals`}
                          aria-pressed={view.intensity === intensity} onClick={() => choose({ intensity })}>
                          {intensity === 'quiet' ? 'Quiet' : intensity === 'focused' ? 'Focused' : 'Standard'}
                        </button>
                      ))}
                    </div>
                  </div>
                </div>
                <details className="listen-visualizer-help">
                  <summary>About the visualizer</summary>
                  <p className="hint">The visualizer follows the live mixed-audio analyser and this song’s analysed beats and sections, never a simulated beat. Each style reacts to something different: kicks, hi-hats, the bar, the stereo width or the waveform. Quiet visuals hide it without affecting playback.</p>
                </details>
                </>
                )}
                {on('listen.stage') && (
                  <div className="listen-view-footer">
                    {withKey('Shortcut: F', <button type="button" className="quiet" data-stage-launcher="view" onClick={launchStage('view')}>Fullscreen lyrics</button>)}
                  </div>
                )}
              </fieldset>
              )}
              {thumbs && (
                <div className="thumbs feel-pop" role="group" aria-label="Rate that transition">
                  <span>How was that transition?</span>
                  <Action waiting={rateBusy} run={() => { tick(); return rate('good'); }}>Good</Action>
                  <Action waiting={rateBusy} run={() => { tick(); return rate('bad'); }}>Bad</Action>
                </div>
              )}
              {steering && (
                <section className="listen-next-steering" aria-labelledby="listen-next-steering-title">
                  <h2 id="listen-next-steering-title" ref={steeringHeading} tabIndex={-1}>Change the next song</h2>
                  <div className="chips steer" role="group" aria-label="Change what plays next">
                    <Action waiting={swapBusy} run={() => swap(1)} working="Finding one…">Bigger</Action>
                    <Action waiting={swapBusy} run={() => swap(-1)} working="Finding one…">Calmer</Action>
                    <Action waiting={swapBusy} run={() => swap(0)} working="Finding one…">Something else</Action>
                  </div>
                  <p className="hint steer-note">Bigger and Calmer swap the next song for one with more or less measured energy<TermHint term="measured-energy" />. Something else picks a different one that fits.<TermHint term="steering" /></p>
                  {showChanged && <p className="notice" role="status">Changed from {showChanged.from} to {showChanged.to}. You can undo this.</p>}
                  {problem && <p className="warn" role="alert">{problem} Nothing has changed, so the plan above still stands.</p>}
                </section>
              )}
              {why && !whyOpen && next && <WhyThisTransition from={item} into={next} names={names} />}
            </details>
          )}
        </aside>
      </div>

      {stage && (
        <div className="stage-controls">
          {stageFallback && <p className="hint stage-notice" role="status">Your browser didn’t allow fullscreen, so this fills the page instead. Press Escape to go back.</p>}
          <button onClick={() => void player.togglePause()} disabled={now.phase === 'loading'}>{playLabel(now.phase)}</button>
          <button className="exit-stage" onClick={toggleStage}>Exit fullscreen</button>
        </div>
      )}
    </main>
  );
}
