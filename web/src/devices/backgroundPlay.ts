import { flagOn } from '../flags';
import type { SessionView } from './playbackWire';

// devices.background_play: what keeps this browser's mix going while its page is hidden (the
// screen locked, another app in front, another tab showing), and what lets the phone show it.
//
// - The browser mix plays through Web Audio. Safari on iPhone suspends Web Audio when the page
//   goes to the background unless the page asks for a music audio session
//   (`navigator.audioSession.type = 'playback'`, Safari 16.4 and later; the background part works
//   from iOS 17.5, WebKit bug 261554). The same session stops the ringer switch muting the mix.
// - Chrome on Android shows its media notification (title, artwork, play, pause, next, the seek
//   bar) and keeps a page's sound going with the screen off only while an audio or video element
//   plays something over five seconds long; Web Audio alone counts as background noise and gets
//   neither ("There is no notification for audio from the Web Audio API unless it is played back
//   via an audio element", developer.chrome.com/blog/media-notifications). A media element fed
//   from the mix through a MediaStream counts as a one-shot sound, which gets no notification
//   either. So a silent track loops in an audio element beside the mix while it plays here: the
//   phone then shows the notification and lock-screen controls with what navigator.mediaSession
//   says (audio/mediaSession.ts), and Safari shows its Now Playing controls the same way.
// - The track is the transport the system sees. When the system pauses it (a call, another app
//   taking the sound, the notification's own button when no handler is set), the mix pauses too,
//   so the lock screen never says paused over music; when the system plays it, the mix plays.

export const BACKGROUND_PLAY_FLAG = 'devices.background_play';
export const backgroundPlayOn = (): boolean => flagOn(BACKGROUND_PLAY_FLAG);

/** The speaker went quiet after saying SelectaDJ was in the background there (a locked phone,
 * another app in front), which is not the same as gone: opening SelectaDJ there fixes it. */
export function quietInBackground(view: Pick<SessionView, 'speaker' | 'session'>): boolean {
  return view.speaker === 'offline' && view.session?.speaker_background === true && backgroundPlayOn();
}

type AudioSessionLike = { type?: string };

/** Ask for a music audio session where the browser has one (Safari's navigator.audioSession).
 * True when the session is now 'playback'. Harmless anywhere else. */
export function askForMusicSession(nav: Navigator | undefined = typeof navigator === 'undefined' ? undefined : navigator): boolean {
  try {
    const session = (nav as (Navigator & { audioSession?: AudioSessionLike }) | undefined)?.audioSession;
    if (!session || !('type' in session)) return false;
    if (session.type !== 'playback') session.type = 'playback';
    return session.type === 'playback';
  } catch {
    return false;
  }
}

/** A WAV file of silence: 8-bit mono, so ten seconds at 8 kHz is about 80 KB. Over five seconds
 * long, so Chrome counts it as real media (its rule for showing the media notification). */
export function silentWav(seconds = 10, rate = 8000): Uint8Array<ArrayBuffer> {
  const samples = Math.max(1, Math.round(seconds * rate));
  const bytes = new Uint8Array(new ArrayBuffer(44 + samples));
  const view = new DataView(bytes.buffer);
  const text = (at: number, words: string) => { for (let index = 0; index < words.length; index += 1) bytes[at + index] = words.charCodeAt(index); };
  text(0, 'RIFF');
  view.setUint32(4, 36 + samples, true);
  text(8, 'WAVE');
  text(12, 'fmt ');
  view.setUint32(16, 16, true); // the format block's size
  view.setUint16(20, 1, true); // plain PCM
  view.setUint16(22, 1, true); // one channel
  view.setUint32(24, rate, true);
  view.setUint32(28, rate, true); // bytes a second: one byte a sample
  view.setUint16(32, 1, true); // bytes a frame
  view.setUint16(34, 8, true); // bits a sample
  text(36, 'data');
  view.setUint32(40, samples, true);
  // 8-bit PCM is unsigned: silence is the middle value, not zero
  bytes.fill(128, 44);
  return bytes;
}

/** The element the silent track plays in, as much of HTMLAudioElement as is used here. */
export type TrackElement = Pick<HTMLAudioElement, 'play' | 'pause' | 'paused' | 'loop' | 'src' | 'preload' | 'addEventListener' | 'removeEventListener' | 'removeAttribute'>;

