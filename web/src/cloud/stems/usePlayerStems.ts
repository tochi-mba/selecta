import { useEffect, useMemo } from 'react';
import {
  armCrashGuard,
  disarmCrashGuard,
  measureStemsHere,
  pageSeparator,
  STEM_MODEL_ARTEFACT,
  StemPrefetcher,
  stemSpeedHere,
  stemsRunHere,
  watchBattery,
  type StemSeparator,
} from '../../dsp/stems';
import { flagOn } from '../../flags';
import type { MediaResolver, ResolvedTrack } from '../../media';
import { stemsFlagOn, stemsLicenceHold } from './flag';

/** The content hash of the song's own file on this device, when that is what answered: never a
 * hosted copy, nor another version's file. `proven` also asks that the workspace has proven the
 * hash already, before the bytes are read. */
export function ownFileSha(track: ResolvedTrack | null, songId: number, proven: boolean): string | null {
  if (!track || (track.source ?? 'device') !== 'device' || track.held?.songId !== songId) return null;
  return proven && !track.held.proven ? null : track.held.sha;
}

/** The player's stem prefetcher (cloud.browser_stems): splits the windows the next transitions
 * need while each song plays. Only with the flag on, the stem model's licence cleared and a model
 * published, and only on a device whose own evidence passes (dsp/stems/deviceGate.ts): the
 * verified file, a clear crash guard and its benchmark; low battery and a thermal slowdown pause
 * it. A device that has the splitter but no measurement measures itself once (one segment
 * through the real worker) as a song starts, then the windows its gate skipped are queued again.
 * Null when stems are off. */
export function usePlayerStems({ workspaceId, resolver, mix, position }: {
  workspaceId: string;
  resolver: () => Promise<MediaResolver | null>;
  mix: readonly { song_id: number; duration: number }[];
  position: number;
}): StemPrefetcher | null {
  // the worker starts with the first split (the benchmark or a window), not with the page, so a
  // device that never splits never runs one; the device studio's named windows take turns in the
  // same worker (dsp/stems/shared.ts)
  const separate = useMemo<StemSeparator | null>(() => {
    const artefact = STEM_MODEL_ARTEFACT;
    if (!stemsFlagOn(flagOn) || stemsLicenceHold() || !artefact) return null;
    let bound: StemSeparator | null = null;
    return (channels, options) => {
      bound ??= pageSeparator(artefact.sha256);
      return bound(channels, options);
    };
  }, []);
  const prefetcher = useMemo(() => {
    if (!separate) return null;
    return new StemPrefetcher({
      separate,
      canRun: () => {
        const here = stemsRunHere();
        return here.supported ? { ok: true } : { ok: false, why: here.reason };
      },
      expectedSecondsPerAudioSecond: stemSpeedHere(),
      getAudio: async (songId) => {
        const track = await (await resolver())?.(songId);
        if (!track || typeof OfflineAudioContext === 'undefined') return null;
        const audio = await new OfflineAudioContext(2, 1, 44100).decodeAudioData(await track.data());
        // the bytes just read are proven to be this file (checked against its hash, or hashed by
        // this visit's import); a hosted copy never is
        return { audio, sha: flagOn('cloud.shared_stems') ? ownFileSha(track, songId, false) : null };
      },
      scope: () => ({ workspaceId, shared: flagOn('cloud.content_cache') }),
      // cloud.shared_stems: stems another account on this browser split for the same file are
      // read by its hash, only once this workspace has proven it holds that file (ADR-0469)
      provenHash: async (songId) => {
        if (!flagOn('cloud.shared_stems')) return null;
        return ownFileSha(await (await resolver())?.(songId).catch(() => null) ?? null, songId, true); // a song that will not resolve has no proven hash
      },
      guard: { arm: () => armCrashGuard(), disarm: () => disarmCrashGuard() },
    });
  }, [separate, workspaceId, resolver]);
  useEffect(() => () => prefetcher?.dispose(), [prefetcher]);
  useEffect(() => {
    if (!prefetcher) return undefined;
    let gone = false;
    let stop: (() => void) | null = null;
    void watchBattery((reason) => (reason ? prefetcher.pause('battery', reason) : prefetcher.resume('battery')))
      .then((unsubscribe) => (gone ? unsubscribe() : (stop = unsubscribe)));
    return () => {
      gone = true;
      stop?.();
    };
  }, [prefetcher]);
  // each time a new song starts here, prepare the stems the next transitions will need
  useEffect(() => {
    prefetcher?.plan(mix.map((item) => ({ songId: item.song_id, durationS: item.duration })), position);
  }, [prefetcher, position, mix]);
  useEffect(() => {
    if (!prefetcher || !separate) return undefined;
    let gone = false;
    void measureStemsHere(separate).then(() => {
      if (gone) return;
      prefetcher.setExpectedSpeed(stemSpeedHere());
      prefetcher.retrySkipped();
    });
    return () => {
      gone = true;
    };
  }, [prefetcher, separate, position]);
  return prefetcher;
}
