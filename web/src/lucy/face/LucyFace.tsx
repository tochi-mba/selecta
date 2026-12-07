import { createElement, useEffect, useRef, useState } from 'react';
import { registerBeatTarget } from '../../feel/beatBus';
import { usePrefs } from '../../state/prefs';
import { useReducedMotion } from '../../ui/useReducedMotion';
import { useFeelPart } from '../../views/feelBits';
import { AvatarDriver, isAvatarUpgraded, type AvatarElement } from './driver';
import { faceColor, MOOD_TEXT, trickAnnouncement, trickAt, type Mood } from './moods';
import './lucyFace.css';

export type FaceSize = 'pill' | 'compact' | 'card' | 'peek' | 'stage';

const PX_BY_SIZE: Record<FaceSize, number> = {
  pill: 24,
  compact: 36,
  card: 48,
  peek: 96,
  stage: 176,
};

let avatarLoaded: Promise<unknown> | null = null;
function defaultLoadAvatar(): Promise<unknown> {
  if (!avatarLoaded) avatarLoaded = import('agent-robot-avatar');
  return avatarLoaded;
}

/** Static inline drawing shown when Lucy is asleep, off-screen, hidden, or in Still motion.
 * Schedules zero animation frames and avoids loading the custom element bundle until needed. */
function AsleepDrawing({ mood }: { mood: Mood }) {
  const warn = mood === 'needs_you' || mood === 'failed' || mood === 'blocked' || mood === 'disconnected';
  return (
    <svg className="lucy-face-svg" viewBox="0 0 104 104" aria-hidden="true" focusable="false">
      <circle className="lucy-face-antenna" cx="52" cy="10" r="4" />
      <rect className="lucy-face-head" x="8" y="16" width="88" height="82" rx="30" />
      {warn ? (
        <path className="lucy-face-eyes" d="M34 52v10M70 52v10M34 69h0.5M70 69h0.5" />
      ) : mood === 'asleep' ? (
        <path className="lucy-face-eyes" d="M32 58q6 6 12 0M60 58q6 6 12 0" />
      ) : (
        <path className="lucy-face-eyes" d="M34 56h8M62 56h8" />
      )}
    </svg>
  );
}

