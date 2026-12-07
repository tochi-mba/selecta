import { errorText } from './errors';
import { fetchBytes, MixItem, post, SeamState } from './api';
import { mainPlayerTouched, stopPreviewsOnly } from './audio/focus';
import { handoffWatcher, noteHandoffHeard, pageOnScreen } from './audio/handoffHeard';
import { saveResume } from './lib';
import { listenEnded, listenStarted } from './lucy/listening';
import { audiblePosition } from './audio/audiblePosition';

/** Plays a mix with no gaps, by scheduling finished audio on the sound card's own clock.
 *
 * Songs and seams arrive whole, so nothing is rendered while playing, and a busy machine can't make
 * it stutter. A seam starts on the exact sample its song reaches it, with a 30 ms crossfade, because
 * both sides hold the same audio there. If a seam can't be made, Selecta falls back to its own pick.
 * If nothing is ready in time, the song plays on and the next one fades in, so a set is never silent.
 *
 * The mix can change while it plays: songs can be moved, swapped or removed, so the player finds its
 * place by song, and drops a planned seam if what it leads to has changed.
 */

export type NowState = {
  phase: 'idle' | 'loading' | 'playing' | 'paused';
  position: number;
  songTime: number;
  duration: number;
  inSeam: boolean;
  /** UF-0374-04: in a transition's tail, after the switch point: the song now current is the one
   * still entering, so the handoff names it, not the song after it. */
  seamTail?: boolean;
  seamAt: number | null;
  /** Cloud's browser engine only: the hand-over it really scheduled, which a mix item there does
   * not carry. `window` is how long the next song takes to come in (seconds); `nextLength` is that
   * song's decoded length, 0 when it is not known; `nextFrom` is where in it the hand-over enters
   * (0 until it has). `move` is the name of the move the engine really scheduled for it, as Up Next
   * says it ("Blend, 8 bars"), or null where it played its own fade with no planned move behind it.
   * Absent in local mode. */
  blend?: { window: number; nextLength: number; nextFrom: number; move?: string | null } | null;
  /** Cloud's browser engine only, while a song plays an edit (planner.song_edits, engine/playMap.ts):
   * seconds into the song as it plays, how long it plays, and its spans. `songTime` and `duration`
   * stay the song's own time. Absent in local mode, which plays every song straight. */
  heard?: { songTime: number; length: number; spans: readonly { from: number; to: number; at: number }[] } | null;
  notice: string;
  nextReady: boolean;
  lastSeamKey: string | null;
  volume: number;
  muted: boolean;
};

const SEAM_FADE = 0.03;
const KEEP_SONGS = 3;
const END_FADE = 3;
const LOAD_NEXT_WITHIN = 45;
const SKIP_LEAD = 8;
const SAVE_EVERY = 5;
const RESTART_WITHIN = 4;
const SOUND_KEY = 'selecta.sound';
const WAKE_WAIT_MS = 3000;
/** Play waits this long for a song's audio before it says so and lets Play ask again. */
const FIRST_SONG_WAIT_MS = 45_000;
const SEAM_POLL_FIRST = 1000;
const SEAM_POLL_MOST = 5000;
const SEAM_POLL_NEAR_END = 30;
/** PF-21: the longest the sound device waits for an idle moment before it is opened anyway. */
export const PREPARE_IDLE_MS = 1000;
/** PF-21: where requestIdleCallback is missing (Safari), open it this long after asking. */
export const PREPARE_FALLBACK_MS = 300;

function savedSound(): { volume: number; muted: boolean } {
  try {
    const saved = JSON.parse(window.localStorage.getItem(SOUND_KEY) ?? '{}');
    const volume = typeof saved.volume === 'number' ? Math.min(Math.max(saved.volume, 0), 1) : 1;
    return { volume, muted: saved.muted === true };
  } catch {
    return { volume: 1, muted: false };
  }
}

type Playing = { source: AudioBufferSourceNode; gain: GainNode };
type Current = Playing & {
  songId: number;
  position: number;
  startedAt: number;
  offset: number;
  duration: number;
};
type Planned = {
  whenA: number;
  clip: Playing;
  next: Current;
  switchAt: number;
  key: string;
};

export { audiblePosition };

export class SetPlayer {
  private context: AudioContext | null = null;
  private preparing = false;
  private visualTaps: { left: AnalyserNode; right: AnalyserNode } | null = null;
  private visualSplit: { split: ChannelSplitterNode; context: AudioContext } | null = null;
  private master: GainNode | null = null;
  private output: GainNode | null = null;
  private analyser: AnalyserNode | null = null;
  private spectrum: Uint8Array<ArrayBuffer> | null = null;
  private songs = new Map<number, Promise<AudioBuffer>>();
  private clips = new Map<string, Promise<AudioBuffer>>();
  private timer: number | null = null;
  private current: Current | null = null;
  private planned: Planned | null = null;
  private layers = new Set<Playing>();
  private seamTailEnd: number | null = null;
  private passed = new Set<string>();
  private ending = false;
  private playGeneration = 0;
  private holdingSound = false;
  private watchedState: SeamState | null = null;
  private stateRead: AbortController | null = null;
  // MI-0162-05: the imminent seam is read again after a growing wait (1 s rising to 5 s), back to the
  // first read at once when the seam changes, and never more than 1 s apart near the song's end.
  private seamPollKey: string | null = null;
  private seamPollReads = 0;
  private seamPollDone = -Infinity;
  private requested = new Set<string>();
  private fallenBack = new Set<number>();
  private savedAt = 0;
  private heard = new Map<number, number>();
  private heardWatch = handoffWatcher(noteHandoffHeard);
  private getMix: () => MixItem[];
  private refreshMix: () => void;
  state: NowState = {
    phase: 'idle',
    position: 0,
    songTime: 0,
    duration: 0,
    inSeam: false,
    seamAt: null,
    notice: '',
    nextReady: false,
    lastSeamKey: null,
    ...savedSound(),
  };
  onChange: (state: NowState) => void = () => {};

