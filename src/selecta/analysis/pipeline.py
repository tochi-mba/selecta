"""Fast analysis of one song, timed step by step so estimates come from this machine."""

from __future__ import annotations

import logging
import sqlite3
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soxr

from selecta import audio, db, flags
from selecta.analysis.beats import BeatGrid, BeatTracker, build_grid, onset_envelope
from selecta.analysis.features import (
    FEATURE_SR,
    SongFeatures,
    extract,
    loudness,
    waveform_peaks,
)
from selecta.analysis.features_file import read_features
from selecta.analysis.key import KeyDetector, KeyResult
from selecta.analysis.refresh import FLAG as REFRESH_FLAG
from selecta.cache_care import replace_when_free
from selecta.config import ANALYSIS_VERSION, SAMPLE_RATE, Settings

log = logging.getLogger(__name__)


@dataclass
class Analysers:
    beats: BeatTracker
    key: KeyDetector | None

    @classmethod
    def load(cls, settings: Settings, beat_model: str | None = None) -> Analysers:
        tracker = BeatTracker(beat_model or settings.beat_model)
        try:
            detector = KeyDetector(settings.models_dir)
        except Exception as error:  # noqa: BLE001 - any model fault falls back to chroma keys
            log.warning("S-KEY unavailable, falling back to chroma: %s", error)
            detector = None
        return cls(beats=tracker, key=detector)


NO_MODELS = Analysers(beats=None, key=None)  # type: ignore[arg-type]
"""For a song measured again with its beats and key kept (`analysis.refresh`), which runs neither
model, so none is loaded."""


@dataclass
class AnalysisResult:
    grid: BeatGrid
    features: SongFeatures
    key: KeyResult
    lufs: float
    peak_db: float
    timings: dict[str, float]


class _Timer:
    def __init__(self) -> None:
        self.timings: dict[str, float] = {}

    def lap(self, name: str, started: float) -> float:
        now = time.perf_counter()
        self.timings[name] = round(now - started, 3)
        return now


def features_path(settings: Settings, song_id: int) -> Path:
    return settings.features_dir / f"{song_id}.npz"


NEWER_BAR_FEATURES = ("pattern_bars", "swing_bars", "tone_low_bars", "tone_high_bars")
"""The bar features that came after songs were first analysed at this `ANALYSIS_VERSION`: the
drum pattern and swing (`features.rhythm_bars`), then the tone bars (`features.tone_bars`,
`config.FEATURES_REVISION` 2). A features file without one of them was written before it came,
and the song is measured again in spare time (`analysis.refresh`). A new optional bar array joins
this list as the revision goes up."""


def features_behind(settings: Settings, song_id: int) -> bool:
    """Whether a song's features file was written before one of `NEWER_BAR_FEATURES` came. Reads
    the file's list of arrays only; a song with no file here is never behind (what it waits for
    is its first analysis)."""
    try:
        with zipfile.ZipFile(features_path(settings, song_id)) as archive:
            held = {name.removesuffix(".npy") for name in archive.namelist()}
    except (OSError, zipfile.BadZipFile):
        return False
    return not held.issuperset(NEWER_BAR_FEATURES)


@dataclass
class Earlier:
    """Slow results worth keeping when only the later steps have changed."""

    raw_beats: np.ndarray
    raw_downbeats: np.ndarray
    key: KeyResult | None
    """None to key the song again (a hosted refresh: the chroma key is cheap to redo)."""


def earlier_results(conn: sqlite3.Connection, settings: Settings, song_id: int) -> Earlier | None:
    from selecta.engine_store import library_rows

    path = features_path(settings, song_id)
    with library_rows.reading(conn) as source:
        row = source.execute(
            "SELECT key, camelot, key_confidence, key_agrees_chroma FROM analysis "
            "WHERE song_id = ? AND key IS NOT NULL",
            (song_id,),
        ).fetchone()
    if row is None or not path.exists():
        return None
    with np.load(path) as data:
        if "raw_beats" not in data.files:
            return None
        beats = data["raw_beats"].astype(np.float64)
        downbeats = data["raw_downbeats"].astype(np.float64)
    key = KeyResult(
        row["key"], row["camelot"], row["key_confidence"], bool(row["key_agrees_chroma"]), ""
    )
    return Earlier(beats, downbeats, key)


