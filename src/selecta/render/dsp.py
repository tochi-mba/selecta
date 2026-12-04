"""Offline signal processing.

Nothing here runs live, which is the point. Filters are zero phase, so a band split with neutral
gains gives back the input exactly. That keeps seams with native playback invisible, which a
real-time mixer's EQ can't do.
"""

from __future__ import annotations

import numpy as np
import pedalboard
import soxr

from selecta.config import SAMPLE_RATE

LOW_SPLIT_HZ = 200.0
HIGH_SPLIT_HZ = 2500.0

_ENV_HOP = 128
_ENV_HOP_TIME = _ENV_HOP / SAMPLE_RATE


def zero_phase_lowpass(audio: np.ndarray, cutoff_hz: float) -> np.ndarray:
    """A second-order Butterworth run both ways: 24 dB per octave with no phase shift."""
    from scipy.signal import butter, sosfiltfilt

    sos = butter(2, cutoff_hz, btype="lowpass", fs=SAMPLE_RATE, output="sos")
    return sosfiltfilt(sos, audio, axis=0).astype(np.float32)


def zero_phase_highpass(audio: np.ndarray, cutoff_hz: float) -> np.ndarray:
    """The exact complement of the lowpass, so the two always sum back to the input."""
    return audio - zero_phase_lowpass(audio, cutoff_hz)


BRAKE_POWER = 2.0
BRAKE_FLOOR = 0.08
"""Today's brake: a motor switched off, speed `1 - 0.92 u^2`, ending at 0.08x."""


def vinyl_brake(
    audio: np.ndarray,
    start_s: float,
    end_s: float,
    power: float = BRAKE_POWER,
    floor: float = BRAKE_FLOOR,
) -> np.ndarray:
    """Turntable varispeed brake over `[start_s, end_s]`. Drops both speed and pitch together,
    speed `1 - (1 - floor) u^power` (so 1.0x down to `floor`), leaving audio outside the window
    untouched. The default is a motor switched off (quadratic); a power of 1 is a hand stopping
    the platter evenly, 3 a slow motor that holds its speed, then falls late."""
    lo = max(0, int(round(start_s * SAMPLE_RATE)))
    hi = min(audio.shape[0], int(round(end_s * SAMPLE_RATE)))
    span = hi - lo
    if span <= 4:
        return audio
    out = audio.copy()
    u = np.linspace(0.0, 1.0, span, dtype=np.float64)
    if power == BRAKE_POWER and floor == BRAKE_FLOOR:
        # Integral of speed v(u) = 1 - 0.92 * u^2 over [0, u]
        pos = lo + span * (u - (0.92 / 3.0) * (u**3))
    else:
        pos = lo + span * (u - ((1.0 - floor) / (power + 1.0)) * (u ** (power + 1.0)))
    idx = np.arange(audio.shape[0], dtype=np.float64)
    for ch in range(audio.shape[1]):
        out[lo:hi, ch] = np.interp(pos, idx, audio[:, ch]).astype(np.float32)
    return out


BACKSPIN_ATTACK = 0.06
"""Share of the spin the hand takes to get the record going backwards (about 30 ms at 128 BPM)."""
BACKSPIN_FADE_FROM = 0.75
"""Share of the spin after which it fades out, as the fader comes down for the next record."""
BACKSPIN_LEVEL = 0.8
"""A spin's level against the record playing: read fast, its lows move up where ears are keener."""
BACKSPIN_MOST_HZ = 16000.0
BACKSPIN_ALIAS = 0.45
"""Audio read faster than real speed is low-passed first, to this share of the sample rate over
the speed, so nothing folds back down as it is sped up."""


BACKSPIN_MOST_DRAG = 0.5
"""A hand drag takes at most half the spin, so the throw always has room."""