  constructor(getMix: () => MixItem[], refreshMix: () => void) {
    this.getMix = getMix;
    this.refreshMix = refreshMix;
    // Physical outputs can vanish independently of the Web Audio graph. Never
    // auto-resume a stopped context (especially after intentional Pause).
    // Tell the listener that the output changed without claiming we can detect
    // whether their headphones are actually making sound.
    navigator.mediaDevices?.addEventListener?.('devicechange', () => {
      if (this.state.phase !== 'playing') return;
      if (this.context?.state !== 'running') {
        this.update({ phase: 'paused', notice: 'Audio output changed. Press play to reconnect the sound.' });
      } else {
        this.update({ notice: 'Audio output changed. Check your speakers or headphones if you cannot hear the music.' });
      }
    });
    window.addEventListener('pageshow', () => {
      if (this.state.phase === 'playing' && this.context && this.context.state !== 'running') {
        this.update({ phase: 'paused', notice: 'The sound stopped while this page was away. Press play to continue.' });
      }
    });
  }

  /** PF-21: open the sound device ahead of the first Play, while the browser is idle.
   *
   * `new AudioContext` opens the output device synchronously and can take 0.3 to 2 s on a slow
   * machine; inside the Play press that froze the page before "Loading song" showed. Made here,
   * outside any gesture, the context starts "suspended" (every browser allows that), so the Play
   * press only has to call resume(), which is cheap, async and still counts as the user gesture that
   * Safari and Chrome need to unlock sound. Asking twice, or after the context exists, does nothing;
   * where Web Audio is missing it does nothing and Play makes the context as before. */
  prepare(): void {
    if (this.context || this.preparing || typeof AudioContext === 'undefined') return;
    this.preparing = true;
    const open = () => {
      this.preparing = false;
      if (this.context) return;
      try {
        const context = this.audio();
        // A browser that allows autoplay starts it running. Nothing plays yet, so put it to sleep
        // rather than keep the sound device busy; Play's resume() wakes it.
        if (context.state === 'running' && this.state.phase === 'idle') void this.hold(context).catch(() => {});
      } catch {
        // the device refused for now; Play makes the context inside its own press instead
        this.context = null;
        this.master = null;
        this.dropVisualTaps();
      }
    };
    const idle = (window as Window & { requestIdleCallback?: Window['requestIdleCallback'] }).requestIdleCallback;
    const later = () => {
      if (typeof idle === 'function') idle.call(window, open, { timeout: PREPARE_IDLE_MS });
      else window.setTimeout(open, PREPARE_FALLBACK_MS);
    };
    // never while the page itself is still loading
    if (document.readyState === 'complete') later();
    else window.addEventListener('load', later, { once: true });
  }

  private audio(): AudioContext {
    if (!this.context) {
      // taps made on an earlier context would read a dead graph
      this.dropVisualTaps();
      this.context = new AudioContext({ sampleRate: 44100 });
      this.master = this.context.createGain();
      this.analyser = this.context.createAnalyser();
      this.analyser.fftSize = 512;
      this.analyser.smoothingTimeConstant = 0.78;
      this.spectrum = new Uint8Array(this.analyser.frequencyBinCount);
      // volume comes after the analyser, so turning it down doesn't flatten the visualizer
      this.output = this.context.createGain();
      this.output.gain.value = this.state.muted ? 0 : this.state.volume;
      this.master.connect(this.analyser);
      this.analyser.connect(this.output);
      this.output.connect(this.context.destination);
      // The system can take the sound away by itself, on a phone call for example. What's on screen
      // follows what's really happening, rather than saying it's playing.
      const context = this.context;
      context.onstatechange = () => {
        if (!this.holdingSound && context.state !== 'running' && this.state.phase === 'playing') {
          this.update({ phase: 'paused', notice: 'The sound was interrupted. Press play to carry on.' });
        }
      };
    }
    return this.context;
  }

  /** Stop the sound on purpose, which isn't the system interrupting it. */
  private async hold(context: AudioContext) {
    this.holdingSound = true;
    try {
      await context.suspend();
    } finally {
      this.holdingSound = false;
    }
  }

  /** Ask for the sound. A browser can refuse without saying so until there's been a tap, by simply
   * never answering, so this stops waiting and reports whether it got it. */
  private async wake(context: AudioContext): Promise<boolean> {
    const isRunning = () => context.state === 'running';
    // Idle preparation may still be suspending an autoplay-enabled context. Queue the
    // resume within this Play gesture even if the context still reports "running".
    if (isRunning() && !this.holdingSound) return true;
    let wait: number | undefined;
    try {
      await Promise.race([
        context.resume(),
        new Promise((settled) => { wait = window.setTimeout(settled, WAKE_WAIT_MS); }),
      ]);
    } catch {
      // whether it worked is what's checked next
    } finally {
      window.clearTimeout(wait);
    }
    return isRunning();
  }