def analyse_audio(
    stereo: np.ndarray, analysers: Analysers, earlier: Earlier | None = None
) -> AnalysisResult | None:
    timer = _Timer()
    tick = time.perf_counter()
    mono = audio.to_mono(stereo)
    mono_22k = soxr.resample(mono, SAMPLE_RATE, FEATURE_SR, quality="HQ").astype(np.float32)
    duration = stereo.shape[0] / SAMPLE_RATE
    tick = timer.lap("resample", tick)

    if earlier is not None:
        raw_beats, raw_downbeats = earlier.raw_beats, earlier.raw_downbeats
    else:
        raw_beats, raw_downbeats = analysers.beats.raw(mono_22k, FEATURE_SR)
    tick = timer.lap("beats", tick)

    envelope = onset_envelope(mono_22k)
    grid = build_grid(raw_beats, raw_downbeats, envelope)
    tick = timer.lap("grid", tick)
    if grid is None or grid.bar_starts.size < 4:
        return None

    features = extract(mono_22k, grid.bar_times(), duration, grid.beats_per_bar)
    tick = timer.lap("features", tick)

    if earlier is not None and earlier.key is not None:
        key = earlier.key
    elif analysers.key is not None:
        key = analysers.key.detect(mono_22k, FEATURE_SR, features.chroma_profile)
    else:
        from selecta.analysis.key import camelot, chroma_key_edma

        name, conf = chroma_key_edma(features.chroma_profile)
        key = KeyResult(name, camelot(name), conf, True, name)
    tick = timer.lap("key", tick)

    lufs, peak_db = loudness(stereo, SAMPLE_RATE)
    timer.lap("loudness", tick)

    return AnalysisResult(grid, features, key, lufs, peak_db, timer.timings)


def analyse_song(
    conn: sqlite3.Connection, settings: Settings, song: sqlite3.Row, analysers: Analysers
) -> AnalysisResult | None:
    started = time.perf_counter()
    # with core.engine_store, the bytes about to be analysed, hashed first, so the features are
    # stored under the hash of exactly what was heard (engine_store.songs.features_key), and with
    # library.audio_identity the audio id from the same read
    hashes = _content_hash(song)
    # a song already analysed at this version is only measured again (`analysis.refresh`): its
    # beats and key are kept, so no bar moves, and a failure leaves its analysis standing
    standing = flags.on(REFRESH_FLAG) and db.is_analysed(conn, song["id"], ANALYSIS_VERSION)
    try:
        stereo = audio.decode(song["path"])
        decode_seconds = time.perf_counter() - started
        earlier = earlier_results(conn, settings, song["id"])
        if standing and earlier is None:
            return None
        result = analyse_audio(stereo, analysers, earlier)
    except Exception as error:  # noqa: BLE001 - one song's failure is recorded on it, not raised
        if standing:
            return None
        db.save_analysis(
            conn,
            song["id"],
            {"version": ANALYSIS_VERSION, "error": f"{type(error).__name__}: {error}"},
        )
        return None

    if result is None:
        if not standing:
            db.save_analysis(
                conn, song["id"], {"version": ANALYSIS_VERSION, "error": "no steady beat found"}
            )
        return None

    result.timings["decode"] = round(decode_seconds, 3)
    save_started = time.perf_counter()
    mono = audio.to_mono(stereo)
    grid, features = result.grid, result.features
    # written beside its real name and swapped in whole, so a crash mid-save can't leave a
    # truncated file behind an older analysis that still points at it
    target = features_path(settings, song["id"])
    partial = target.with_name(target.name + ".part")
    try:
        with partial.open("wb") as stream:
            np.savez_compressed(
                stream,
                beats=grid.beats,
                bar_starts=grid.bar_starts.astype(np.int32),
                raw_beats=grid.raw_beats.astype(np.float32),
                raw_downbeats=grid.raw_downbeats.astype(np.float32),
                chroma_bars=features.chroma_bars.astype(np.float16),
                mfcc_bars=features.mfcc_bars.astype(np.float16),
                energy_bars=features.energy_bars.astype(np.float16),
                rms_db_bars=features.rms_db_bars.astype(np.float16),
                low_share_bars=features.low_share_bars.astype(np.float16),
                # the drum pattern and swing (`features.rhythm_bars`); a file without them is
                # an older analysis, which the planner reads as no opinion on rhythm
                pattern_bars=features.pattern_bars.astype(np.float16),
                swing_bars=features.swing_bars.astype(np.float16),
                **(
                    {"vocal_bars": features.vocal_bars.astype(np.float16)}
                    if features.vocal_bars is not None
                    else {}
                ),
                **(
                    {"keyness_bars": features.keyness_bars.astype(np.float16)}
                    if features.keyness_bars is not None
                    else {}
                ),
                **(
                    {"centroid_bars": features.centroid_bars.astype(np.float32)}
                    if features.centroid_bars is not None
                    else {}
                ),
                **(
                    {"sub_bass_bars": features.sub_bass_bars.astype(np.float16)}
                    if features.sub_bass_bars is not None
                    else {}
                ),
                # bass and treble against the middle in dB (`features.tone_bars`), for the
                # tone match, kept as measured (float32, as the account takes them)
                **{
                    name: getattr(features, name).astype(np.float32)
                    for name in ("tone_low_bars", "tone_high_bars")
                    if getattr(features, name) is not None
                },
                peaks=waveform_peaks(mono),
            )
        replace_when_free(partial, target)
    finally:
        partial.unlink(missing_ok=True)
    if hashes is not None:
        _publish_features(settings, song["id"], hashes, target)
    result.timings["save"] = round(time.perf_counter() - save_started, 3)
    result.timings["total"] = round(time.perf_counter() - started, 3)

    _save(
        conn,
        song["id"],
        hashes,
        {
            "version": ANALYSIS_VERSION,
            "bpm": round(grid.bpm, 2),
            "constant_tempo": int(grid.constant_tempo),
            "grid_confidence": round(grid.confidence, 3),
            "beats_per_bar": grid.beats_per_bar,
            "key": result.key.name,
            "camelot": result.key.camelot,
            "key_confidence": round(result.key.confidence, 3),
            "key_agrees_chroma": int(result.key.agrees_with_chroma),
            "lufs": round(result.lufs, 2),
            "peak_db": round(result.peak_db, 2),
            "energy": round(features.energy, 3),
            "sections": features.sections,
            "timbre": [round(float(v), 3) for v in features.timbre],
            # a song measured again keeps its whole analysis's times, which the estimates read
            **({} if standing else {"timings": result.timings}),
        },
    )
    return result


