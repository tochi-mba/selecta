import { NamedStems, pageSeparator, STEM_MODEL_ARTEFACT, stemsRunHere, type StemSet } from '../dsp/stems';
import { stereoSingingSpans } from '../dsp/stemMoves/voice';
import { flagOn } from '../flags';
import type { StudioSong, StudioStems } from './deviceStudio';
import { stemsFlagOn, stemsLicenceHold } from './stems/flag';

/** The device studio's stems (cloud.device_render with cloud.browser_stems): the voices of the
 * windows a mashup or vocals out names, split on this device (dsp/stems/named.ts) in the page's one
 * stem worker (dsp/stems/shared.ts), and who sings in the windows the player split ahead
 * (usePlayerStems), for every take's audit. Only with stems on, their licence cleared and a model
 * published; each split also waits for this device's own evidence (dsp/stems/deviceGate.ts). No
 * audio leaves the device: the song's decode goes in, its voice comes out, and both stay here.
 * Null when stems are off. */
export function studioStems({ workspaceId, aheadStems }: {
  workspaceId: string;
  /** The stems the player split ahead for a song's last or first stretch, from the cache only. */
  aheadStems?: (songId: number, part: 'tail' | 'head') => Promise<StemSet | null>;
}): StudioStems | null {
  const artefact = STEM_MODEL_ARTEFACT;
  if (!stemsFlagOn(flagOn) || stemsLicenceHold() || !artefact) return null;
  const named = new NamedStems({
    separate: pageSeparator(artefact.sha256),
    canRun: () => {
      const here = stemsRunHere();
      return here.supported ? { ok: true } : { ok: false, why: here.reason };
    },
    scope: () => ({ workspaceId, shared: flagOn('cloud.content_cache') }),
  });
  return {
    cannotSplit: () => named.cannotSplit(),
    voice: (song: StudioSong, audio, window, signal) => named.voice({ songId: song.songId, contentSha256: song.sha }, audio, window, signal),
    heard: aheadStems
      ? async (song, part) => {
        const set = await aheadStems(song.songId, part);
        if (!set) return null;
        const from = set.startMs / 1000;
        return { from, to: set.endMs / 1000, spans: stereoSingingSpans(set.stems.vocals, from, set.sampleRate) };
      }
      : undefined,
    clear: () => named.clear(),
  };
}