  private applySound() {
    if (this.output) this.output.gain.value = this.state.muted ? 0 : this.state.volume;
    try {
      window.localStorage.setItem(SOUND_KEY, JSON.stringify({ volume: this.state.volume, muted: this.state.muted }));
    } catch {
      // it just won't be remembered next time
    }
  }

  setVolume(volume: number) {
    this.update({ volume: Math.min(Math.max(volume, 0), 1), muted: volume <= 0 ? this.state.muted : false });
    this.applySound();
  }

  toggleMute() {
    // Zero volume is already silent. The next press must restore audible sound,
    // not switch an invisible mute flag while leaving volume at zero.
    if (this.state.volume === 0) {
      this.update({ volume: 0.5, muted: false });
    } else {
      this.update({ muted: !this.state.muted });
    }
    this.applySound();
  }

  /** The mixed output's frequency bands, sampled only by the visualizer. */
  getSpectrum(): Uint8Array | null {
    if (!this.analyser || !this.spectrum) return null;
    this.analyser.getByteFrequencyData(this.spectrum);
    return this.spectrum;
  }

  /** Read-only side taps for the visualizer: unsmoothed left and right analysers on the mix. Never
   * routed to the speakers. They belong to the context they were made on, so a new context gets new
   * taps and the old splitter is disconnected. */
  getVisualTaps(): { left: AnalyserNode; right: AnalyserNode } | null {
    if (!this.context || !this.master) return null;
    if (this.visualSplit && this.visualSplit.context !== this.context) this.dropVisualTaps();
    if (!this.visualTaps) {
      const split = this.context.createChannelSplitter(2);
      const left = this.context.createAnalyser();
      const right = this.context.createAnalyser();
      for (const tap of [left, right]) { tap.fftSize = 1024; tap.smoothingTimeConstant = 0; }
      this.master.connect(split);
      split.connect(left, 0);
      split.connect(right, 1);
      this.visualTaps = { left, right };
      this.visualSplit = { split, context: this.context };
    }
    return this.visualTaps;
  }

  private dropVisualTaps() {
    try {
      this.visualSplit?.split.disconnect();
    } catch {
      // already gone with its context
    }
    this.visualSplit = null;
    this.visualTaps = null;
  }

  private update(changes: Partial<NowState>) {
    this.state = { ...this.state, ...changes };
    // read only: says a hand-over played to its end here, on screen, once it has (T-20261125-ebda)
    this.heardWatch({ phase: this.state.phase, position: this.state.position, inSeam: this.state.inSeam, songId: this.current?.songId, seamKey: this.state.lastSeamKey }, pageOnScreen());
    this.onChange(this.state);
  }

  /** Point at a place in the mix without playing, after a reload. Browsers need a tap to play. */
  cue(position: number, time: number) {
    const item = this.getMix()[position];
    if (!item || this.state.phase !== 'idle') return;
    this.update({ position, songTime: time, duration: item.duration });
  }

  private loadSong(id: number): Promise<AudioBuffer> {
    let found = this.songs.get(id);
    if (!found) {
      found = fetchBytes(`/songs/${id}/audio`).then(async (response) => {
        if (!response.ok) throw new Error('That song isn’t available.');
        const bytes = await response.arrayBuffer();
        try {
          return await this.audio().decodeAudioData(bytes);
        } catch {
          throw new Error('That song’s audio couldn’t be read.');
        }
      });
      found.catch(() => this.songs.delete(id));
      this.songs.set(id, found);
      while (this.songs.size > KEEP_SONGS) {
        this.songs.delete(this.songs.keys().next().value as number);
      }
    }
    return found;
  }

  private loadClip(key: string): Promise<AudioBuffer> {
    let found = this.clips.get(key);
    if (!found) {
      found = fetchBytes(`/seams/${key}/clip`).then(async (response) => {
        if (!response.ok) throw new Error('That seam isn’t available.');
        return this.audio().decodeAudioData(await response.arrayBuffer());
      });
      found.catch(() => this.clips.delete(key));
      this.clips.set(key, found);
      if (this.clips.size > KEEP_SONGS) this.clips.delete(this.clips.keys().next().value as string);
    }
    return found;
  }

  private layer(buffer: AudioBuffer): Playing {
    const context = this.audio();
    const source = context.createBufferSource();
    source.buffer = buffer;
    const gain = context.createGain();
    source.connect(gain);
    gain.connect(this.master!);
    const playing = { source, gain };
    this.layers.add(playing);
    source.onended = () => {
      source.disconnect();
      gain.disconnect();
      this.layers.delete(playing);
    };
    return playing;
  }

  private silence(playing: Playing | undefined | null) {
    if (!playing) return;
    const now = this.context?.currentTime ?? 0;
    playing.gain.gain.cancelScheduledValues(now);
    try {
      playing.source.stop();
    } catch {
      /* a layer that hasn't started can't be stopped, and that's fine */
    }
    playing.source.disconnect();
    playing.gain.disconnect();
    this.layers.delete(playing);
  }

