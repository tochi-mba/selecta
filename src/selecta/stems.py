"""On-demand, windowed stem separation with a strict least-recently-used disk cap.

The Desktop splits with Demucs (`run_demucs`). In cloud mode Demucs's weights are not cleared
and Spleeter's are (docs/saas/licence-register.md), so a hosted worker splits the same windows
with Spleeter in its own process (`selecta.separator`), into the same four files, and every
caller (the vocal sense, the stem moves) works unchanged. A cache never mixes the two: a
Spleeter window has a key of its own. A window is keyed by the song file's bytes and the stretch
(`content_sha`), so the same song at another path finds the stems already split."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf

from selecta import flags, jobs
from selecta.config import SAMPLE_RATE, Settings
from selecta.eta import JobClock

MIN_CACHE_BYTES = 512 * 1024**2
FREE_SPACE_RESERVE = 2 * 1024**3
"""However high the limit is set, leave this much of the drive free."""
HOLD_SECONDS = 30 * 60
"""A window this process made or reused this recently is still in use: a seam needs both of its
songs' windows, and making the second must never throw away the first."""

_held: dict[str, float] = {}


def _hold(name: str) -> None:
    _held[name] = time.monotonic()


def held_windows() -> set[str]:
    """Stem windows this process is still working with (see `HOLD_SECONDS`)."""
    now = time.monotonic()
    for name, at in list(_held.items()):
        if now - at > HOLD_SECONDS:
            _held.pop(name, None)
    return set(_held)


@dataclass(frozen=True)
class StemWindow:
    vocals: Path
    drums: Path
    bass: Path
    other: Path


def band_of(stems: StemWindow) -> Path:
    """Everything except the voice, written once beside the stems it comes from."""
    path = stems.vocals.parent / "band.wav"
    if not path.exists():
        drums = sf.read(stems.drums, dtype="float32")[0]
        bass = sf.read(stems.bass, dtype="float32")[0]
        other = sf.read(stems.other, dtype="float32")[0]
        # whole or not there: a crash mid-write must not leave a short band that looks finished
        partial = path.with_name(path.name + ".part")
        try:
            sf.write(partial, drums + bass + other, SAMPLE_RATE, subtype="FLOAT", format="WAV")
            os.replace(partial, path)
        finally:
            partial.unlink(missing_ok=True)
    return path


def _file_stats(folder: Path) -> tuple[list[os.stat_result], os.stat_result | None]:
    """Every file under `folder` (not following linked folders, as rglob doesn't), and its own
    window.json, if there is one."""
    top = os.fspath(folder)
    stats: list[os.stat_result] = []
    marker = None
    pending = [top]
    while pending:
        place = pending.pop()
        with os.scandir(place) as entries:
            for entry in entries:
                own_marker = place == top and entry.name == "window.json"
                if entry.is_symlink() or (hasattr(entry, "is_junction") and entry.is_junction()):
                    continue
                if entry.is_file():
                    stats.append(os.stat(entry.path))
                    if own_marker:
                        marker = stats[-1]
                elif entry.is_dir(follow_symlinks=False):
                    pending.append(entry.path)
                    if own_marker:
                        marker = os.stat(entry.path)
    return stats, marker