/** Expressive Lucy character face used from the 28px header pill up to the 200px DJ Booth stage. */
export function LucyFace({
  mood = 'asleep',
  size = 'compact',
  awake,
  beatHalo = false,
  interactive = false,
  label,
  className,
  onPress,
  load = defaultLoadAvatar,
}: {
  mood?: Mood;
  size?: FaceSize;
  /** Keep the custom element mounted when visible; defaults to true whenever mood !== 'asleep'. */
  awake?: boolean;
  /** Couple the subtle halo ring to real measured audio via beatBus when awake and playing. */
  beatHalo?: boolean;
  /** When true, renders as a button that wakes Lucy and plays pat tricks on subsequent taps. */
  interactive?: boolean;
  label?: string;
  className?: string;
  onPress?: () => void;
  /** Seam for tests to stub loading `agent-robot-avatar`. */
  load?: () => Promise<unknown>;
}) {
  const reduced = useReducedMotion();
  const { motion } = usePrefs();
  const musicFeel = useFeelPart('music');
  const still = reduced || motion === 'still';

  const [woken, setWoken] = useState(false);
  const [ready, setReady] = useState(false);
  const [inView, setInView] = useState(true);
  const [hidden, setHidden] = useState(
    () => typeof document !== 'undefined' && document.visibilityState === 'hidden',
  );
  const [pats, setPats] = useState(0);
  const [said, setSaid] = useState('');

  const rootRef = useRef<HTMLDivElement>(null);
  const haloRef = useRef<HTMLSpanElement>(null);
  const avatarRef = useRef<HTMLElement | null>(null);
  const driverRef = useRef<AvatarDriver | null>(null);

  const shouldWake = (awake ?? mood !== 'asleep') || woken;
  const live = shouldWake && !still && inView && !hidden && ready;

  // Lazy-load the web component the first time this face actually needs to wake.
  useEffect(() => {
    if (!shouldWake || still || ready) return;
    let active = true;
    void load().then(() => {
      if (active) setReady(true);
    }).catch(() => { /* a face that will not load stays the still one */ });
    return () => { active = false; };
  }, [shouldWake, still, ready, load]);

  // Pause automatically when hidden or scrolled off-screen so zero frames run unwatched.
  useEffect(() => {
    const onVisibility = () => setHidden(document.visibilityState === 'hidden');
    document.addEventListener('visibilitychange', onVisibility);
    if (typeof IntersectionObserver === 'undefined' || !rootRef.current) {
      return () => document.removeEventListener('visibilitychange', onVisibility);
    }
    const observer = new IntersectionObserver(([entry]) => {
      setInView(entry?.isIntersecting ?? true);
    });
    observer.observe(rootRef.current);
    return () => {
      document.removeEventListener('visibilitychange', onVisibility);
      observer.disconnect();
    };
  }, []);

  // Couple halo ring to real audio energy via beatBus when awake and music feel is active.
  useEffect(() => {
    if (!beatHalo || !musicFeel || still || !shouldWake || !haloRef.current) return undefined;
    return registerBeatTarget(haloRef.current, 'ring');
  }, [beatHalo, musicFeel, still, shouldWake]);

  // Drive the upgraded custom element whenever mood changes.
  useEffect(() => {
    if (!live) {
      driverRef.current?.destroy();
      driverRef.current = null;
      return;
    }
    const el = avatarRef.current;
    if (!isAvatarUpgraded(el)) return;
    if (!driverRef.current) driverRef.current = new AvatarDriver(el as AvatarElement);
    driverRef.current.set(mood === 'asleep' ? 'idle' : mood);
  }, [live, mood]);

  useEffect(() => () => {
    driverRef.current?.destroy();
    driverRef.current = null;
  }, []);

  const pat = () => {
    onPress?.();
    if (!shouldWake) {
      setWoken(true);
      setSaid(trickAnnouncement(null));
      return;
    }
    const trick = trickAt(pats);
    setPats((n) => n + 1);
    setSaid(trickAnnouncement(trick));
    driverRef.current?.trick(trick);
  };

  const px = PX_BY_SIZE[size];
  const tone =
    mood === 'needs_you' || mood === 'failed' || mood === 'blocked' || mood === 'disconnected'
      ? 'warn'
      : mood === 'done'
        ? 'ready'
        : shouldWake
          ? 'awake'
          : 'rest';

  const faceBody = (
    <>
      <span ref={haloRef} className="lucy-face-halo" data-beat={beatHalo ? 'ring' : undefined} aria-hidden="true" />
      {live ? (
        createElement('agent-robot-avatar', {
          ref: avatarRef,
          className: 'lucy-face-avatar',
          size: String(px),
          color: faceColor(),
          'auto-sleep': '0',
          motion: still ? 'off' : 'auto',
          'aria-hidden': 'true',
        })
      ) : (
        <AsleepDrawing mood={shouldWake ? mood : 'asleep'} />
      )}
    </>
  );

  const classes = `lucy-face lucy-face-${size}${className ? ` ${className}` : ''}`;
  const ariaName = label ?? MOOD_TEXT[shouldWake ? mood : 'asleep'];

  return (
    <div ref={rootRef} className={classes} data-mood={mood} data-tone={tone} data-awake={shouldWake ? 'true' : 'false'}>
      {interactive ? (
        <button type="button" className="lucy-face-frame lucy-face-trigger" aria-label={ariaName} title={ariaName} onClick={pat}>
          {faceBody}
        </button>
      ) : (
        <span className="lucy-face-frame" aria-hidden="true">
          {faceBody}
        </span>
      )}
      {interactive && <span className="visually-hidden" role="status" aria-live="polite">{said}</span>}
    </div>
  );
}
