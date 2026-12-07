import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { releaseAudio, takeAudio } from '../audio/focus';
import { useFlag } from '../flags';
import { Icon } from '../ui/Icon';

/** library.row_preview: Play over a Library row's cover plays a short stretch of
 * the song, and bars over the cover move with what is actually playing. It takes the sound like
 * every other preview (audio/focus.ts): starting it pauses the mix, which carries on when the
 * preview ends, and any other preview stops. It has its own element, so the meter on it never
 * touches the other previews' sound. Local mode plays the song from the server
 * on this computer; browser-first Cloud plays the file on this device, never anything uploaded. */

/** How long a preview plays, and how far into the song it starts. */
const PREVIEW_SECONDS = 15;
const PREVIEW_FROM = 0.35;

/** Where a song's preview plays from, as an address the preview element can open, or null when it
 * cannot be previewed here. */
export type PreviewSource = (songId: number) => Promise<string | null>;

type RowPreview = { playing: number | null; toggle: (songId: number, duration: number, name: string) => void };
const RowPreviewContext = createContext<RowPreview | null>(null);

/** The stretch to play, as a media fragment: from a third of the way in, for PREVIEW_SECONDS. */
export function previewFragment(duration: number): string {
  const length = Number.isFinite(duration) && duration > 0 ? duration : 0;
  const from = length > PREVIEW_SECONDS ? Math.min(length * PREVIEW_FROM, length - PREVIEW_SECONDS) : 0;
  return `#t=${from.toFixed(1)},${(from + PREVIEW_SECONDS).toFixed(1)}`;
}

/** Local mode: the song's own audio route on this computer. */
export const localPreview: PreviewSource = async (songId) => `/api/songs/${songId}/audio`;

const OWNER = 'library-row-preview';
let element: HTMLAudioElement | null = null;
/** The row previews' own element, made on the first press. */
function rowElement(): HTMLAudioElement {
  if (!element) {
    element = new Audio();
    element.preload = 'none';
  }
  return element;
}

export function RowPreviewProvider({ source, children }: { source: PreviewSource | null; children: ReactNode }) {
  const on = useFlag('library.row_preview');
  const [playing, setPlaying] = useState<number | null>(null);
  // which press this is: anything still arriving from an older press leaves a newer one alone
  const session = useRef(0);
  const made = useRef<string | null>(null);
  const forget = () => {
    if (made.current?.startsWith('blob:')) URL.revokeObjectURL(made.current);
    made.current = null;
  };
  const halt = useCallback(() => {
    session.current += 1;
    const audio = element;
    if (audio) { audio.onended = null; audio.onpause = null; audio.onerror = null; audio.pause(); }
    setPlaying(null);
  }, []);
  const stop = useCallback(() => { halt(); releaseAudio(OWNER); }, [halt]);
  useEffect(() => () => { stop(); forget(); }, [stop]);
  const toggle = useCallback((songId: number, duration: number, name: string) => {
    if (playing === songId) { stop(); return; }
    // taken inside the press, so the mix pauses at once and the browser lets the sound start
    takeAudio({ id: OWNER, label: `A preview of ${name}`, stop: halt });
    session.current += 1;
    const mine = session.current;
    const audio = rowElement();
    audio.pause();
    setPlaying(songId);
    const done = () => {
      if (mine !== session.current) return;
      setPlaying(null);
      releaseAudio(OWNER);
    };
    void (source?.(songId) ?? Promise.resolve(null)).then((address) => {
      if (mine !== session.current) return;
      if (!address) { done(); return; }
      forget();
      made.current = address;
      // the fragment's end pauses the element, which ends the preview and gives the sound back
      audio.src = `${address}${previewFragment(duration)}`;
      audio.onended = done;
      audio.onpause = done;
      audio.onerror = done;
      void Promise.resolve(audio.play()).catch((error: Error) => { if (error?.name !== 'AbortError') done(); });
    }).catch(done);
  }, [source, playing, stop, halt]);
  const value = useMemo<RowPreview>(() => ({ playing, toggle }), [playing, toggle]);
  if (!on || !source) return <>{children}</>;
  return <RowPreviewContext.Provider value={value}>{children}</RowPreviewContext.Provider>;
}

/** Real bars while a preview plays: each bar is scaled by the level the preview element is putting
 * out now, read from an analyser on it. Decorative; the button says what is playing. */
function PreviewBars() {
  const bars = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    const meter = previewMeter();
    if (!meter || !bars.current) return undefined;
    const data = new Uint8Array(meter.frequencyBinCount);
    const lines = Array.from(bars.current.children) as HTMLElement[];
    let frame = 0;
    const draw = () => {
      meter.getByteFrequencyData(data);
      const third = Math.max(1, Math.floor(data.length / 3));
      lines.forEach((line, index) => {
        let sum = 0;
        for (let at = index * third; at < (index + 1) * third; at += 1) sum += data[at];
        line.style.transform = `scaleY(${(0.2 + (0.8 * sum) / (third * 255)).toFixed(3)})`;
      });
      frame = requestAnimationFrame(draw);
    };
    frame = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(frame);
  }, []);
  return <span ref={bars} className="lw-preview-bars" aria-hidden="true"><i /><i /><i /></span>;
}

let meter: AnalyserNode | null = null;
let meterContext: AudioContext | null = null;
/** An analyser on the row previews' element, made on the first press (so the browser lets its
 * context run). That element's sound then reaches the speakers through it; only row previews,
 * which play from this computer or this device, ever use the element. */
function previewMeter(): AnalyserNode | null {
  if (meter) {
    if (meterContext?.state === 'suspended') void meterContext.resume().catch(() => undefined); // a refused resume leaves the meter still; the preview plays without it
    return meter;
  }
  try {
    const Context = window.AudioContext;
    if (typeof Context !== 'function') return null;
    const context = new AudioContext();
    const analyser = context.createAnalyser();
    analyser.fftSize = 64;
    context.createMediaElementSource(rowElement()).connect(analyser);
    analyser.connect(context.destination);
    meter = analyser;
    meterContext = context;
  } catch {
    meter = null;
  }
  return meter;
}

/** Play or stop a preview, over the row's cover. Drawn only where a preview can play. */
export function PreviewButton({ songId, duration, name }: { songId: number; duration: number; name: string }) {
  const preview = useContext(RowPreviewContext);
  if (!preview) return null;
  const playing = preview.playing === songId;
  const label = playing ? `Stop the preview of ${name}` : `Preview ${name}`;
  // over the row's cover (feel-library.css places it), outside the row's own open button
  return (
    <span className="lw-preview-at" data-previewing={playing ? '' : undefined}>
      {playing && <PreviewBars />}
      <button type="button" className="lw-preview" aria-pressed={playing} aria-label={label} title={label}
        onClick={(event) => { event.stopPropagation(); if (!playing) previewMeter(); preview.toggle(songId, duration, name); }}>
        <Icon name={playing ? 'pause' : 'play'} size="toolbar" />
      </button>
    </span>
  );
}
