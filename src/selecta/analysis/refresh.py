"""Older songs' bar features measured again in spare time (T-20261204-c728, T-20261126-07b5).

A song analysed before the drum pattern and swing (`features.rhythm_bars`) or the tone bars
(`features.tone_bars`) came has no rhythm opinion and no tone match: its features file lacks
them (`pipeline.features_behind`, `pipeline.NEWER_BAR_FEATURES`). On the Desktop, with
`analysis.refresh_bar_features` on, such a song is measured again in spare time:

- only once the library has no song waiting for its first analysis, never while analysis is
  paused, waiting while a mix renders, at the lowest priority, in a process of its own that loads
  no models and stops with the app (`python -m selecta.analysis.refresh`, which the library's
  watcher starts: `routes.library`);
- keeping the song's beats and key (`pipeline.earlier_results`), so Beat This and the key model
  never run and no bar moves: only the bar features and loudness are measured, and every seam
  made from the older analysis stays (a seam's key names the analysis version, which is the
  same). The analysis keeps its measured times, so time estimates stay those of a whole analysis;
- tried once for each revision of the bar features (`config.FEATURES_REVISION`): if it fails,
  the older analysis stands.

`selecta analyse --refresh` measures the same songs again on demand. The hosted analysis has its
own refresh (`hosted_refresh`), and a device measures its songs again with each new port of its
analysis (web/src/dsp/analysis/deviceAnalysisIds.ts).
"""

from __future__ import annotations

import sqlite3
from collections.abc import Collection
from typing import Any

from selecta import db, flags, jobs
from selecta.config import ANALYSIS_VERSION, FEATURES_REVISION, Settings, load_settings

FLAG = "analysis.refresh_bar_features"
STATE = "features_refresh"
"""The preference that remembers, for one revision of the bar features, whether every song is
up to date and which songs could not be measured again."""
PAGE = 20
"""How many songs are looked for at a time."""


def _state(conn: sqlite3.Connection) -> dict[str, Any]:
    kept = db.preference(conn, STATE, None)
    if isinstance(kept, dict) and kept.get("revision") == FEATURES_REVISION:
        failed = [int(song) for song in kept.get("failed") or []]
        return {"revision": FEATURES_REVISION, "done": bool(kept.get("done")), "failed": failed}
    return {"revision": FEATURES_REVISION, "done": False, "failed": []}


def due(conn: sqlite3.Connection) -> bool:
    """Whether the spare-time refresh may work now: on, analysis not paused, no song waiting for
    its first analysis, and not yet finished for this revision."""
    if not flags.on(FLAG) or db.preference(conn, "analysis_paused", False):
        return False
    return not _state(conn)["done"] and not db.anything_to_analyse(conn, ANALYSIS_VERSION)


def behind(
    conn: sqlite3.Connection,
    settings: Settings,
    limit: int = 0,
    skip: Collection[int] = (),
    folder: str | None = None,
) -> list[sqlite3.Row]:
    """Songs analysed at this version whose features are behind (`pipeline.features_behind`), in
    the library's order, at most `limit` (0: all), only in folders containing `folder`."""
    from selecta.analysis.pipeline import features_behind

    found = []
    for row in db.songs_analysed(conn, ANALYSIS_VERSION):
        if row["id"] in skip or (folder and folder.lower() not in (row["folder"] or "").lower()):
            continue
        if features_behind(settings, row["id"]):
            found.append(row)
            if limit and len(found) >= limit:
                break
    return found


def on_demand(
    conn: sqlite3.Connection, settings: Settings, folder: str | None = None
) -> list[sqlite3.Row]:
    """The songs `selecta analyse --refresh` measures again besides those of an older version:
    every song whose features are behind, with the flag on."""
    return behind(conn, settings, folder=folder) if flags.on(FLAG) else []


def next_songs(
    conn: sqlite3.Connection, settings: Settings, tried: Collection[int] = ()
) -> list[sqlite3.Row]:
    """The next page of songs to measure again, leaving out those that failed at this revision
    and those `tried` already. With none left the revision is marked done, so the library's
    watcher stops starting the refresh."""
    state = _state(conn)
    found = behind(conn, settings, PAGE, {*state["failed"], *tried})
    if not found:
        db.set_preference(conn, STATE, {**state, "done": True})
    return found


def refresh_song(conn: sqlite3.Connection, settings: Settings, song: sqlite3.Row) -> bool:
    """One song measured again with its beats and key kept. False when its older analysis stands,
    and then it is not tried again at this revision."""
    from selecta.analysis.pipeline import NO_MODELS, analyse_song, features_behind

    result = analyse_song(conn, settings, song, NO_MODELS)
    if result is not None and not features_behind(settings, song["id"]):
        return True
    state = _state(conn)
    failed = sorted({*state["failed"], int(song["id"])})
    db.set_preference(conn, STATE, {**state, "failed": failed})
    return False


def run(settings: Settings) -> int:
    """Measure songs again until none is behind or the refresh is no longer due (`due`), each
    after any mix that is rendering. Returns how many were brought up to date."""
    conn = db.connect(settings.db_path)
    refreshed = 0
    tried: set[int] = set()
    try:
        while due(conn):
            for song in next_songs(conn, settings, tried):
                jobs.wait_while_mix_renders(settings.home)
                if not due(conn):
                    return refreshed
                tried.add(int(song["id"]))
                refreshed += refresh_song(conn, settings, song)
        return refreshed
    finally:
        conn.close()


def main() -> None:
    jobs.lowest_priority()
    jobs.stop_when_app_stops()
    run(load_settings())


if __name__ == "__main__":
    main()