def _window_dirs(root: Path) -> list[tuple[Path, int, float]]:
    """Each cached folder with its size and when it was last used.

    A file shared with other folders by a hard link (`cache_care` links identical clips) counts
    its share once per link, so the total is what the disk really holds. Another process may be
    pruning at the same moment, so a folder that vanishes mid-look is simply left out.
    """
    found = []
    with os.scandir(root) as entries:
        folders = [
            Path(entry.path) for entry in entries
            if entry.is_dir() and not entry.is_symlink()
            and not (hasattr(entry, "is_junction") and entry.is_junction())
        ]
    for folder in folders:
        try:
            # r11: one walk with scandir, whose entries already know what's a file, and one stat
            # per file (for its links); rglob asked the disk twice per file
            stats, marker = _file_stats(folder)
            if not stats:
                continue
            size = sum(stat.st_size // max(stat.st_nlink, 1) for stat in stats)
            if marker is not None:
                touched = marker.st_mtime
            else:
                # last read (see `mark_used`) or last written, whichever is later
                touched = max(max(stat.st_atime, stat.st_mtime) for stat in stats)
        except OSError:
            continue
        found.append((folder, size, touched))
    return found


def mark_used(path: Path) -> None:
    """Record that a cached file was just used, for the least-recently-used order. Windows
    rarely updates access times on its own, so serving a clip sets it here. Only the access time
    moves: the modified time, which browsers and the seam records compare, is left alone."""
    try:
        stat = path.stat()
        os.utime(path, ns=(time.time_ns(), stat.st_mtime_ns))
    except OSError:
        pass


def _covers(settings: Settings) -> tuple[list[tuple[Path, int, float]], int]:
    """The song files' own covers (`<home>/art/v1/`): each picture with its size
    and when it was last shown, and the bytes of the small per-file markers. A picture is its own
    item in the cache's least-recently-used trim, since a cover read again from its file is
    whole on its own; the markers are only counted (cache_care tidies them)."""
    from selecta.library import art

    root = settings.home / "art" / art.VERSION
    pictures: list[tuple[Path, int, float]] = []
    markers = 0
    for place, evictable in ((root / "pictures", True), (root / "files", False)):
        try:
            entries = list(os.scandir(place))
        except OSError:
            continue
        for entry in entries:
            try:
                if not entry.is_file(follow_symlinks=False):
                    continue
                stat = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            if evictable:
                pictures.append((Path(entry.path), stat.st_size, max(stat.st_atime, stat.st_mtime)))
            else:
                markers += stat.st_size
    return pictures, markers


def _prune(
    root: Path | list[Path],
    cap: int,
    keep: set[str] | None = None,
    protect: set[str] | None = None,
    covers: tuple[list[tuple[Path, int, float]], int] = ([], 0),
) -> None:
    """Delete whole windows, oldest first, since one missing stem makes the rest useless, and
    single cover pictures (`covers`) in the same least-recently-used order.

    Active windows named in `keep` survive this trim. Priority windows named in `protect` are
    never evicted; the cache can temporarily exceed its target if those alone exceed the budget.
    """
    keep = keep or set()
    protect = protect or set()
    roots = [root] if isinstance(root, Path) else root
    windows = [window for place in roots if place.is_dir() for window in _window_dirs(place)]
    pictures, fixed = covers
    items = [(*window, False) for window in windows] + [(*picture, True) for picture in pictures]
    total = sum(size for _, size, _, _ in items) + fixed

    def held(path: Path, picture: bool) -> bool:
        return not picture and (path.name in keep or path.name in protect)

    ordered = sorted(items, key=lambda item: (held(item[0], item[3]), item[2]))
    for path, size, _, picture in ordered:
        if total <= cap:
            break
        if held(path, picture):
            continue
        if picture:
            # read again from its own file the next time it is shown (library/art.py cover_for)
            with contextlib.suppress(OSError):
                path.unlink()
        else:
            shutil.rmtree(path, ignore_errors=True)
        total -= size


def cache_roots(settings: Settings) -> list[Path]:
    """Everything Selecta can make again: separated stems, finished seams and (r10) whole songs
    decoded for the song audio route."""
    return [
        settings.home / "stems",
        settings.renders_dir / "seams",
        settings.renders_dir / "auditions",
        settings.renders_dir / "songs",
    ]


def cache_bytes(settings: Settings) -> int:
    pictures, markers = _covers(settings)
    return sum(
        size
        for place in cache_roots(settings)
        if place.is_dir()
        for _, size, _ in _window_dirs(place)
    ) + sum(size for _, size, _ in pictures) + markers


def largest_cache_bytes(settings: Settings) -> int:
    """The most the cache may ever hold: what it holds now plus free space, less a safety margin."""
    return cache_room(settings)[1]


def cache_room(settings: Settings) -> tuple[int, int]:
    """What the cache holds now, and the most it may ever hold, from one walk of it (r8d). Asking
    `cache_bytes` and `largest_cache_bytes` one after the other walked every cached file twice."""
    used = cache_bytes(settings)
    free = shutil.disk_usage(settings.home).free
    return used, max(MIN_CACHE_BYTES, used + free - FREE_SPACE_RESERVE)


def _priority_window_names(settings: Settings) -> set[str]:
    """Find cached stem windows belonging to songs the user marked as priority."""
    root = settings.home / "stems"
    if not root.is_dir() or not settings.db_path.is_file():
        return set()
    try:
        from selecta.engine_store import library_reads

        with sqlite3.connect(settings.db_path) as conn:
            paths = {str(Path(path).resolve()) for path in library_reads.priority_paths(conn)}
    except sqlite3.Error:
        return set()
    protected = set()
    for folder in root.iterdir():
        marker = folder / "window.json"
        try:
            source = str(Path(json.loads(marker.read_text("utf-8"))["source"]).resolve())
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if source in paths:
            protected.add(folder.name)
    return protected


def prune_cache(settings: Settings, keep: set[str] | None = None) -> None:
    """Keep the cache under the person's limit, and never let it fill the drive.

    Whoever calls this, the current mix's seams survive it: the seam worker records them
    (`cache_care.protected_keys`), and the stem windows this process is still using stay too.
    """
    from selecta import cache_care

    cap = min(settings.effective_cache_cap_bytes, largest_cache_bytes(settings))
    kept = set(keep or ()) | held_windows() | cache_care.protected_keys(settings)
    _prune(cache_roots(settings), cap, kept, _priority_window_names(settings), _covers(settings))


def run_demucs(wav: Path, out_dir: Path) -> Path:
    """Run Demucs from this environment, wherever the app was started from."""
    from selecta.modes.models import require_model

    require_model("demucs.htdemucs")
    command = [
        sys.executable,
        "-m",
        "demucs",
        "-d",
        "cpu",
        "-n",
        "htdemucs",
        "--shifts",
        "0",
        "-o",
        str(out_dir),
        str(wav),
    ]
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(
            command,
            stdout=subprocess.DEVNULL,
            stderr=errors,
            creationflags=jobs.child_priority(),
        )
        try:
            while True:
                try:
                    process.wait(timeout=1.0)
                    break
                except subprocess.TimeoutExpired:
                    jobs.check_in()
        except jobs.Interrupted:
            jobs.kill_tree(process.pid)
            raise
        if process.returncode:
            errors.seek(0)
            raise subprocess.CalledProcessError(process.returncode, command, stderr=errors.read())
    return out_dir / "htdemucs" / wav.stem


def separate_audio(audio: np.ndarray) -> dict[str, np.ndarray]:
    """Split audio already in memory, for checks that don't need to keep the stems."""
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        wav = work / "clip.wav"
        sf.write(wav, audio, SAMPLE_RATE, subtype="FLOAT")
        produced = run_demucs(wav, work)
        return {
            name: sf.read(produced / f"{name}.wav", dtype="float32")[0]
            for name in ("vocals", "drums", "bass", "other")
        }


_contents: dict[tuple[str, int, int], str] = {}


def content_sha(source: Path) -> str:
    """The SHA-256 of a song file's bytes, worked out once per file as it stands now. A stem
    window is keyed by this, never by where the file happens to be: a cloud worker downloads each
    song to a new scratch path for every job, and a key with that path in it never hit (C9)."""
    found = source.stat()
    memo = (str(source.resolve()), found.st_mtime_ns, found.st_size)
    if memo not in _contents:
        digest = hashlib.sha256()
        with source.open("rb") as file:
            for block in iter(lambda: file.read(1 << 20), b""):
                digest.update(block)
        if len(_contents) > 256:
            _contents.clear()
        _contents[memo] = digest.hexdigest()
    return _contents[memo]


def _complete(folder: Path) -> bool:
    return all((folder / f"{name}.wav").exists() for name in ("vocals", "drums", "bass", "other"))


def _window_folder(settings: Settings, source: Path, start: float, duration: float) -> Path:
    """Where this window's four stems live: keyed by the song's bytes, the stretch and the
    separator (a Spleeter window has a key of its own). A window the Desktop split before
    windows were keyed by content keeps its old place, so it isn't split again."""
    root = settings.home / "stems"
    spleeter = spleeter_here()
    origin = f"{content_sha(source)}:{start:.3f}:{duration:.3f}"
    current = (
        root
        / hashlib.sha256((origin + (":spleeter" if spleeter else "")).encode()).hexdigest()[:20]
    )
    if spleeter or _complete(current):
        return current
    older = (
        root
        / hashlib.sha256(
            f"{source.resolve()}:{source.stat().st_mtime}:{start:.3f}:{duration:.3f}".encode()
        ).hexdigest()[:20]
    )
    return older if _complete(older) else current


_separating = [0.0]


def seconds_separating() -> float:
    """How long this process has spent splitting stems, so a job can tell it from its other work."""
    return _separating[0]


def window_is_ready(settings: Settings, source: Path, start: float, duration: float) -> bool:
    """Whether separating this window would be instant, because it's already been done."""
    try:
        folder = _window_folder(settings, source, start, duration)
    except OSError:
        return False
    return _complete(folder)


def spleeter_here() -> bool:
    """Whether this process splits with Spleeter: in cloud mode, where Demucs may not load."""
    from selecta.modes.core import Mode, current_mode

    return current_mode() is Mode.CLOUD


def _spleeter_window(excerpt: Path, paths: StemWindow) -> None:
    """Split a window with Spleeter here, into the four files Demucs would write. They add up to
    the window (Spleeter's `other` carries what its masks leave)."""
    from selecta.separator import spleeter

    audio, _ = sf.read(excerpt, dtype="float32", always_2d=True)
    if audio.shape[1] == 1:
        audio = np.repeat(audio, 2, axis=1)
    stems = spleeter.separate(audio[:, :2], check_in=jobs.check_in).stems
    for name, destination in paths.__dict__.items():
        sf.write(destination, stems[name], SAMPLE_RATE, subtype="FLOAT")


def separate_window(
    settings: Settings, source: Path, start: float, duration: float = 46.0
) -> StemWindow:
    """Separate only the transition window; Demucs (Spleeter in Cloud) is optional until this is
    called. With stems turned off in this build, nothing is ever separated: every caller is
    meant to have checked."""
    flags.require("stems")
    spleeter = spleeter_here()
    target = _window_folder(settings, source, start, duration)
    paths = StemWindow(*(target / f"{name}.wav" for name in ("vocals", "drums", "bass", "other")))
    _hold(target.name)
    if all(path.exists() for path in paths.__dict__.values()):
        marker = target / "window.json"
        if marker.exists():
            marker.touch()
        return paths
    target.mkdir(parents=True, exist_ok=True)
    excerpt = target / "window.wav"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-protocol_whitelist",  # local files only, as in selecta.audio.decode
            "file,pipe",
            "-ss",
            str(max(0.0, start)),
            "-t",
            str(duration),
            "-i",
            str(source),
            "-ar",
            "44100",
            "-ac",
            "2",
            str(excerpt),
        ],
        check=True,
        capture_output=True,
    )
    started = time.monotonic()
    produced = None if spleeter else run_demucs(excerpt, target)
    if spleeter:
        _spleeter_window(excerpt, paths)
    took = time.monotonic() - started
    _separating[0] += took
    JobClock(settings.home).record("stem_window", took)
    if produced is not None:
        for name, destination in paths.__dict__.items():
            shutil.move(str(produced / f"{name}.wav"), destination)
    excerpt.unlink(missing_ok=True)
    (target / "window.json").write_text(
        json.dumps({"source": str(source.resolve()), "start": start, "duration": duration}),
        "utf-8",
    )
    prune_cache(settings, {target.name})
    return paths