export type PresenceTrack = {
  /** From a press: start the track once so the browser lets it play later without one (Safari
   * allows an element that has played from a press to play again by itself). It stops again at
   * once unless the mix is playing by then. */
  prime(): void;
  /** Play while the mix plays here; stop when it does not. Settled on the next microtask, so a
   * stop and a start in one go (a skip) never reach the element as a pause and a play. */
  follow(playing: boolean): void;
  /** The track is really playing (the browser took the play), so the system sees music. */
  playing(): boolean;
  dispose(): void;
};

export type PresenceOptions = {
  /** The element; a new Audio() by default. */
  make?: () => TrackElement;
  /** The track's file; a blob URL of silentWav() by default. */
  source?: () => string;
  /** The system paused the track while the mix plays: pause the mix. */
  onSystemPause?: () => void;
  /** The system played the track while the mix is not playing: play the mix. */
  onSystemPlay?: () => void;
};

function defaultSource(): string {
  return URL.createObjectURL(new Blob([silentWav()], { type: 'audio/wav' }));
}

/** The silent track that stands for the mix where the system can see it (see the top). */
export function presenceTrack(options: PresenceOptions = {}): PresenceTrack {
  let element: TrackElement | null = null;
  let url: string | null = null;
  let wanted = false;
  let started = false;
  let settling = false;
  let disposed = false;
  // our own plays and pauses, in order, so the events they cause are told apart from the system's
  const expected: ('play' | 'pause')[] = [];

  const onPlay = () => {
    if (expected[0] === 'play') { expected.shift(); return; }
    started = true;
    if (!wanted && !disposed) options.onSystemPlay?.();
  };
  const onPause = () => {
    if (expected[0] === 'pause') { expected.shift(); started = false; return; }
    started = false;
    if (wanted && !disposed) options.onSystemPause?.();
  };

  const ensure = (): TrackElement | null => {
    if (disposed) return null;
    if (element) return element;
    try {
      const made = options.make ? options.make() : new Audio();
      url = (options.source ?? defaultSource)();
      made.loop = true;
      made.preload = 'auto';
      made.src = url;
      made.addEventListener('play', onPlay);
      made.addEventListener('pause', onPause);
      element = made;
      return made;
    } catch {
      return null;
    }
  };

  const playNow = (made: TrackElement) => {
    if (!made.paused) return;
    expected.push('play');
    let answer: Promise<void> | undefined;
    try {
      answer = made.play();
    } catch {
      expected.pop();
      return;
    }
    void Promise.resolve(answer).then(() => {
      started = !made.paused;
      // asked for from a press and not wanted by the time it began: stop it again
      if (!wanted) settle();
    }, (problem: unknown) => {
      started = false;
      // refused outright (no press yet): it never began, so no play event comes for it. Any other
      // failure (a pause that cut it short) did fire one, which the queue still waits for.
      if ((problem as { name?: string } | null)?.name !== 'NotAllowedError') return;
      const mine = expected.lastIndexOf('play');
      if (mine >= 0) expected.splice(mine, 1);
    });
  };

  const pauseNow = (made: TrackElement) => {
    if (made.paused) return;
    expected.push('pause');
    try {
      made.pause();
    } catch {
      expected.pop();
    }
    started = false;
  };

  function settle() {
    if (settling) return;
    settling = true;
    queueMicrotask(() => {
      settling = false;
      if (disposed) return;
      const made = wanted ? ensure() : element;
      if (!made) return;
      if (wanted) playNow(made);
      else pauseNow(made);
    });
  }

  return {
    prime() {
      const made = ensure();
      if (made) playNow(made);
    },
    follow(playing) {
      if (wanted === playing) return;
      wanted = playing;
      settle();
    },
    playing: () => !disposed && started && !!element && !element.paused,
    dispose() {
      if (disposed) return;
      disposed = true;
      wanted = false;
      const made = element;
      element = null;
      if (made) {
        made.removeEventListener('play', onPlay);
        made.removeEventListener('pause', onPause);
        try { made.pause(); } catch { /* already gone */ }
        made.removeAttribute('src');
      }
      if (url?.startsWith('blob:')) URL.revokeObjectURL(url);
      url = null;
    },
  };
}