  private stopAll() {
    this.playGeneration += 1;
    this.stateRead?.abort();
    this.stateRead = null;
    this.watchedState = null;
    this.seamPollKey = null;
    this.seamPollReads = 0;
    if (this.current && this.context) {
      const elapsed = Math.max(0, this.context.currentTime - this.current.startedAt);
      this.heard.set(this.current.songId, (this.heard.get(this.current.songId) ?? 0) + elapsed);
    }
    // Include the still-audible seam tail after the display has switched to B,
    // and the outgoing song during a fallback fade.
    for (const layer of this.layers) this.silence(layer);
    this.seamTailEnd = null;
    this.current = null;
    this.planned = null;
    this.ending = false;
  }

  /** Take back a planned seam, because the song after this one has changed. */
  private unplan() {
    const planned = this.planned;
    const current = this.current;
    if (!planned || !current || !this.context) return;
    this.silence(planned.clip);
    this.silence(planned.next);
    const now = this.context.currentTime;
    current.gain.gain.cancelScheduledValues(now);
    current.gain.gain.setValueAtTime(1, now);
    // calling stop again replaces the earlier stop time
    current.source.stop(current.startedAt + (current.duration - current.offset) + 1);
    this.planned = null;
  }

  async playFrom(position: number, offset = 0) {
    const mix = this.getMix();
    const item = mix[position];
    if (!item) return;
    stopPreviewsOnly();
    this.stopAll();
    const generation = this.playGeneration;
    const context = this.audio();
    const woken = await this.wake(context);
    if (generation !== this.playGeneration) return;
    if (!woken) {
      this.update({ phase: 'idle', position, songTime: offset, duration: item.duration, inSeam: false, notice: 'Your browser is holding the sound back. Press play to start.' });
      return;
    }
    if (this.master) {
      const now = context.currentTime;
      this.master.gain.cancelScheduledValues(now);
      this.master.gain.setValueAtTime(1, now);
    }
    this.update({ phase: 'loading', position, songTime: offset, duration: item.duration, notice: '', inSeam: false });
    let buffer: AudioBuffer;
    // A download that never answers must not leave "Loading" for ever: Play gives up waiting, drops
    // the stuck download from the cache so the next press fetches afresh, and says so.
    const loading = this.loadSong(item.song_id);
    let slow: number | undefined;
    try {
      buffer = await Promise.race([loading, new Promise<never>((_done, fail) => {
        slow = window.setTimeout(() => {
          if (this.songs.get(item.song_id) === loading) this.songs.delete(item.song_id);
          fail(new Error('That song is taking too long to load. Press play to try again.'));
        }, FIRST_SONG_WAIT_MS);
      })]);
    } catch (error) {
      if (generation !== this.playGeneration) return;
      this.update({ phase: 'idle', notice: errorText(error) });
      return;
    } finally {
      window.clearTimeout(slow);
    }
    if (generation !== this.playGeneration) return;
    const playing = this.layer(buffer);
    const startedAt = context.currentTime + 0.05;
    playing.gain.gain.setValueAtTime(1, startedAt);
    playing.source.start(startedAt, offset);
    this.current = { ...playing, songId: item.song_id, position, startedAt, offset, duration: buffer.duration };
    this.requested.clear();
    this.update({ phase: 'playing', duration: buffer.duration });
    listenStarted(item.song_id, offset, this.heard.get(item.song_id) ?? 0);
    if (this.timer === null) this.timer = window.setInterval(() => this.tick(), 50);
    this.tick();
    // Pre-warm the next song in the background so early Next presses are instant cache hits.
    const nextItem = this.getMix()[position + 1];
    if (nextItem) void this.loadSong(nextItem.song_id).catch(() => { /* warming the next song is a head start; playing it loads it again and reports a failure */ });
  }

  /** Pause or carry on because something else needs the sound, not because anyone asked. */
  async pause() {
    if (this.state.phase !== 'playing' || !this.context) return;
    const context = this.context;
    // Flip UI synchronously on press (0ms) and ramp master gain down in 8ms before suspending so
    // any scheduled seam fade envelopes on individual layers remain intact across pause/resume.
    this.update({ phase: 'paused' });
    if (this.master && context.state === 'running') {
      const now = context.currentTime;
      this.master.gain.cancelScheduledValues(now);
      this.master.gain.setValueAtTime(this.master.gain.value, now);
      this.master.gain.linearRampToValueAtTime(0, now + 0.008);
    }
    await this.hold(context);
  }

  async resume() {
    if (this.state.phase !== 'paused') return;
    if (!this.current) {
      await this.playFrom(this.state.position, this.state.songTime);
      return;
    }
    if (!this.context) return;
    const context = this.context;
    // Optimistically show playing immediately; roll back if the browser refuses to wake audio.
    this.update({ phase: 'playing', notice: '' });
    if (await this.wake(context)) {
      if (this.master && context.state === 'running') {
        const now = context.currentTime;
        this.master.gain.cancelScheduledValues(now);
        this.master.gain.setValueAtTime(0, now);
        this.master.gain.linearRampToValueAtTime(1, now + 0.008);
      }
    } else {
      this.update({ phase: 'paused', notice: 'Your browser is holding the sound back. Press play to carry on.' });
    }
  }

