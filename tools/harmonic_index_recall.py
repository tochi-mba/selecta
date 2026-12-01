#!/usr/bin/env python3
"""How much the chord-delta index finds of what the full harmonic sweep finds, and how fast.

The account's sweep (`engine_store.harmonic.catch_up`) compares each new song with every song
swept before it (`sweep_many.best_links` over all of them). Past `harmonic.INDEX_FROM` songs it
scores a song only against the partners a chord-delta index retrieves for it
(`_catch_up_indexed`). This runs both, in memory, on the same library and in the same order, and
reports, for each library size asked for:

- recall of the pairs a member said yes to (a Desktop home's approved harmonic links), or, for the
  made-up library, of the pairs planted to share an eight-bar chord run (a yes stands in for those);
- recall of the full sweep's 50 best links (`chord_index.link_rank`, the order Harmonic matches
  lists them in);
- wall time for each path, and the index's partners per song.

Read-only. A Desktop home is opened read-only, and only a copy should be given (never the live
`~/.selecta`). With no home, or one with too few analysed songs, it builds a made-up library:
songs of verse and chorus sections on common four-chord progressions in random keys, with bass,
sevenths, noise and bars that straddle two chords, some pairs of songs sharing a distinctive
eight-bar run at a key move a suggestion may use.

    python tools/harmonic_index_recall.py --sizes 300,700,1500 --seed 7
    python tools/harmonic_index_recall.py --home C:/copy-of-selecta-home
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from selecta.analysis.song import SongInfo  # noqa: E402
from selecta.discovery.chord_index import (  # noqa: E402
    SUNG_SAFE,
    ChordIndex,
    IndexedSong,
    extract_buckets,
    link_rank,
)
from selecta.discovery.sweep_many import Sheet, best_links, sheet  # noqa: E402
from selecta.engine_store.harmonic import MOST_PER_SONG, PARTNERS  # noqa: E402

TOP = 50
TARGET_YES = 0.90
TARGET_TOP = 0.80

# a few progressions half of all pop leans on, as (root step from the key, minor) per bar
COMMON = [
    [(0, 0), (7, 0), (9, 1), (5, 0)],
    [(9, 1), (5, 0), (0, 0), (7, 0)],
    [(0, 0), (9, 1), (5, 0), (7, 0)],
    [(0, 0), (5, 0), (7, 0), (5, 0)],
    [(2, 1), (7, 0), (0, 0), (0, 0)],
    [(9, 1), (7, 0), (5, 0), (7, 0)],
]
# the diatonic triads of a major key; a minor key is the same set from its relative major
DIATONIC = [(0, 0), (2, 1), (4, 1), (5, 0), (7, 0), (9, 1)]
COMMON_SHARE = 0.25
"""How often a section uses one of `COMMON` rather than its own diatonic progression."""


def _progression(rng: np.random.Generator) -> list[tuple[int, int]]:
    """Four bars of chords: a common progression, or the song's own from the key's triads,
    sometimes with a chord held for two bars."""
    if rng.random() < COMMON_SHARE:
        return list(COMMON[int(rng.integers(0, len(COMMON)))])
    chords = [DIATONIC[int(rng.integers(0, len(DIATONIC)))] for _ in range(4)]
    if rng.random() < 0.35:
        chords = [chords[0], chords[0], chords[1], chords[1]]
    return chords


def _chord(root: int, minor: bool, rng: np.random.Generator) -> np.ndarray:
    """One bar's chroma for a triad with its bass, maybe a seventh, and some noise."""
    bar = rng.gamma(1.2, 0.06, 12)
    third = 3 if minor else 4
    for step, level in ((0, 1.0), (third, 0.8), (7, 0.75)):
        bar[(root + step) % 12] += level * rng.uniform(0.75, 1.1)
    bar[root % 12] += 0.4 * rng.uniform(0.5, 1.0)  # the bass
    if rng.random() < 0.3:
        bar[(root + (10 if minor else 11)) % 12] += rng.uniform(0.2, 0.5)  # a seventh
    return bar


def _bars(run: list[tuple[int, int]], key: int, rng: np.random.Generator) -> list[np.ndarray]:
    bars = []
    for index, (step, minor) in enumerate(run):
        bar = _chord(key + step, bool(minor), rng)
        if rng.random() < 0.12 and index + 1 < len(run):  # a bar that changes chord halfway
            following = run[index + 1]
            bar = 0.55 * bar + 0.45 * _chord(key + following[0], bool(following[1]), rng)
        bars.append(bar)
    return bars


