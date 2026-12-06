"""`export.render`: one file of a hosted mix, joined from the parts the customer heard.

The first export (version 1) downloaded every original, decoded it and ran `render.setmix`, which
chose and rendered every transition again: about 3 to 7 minutes of engine work per hand-off, and
a file that could differ from what played (docs/engineering/cloud-library-walkthrough.md,
section 9). This one renders nothing. Its input is the timeline the web player plays
(`hosted_render.mix_state`, `web/src/cloud/hosted/timelinePlayer.ts`): song parts cut from each
song's lossless playback file at the seam cue points, the rendered seam clips between them, and
each song part's mix level. It reads each part a block at a time and writes the blocks one after
the other into a single 24-bit FLAC, cutting and levelling exactly as the player does:

- a part runs from sample `round(from_s * rate)` for `round(seconds * rate)` samples (JavaScript
  `Math.round`, half up), never past the file's last sample (`partReader.ts`);
- a song part is multiplied by the float32 gain `10 ** (gain_db / 20)` (the player's GainNode),
  a seam clip by 1 (its level is built in);
- the samples are decoded to float exactly as the browser decodes them (24-bit integer / 2^23),
  so the only difference from what the player sends to the speakers is the 24-bit rounding of
  each levelled sample (at most half a step, about 6e-8);
- a hand-off whose render failed is the player's fallback fade between the two songs (`"fade"`
  below), as it plays.

Version 3 joins the parts as the player does (`render.edited_native` holds the rule on whole
arrays; `writer` streams it). A part's `join` says how it meets the part before:

- `"seam"`, a song and a rendered seam's clip: the player's 30 ms linear crossfade
  (`web/src/engine/renderedSeam.ts`, `trunc(0.03 * rate)` samples). The song before a clip
  carries on that many samples past its cut and fades out under the clip's first samples; the
  song after a clip starts that many samples before its cut and fades in under the clip's last.
  Version 2 butt-joined the two, so each join clicked where the player's crossfade does not.
- `"edit"`, two spans of one song (`planner.song_edits`): the 10 ms equal-power crossfade
  centred on the downbeat (`web/src/engine/playMap.ts`), the earlier span carrying on `n - h`
  samples and the later one starting `h` samples early.
- `"fade"`, two songs where the hand-off between them failed: the player's three-second
  equal-power fallback fade (`web/src/engine/scheduler.ts fadeInto`, `edited_native.fade_samples`),
  centred on the cut as an edit's join is, so the song before plays to its end while the song
  after rises from its first sample (T-20261204-d395: such songs were once butt-joined, a click
  and three seconds the player never plays).
- none: straight after, as before.

Either way every part keeps its own length: the joined file is exactly as long as the parts laid
end to end. A playback file at another rate is resampled with `PAD_SECONDS` of the file read
either side of the part and dropped after, so each part's first and last samples are the
resampled file's own rather than a resampler's starting cold at the cut (version 2 started a
fresh one at each part's first sample).

Input reference::

    {"timeline": [{"kind": "song" | "seam", "key": str, "sha256": str, "from_s": float,
                   "seconds": float, "gain_db": float, "join"?: "seam" | "edit"}, ...],
     "objects": [key, ...], "output": {"kind": "export", "input_hash": str}}

Every file is checked against its `sha256` before it is read. The published input hash is
`export_hash(timeline)`, which the queue side declares as the job's output (one rule, here).
Progress is parts written of the parts plus one (the last unit is the upload).
"""

from __future__ import annotations

import hashlib
import json
import math
import shutil
from collections import deque
from collections.abc import Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np

from selecta.config import SAMPLE_RATE
from selecta.planner_core.song_edits import MAX_JOINS
from selecta.render.edited_native import (
    EQUAL_POWER,
    LINEAR,
    equal_power,
    fade_samples,
    linear,
    ramp_samples,
    seam_samples,
)
from selecta.work.model import Job
from selecta.work.provenance import build as build_provenance
from selecta.workers.context import InputInvalid, JobContext