  /** Is a transition being heard right now? What's already sounding can't be taken back. */
  private transitionIsLive(): boolean {
    const now = this.context?.currentTime ?? 0;
    return (!!this.planned && now >= this.planned.whenA) || this.seamTailEnd !== null;
  }

  /** The next song, straight away. Not the same as jumping to the transition, which still plays it. */
  async next() {
    mainPlayerTouched();
    stopPreviewsOnly();
    const current = this.current;
    // pressed again while loading, or after a paused seek cleared the live layer
    if (!current && this.state.phase !== 'loading' && this.state.phase !== 'paused') return;
    const found = current ? audiblePosition(this.getMix(), current.songId, current.position) : this.state.position;
    // a playing song that was removed has no place: what slid into it comes next, not the top of the mix
    const nextPosition = current && found < 0 ? current.position : found + 1;
    const following = this.getMix()[nextPosition];
    if (!following) return;
    if (!current) {
      await this.playFrom(nextPosition);
      return;
    }
    if (this.transitionIsLive()) {
      this.update({ notice: `Already on the way into ${following.title}.` });
      return;
    }
    const heard = (this.heard.get(current.songId) ?? 0) + Math.max(0, (this.context?.currentTime ?? current.startedAt) - current.startedAt);
    void post('/playback/skip', { song_id: current.songId, heard_seconds: heard, source_position: this.songTime() }).catch(() => { /* the skip count only tunes taste; the skip itself has happened */ });
    listenEnded(current.songId, 'skip', heard, this.songTime());
    await this.playFrom(nextPosition);
  }

  /** Back to the start of this song, or to the song before if it has only just begun. */
  async previous() {
    mainPlayerTouched();
    stopPreviewsOnly();
    const current = this.current;
    if (!current) {
      if (this.state.phase === 'idle' || this.state.phase === 'loading') {
        await this.playFrom(Math.max(this.state.position - 1, 0));
      } else if (this.state.phase === 'paused') {
        if (this.state.songTime > RESTART_WITHIN || this.state.position <= 0) {
          this.update({ songTime: 0 });
        } else {
          await this.playFrom(this.state.position - 1);
        }
      }
      return;
    }
    if (this.transitionIsLive()) {
      this.update({ notice: 'A transition is playing. This can go back once it’s finished.' });
      return;
    }
    const position = audiblePosition(this.getMix(), current.songId, current.position);
    if (this.songTime() > RESTART_WITHIN || position <= 0) await this.seek(0);
    else await this.playFrom(position - 1);
  }

  /** Move within this song. A transition already sounding has to finish first. Past the way out,
   * the player asks for another further on rather than playing one late. */
  async seek(seconds: number) {
    mainPlayerTouched();
    // A deliberate seek takes ownership from an audition. Otherwise a
    // preview may continue while playFrom wakes the main AudioContext.
    stopPreviewsOnly();
    if (!Number.isFinite(seconds)) {
      this.update({ notice: 'That seek position is not valid.' });
      return;
    }
    const current = this.current;
    if (!current) {
      if (this.state.phase === 'idle') this.update({ songTime: Math.max(seconds, 0) });
      else if (this.state.phase === 'loading') await this.playFrom(this.state.position, Math.max(seconds, 0));
      return;
    }
    if (this.transitionIsLive()) {
      this.update({ notice: 'A transition is playing. This can move once it’s finished.' });
      return;
    }
    const wasPaused = this.state.phase === 'paused';
    const position = audiblePosition(this.getMix(), current.songId, current.position);
    if (position < 0) return;
    const target = Math.min(Math.max(seconds, 0), Math.max(current.duration - 1, 0));
    if (wasPaused) {
      // Update paused playhead directly without waking and re-suspending the AudioContext.
      this.stopAll();
      this.current = null;
      this.update({ phase: 'paused', position, songTime: target });
      return;
    }
    await this.playFrom(position, target);
  }

  async togglePause() {
    mainPlayerTouched();
    stopPreviewsOnly();
    const context = this.audio();
    if (this.state.phase === 'playing') {
      await this.pause();
    } else if (this.state.phase === 'paused') {
      await this.resume();
    } else if (this.state.phase === 'idle') {
      void context;
      await this.playFrom(this.state.position, this.state.songTime);
    }
  }

  /** Jump to just before the next seam. Past that point, or with no seam ready, go straight on. */
  async skip() {
    mainPlayerTouched();
    stopPreviewsOnly();
    const mix = this.getMix();
    const current = this.current;
    if (!current) {
      if (this.state.phase === 'paused') {
        const position = this.state.position;
        const seam = mix[position + 1]?.seam?.state;
        if (seam?.status === 'ready' && seam.a_source_start !== undefined) {
          const target = Math.max(seam.a_source_start - SKIP_LEAD, 0);
          if (target > this.state.songTime + 1) {
            await this.playFrom(position, target);
            this.update({ notice: 'Jumped to just before the seam.' });
            return;
          }
        }
        if (mix[position + 1]) {
          await this.playFrom(position + 1);
          this.update({ notice: seam?.status === 'ready' ? '' : 'That seam wasn’t ready, so this skipped straight on.' });
        }
      }
      return;
    }
    const seam = mix[current.position + 1]?.seam?.state;
    if (seam?.status === 'ready' && seam.a_source_start !== undefined) {
      const target = Math.max(seam.a_source_start - SKIP_LEAD, 0);
      if (target > this.songTime() + 1) {
        await this.playFrom(current.position, target);
        this.update({ notice: 'Jumped to just before the seam.' });
        return;
      }
    }
    if (mix[current.position + 1]) {
      const heard = (this.heard.get(current.songId) ?? 0) + Math.max(0, (this.context?.currentTime ?? current.startedAt) - current.startedAt);
      void post('/playback/skip', { song_id: current.songId, heard_seconds: heard, source_position: this.songTime() }).catch(() => { /* the skip count only tunes taste; the skip itself has happened */ });
      listenEnded(current.songId, 'skip', heard, this.songTime());
      await this.playFrom(current.position + 1);
      this.update({ notice: seam?.status === 'ready' ? '' : 'That seam wasn’t ready, so this skipped straight on.' });
    }
  }