def _spin_path(span: int, back_samples: float, drag: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
    """For each of a spin's `span` output samples, how far back it reads (in samples) and how
    fast (samples per sample). The hand stops the record dead and throws it backwards: the speed
    rises from nothing over `BACKSPIN_ATTACK` and dies away as the platter slows, so the path is
    (1 - (1 - u)^3)(1 - e^(-u/attack)), scaled to end exactly `back_samples` back.

    With a `drag` (a share of the spin, at most `BACKSPIN_MOST_DRAG`), the hand first drags the
    record to a stop: it plays on forwards for the first `floor(drag * span)` samples, slowing
    evenly from real speed to nothing (half that many samples forwards, read as a negative
    distance back), then is thrown from where it stopped, `back_samples` back from there."""
    split = int(np.floor(min(max(drag, 0.0), BACKSPIN_MOST_DRAG) * span))
    if split > 0:
        t = np.arange(split, dtype=np.float64) / split
        forward = split * (t - t * t / 2.0)
        thrown, thrown_speed = _spin_path(span - split, back_samples)
        distance = np.concatenate((-forward, thrown - split / 2.0))
        return distance, np.concatenate((1.0 - t, thrown_speed))
    u = np.linspace(0.0, 1.0, span, dtype=np.float64)
    rise = 1.0 - np.exp(-u / BACKSPIN_ATTACK)
    turn = 1.0 - (1.0 - u) ** 3
    shape = turn * rise
    slope = 3.0 * (1.0 - u) ** 2 * rise + turn * np.exp(-u / BACKSPIN_ATTACK) / BACKSPIN_ATTACK
    scale = back_samples / float(shape[-1])
    return shape * scale, slope * (scale / (span - 1))


def backspin(
    audio: np.ndarray, start_s: float, end_s: float, back_s: float, drag: float = 0.0
) -> np.ndarray:
    """The record spun backwards over `[start_s, end_s]`: from `start_s` the audio is read in
    reverse, `back_s` seconds of it by `end_s`, fast then slowing, and silent after `end_s` (the
    next record takes over there). Its level follows the platter as a cartridge's does, down
    with the square root of the speed below real speed (so the hand stopping the record is a
    dip, not a click), at `BACKSPIN_LEVEL`, fading out over its last quarter. What is read
    faster than real speed is low-passed first by a bank of fixed zero-phase filters
    (`_filter_bank`, as `sweep_filter`), each output sample crossfaded from the two members
    around its own speed's cutoff, so the spin can't alias or click. Audio before `start_s` is
    untouched. A `drag` share first drags the record forwards to a stop by hand (`_spin_path`),
    its level falling with its speed, before the throw."""
    lo = max(0, int(round(start_s * SAMPLE_RATE)))
    hi = min(audio.shape[0], int(round(end_s * SAMPLE_RATE)))
    span = hi - lo
    back = min(back_s * SAMPLE_RATE, lo - 2.0)
    if span <= 4 or back <= 1.0:
        return audio
    distance, speed = _spin_path(span, back, drag)
    first = max(0, int(np.floor(lo - float(np.max(distance)))) - 1)
    ahead = max(0, int(np.ceil(-float(np.min(distance)))))
    region = audio[first : lo + 2 + ahead]
    cutoffs = np.minimum(BACKSPIN_MOST_HZ, BACKSPIN_ALIAS * SAMPLE_RATE / np.maximum(speed, 1.0))
    centres, bank = _filter_bank(region, cutoffs, highpass=False)
    where = np.interp(np.log(cutoffs), np.log(centres), np.arange(centres.size, dtype=np.float64))
    lower = np.minimum(where.astype(int), centres.size - 2)
    fraction = (where - lower).astype(np.float32)
    reads = (lo - first) - distance
    index = np.arange(region.shape[0], dtype=np.float64)
    u = np.linspace(0.0, 1.0, span, dtype=np.float64)
    fade = np.clip((u - BACKSPIN_FADE_FROM) / (1.0 - BACKSPIN_FADE_FROM), 0.0, 1.0)
    level = BACKSPIN_LEVEL * np.sqrt(np.minimum(speed, 1.0)) * np.cos(fade * np.pi / 2)
    gain = level.astype(np.float32)
    picks = np.arange(span)
    out = audio.copy()
    out[hi:] = 0.0
    for ch in range(audio.shape[1]):
        read = np.stack([np.interp(reads, index, member[:, ch]) for member in bank])
        read = read.astype(np.float32)
        spun = read[lower, picks] * (1.0 - fraction) + read[lower + 1, picks] * fraction
        out[lo:hi, ch] = spun * gain
    return out


def reverse_swell(
    audio: np.ndarray,
    at_s: float,
    beat_s: float,
    decay_seconds: float,
    damping: float,
    wet: float,
    return_highpass_hz: float,
    fade_s: float = 0.005,
) -> np.ndarray:
    """A reverse reverb: the beat landing at `at_s` reversed, through a room (`reverb_tail`),
    reversed back, so its reverb swells up out of nothing and ends exactly at `at_s`, where the
    beat itself lands. The swell alone, as long as `audio`, high-passed by the room's return,
    with a `fade_s` fade ending on `at_s` so it stops without a click. `wet` is how loud its
    last half beat is against the beat itself (both as root mean square), so a beat with
    little above the return's high-pass still swells up to be heard."""
    out = np.zeros_like(audio)
    at = int(round(at_s * SAMPLE_RATE))
    size = int(round(beat_s * SAMPLE_RATE))
    if size <= 0 or at <= 0 or at >= audio.shape[0]:
        return out
    room = room_response(decay_seconds, damping).shape[0]
    send = np.zeros((size + room, audio.shape[1]), dtype=np.float32)
    hit = audio[at : at + size]
    # reversed, the beat's first sample sits at size - 1; the tail after it, reversed back, is
    # what rises into the landing
    send[size - hit.shape[0] : size] = hit[::-1]
    tail = reverb_tail(send, decay_seconds, damping, 1.0, return_highpass_hz)
    rise = tail[::-1][:room]
    top = min(room, max(1, size // 2))
    rise_level = float(np.sqrt(np.mean(np.square(rise[-top:], dtype=np.float64))))
    hit_level = float(np.sqrt(np.mean(np.square(hit, dtype=np.float64))))
    if rise_level <= 0.0 or hit_level <= 0.0:
        return out
    rise = rise * np.float32(wet * hit_level / rise_level)
    begin = at - room
    out[max(begin, 0) : at] = rise[max(0, -begin) :]
    ramp = min(at, int(round(fade_s * SAMPLE_RATE)))
    if ramp > 1:
        closing = np.cos(np.linspace(0.0, 1.0, ramp, dtype=np.float64) * np.pi / 2)
        out[at - ramp : at] *= closing.astype(np.float32)[:, None]
    return out


def split_bands(audio: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Three bands that sum to the input exactly."""
    low = zero_phase_lowpass(audio, LOW_SPLIT_HZ)
    high = zero_phase_highpass(audio, HIGH_SPLIT_HZ)
    return low, audio - low - high, high


def _filter_bank(
    audio: np.ndarray, cutoffs: np.ndarray, highpass: bool
) -> tuple[np.ndarray, list[np.ndarray]]:
    low = float(np.min(cutoffs))
    high = float(np.max(cutoffs))
    count = max(2, int(np.ceil(np.log2(max(high / max(low, 1.0), 1.01)) * 3)) + 1)
    centres = np.geomspace(max(low, 10.0), min(high, SAMPLE_RATE * 0.45), count)
    filter_fn = zero_phase_highpass if highpass else zero_phase_lowpass
    return centres, [filter_fn(audio, float(c)) for c in centres]


def sweep_filter(audio: np.ndarray, cutoffs: np.ndarray, highpass: bool) -> np.ndarray:
    """A moving filter, built by crossfading a bank of fixed zero-phase filters.

    A filter whose coefficients change while it runs can click. These bank members are all in
    phase with each other, so crossfading between them can't.
    """
    centres, bank = _filter_bank(audio, cutoffs, highpass)
    positions = np.interp(
        np.log(np.maximum(cutoffs, 1.0)), np.log(centres), np.arange(centres.size)
    )
    lower = np.minimum(positions.astype(int), centres.size - 2)
    fraction = (positions - lower)[:, None].astype(np.float32)
    stack = np.stack(bank)
    samples = np.arange(audio.shape[0])
    return stack[lower, samples] * (1.0 - fraction) + stack[lower + 1, samples] * fraction


def echo_tail(
    send: np.ndarray,
    delay_seconds: float,
    feedback: float,
    wet: float,
    return_highpass_hz: float,
    damp_lowpass_hz: float,
    total: int,
) -> np.ndarray:
    """Repeats only, each one a little darker, the way a tape delay loses top end."""
    delay = int(round(delay_seconds * SAMPLE_RATE))
    tail = np.zeros((total, 2), dtype=np.float32)
    voice = send
    gain = wet
    while gain > 0.01:
        tail_end = min(total, send.shape[0] + delay)
        length = tail_end - delay
        if length <= 0:
            break
        voice = zero_phase_lowpass(voice, damp_lowpass_hz)
        tail[delay : delay + length] += voice[:length] * gain
        gain *= feedback
        delay += int(round(delay_seconds * SAMPLE_RATE))
    return zero_phase_highpass(tail, return_highpass_hz)


def room_response(decay_seconds: float = 2.2, damping: float = 0.45, seed: int = 11) -> np.ndarray:
    """A synthetic hall: decaying noise, different in each ear, with highs dying first.

    Comb-filter reverbs ring at fixed pitches, which sits badly on a full mix. Decaying noise has
    no pitch of its own, so it adds space without adding a tone.
    """
    length = int(decay_seconds * 1.5 * SAMPLE_RATE)
    rng = np.random.default_rng(seed)
    noise = rng.standard_normal((length, 2)).astype(np.float32)
    low = zero_phase_lowpass(noise, 700.0)
    high = noise - low
    time = np.arange(length, dtype=np.float32) / SAMPLE_RATE
    # -60 dB at decay_seconds; highs decay faster the more damping there is
    low_decay = np.exp(-6.91 * time / decay_seconds)[:, None]
    high_decay = np.exp(-6.91 * time / (decay_seconds * max(1.0 - damping, 0.1)))[:, None]
    response = low * low_decay + high * high_decay
    onset = int(0.012 * SAMPLE_RATE)
    response[:onset] *= np.linspace(0.0, 1.0, onset, dtype=np.float32)[:, None]
    response /= np.sqrt(np.sum(response**2, axis=0, keepdims=True)) + 1e-9
    predelay = np.zeros((int(0.015 * SAMPLE_RATE), 2), dtype=np.float32)
    return np.concatenate((predelay, response))


def reverb_tail(
    send: np.ndarray, decay_seconds: float, damping: float, wet: float, return_highpass_hz: float
) -> np.ndarray:
    from scipy.signal import fftconvolve

    response = room_response(decay_seconds, damping)
    tail = fftconvolve(send, response, axes=0)[: send.shape[0]]
    return zero_phase_highpass(tail.astype(np.float32) * wet, return_highpass_hz)


def true_peaks(audio: np.ndarray) -> np.ndarray:
    """Per-sample peak including what happens between samples, read at four times the rate."""
    fine = np.abs(soxr.resample(audio, SAMPLE_RATE, SAMPLE_RATE * 4, quality="HQ"))
    usable = min(fine.shape[0] // 4, audio.shape[0])
    return fine[: usable * 4].reshape(usable, 4, audio.shape[1]).max(axis=(1, 2))


def limit(
    audio: np.ndarray,
    ceiling_db: float = -1.1,
    release_ms: float = 80.0,
    span: tuple[int, int] | None = None,
    edge: int = 0,
) -> np.ndarray:
    """A look-ahead limiter that leaves anything under the ceiling sample-identical.

    With `span` (first sample, one past the last) only peaks inside it are held down: the gain is
    exactly 1 from one window (`release_ms`) beyond it, and exactly 1 on the first and last `edge`
    samples, eased in over one window after them, so a clip's ends stay the songs themselves
    (`render.limit_span`)."""
    ceiling = 10.0 ** (ceiling_db / 20.0)
    peak = true_peaks(audio)
    if peak.size < audio.shape[0]:
        peak = np.pad(peak, (0, audio.shape[0] - peak.size), mode="edge")
    peak = np.maximum(peak, np.max(np.abs(audio), axis=1))
    needed = np.minimum(1.0, ceiling / np.maximum(peak, 1e-9))
    count = needed.shape[0]
    if span is not None:
        lo, hi = max(0, min(count, span[0])), max(0, min(count, span[1]))
        needed[:lo] = 1.0
        needed[max(lo, hi) :] = 1.0
    if count == 0 or needed.min() >= 1.0:
        return audio
    from scipy.ndimage import minimum_filter1d, uniform_filter1d

    hold = max(3, int(release_ms / 1000 * SAMPLE_RATE)) | 1
    held = minimum_filter1d(needed, size=hold, mode="nearest")
    smooth = uniform_filter1d(held, size=hold, mode="nearest")
    gain = np.minimum(smooth, needed)
    if span is not None:
        gain[: max(0, lo - hold)] = 1.0
        gain[min(count, hi + hold) :] = 1.0
        index = np.arange(count, dtype=np.float64)
        ease = np.clip(np.minimum(index - edge, count - 1 - edge - index) / hold, 0.0, 1.0)
        eased = (1.0 - (1.0 - gain.astype(np.float64)) * ease).astype(np.float32)
        gain = np.where(ease < 1.0, eased, gain)
    return audio * gain[:, None].astype(np.float32)


def transient_envelope(mono: np.ndarray) -> np.ndarray:
    """Positive changes in short-term level, on a 2.9 ms grid. Peaks mark onsets."""
    change = np.abs(np.diff(mono, prepend=mono[:1]))
    usable = change.size - change.size % _ENV_HOP
    frames = change[:usable].reshape(-1, _ENV_HOP).sum(axis=1)
    logged = np.log1p(frames * 200.0)
    return np.maximum(np.diff(logged, prepend=logged[:1]), 0.0)


def onset_offset(reference: np.ndarray, other: np.ndarray, reach: float = 0.02) -> float | None:
    """How late `other`'s onsets fall against `reference`'s, in seconds, or None if unclear.

    Kicks and snares are what flam audibly, so low-band onsets get a say alongside the
    full-band ones, which hats and consonants otherwise dominate. Two different songs rarely
    correlate cleanly, so a weak peak, or one at the edge of the search, means no answer: a
    wrong nudge does more harm than none.
    """

    def envelope(mono: np.ndarray) -> np.ndarray:
        full = transient_envelope(mono)
        low = transient_envelope(zero_phase_lowpass(mono, 250.0))
        return full / max(float(full.max()), 1e-9) + low / max(float(low.max()), 1e-9)

    env_r, env_o = envelope(reference), envelope(other)
    size = min(env_r.size, env_o.size)
    frames = int(reach / _ENV_HOP_TIME)
    if size <= frames * 4:
        return None
    r = env_r[frames : size - frames]
    r = r - r.mean()
    scores = np.array(
        [
            float(np.dot(r, env_o[frames + lag : size - frames + lag]))
            for lag in range(-frames, frames + 1)
        ]
    )
    best = int(np.argmax(scores))
    if best in (0, scores.size - 1) or scores[best] <= 0:
        return None
    if scores[best] < float(np.median(scores)) * 1.25:
        return None
    lag = float(best - frames)
    left, mid, right = scores[best - 1 : best + 2]
    curve = left - 2 * mid + right
    if abs(curve) > 1e-9:
        lag += 0.5 * (left - right) / curve
    return lag * _ENV_HOP_TIME


def _stretch_lag(
    reference: np.ndarray, actual: np.ndarray, window: float = 2.0, hop: float = 0.5
) -> tuple[np.ndarray, np.ndarray]:
    """Slide windows of the actual envelope against the expected one, and find the offset."""
    reach = int(0.09 / _ENV_HOP_TIME)
    width = int(window / _ENV_HOP_TIME)
    step_frames = int(hop / _ENV_HOP_TIME)
    centres, lags = [], []
    limit_frames = min(reference.size, actual.size)
    for start in range(reach, limit_frames - width - reach, step_frames):
        ref = reference[start : start + width]
        if ref.sum() < 1e-3:
            continue
        ref = ref - ref.mean()
        scores = np.array(
            [
                float(np.dot(ref, actual[start + lag : start + lag + width]))
                for lag in range(-reach, reach + 1)
            ]
        )
        best = int(np.argmax(scores))
        if scores[best] <= 0:
            continue
        lag = best - reach
        if 0 < best < scores.size - 1:
            left, mid, right = scores[best - 1 : best + 2]
            denominator = left - 2 * mid + right
            if abs(denominator) > 1e-9:
                lag += 0.5 * (left - right) / denominator
        centres.append((start + width / 2) * _ENV_HOP_TIME)
        lags.append(lag * _ENV_HOP_TIME)
    return np.asarray(centres), np.asarray(lags)


_SINC_TAPS = 16
_SINC_PHASES = 256


def _sinc_table() -> np.ndarray:
    half = _SINC_TAPS // 2
    table = np.zeros((_SINC_PHASES, _SINC_TAPS), dtype=np.float32)
    window = np.kaiser(_SINC_TAPS * 64 + 1, 8.6)
    for phase in range(_SINC_PHASES):
        fraction = phase / _SINC_PHASES
        x = np.arange(-half + 1, half + 1) - fraction
        positions = (x + half) / _SINC_TAPS * (window.size - 1)
        taper = np.interp(positions, np.arange(window.size), window)
        table[phase] = np.sinc(x) * taper
    return table / table.sum(axis=1, keepdims=True)


_TABLE = _sinc_table()


def fine_warp(audio: np.ndarray, positions: np.ndarray) -> np.ndarray:
    """Read audio at fractional sample positions, with a windowed sinc kernel."""
    half = _SINC_TAPS // 2
    padded = np.pad(audio, ((half, half), (0, 0)))
    output = np.zeros((positions.size, audio.shape[1]), dtype=np.float32)
    chunk = 200_000
    for begin in range(0, positions.size, chunk):
        where = positions[begin : begin + chunk]
        base = np.floor(where).astype(np.int64)
        phase = ((where - base) * _SINC_PHASES).astype(np.int64) % _SINC_PHASES
        kernels = _TABLE[phase]
        indices = base[:, None] + np.arange(1, _SINC_TAPS + 1)
        indices = np.clip(indices, 0, padded.shape[0] - 1)
        output[begin : begin + chunk] = np.einsum("ij,ijk->ik", kernels, padded[indices])
    return output


DRIFT_MOST_RATE = 0.006
"""How fast the drift correction may change its lag, in seconds per second, so its resample stays
within 0.6% of real speed (about 10 cents, at the edge of what is heard in a mix). Real drift asked
for up to 0.47% (the stretch goldens; 0.37% on a real song). Unbounded, the correction followed the
lag measured on a soft intro with few onsets, 72 ms within seconds, and resampled by up to 18%, a
bend of almost three semitones while the songs overlapped: the owner heard it as "the pitch
shift" (reel dj-craft-1, clip 12)."""


def _rate_limited(centres: np.ndarray, lags: np.ndarray, most: float) -> np.ndarray:
    """`lags` changed no faster than `most` seconds per second between neighbouring centres."""
    out = np.asarray(lags, dtype=np.float64).copy()
    for index in range(1, out.size):
        reach = most * float(centres[index] - centres[index - 1])
        out[index] = min(max(out[index], out[index - 1] - reach), out[index - 1] + reach)
    return out


def correct_drift(
    stretched: np.ndarray, expected_envelope: np.ndarray, count: int
) -> tuple[np.ndarray, float]:
    """Remove the slow timing drift Rubber Band leaves behind.

    Rubber Band gets total length right, but beats wander by about 1.3 ms per second inside.
    The drift is measured against where onsets should be, and removed with a resample so small
    (`DRIFT_MOST_RATE`, under 0.6%, about 10 cents) that the pitch is not heard to move.
    """
    from scipy.ndimage import median_filter

    mono = stretched.mean(axis=1)
    actual = transient_envelope(mono)
    centres, lags = _stretch_lag(expected_envelope, actual)
    times = np.arange(count, dtype=np.float64) / SAMPLE_RATE
    if lags.size < 2:
        return stretched[:count], 0.0
    size = min(5, lags.size if lags.size % 2 else lags.size - 1)
    smooth = median_filter(lags, size=size, mode="nearest") if size >= 3 else lags
    smooth = _rate_limited(centres, smooth, DRIFT_MOST_RATE)
    lag_curve = np.interp(times, centres, smooth)
    positions = times * SAMPLE_RATE + lag_curve * SAMPLE_RATE
    positions = np.clip(positions, 0, stretched.shape[0] - 1)
    return fine_warp(stretched, positions), float(np.max(np.abs(smooth)))


def stretch_to_warp(
    source: np.ndarray,
    warp_output: np.ndarray,
    warp_source: np.ndarray,
    source_start: float,
    semitones: float = 0.0,
    preserve_formants: bool = True,
) -> tuple[np.ndarray, float]:
    """Stretch so each matched source point lands on its output time.

    `source` begins at `source_start` seconds of the song and must cover the warp plus context.
    Returns audio for the warp's output span, and the drift that had to be corrected, in seconds.
    `semitones` moves the pitch in the same Rubber Band pass and leaves every beat where the warp
    puts it (a key move, `render.script.KeyMove`; a mashup's voice); `preserve_formants` keeps the
    voice's formants where they were, so a moved voice keeps its own timbre.
    """
    context = 0.5
    first_source = warp_source[0] - context
    last_source = warp_source[-1] + context
    begin = int(round((first_source - source_start) * SAMPLE_RATE))
    end = int(round((last_source - source_start) * SAMPLE_RATE))
    segment = source[max(begin, 0) : end]

    segment_times = source_start + (max(begin, 0) + np.arange(segment.shape[0])) / SAMPLE_RATE
    slopes = np.diff(warp_source) / np.diff(warp_output)
    edges = np.searchsorted(warp_source, segment_times, side="right") - 1
    ratio = slopes[np.clip(edges, 0, slopes.size - 1)].astype(np.float64)

    # the formants are said, never left to pedalboard's default; the browser's pitch shifter keeps
    # them too (web/src/dsp/render/pitchShift.ts)
    moved = (
        {"pitch_shift_in_semitones": float(semitones), "preserve_formants": bool(preserve_formants)}
        if semitones
        else {}
    )
    stretched = pedalboard.time_stretch(
        segment.T.astype(np.float32),
        SAMPLE_RATE,
        stretch_factor=ratio,
        high_quality=True,
        transient_mode="crisp",
        **moved,
    ).T

    per_sample = 1.0 / ratio / SAMPLE_RATE
    output_position = np.concatenate(([0.0], np.cumsum(per_sample)))
    head = output_position[int(round((warp_source[0] - segment_times[0]) * SAMPLE_RATE))]
    count = int(round((warp_output[-1] - warp_output[0]) * SAMPLE_RATE))

    source_envelope = transient_envelope(segment.mean(axis=1))
    frame_times = np.arange(source_envelope.size) * _ENV_HOP_TIME
    target_frames = np.interp(
        frame_times * SAMPLE_RATE, np.arange(output_position.size), output_position
    )
    expected = np.zeros(int(stretched.shape[0] / _ENV_HOP) + 2)
    slots = np.clip((target_frames / _ENV_HOP_TIME).astype(int), 0, expected.size - 1)
    np.maximum.at(expected, slots, source_envelope)

    head_samples = int(round(head * SAMPLE_RATE))
    corrected, drift = correct_drift(stretched, expected, head_samples + count)
    return corrected[head_samples : head_samples + count], drift