# 3: the player's crossfades at seams and song edits, padded resampling. 2: joined from the
# heard parts (timeline input, 24-bit), butt-joined. 1 re-planned the set with setmix.
EXPORT_VERSION = 3
MAX_EXPORT_SONGS = 60
# each song as up to MAX_JOINS + 1 spans of an edit, and a seam between each two songs
MAX_PARTS = (MAX_JOINS + 1) * MAX_EXPORT_SONGS + MAX_EXPORT_SONGS - 1
BLOCK_FRAMES = 1 << 16
FETCH_AHEAD = 3
FULL_SCALE = float(1 << 23)
KINDS = ("song", "seam")
SEAM_JOIN, EDIT_JOIN, FADE_JOIN = "seam", "edit", "fade"
JOINS = (SEAM_JOIN, EDIT_JOIN, FADE_JOIN)
PAD_SECONDS = 0.05
SHA256_CHARS = frozenset("0123456789abcdef")
OLD_INPUT = ("This export was asked for before exports were joined from the mix as it plays. "
             "Ask for the export again.")


def _hash(payload: Mapping[str, Any]) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def _sha(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 64 and set(value) <= SHA256_CHARS


def _number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def timeline_identity(parts: Sequence[Mapping[str, Any]]) -> list[list[Any]]:
    """What decides the exported bytes: each part's file content, cut and level. Object keys are
    left out (a remade playback file of the same bytes is the same export)."""
    return [[str(p["kind"]), str(p["sha256"]), round(float(p["from_s"]), 4),
             round(float(p["seconds"]), 4),
             round(float(p.get("gain_db") or 0.0), 3) if p["kind"] == "song" else 0.0,
             *([str(p["join"])] if p.get("join") else [])]
            for p in parts]


def export_hash(parts: Sequence[Mapping[str, Any]]) -> str:
    """The export's input hash, from its timeline: the job's idempotency key and the declared
    output both follow from it, so a later change of plan can't change a requested export."""
    return _hash({"timeline": timeline_identity(parts), "export": EXPORT_VERSION})


def check_timeline(raw: Any) -> list[dict[str, Any]]:
    """The timeline of an export input, or `InputInvalid` saying what is wrong with it."""
    if not isinstance(raw, list) or not 2 <= len(raw) <= MAX_PARTS:
        raise InputInvalid(f"An export needs two to {MAX_PARTS} parts.")
    parts = []
    for part in raw:
        if not isinstance(part, Mapping) or part.get("kind") not in KINDS:
            raise InputInvalid("Every part of an export is a song or a transition.")
        if not isinstance(part.get("key"), str) or not _sha(part.get("sha256")):
            raise InputInvalid("Every part of an export names its file and its SHA-256.")
        from_s, seconds = part.get("from_s"), part.get("seconds")
        gain = part.get("gain_db", 0.0) if part["kind"] == "song" else 0.0
        if not (_number(from_s) and _number(seconds) and _number(gain)):
            raise InputInvalid("Every part of an export has a start, a length and a level.")
        if from_s < 0 or seconds <= 0 or not -60.0 <= gain <= 24.0:
            raise InputInvalid("A part of this export has an impossible start, length or level.")
        how = part.get("join")
        if how is not None and (how not in JOINS or not parts):
            raise InputInvalid("A part of this export meets the one before it in a way it can't.")
        if how == SEAM_JOIN and {parts[-1]["kind"], part["kind"]} != {"song", "seam"}:
            raise InputInvalid("A transition's crossfade joins a song and its transition.")
        if how == EDIT_JOIN and not (part["kind"] == parts[-1]["kind"] == "song"
                                     and part["sha256"] == parts[-1]["sha256"]):
            raise InputInvalid("An edit joins two stretches of the same song.")
        if how == FADE_JOIN and not part["kind"] == parts[-1]["kind"] == "song":
            raise InputInvalid("A fade joins two songs whose transition failed.")
        parts.append({"kind": part["kind"], "key": part["key"], "sha256": part["sha256"],
                      "from_s": float(from_s), "seconds": float(seconds), "gain_db": float(gain),
                      **({"join": how} if how else {})})
    if not any(p["kind"] == "song" for p in parts):
        raise InputInvalid("An export needs at least one song.")
    return parts


def overlap(earlier: Mapping[str, Any], later: Mapping[str, Any],
            rate: int = SAMPLE_RATE) -> tuple[int, int, int, str] | None:
    """How `later` meets `earlier` (module notes): (samples crossfaded, samples `earlier` reads
    past its end, samples `later` reads before its start, the curve), or None for straight after.
    A part too short to hold its join's samples meets its neighbour straight."""
    how = later.get("join")
    if how == SEAM_JOIN:
        n = seam_samples(rate)
        shape = (n, n, 0, LINEAR) if earlier["kind"] == "song" else (n, 0, n, LINEAR)
    elif how in (EDIT_JOIN, FADE_JOIN):
        n = ramp_samples(rate) if how == EDIT_JOIN else fade_samples(rate)
        shape = (n, n - n // 2, n // 2, EQUAL_POWER)
    else:
        return None
    if min(js_round(earlier["seconds"] * rate), js_round(later["seconds"] * rate)) < 2 * n + 1:
        return None
    return shape


def js_round(value: float) -> int:
    """JavaScript's `Math.round` (half up), which the player uses for every cut."""
    return math.floor(value + 0.5)


def player_gain(part: Mapping[str, Any]) -> np.float32:
    """The level the player applies: a float32 GainNode at `10 ** (gain_db / 20)`."""
    if part["kind"] != "song":
        return np.float32(1.0)
    return np.float32(10.0 ** (float(part["gain_db"]) / 20.0))


def span(part: Mapping[str, Any], rate: int, frames: int) -> tuple[int, int]:
    """(first sample, end sample) of a part in its file, as `partReader.ts` cuts it."""
    begin = js_round(part["from_s"] * rate)
    end = min(frames, begin + js_round(part["seconds"] * rate)) if frames else (
        begin + js_round(part["seconds"] * rate))
    return min(begin, end), end


def to_pcm24(levelled: np.ndarray) -> np.ndarray:
    """Float samples as 24-bit steps (rounded, clipped), in the int32 layout soundfile writes to
    a 24-bit file (the low 8 bits are dropped)."""
    steps = np.rint(levelled.astype(np.float64) * FULL_SCALE)
    np.clip(steps, -FULL_SCALE, FULL_SCALE - 1, out=steps)
    return steps.astype(np.int32) << 8


def _stereo(block: np.ndarray) -> np.ndarray:
    if block.shape[1] == 2:
        return block
    if block.shape[1] == 1:  # Web Audio plays a mono buffer on both speakers
        return np.repeat(block, 2, axis=1)
    return block[:, :2]


def part_samples(path: Path, part: Mapping[str, Any], ctx: JobContext | None = None, *,
                 before: int = 0, after: int = 0):
    """The samples of one part as the player plays them, a block at a time (float32, stereo, at
    its level, at `SAMPLE_RATE`): from `before` samples before its cut to `after` samples past
    it, silence where that runs outside the file."""
    import soundfile as sf

    gain = player_gain(part)
    with sf.SoundFile(str(path)) as source:
        rate = source.samplerate
        if rate == SAMPLE_RATE:
            begin, end = span(part, rate, source.frames)
            yield from _blocks(source, begin - before, end + after, gain, ctx)
            return
        # the browser decodes such a file at the context's rate, then cuts; so does the export,
        # reading PAD_SECONDS more either side so the resampler is warm at both cuts (not
        # sample-exact: a different resampler; playback files are made at 44.1 kHz)
        frames = js_round(source.frames * SAMPLE_RATE / rate)
        begin, end = span(part, SAMPLE_RATE, frames)
        first, count = begin - before, (end - begin) + before + after
        pad = js_round(PAD_SECONDS * rate)
        read_from = max(0, math.floor(first * rate / SAMPLE_RATE) - pad)
        read_to = min(source.frames, math.ceil((first + count) * rate / SAMPLE_RATE) + pad)
        drop = first - js_round(read_from * SAMPLE_RATE / rate)
        if drop < 0:
            yield np.zeros((min(-drop, count), 2), np.float32)
            count -= min(-drop, count)
            drop = 0
        yield from _resampled(source, rate, read_from, read_to, drop, count, gain, ctx)


def _decoded(block: np.ndarray) -> np.ndarray:
    # int32 then / 2^31: the browser's own decode of 16- and 24-bit files, exactly
    return _stereo(block).astype(np.float32) * np.float32(1.0 / 2147483648.0)


def _blocks(source, first: int, last: int, gain: np.float32, ctx: JobContext | None):
    """Samples `first` to `last` of an open file at the export's rate, silence outside it."""
    if first < 0:
        yield np.zeros((min(-first, max(0, last - first)), 2), np.float32)
    lo, hi = max(0, first), min(source.frames, last)
    if hi > lo:
        source.seek(lo)
        left = hi - lo
        while left > 0:
            if ctx is not None:
                ctx.check_in()
            block = source.read(min(BLOCK_FRAMES, left), dtype="int32", always_2d=True)
            if not len(block):
                break
            left -= len(block)
            yield _decoded(block) * gain
        if left > 0:
            yield np.zeros((left, 2), np.float32)
    if last > max(source.frames, first):
        yield np.zeros((last - max(source.frames, first), 2), np.float32)


def _resampled(source, rate: int, read_from: int, read_to: int, drop: int, count: int,
               gain: np.float32, ctx: JobContext | None):
    """`count` samples at the export's rate, after the first `drop`, of the file's samples
    `read_from` to `read_to` resampled (silence after the file's end)."""
    import soxr

    resampler = soxr.ResampleStream(rate, SAMPLE_RATE, 2, dtype="float32")
    source.seek(read_from)
    left = read_to - read_from
    while count > 0:
        if ctx is not None:
            ctx.check_in()
        block = source.read(min(BLOCK_FRAMES, left), dtype="int32", always_2d=True) if left > 0 \
            else np.zeros((0, 2), np.int32)
        left -= len(block)
        last = left <= 0 or not len(block)
        samples = resampler.resample_chunk(_decoded(block), last=last)
        if drop:
            skipped = min(drop, len(samples))
            samples, drop = samples[skipped:], drop - skipped
        samples = samples[:count]
        count -= len(samples)
        if len(samples):
            yield samples * gain
        if last:
            break
    if count > 0:
        yield np.zeros((count, 2), np.float32)


class Writer:
    """Writes parts one after another, each join's crossfade over the samples it holds back from
    the earlier part (module notes). `frames` counts what is written."""

    def __init__(self, out):
        self.out = out
        self.frames = 0
        self.held: np.ndarray | None = None
        self.fade: tuple[np.ndarray, np.ndarray] | None = None

    def _write(self, samples: np.ndarray) -> None:
        if len(samples):
            self.out.write(to_pcm24(samples))
            self.frames += len(samples)

    def part(self, blocks, *, keep: int = 0, fade: tuple[int, str] | None = None) -> None:
        """Write one part's samples, crossfading its first ones with what the part before held
        back, and hold back its last `keep` for the next part's join (`fade`: its samples and
        curve)."""
        waiting = np.zeros((0, 2), np.float32)
        head = self.held
        for block in blocks:
            waiting = np.concatenate((waiting, np.asarray(block, np.float32)))
            if head is not None:
                if len(waiting) < len(head):
                    continue
                down, up = self.fade or (np.zeros(len(head), np.float32),
                                         np.ones(len(head), np.float32))
                n = len(head)
                waiting[:n] = head * down[:, None] + waiting[:n] * up[:, None]
                head = None
            if len(waiting) > keep:
                self._write(waiting[: len(waiting) - keep])
                waiting = waiting[len(waiting) - keep:]
        if head is not None:  # a part shorter than its join: the rest of it, then this one
            self._write(head)
        if keep and fade is not None:
            self.held = waiting
            self.fade = equal_power(fade[0]) if fade[1] == EQUAL_POWER else linear(fade[0])
            if len(waiting) < fade[0]:
                self.fade = (self.fade[0][-len(waiting):], self.fade[1][-len(waiting):])
        else:
            self._write(waiting)
            self.held, self.fade = None, None

    def close(self) -> None:
        if self.held is not None:
            self._write(self.held)
            self.held = None


def write_part(out, path: Path, part: Mapping[str, Any], ctx: JobContext | None = None) -> int:
    """Append one part to the open output file, straight after what is there. Returns frames
    written."""
    writer = Writer(out)
    writer.part(part_samples(path, part, ctx))
    return writer.frames


def _fetch(ctx: JobContext, part: Mapping[str, Any], number: int) -> Path:
    """A checked private copy in scratch of one part's file."""
    destination = ctx.scratch / f"part{number:03d}.audio"
    if ctx.store is None:
        ctx.download_input(part["key"], destination)
    else:
        with ctx.open_input(part["key"]) as path:
            shutil.copyfile(path, destination)
    digest = hashlib.sha256()
    with destination.open("rb") as stream:
        while chunk := stream.read(1 << 20):
            digest.update(chunk)
    if digest.hexdigest() != part["sha256"]:
        destination.unlink(missing_ok=True)
        raise InputInvalid("A part of this export does not match its checksum.")
    return destination


def join(ctx: JobContext, parts: list[dict[str, Any]], output: Path) -> int:
    """Write every part into `output`, fetching up to `FETCH_AHEAD` parts ahead of the writer and
    deleting each file once written, so scratch holds a few files, never the whole mix."""
    import soundfile as sf

    total = len(parts) + 1
    joins = [None, *(overlap(a, b) for a, b in zip(parts, parts[1:], strict=False)), None]
    with ThreadPoolExecutor(max_workers=FETCH_AHEAD, thread_name_prefix="export-fetch") as pool, \
            sf.SoundFile(str(output), "w", SAMPLE_RATE, 2, "PCM_24", format="FLAC") as out:
        writer = Writer(out)
        pending: deque[Future[Path]] = deque()
        queued = 0
        try:
            for number, part in enumerate(parts):
                while queued < len(parts) and len(pending) < FETCH_AHEAD:
                    pending.append(pool.submit(_fetch, ctx, parts[queued], queued))
                    queued += 1
                ctx.check_in()
                path = pending.popleft().result()
                into, out_of = joins[number], joins[number + 1]
                try:
                    writer.part(
                        part_samples(path, part, ctx, before=into[2] if into else 0,
                                     after=out_of[1] if out_of else 0),
                        keep=out_of[0] if out_of else 0,
                        fade=(out_of[0], out_of[3]) if out_of else None)
                finally:
                    path.unlink(missing_ok=True)
                ctx.progress(number + 1, total)
            writer.close()
        finally:
            for future in pending:
                future.cancel()
    return writer.frames


def render_export(job: Job, ctx: JobContext) -> dict:
    ref = job.input_ref
    if not isinstance(ref, Mapping):
        raise InputInvalid("Export input must be an object.")
    if "timeline" not in ref and "songs" in ref:
        raise InputInvalid(OLD_INPUT)
    parts = check_timeline(ref.get("timeline"))
    ctx.check_in()
    ctx.progress(0, len(parts) + 1)
    output = ctx.scratch / "mix.flac"
    frames = join(ctx, parts, output)
    ctx.check_in()
    input_hash = export_hash(parts)
    provenance = build_provenance(
        inputs={"parts": [part["sha256"] for part in parts]},
        versions={"export": EXPORT_VERSION},
        settings={"timeline": timeline_identity(parts), "codec": "flac", "bits": 24,
                  "sample_rate": SAMPLE_RATE},
    )
    artifact = ctx.publish("export", input_hash, output, "mix.flac", provenance=provenance)
    ctx.progress(len(parts) + 1, len(parts) + 1)
    return {
        "input_hash": input_hash,
        "keys": artifact.keys,
        # an edit's later spans are the same song
        "songs": sum(1 for part in parts if part["kind"] == "song" and part.get("join") != "edit"),
        "parts": len(parts),
        "seconds": round(frames / SAMPLE_RATE, 3),
        "size_bytes": artifact.size_bytes,
        "checksum": artifact.checksum,
    }


__all__ = ["EXPORT_VERSION", "Writer", "check_timeline", "export_hash", "overlap",
           "part_samples", "render_export", "span", "timeline_identity", "to_pcm24",
           "write_part"]