  stop() {
    mainPlayerTouched();
    this.stopAll();
    if (this.timer !== null) {
      window.clearInterval(this.timer);
      this.timer = null;
    }
    this.update({ phase: 'idle', notice: '', position: 0, songTime: 0, inSeam: false, seamAt: null });
  }

  /** How much of this song the main player has sounded, up to `at` on the audio clock. */
  private heardOf(current: Current, at = this.context?.currentTime ?? current.startedAt): number {
    return (this.heard.get(current.songId) ?? 0) + Math.max(0, at - current.startedAt);
  }

  private songTime(): number {
    if (!this.current || !this.context) return 0;
    const played = this.current.offset + Math.max(0, this.context.currentTime - this.current.startedAt);
    return Math.min(played, this.current.duration);
  }

  private requestSeam(item: MixItem, seam: SeamState) {
    if (seam.status === 'failed') {
      // whatever was chosen won't work here, so let Selecta pick, unless that's what failed
      const chosen = item.seam?.settings.move ?? 'auto';
      if (chosen === 'auto' || this.fallenBack.has(item.position)) return;
      this.fallenBack.add(item.position);
      post(`/mix/${item.position}/seam`, { move: 'auto' })
        .then(() => post(`/mix/${item.position}/render`))
        .then(() => this.refreshMix())
        .catch(() => { /* if the new move fails too, the seam fades in and the notice says so */ });
      this.update({ notice: `That move couldn’t work into ${item.title}, so SelectaDJ picked another.` });
      return;
    }
    if ((seam.status === 'none' || seam.status === 'queued') && !this.requested.has(seam.key)) {
      this.requested.add(seam.key);
      post(`/mix/${item.position}/render`).then(() => this.refreshMix()).catch(() => { /* a render that does not start leaves the seam unready, and the fade there says so */ });
    }
  }

  /** Watch only the imminent seam, independently of the slower whole-mix UI poll. */
  private watchSeam(current: Current, nextItem: MixItem, seam: SeamState) {
    if (seam.status === 'ready' || seam.status === 'failed' || this.stateRead) return;
    if (seam.key !== this.seamPollKey) {
      this.seamPollKey = seam.key;
      this.seamPollReads = 0;
    }
    if (this.seamPollReads > 0) {
      const grown = Math.min(SEAM_POLL_FIRST * 1.6 ** (this.seamPollReads - 1), SEAM_POLL_MOST);
      const nearEnd = current.duration - this.songTime() < SEAM_POLL_NEAR_END;
      if (performance.now() - this.seamPollDone < (nearEnd ? SEAM_POLL_FIRST : grown)) return;
    }
    const controller = new AbortController();
    this.stateRead = controller;
    const timeout = window.setTimeout(() => controller.abort(), 2000);
    void fetchBytes(`/seams/${encodeURIComponent(seam.key)}`, { signal: controller.signal, cache: 'no-store' })
      .then(async (response) => {
        if (!response.ok) return;
        const fresh = await response.json() as SeamState;
        const mix = this.getMix();
        const position = audiblePosition(mix, current.songId, current.position);
        const next = mix[position + 1];
        if (controller.signal.aborted || this.current !== current || position < 0
          || next?.song_id !== nextItem.song_id || next.seam?.state.key !== seam.key
          || fresh.key !== seam.key) return;
        if (fresh.status === 'ready') {
          this.watchedState = fresh;
          void this.plan(current, next, fresh);
          this.refreshMix();
        } else if (fresh.status === 'failed') {
          // A failed seam is terminal: use the fresh state to request a fallback
          // now, rather than waiting for the slower whole-mix refresh.
          this.watchedState = fresh;
          this.requestSeam(next, fresh);
          this.refreshMix();
        }
      })
      .catch(() => { /* Retry while the original song continues playing. */ })
      .finally(() => {
        window.clearTimeout(timeout);
        // a read stopAll let go of (playback stopped or restarted) is not one of the current backoff's
        const current = this.stateRead === controller;
        if (current) this.stateRead = null;
        if (!current || this.seamPollKey !== seam.key) return;
        this.seamPollReads += 1;
        this.seamPollDone = performance.now();
      });
  }