def _song(song_id: int, artist: str, chroma: np.ndarray, bpm: float) -> SongInfo:
    bars = len(chroma)
    period = 60.0 / bpm
    return SongInfo(
        id=song_id, path=f"{song_id}.wav", artist=artist, title=f"Song {song_id}", genre=None,
        family="other", duration=bars * 4 * period, bpm=bpm,
        beats=np.arange(bars * 4, dtype=float) * period, bar_starts=np.arange(0, bars * 4, 4),
        beats_per_bar=4, constant_tempo=True, grid_confidence=1.0, sections=[], camelot="8A",
        key_confidence=1.0, lufs=-14.0, peak_db=-2.0, energy=0.5,
        energy_bars=np.ones(bars, dtype=np.float32),
        low_share_bars=np.ones(bars, dtype=np.float32) * 0.3,
        chroma_bars=chroma.astype(np.float32),
    )


def made_up(count: int, seed: int) -> tuple[list[SongInfo], set[tuple[int, int]]]:
    """A made-up library and the pairs planted to share a distinctive eight-bar run."""
    rng = np.random.default_rng(seed)
    songs: list[list[np.ndarray]] = []
    keys, bpms = [], []
    for _ in range(count):
        key = int(rng.integers(0, 12))
        verse, chorus = _progression(rng), _progression(rng)
        bars: list[np.ndarray] = []
        bars += [_chord(key, False, rng) * rng.uniform(0.3, 0.6) for _ in range(4)]  # intro
        for section in (verse, chorus, verse, chorus, chorus):
            for _ in range(4 if section is verse else 2):
                bars += _bars(section if section is chorus else verse, key, rng)
        bars += [_chord(key, False, rng) * 0.4 for _ in range(4)]  # outro
        songs.append(bars)
        keys.append(key)
        bpms.append(float(rng.choice([96.0, 110.0, 118.0, 122.0, 124.0, 126.0, 128.0, 140.0])))
    planted: set[tuple[int, int]] = set()
    moves = sorted(SUNG_SAFE)
    for _ in range(max(1, count // 12)):
        a, b = (int(value) for value in rng.choice(count, 2, replace=False))
        run = [(int(rng.integers(0, 12)), int(rng.integers(0, 2))) for _ in range(8)]
        move = int(rng.choice(moves))
        at_a = int(rng.integers(4, len(songs[a]) - 12))
        at_b = int(rng.integers(4, len(songs[b]) - 12))
        songs[a][at_a : at_a + 8] = _bars(run, keys[a], rng)
        # B's run sits `move` semitones below A's, so moving B up `move` meets A
        songs[b][at_b : at_b + 8] = _bars(run, keys[a] - move, rng)
        bpms[b] = bpms[a] * float(rng.uniform(0.97, 1.03))
        planted.add((min(a, b) + 1, max(a, b) + 1))
    library = [
        _song(index + 1, f"Artist {index}", np.array(bars), bpms[index])
        for index, bars in enumerate(songs)
    ]
    return library, planted


def from_home(home: Path) -> tuple[list[SongInfo], set[tuple[int, int]]]:
    """The analysed songs of a Desktop home (a copy), and the pairs answered yes, read-only."""
    from selecta.analysis.song import load_song
    from selecta.config import Settings

    settings = Settings(home=home)
    conn = sqlite3.connect(f"file:{settings.db_path.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        ids = [int(row[0]) for row in conn.execute("SELECT song_id FROM analysis ORDER BY song_id")]
        songs = []
        for song_id in ids:
            try:
                songs.append(load_song(conn, settings, song_id))
            except Exception as problem:  # noqa: BLE001 - one unreadable song is skipped
                print(f"skipped song {song_id}: {problem}", file=sys.stderr)
        yes = {
            (min(int(a), int(b)), max(int(a), int(b)))
            for a, b in conn.execute(
                "SELECT song_a, song_b FROM seam_book "
                "WHERE kind = 'harmonic_sequence_candidate' AND status = 'approved'"
            )
        }
    finally:
        conn.close()
    return songs, yes


Kept = dict[tuple[int, int], float]


def full_sweep(sheets: list[Sheet]) -> tuple[Kept, float]:
    """`catch_up`'s full path: each song against every song before it."""
    kept: Kept = {}
    began = time.perf_counter()
    for index, one in enumerate(sheets):
        _keep(kept, best_links(one, sheets[:index], MOST_PER_SONG), sheets)
    return kept, time.perf_counter() - began


def indexed_sweep(sheets: list[Sheet], partners: int = PARTNERS) -> tuple[Kept, float, float]:
    """`_catch_up_indexed`: each song against the partners the chord index retrieves for it."""
    kept: Kept = {}
    by_id = {one.id: one for one in sheets}
    index = ChordIndex()
    compared: set[int] = set()
    retrieved = 0
    began = time.perf_counter()
    for one in sheets:
        buckets = extract_buckets(one.chroma, one.starts)
        found = index.candidates(
            one.id, one.artist, one.bpm, buckets, allowed_ids=compared, max_candidates=partners
        )
        retrieved += len(found)
        _keep(kept, best_links(one, [by_id[i] for i in found], MOST_PER_SONG), sheets)
        index.add(IndexedSong(one.id, one.artist, one.bpm, one.beats_per_bar, buckets))
        compared.add(one.id)
    return kept, time.perf_counter() - began, retrieved / max(1, len(sheets))


_BPM: dict[int, float | None] = {}


def _keep(kept: Kept, links: list, sheets: list[Sheet]) -> None:
    """Each kept link's pair, with how well it plays (`link_rank`), the best when kept twice."""
    for a, b, _kind, payload, score in links:
        rank = link_rank(payload, score, *_bpms(sheets, a, b))
        kept[(a, b)] = max(kept.get((a, b), -9.0), rank)


def _bpms(sheets: list[Sheet], a: int, b: int) -> tuple[float | None, float | None]:
    if not _BPM:
        _BPM.update({one.id: one.bpm for one in sheets})
    return _BPM.get(a), _BPM.get(b)


def measure(songs: list[SongInfo], yes: set[tuple[int, int]], partners: int, planted: bool) -> dict:
    """Both sweeps over `songs`. `yes` are a home's approved pairs, or, `planted`, the pairs the
    made-up library planted, of which only those the full sweep keeps could have been heard and
    answered: those stand in for the yes pairs."""
    _BPM.clear()
    sheets = sorted((made for made in map(sheet, songs) if made is not None), key=lambda s: s.id)
    full, full_s = full_sweep(sheets)
    indexed, indexed_s, mean_partners = indexed_sweep(sheets, partners)
    top = sorted(full, key=lambda pair: -full[pair])[:TOP]
    answered = [pair for pair in yes if pair in full] if planted else sorted(yes)
    return {
        "songs": len(sheets),
        "planted_pairs": len(yes) if planted else None,
        "planted_found_full": _share([pair in full for pair in yes]) if planted else None,
        "planted_found_index": _share([pair in indexed for pair in yes]) if planted else None,
        "yes_pairs": len(answered),
        "yes_recall_index": _share([pair in indexed for pair in answered]),
        "top50_recall_index": _share([pair in indexed for pair in top]),
        "links_full": len(full),
        "links_index": len(indexed),
        "seconds_full": round(full_s, 2),
        "seconds_index": round(indexed_s, 2),
        "ms_per_song_full": round(1000 * full_s / max(1, len(sheets)), 1),
        "ms_per_song_index": round(1000 * indexed_s / max(1, len(sheets)), 1),
        "partners_per_song": round(mean_partners, 1),
    }


def _share(hits: list[bool]) -> float | None:
    return round(sum(hits) / len(hits), 3) if hits else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--home", type=Path, help="a COPY of a Desktop SELECTA_HOME")
    parser.add_argument("--sizes", default="700", help="made-up library sizes, comma separated")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--partners", type=int, default=PARTNERS)
    parser.add_argument("--min-songs", type=int, default=100)
    parser.add_argument("--json", type=Path, help="also write the results here")
    args = parser.parse_args(argv)
    results = []
    if args.home is not None:
        songs, yes = from_home(args.home)
        usable = [song for song in songs if song.chroma_bars is not None]
        print(f"home {args.home}: {len(usable)} analysed songs with chroma, {len(yes)} yes pairs")
        if len(usable) >= args.min_songs:
            results.append({"library": "home", **measure(usable, yes, args.partners, False)})
        else:
            print(f"fewer than {args.min_songs}: measuring a made-up library instead")
    if not results:
        for size in (int(part) for part in args.sizes.split(",") if part.strip()):
            songs, planted = made_up(size, args.seed)
            made = measure(songs, planted, args.partners, True)
            results.append({"library": f"made-up {size}", **made})
            print(json.dumps(results[-1]), flush=True)
    else:
        print(json.dumps(results[-1]))
    for row in results:
        ok = (row["yes_recall_index"] or 0) >= TARGET_YES
        ok = ok and (row["top50_recall_index"] or 0) >= TARGET_TOP
        print(f"{row['library']}: index recall of yes pairs {row['yes_recall_index']}, of the top "
              f"{TOP} {row['top50_recall_index']}; {row['seconds_full']} s full against "
              f"{row['seconds_index']} s indexed; {'holds' if ok else 'below target'}")
    if args.json is not None:
        args.json.write_text(json.dumps(results, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
