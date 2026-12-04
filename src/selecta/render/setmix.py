"""Render a planned queue as one continuous set.

Each song plays from where the transition into it hands over to where the transition out of it
begins, and each rendered transition plays between them. The joins are the player's
(`web/src/engine/renderedSeam.ts renderedJoins`): native A carries on `trunc(0.03 * rate)`
samples past the clip's first sample, fading out as the clip fades in, and native B starts that
many samples before the clip's last, fading in as the clip fades out, so the set is exactly as
long as the songs and clips laid end to end and every join is the audio the clip was rendered
over. With `planner.song_edits` each song's stretch between its two transitions may play as an
edit (`planner_core.song_edits`, joined by `render.edited_native`), asked for exactly as the
browser asks while it plays the mix. `join` and `_native` are kept as they were for `selecta.mix`.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import numpy as np
import soundfile as sf

from selecta.analysis.song import SongInfo
from selecta.audit.checks import audit
from selecta.config import SAMPLE_RATE
from selecta.planner.choose import Choice, enumerate_candidates
from selecta.planner_core.song_edits import PlayMap, Recent
from selecta.render import dsp
from selecta.render.edited_native import LINEAR, edited, overlap_join, seam_samples
from selecta.render.engine import SongCache, render
from selecta.render.sources import LocalFiles, SourceRef, SourceResolver

SEAM_SECONDS = 0.03


def _native(
    cache: SongCache,
    song: SongInfo,
    start: float,
    end: float,
    resolver: SourceResolver | None = None,
) -> np.ndarray:
    found = (resolver or LocalFiles()).resolve(SourceRef(song.id), song.path)
    audio = cache.get(found) if isinstance(found, str) else found
    lo = max(0, int(round(start * SAMPLE_RATE)))
    hi = min(audio.shape[0], int(round(end * SAMPLE_RATE)))
    gain = 10.0 ** (song.gain_db / 20.0)
    return audio[lo:hi] * gain


def _song_part(
    cache: SongCache,
    song: SongInfo,
    start: float,
    end: float,
    resolver: SourceResolver | None = None,
    *,
    before: int = 0,
    after: int = 0,
    edit: PlayMap | None = None,
) -> np.ndarray:
    """A song from `start` to `end` with `before` and `after` samples more for its joins, through
    its edit when it has one, at its mix level."""
    found = (resolver or LocalFiles()).resolve(SourceRef(song.id), song.path)
    audio = cache.get(found) if isinstance(found, str) else found
    spans = edit.spans if edit is not None else ((start, end),)
    made = edited(audio, SAMPLE_RATE, spans, start, end, before=before, after=after)
    return made * np.float32(10.0 ** (song.gain_db / 20.0))


def join(parts: list[np.ndarray], seam_seconds: float = SEAM_SECONDS) -> np.ndarray:
    """Join timeline-adjacent pieces with a tiny equal-gain declick."""
    if not parts:
        return np.zeros((0, 2), dtype=np.float32)
    out = parts[0].astype(np.float32, copy=True)
    for part in parts[1:]:
        part = part.astype(np.float32, copy=False)
        seam = min(int(seam_seconds * SAMPLE_RATE), out.shape[0], part.shape[0])
        if seam:
            up = np.linspace(0.0, 1.0, seam, dtype=np.float32)[:, None]
            merged = out[-seam:] * (1.0 - up) + part[:seam] * up
            out = np.concatenate((out[:-seam], merged, part[seam:]))
        else:
            out = np.concatenate((out, part))
    return out


def render_set(
    songs: list[SongInfo],
    output: Path,
    log: Callable[[str], None] = print,
    resolver: SourceResolver | None = None,
) -> tuple[list[Choice], float]:
    if len(songs) < 2:
        raise ValueError("a set needs at least two songs")
    cache = SongCache(capacity=3)
    choices: list[Choice] = []
    for number, (a, b) in enumerate(zip(songs, songs[1:], strict=False), 1):
        if choices:
            earliest = choices[-1].rendered.script.b_source_end + 8.0
            choice = _choose_after(a, b, earliest, cache, resolver)
        else:
            choice = _choose_after(a, b, 0.0, cache, resolver)
        if not choice.report.passed:
            failed = ", ".join(check.name for check in choice.report.failures)
            raise RuntimeError(f"transition {number} failed its audit: {failed}")
        choices.append(choice)
        log(f"{number}/{len(songs) - 1} {a.name} -> {b.name}: {choice.rendered.script.style}")

    clips: list[np.ndarray] = []
    starts: list[float] = [0.0]
    for index, choice in enumerate(choices):
        rendered_audio = choice.rendered.audio
        script = choice.rendered.script
        start = script.b_source_end
        if index + 1 < len(choices):
            current = songs[index + 1]
            end = choices[index + 1].rendered.script.a_source_start
            if end <= start + 4.0:
                # A transition clip carries a few seconds of B for auditioning. In a full set,
                # hand that preview tail back to the identical native song early enough to leave
                # room before B's own exit. This changes no cue or cross-song overlap.
                desired_source = end - 4.0
                clip_end = float(script.b.warp.output_at(desired_source))
                clip_end = max(script.overlap[1] + 0.5, min(clip_end, script.duration))
                rendered_audio = rendered_audio[: int(round(clip_end * SAMPLE_RATE))]
                start = float(script.b.warp.source_at(clip_end))
            if end <= start:
                raise RuntimeError(f"the planned cues overlap inside {current.name}")
        clips.append(rendered_audio)
        starts.append(start)

    seam = seam_samples(SAMPLE_RATE)
    recent = Recent()
    parts: list[np.ndarray] = []
    joins: list[tuple[int, str] | None] = []
    for index, song in enumerate(songs):
        leaving = index < len(choices)
        start = starts[index]
        end = choices[index].rendered.script.a_source_start if leaving else song.duration
        # the browser asks for a song's edit as it plans the transition out of it
        edit = recent.ask(song, str(song.id), start, end) if leaving else None
        if index:
            joins.append((seam, LINEAR))
        parts.append(
            _song_part(
                cache,
                song,
                start,
                end,
                resolver,
                before=seam if index else 0,
                after=seam if leaving else 0,
                edit=edit,
            )
        )
        if leaving:
            joins.append((seam, LINEAR))
            parts.append(clips[index])

    mixed = dsp.limit(overlap_join(parts, joins))
    output.parent.mkdir(parents=True, exist_ok=True)
    sf.write(output, mixed, SAMPLE_RATE, subtype="PCM_16")
    return choices, mixed.shape[0] / SAMPLE_RATE


def _choose_after(
    a: SongInfo,
    b: SongInfo,
    earliest: float,
    cache: SongCache,
    resolver: SourceResolver | None = None,
) -> Choice:
    """Choose an audited handoff that leaves the current song time to play first."""
    for candidate in enumerate_candidates(a, b):
        script = candidate.recipe.make(
            a, b, candidate.exit_cue, candidate.entry_cue, candidate.bars
        )
        if script is None or script.a_source_start < earliest:
            continue
        rendered = render(script, cache, resolver)
        report = audit(rendered)
        if report.passed:
            return Choice(rendered, report, candidate)
    raise RuntimeError(f"no audited transition out of {a.name} occurs after {earliest:.1f}s")