  private tick() {
    const context = this.context;
    if (!context || !this.current || this.state.phase === 'paused') return;
    const mix = this.getMix();
    const now = context.currentTime;

    // A planned seam has passed its switch point: B is now the song on screen.
    if (this.planned && now >= this.planned.whenA + this.planned.switchAt) {
      const left = this.current;
      listenEnded(left.songId, 'complete', this.heardOf(left, this.planned.whenA), left.offset + Math.max(0, this.planned.whenA - left.startedAt));
      this.seamTailEnd = this.planned.next.startedAt + SEAM_FADE;
      this.current = this.planned.next;
      listenStarted(this.current.songId, this.current.offset, this.heard.get(this.current.songId) ?? 0);
      const key = this.planned.key;
      this.planned = null;
      this.requested.clear();
      this.ending = false;
      this.update({ duration: this.current.duration, lastSeamKey: key });
      this.refreshMix();
    }

    const current = this.current;
    // the mix may have been edited, so find our place by song
    const found = audiblePosition(mix, current.songId, current.position);
    if (found >= 0) current.position = found;
    // If the playing song was removed, the song that slid into its place comes next, and the
    // seam listed there leads from a different song, so this one ends on the plain fade.
    const nextItem = mix[found >= 0 ? current.position + 1 : current.position];
    const listedSeam = found >= 0 ? nextItem?.seam?.state : undefined;
    if (this.watchedState?.key !== listedSeam?.key) this.watchedState = null;
    const seam: SeamState | undefined = this.watchedState ?? listedSeam;
    if (nextItem && seam && !this.planned) this.watchSeam(current, nextItem, seam);

    if (this.planned && (!seam || seam.key !== this.planned.key) && now < this.planned.whenA - 0.1) {
      this.unplan();
    }

    const time = this.songTime();
    if (this.seamTailEnd !== null && now >= this.seamTailEnd) this.seamTailEnd = null;
    const inSeam = (!!this.planned && now >= this.planned.whenA) || this.seamTailEnd !== null;
    this.update({
      position: current.position,
      songTime: time,
      inSeam,
      seamTail: this.seamTailEnd !== null && !(this.planned && now >= this.planned.whenA),
      seamAt: seam?.status === 'ready' ? (seam.a_source_start ?? null) : null,
      nextReady: seam?.status === 'ready',
    });

    if (now - this.savedAt > SAVE_EVERY) {
      this.savedAt = now;
      saveResume({ songId: current.songId, position: current.position, time });
    }

    if (!nextItem) {
      if (now > current.startedAt + (current.duration - current.offset)) {
        listenEnded(current.songId, 'complete', this.heardOf(current), time);
        this.stopAll();
        if (this.timer !== null) {
          window.clearInterval(this.timer);
          this.timer = null;
        }
        this.update({ phase: 'idle', songTime: 0, inSeam: false, seamAt: null });
      }
      return;
    }
    if (seam) this.requestSeam(nextItem, seam);
    this.watchForPassing(nextItem, seam, time, inSeam);
    if (!this.planned && seam?.status === 'ready') {
      this.loadSong(nextItem.song_id).catch(() => { /* warming the next song is a head start; playing it loads it again and reports a failure */ });
      void this.plan(current, nextItem, seam);
    }
    const left = current.duration - time;
    if (left < LOAD_NEXT_WITHIN) this.loadSong(nextItem.song_id).catch(() => { /* warming the next song is a head start; playing it loads it again and reports a failure */ });
    // A ready seam may start within the normal fallback window. Give its audio
    // until its actual cue to decode; an early fallback must not steal that cue.
    const upcomingCue = seam?.status === 'ready' && seam.a_source_start !== undefined
      && current.startedAt + seam.a_source_start - current.offset >= now;
    if (!inSeam && !this.planned && !this.ending && !upcomingCue && left < END_FADE + 0.2 && this.state.phase === 'playing') {
      this.ending = true;
      void this.fadeInto(nextItem.position);
    }
  }

  /** A seek or a resume can land past the way out, which can't be used from here. Rather than run
   * on to the end and fade, ask for another way out further on. */
  private watchForPassing(nextItem: MixItem, seam: SeamState | undefined, time: number, inSeam: boolean) {
    if (seam?.status !== 'ready' || seam.a_source_start === undefined || time <= seam.a_source_start + 0.5) return;
    if (this.planned || inSeam || this.ending || this.state.phase !== 'playing' || this.passed.has(seam.key)) return;
    this.passed.add(seam.key);
    post<{ moved: boolean }>(`/mix/${nextItem.position}/leave-later`, { after: time })
      .then(({ moved }) => {
        if (!moved) return;
        this.update({ notice: 'That transition has gone by, so SelectaDJ is making another further on.' });
        this.refreshMix();
      })
      .catch(() => { /* with no later way out, the song fades at its end as usual */ });
  }