def _content_hash(song: sqlite3.Row) -> tuple[str, str | None] | None:
    """The file's SHA-256 and, with `library.audio_identity` and its column, its audio id ("" for
    a file that has none), from one read; None when the engine store is off, the library has no
    column for it, or the file can't be read here (a cloud placeholder is not fetched for it)."""
    if not flags.on("core.engine_store") or "content_hash" not in song.keys():
        return None
    from selecta.engine_store.song_hashes import hash_both

    audio = flags.on("library.audio_identity") and "audio_id" in song.keys()
    return hash_both(Path(song["path"]), song["size"], song["mtime"], audio)


def _save(
    conn: sqlite3.Connection,
    song_id: int,
    hashes: tuple[str, str | None] | None,
    values: dict,
) -> None:
    """The analysis row and the hashes its features are keyed by, together. Through the store
    (core.engine_store) that is one write; on the old path the hashes are written on `conn` and
    `save_analysis` commits them with the row."""
    if hashes is None:
        db.save_analysis(conn, song_id, values)
        return
    from selecta.engine_store import library_rows, library_writes

    store = library_rows.store_path(conn)
    if store is not None:
        library_writes.save_analysis(store, song_id, values, hashes)
        return
    content_hash, audio_id = hashes
    if audio_id is None:
        conn.execute("UPDATE songs SET content_hash=? WHERE id=?", (content_hash, song_id))
    else:
        conn.execute(
            "UPDATE songs SET content_hash=?, audio_id=? WHERE id=?",
            (content_hash, audio_id, song_id),
        )
    db.save_analysis(conn, song_id, values)


def _publish_features(
    settings: Settings,
    song_id: int,
    hashes: tuple[str, str | None],
    path: Path,
) -> None:
    """Also publish the features file under its content key (the file above stays, for the flag
    off and as the fallback), before the row that names it is written (`_save`). A song with an
    audio id is stored under that key instead, which a tag edit leaves alone."""
    from selecta.engine_store import library
    from selecta.engine_store.songs import audio_features_key, features_key
    from selecta.persistence import LOCAL_WORKSPACE

    content_hash, audio_id = hashes
    if audio_id:
        key = audio_features_key(LOCAL_WORKSPACE, audio_id, ANALYSIS_VERSION)
    else:
        key = features_key(LOCAL_WORKSPACE, content_hash, ANALYSIS_VERSION)
    try:
        library.artifacts_for(settings).publish(key, path)
    except OSError as error:
        # the file above is complete and is what a read falls back to, so the song is still fine
        log.warning("Features for song %s were not stored by content: %s", song_id, error)


def load_features(
    settings: Settings,
    song_id: int,
    names: tuple[str, ...] | None = None,
    *,
    from_file: bool = False,
) -> dict[str, np.ndarray]:
    """A song's arrays. `names` reads only those (r8d): each member of the file is decompressed
    on its own, so planning skips the raw beats and the waveform it never looks at.

    With `core.engine_store` on they come through the engine store's features artifact, with
    this file as the fallback (`engine_store.songs`); `from_file` always reads this file."""
    if not from_file and flags.on("core.engine_store") and settings.db_path.exists():
        from selecta.engine_store import library
        from selecta.engine_store import songs as stored

        return stored.load_features(
            library.store_for(settings.db_path),
            library.artifacts_for(settings),
            song_id,
            names,
            legacy=settings.features_dir,
        )
    return read_features(features_path(settings, song_id), names)
