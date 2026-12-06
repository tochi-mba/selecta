/** Whether this browser plays the compressed copies (cloud.data_saver, src/selecta/hosted_lite.py)
 * at their source's sample positions.
 *
 * A song's copy has to meet its transition's copy where the lossless files meet, so the decoder
 * must drop the encoder's delay at the start (the OpusHead pre-skip, 312 samples, 6.5 ms) and
 * stop at the stream's exact length (the last page's granule position). PROBE is a tiny Ogg Opus
 * file made as play.lite makes copies (ffmpeg's libopus): 4,807 samples at 48 kHz of a quiet tone,
 * not a whole number of 20 ms frames. A browser that decodes it to exactly that length honours
 * both; one that decodes it longer, or cannot decode Ogg Opus at all (older Safari), plays the
 * lossless files instead. Checked once per player, on the playing context's own decoder. */

const PROBE = 'T2dnUwACAAAAAAAAAAAAAAAAAAAAABzVxfcBE09wdXNIZWFkAQI4AYC7AAAAAABPZ2dTAAAAAAAAAAAAAAAAAAABAAAASZW+VAEuT3B1c1RhZ3MGAAAAZmZtcGVnAQAAABQAAABlbmNvZGVyPUxhdmMgbGlib3B1c09nZ1MABP8TAAAAAAAAAAAAAAIAAADM8w2vBlNHR0ZIPXyH/LhSvza88zojDxSdCHgxhn9u8ZXqxfMoDIVYyi+btNtzSXYonZ1h83Cgr5xtYqo604ypKJdgNt+r0BRNqZ6DTbJ0CeJ2tx04lEXTRnK0ZjNlfIf/TR8nwtZQ758D/VHEt7RqpHPpRSsP20qfolxGakBf4ZNhxUd6XqYLa31Yd3Q4zIgf5HCo4Vc9vlHS96572uWuA84uw/p8iAJiWiC2eRgbBzeUDbaIKBQcsrCBGwdzOFQrRHxelEFq1y3So1gczrxEXsS+qBoU4TvvUQZqwPBEs6YjM79I4RXeEsPACnyIAmJaILZ5GBl+HfIez16zh/tNBZbALd8q70fzKQme/4GOsGtoUg4HLT15vwFqOAwH5GmIVgFI+7Em9swkvCQdsFNSvAp8iAJiWiC2eRgWv8Bftoiyu4i9mc1O0uN/UYW1rZGkNMUtmB7Et1u06q0S0TWWsIB6rmkAtNeJ2K0L/RQp5jliSg0yrOYWAAp8iAHFkdK5MQVISlJpqSVuYkHnb0Tf/Gj0Ujvvxb5SpCOsLZ4TukAyc/1CxDy1D1rohO+NfjEzpip8AP2w';
export const PROBE_SAMPLES = 4807;
export const PROBE_RATE = 48_000;

type Decoded = { length?: number; duration: number; sampleRate: number };

export function probeBytes(): ArrayBuffer {
  const text = atob(PROBE);
  const bytes = new Uint8Array(text.length);
  for (let at = 0; at < text.length; at += 1) bytes[at] = text.charCodeAt(at);
  return bytes.buffer;
}

/** True when `decode` gives the probe back at its exact length, counted at the rate it decodes
 * at (within the sample resampling rounds). */
export async function playsLite(decode: (bytes: ArrayBuffer) => Promise<Decoded | null>): Promise<boolean> {
  try {
    const audio = await decode(probeBytes());
    if (!audio || !(audio.sampleRate > 0)) return false;
    const length = audio.length ?? Math.round(audio.duration * audio.sampleRate);
    return Math.abs(length - (PROBE_SAMPLES * audio.sampleRate) / PROBE_RATE) <= 1.5;
  } catch {
    return false;
  }
}