  private async plan(current: Current, nextItem: MixItem, seam: SeamState) {
    if (this.planned || seam.a_source_start === undefined) return;
    const context = this.audio();
    let clipBuffer: AudioBuffer;
    let nextBuffer: AudioBuffer;
    try {
      [clipBuffer, nextBuffer] = await Promise.all([this.loadClip(seam.key), this.loadSong(nextItem.song_id)]);
    } catch {
      return;
    }
    if (this.planned || this.current !== current) return;
    const liveMix = this.getMix();
    const livePosition = audiblePosition(liveMix, current.songId, current.position);
    const liveNext = liveMix[livePosition + 1];
    if (livePosition < 0 || liveNext?.song_id !== nextItem.song_id
      || liveNext.seam?.state.key !== seam.key
      || (liveNext.seam.state.status !== 'ready' && this.watchedState?.key !== seam.key)) return;
    const whenA = current.startedAt + (seam.a_source_start - current.offset);
    // Web Audio schedules against its own clock. Do not reject decoded audio
    // merely because it arrived inside an arbitrary quarter-second margin.
    if (whenA < context.currentTime || (this.seamTailEnd !== null && whenA < this.seamTailEnd)) return; // Never play a transition off its cue.
    const clip = this.layer(clipBuffer);
    clip.gain.gain.setValueAtTime(0, whenA);
    clip.gain.gain.linearRampToValueAtTime(1, whenA + SEAM_FADE);
    clip.source.start(whenA);
    current.gain.gain.setValueAtTime(1, whenA);
    current.gain.gain.linearRampToValueAtTime(0, whenA + SEAM_FADE);
    current.source.stop(whenA + SEAM_FADE + 0.02);

    const clipEnd = whenA + clipBuffer.duration;
    clip.gain.gain.setValueAtTime(1, clipEnd - SEAM_FADE);
    clip.gain.gain.linearRampToValueAtTime(0, clipEnd);
    const after = this.layer(nextBuffer);
    const offset = Math.max(0, (seam.b_source_end ?? 0) - SEAM_FADE);
    after.gain.gain.setValueAtTime(0, clipEnd - SEAM_FADE);
    after.gain.gain.linearRampToValueAtTime(1, clipEnd);
    after.source.start(clipEnd - SEAM_FADE, offset);
    this.planned = {
      whenA,
      clip,
      key: seam.key,
      switchAt: seam.switch_at ?? 0,
      next: {
        ...after,
        songId: nextItem.song_id,
        position: nextItem.position,
        startedAt: clipEnd - SEAM_FADE,
        offset,
        duration: nextBuffer.duration,
      },
    };
  }

  /** Nothing ready in time: bring the next song in over the end of this one. */
  private async fadeInto(position: number) {
    const item = this.getMix()[position];
    const current = this.current;
    if (!item || !current) return;
    const context = this.audio();
    let buffer: AudioBuffer;
    try {
      buffer = await this.loadSong(item.song_id);
    } catch {
      // A failed download from an older playback session must not skip or stop
      // the song the listener has since chosen.
      if (this.current !== current || this.planned) return;
      if (this.getMix()[position]?.song_id !== item.song_id) {
        this.ending = false;
        return;
      }
      const following = this.getMix()[position + 1];
      if (following) {
        this.update({ notice: `${item.title} wouldn’t load, so this skipped it.` });
        await this.fadeInto(position + 1);
      } else {
        this.stopAll();
        this.update({ phase: 'idle', notice: `${item.title} wouldn’t load, so the mix stopped here.` });
      }
      return;
    }
    if (this.current !== current || this.planned) return;
    const liveMix = this.getMix();
    const livePosition = audiblePosition(liveMix, current.songId, current.position);
    // a playing song that was removed keeps its old place, which the following song now holds
    const gone = livePosition < 0;
    if (liveMix[position]?.song_id !== item.song_id || (gone ? position < current.position : position <= livePosition)) {
      this.ending = false;
      // The mix can be compacted while the fallback audio is loading (for
      // example when the song that is still sounding is removed). Re-evaluate
      // the successor immediately instead of waiting for the interval tick;
      // otherwise the old position can consume the whole end-of-song window.
      this.tick();
      return;
    }
    // Rendering can finish while the fallback song downloads. Let the next tick
    // schedule that seam instead of committing a competing fade.
    const listedSeam = gone ? undefined : liveMix[livePosition + 1]?.seam?.state;
    const liveSeam = this.watchedState?.key === listedSeam?.key ? this.watchedState : listedSeam;
    if (liveSeam?.status === 'ready' && liveSeam.a_source_start !== undefined
      && current.startedAt + liveSeam.a_source_start - current.offset >= context.currentTime) {
      this.ending = false;
      return;
    }
    const playing = this.layer(buffer);
    const at = Math.max(context.currentTime + 0.05, current.startedAt + (current.duration - current.offset) - END_FADE);
    current.gain.gain.cancelScheduledValues(at);
    current.gain.gain.setValueAtTime(1, at);
    current.gain.gain.linearRampToValueAtTime(0, at + END_FADE);
    try {
      current.source.stop(at + END_FADE + 0.05);
    } catch {
      /* outgoing source may already have ended */
    }
    playing.gain.gain.setValueAtTime(0, at);
    playing.gain.gain.linearRampToValueAtTime(1, at + END_FADE);
    playing.source.start(at);
    listenEnded(current.songId, 'complete', this.heardOf(current, at), current.offset + Math.max(0, at - current.startedAt));
    this.current = { ...playing, songId: item.song_id, position, startedAt: at, offset: 0, duration: buffer.duration };
    listenStarted(item.song_id, 0, this.heard.get(item.song_id) ?? 0);
    this.requested.clear();
    this.ending = false;
    this.update({
      position,
      duration: buffer.duration,
      notice: 'That seam wasn’t ready in time, so this one faded in.',
    });
  }
}
