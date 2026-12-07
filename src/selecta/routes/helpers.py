"""What the routes share: finding songs, reading mixes and drafts."""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Callable

from fastapi import HTTPException

from selecta import db, jobs, mix
from selecta import requests as song_requests
from selecta.api_common import _counts
from selecta.config import ANALYSIS_VERSION
from selecta.engine_store import library_reads, library_rows
from selecta.eta import combine, mix_time_left, time_ahead
from selecta.seams import STUDIO_SESSION, SeamRequest, request_from
from selecta.stems import cache_room


def add_routes(app, ctx) -> None:
    background = ctx.background
    settings = ctx.settings
    store = ctx.store

    links_cache: dict = {"stamp": None, "links": []}

    library_cache: dict = {}

    library_lock = threading.Lock()

    def connect() -> sqlite3.Connection:
        return db.connect(settings.db_path)

    def analysed_or_404(conn: sqlite3.Connection, song_id: int):
        from selecta.analysis.song import load_song

        try:
            return load_song(conn, settings, song_id)
        except (KeyError, OSError) as problem:
            raise HTTPException(404, "That song hasn't been analysed yet.") from problem

    def never_played(conn: sqlite3.Connection) -> set[int]:
        return set(db.preference(conn, "never_play", []))

    def all_links(conn: sqlite3.Connection):
        """Word links across the library. r8d: found again only when the timed lyrics they come
        from have changed. They were found again every ten minutes, and on every call while a
        library had none, and finding them parses every song's lyrics (seconds on a laptop)."""
        from selecta.discovery.search import lyric_links

        with library_rows.reading(conn) as source:
            stamp = tuple(
                source.execute(
                    "SELECT COUNT(*), MAX(l.fetched_at), TOTAL(l.song_id), TOTAL(s.mtime), "
                    "MAX(s.id) FROM lyrics l JOIN songs s ON s.id=l.song_id "
                    "WHERE l.status='synced' AND l.synced IS NOT NULL "
                    "AND s.is_music=1 AND s.duplicate_of IS NULL"
                ).fetchone()
            )
        if links_cache["stamp"] != stamp:
            links_cache["links"] = lyric_links(conn)
            links_cache["stamp"] = stamp
        return links_cache["links"]

    def songs_in_line(conn: sqlite3.Connection) -> list[int]:
        """Songs a person asked for that aren't done, with the one being worked on first."""
        return [
            song
            for song in list(background.asked)
            if not db.is_analysed(conn, song, ANALYSIS_VERSION)
        ]

    def one_look(scan: bool = True) -> Callable[[str], dict]:
        """Seam states for reading many mixes in one request: one look at which seams exist on
        disk (unless `scan` is off, for a handful of seams), and each seam read at most once
        however many mixes, or passes over a mix, ask for it."""
        reader = store.status_reader() if scan else store.status
        seen: dict[str, dict] = {}

        def status(key: str) -> dict:
            if key not in seen:
                seen[key] = reader(key)
            # a copy each time, since a mix's own reading adds to its states
            return dict(seen[key])

        return status

    def read_with_windows(
        conn: sqlite3.Connection,
        draft: int | None = None,
        rows: list | None = None,
        status: Callable[[str], dict] | None = None,
        songs_by_id: dict | None = None,
    ) -> list[dict]:
        """A mix, with how many stems each unfinished seam still has to split, which is what most
        decides how long it will take. Songs that can't be looked at just get the usual estimate.
        `rows` (from mix.rows_for_drafts) and `status` (from one_look) are for reading many."""
        try:
            if mix.settle_chain(conn, store, draft, rows, status):
                rows = None  # a seam changed, so read the mix again as it now is
        except sqlite3.OperationalError:
            pass  # the worker is writing, and the next look will do it
        items = mix.read_mix(conn, store, draft, rows, status)
        waiting = [
            (before, item)
            for before, item in zip(items, items[1:], strict=False)
            if item["seam"]["state"]["status"] in {"none", "queued", "rendering"}
        ]
        if not waiting:
            return items
        if songs_by_id is None:
            try:
                songs, _ = library_now(conn)
            except (OSError, ValueError, KeyError, AttributeError, TypeError):
                return items
            songs_by_id = {song.id: song for song in songs}
        for before, item in waiting:
            a, b = songs_by_id.get(before["song_id"]), songs_by_id.get(item["song_id"])
            if a is None or b is None:
                continue
            request = request_from(before["song_id"], item["song_id"], item["seam"]["settings"])
            left = store.windows_left(request, a, b)
            total = max(store.window_totals.get(request.key, 0), left)
            store.window_totals[request.key] = total
            item["seam"]["state"].update(windows=left, windows_total=total)
        return items

    def rendering_ahead(conn: sqlite3.Connection) -> list:
        """Analysis waits while mixes render, so that wait is part of how long it will take."""
        if not jobs.mix_is_rendering(settings.home):
            return []
        status = one_look()
        mixes = [read_with_windows(conn, status=status)]
        mixes += [read_with_windows(conn, draft, status=status) for draft in mix.line_order(conn)]
        return time_ahead(mixes, store.clock)[0]

    def studio_request_at(
        conn: sqlite3.Connection, position: int, draft: int | None = None
    ) -> tuple:
        request = seam_request_at(conn, position, draft)
        session = SeamRequest(
            request.a,
            request.b,
            STUDIO_SESSION,
            exit_bar=request.exit_bar,
            entry_bar=request.entry_bar,
        )
        return request, session

    def mix_payload(conn: sqlite3.Connection, draft: int | None = None) -> dict:
        # each seam read from disk once, though settling and reading both ask, and so may the
        # mixes ahead of this one
        status = one_look(scan=False)
        items = read_with_windows(conn, draft, status=status)
        payload = {
            "mix": items,
            "name": mix.mix_name(conn, draft),
            "can_undo": mix.can_undo(conn, draft),
        }
        if draft is None:
            marks = song_requests.marks_for(conn, [item["song_id"] for item in items])
            for item in items:
                if item["song_id"] in marks:
                    item["from_request"] = marks[item["song_id"]]
            return {**payload, "eta": mix_time_left(items, store.clock)}
        line = mix.line_order(conn)
        before = line[: line.index(draft)] if draft in line else line
        ahead, seen = time_ahead(
            [
                read_with_windows(conn, status=status),
                *(read_with_windows(conn, other, status=status) for other in before),
            ],
            store.clock,
        )
        eta = mix_time_left(items, store.clock, ahead=ahead, seen=seen)
        if draft not in line:
            # these won't start by themselves, so there's no time to quote for them
            for item in items[1:]:
                if item["seam"]["state"]["status"] == "none":
                    item["seam"]["state"].pop("eta", None)
        place = line.index(draft) + 1 if draft in line else None
        return {**payload, "eta": eta, "draft": {"id": draft, "place": place}}

    def draft_summary(
        row: sqlite3.Row,
        items: list[dict],
        place: int | None,
        eta: dict | None,
        own: float,
    ) -> dict:
        states = [item["seam"]["state"] for item in items[1:]]
        stored = len(json.loads(row["items"]))
        return {
            "id": row["id"],
            "name": row["name"],
            "songs": len(items),
            "seconds": sum(item["duration"] or 0 for item in items),
            "seams": len(states),
            "ready": sum(state["status"] == "ready" for state in states),
            "failed": sum(state["status"] == "failed" for state in states),
            "waiting": sum(state["status"] in {"none", "queued", "rendering"} for state in states),
            "rendering": any(state["status"] == "rendering" for state in states),
            "place": place,
            "eta": eta,
            "to_render": round(own),
            "missing": max(stored - len(items), 0),
            # The returned song order makes a draft's Mix Sleeve reflect what it
            # really holds (SF-0206-04).
            "song_ids": [item["song_id"] for item in items],
        }

    def drafts_payload(conn: sqlite3.Connection) -> dict:
        # r11: thousands of seam estimates, and one look at the job times file for all of them
        with store.clock.held():
            return _drafts_payload(conn)

    def _drafts_payload(conn: sqlite3.Connection) -> dict:
        # One query for the drafts (without their revisions), one for all of their songs, and one
        # look at the seams on disk, rather than several queries and a disk read per seam per draft.
        rows = {row["id"]: row for row in mix.all_drafts(conn)}
        status = one_look()
        loaded = mix.rows_for_drafts(conn, {draft: row["items"] for draft, row in rows.items()})
        # One library snapshot for the whole draft list. Re-reading it per draft used to
        # execute thousands of SQLite queries for a 500-draft library.
        try:
            songs, _ = library_now(conn)
        except (OSError, ValueError, KeyError, AttributeError, TypeError):
            songs = []
        songs_by_id = {song.id: song for song in songs}
        items = {
            draft: read_with_windows(conn, draft, loaded[draft], status, songs_by_id)
            for draft in rows
        }
        for draft in mix.line_order(conn):
            # a mix with nothing left to render has had its turn
            if not any(seam_unfinished(item) for item in items[draft]):
                mix.leave_line(conn, draft)
        line = mix.line_order(conn)
        current = read_with_windows(conn, status=status, songs_by_id=songs_by_id)
        # each place adds one more mix to what is ahead of it, rather than adding them all up again
        ahead, seen = time_ahead([current], store.clock)
        places: dict[int, tuple[int, dict]] = {}
        for index, draft in enumerate(line):
            more, seen = time_ahead([items[draft]], store.clock, seen=seen)
            ahead = [*ahead, *more]
            places[draft] = (index + 1, combine(ahead).as_dict())
        summaries = []
        for draft in sorted(rows, key=lambda d: line.index(d) if d in line else len(line)):
            place, eta = places.get(draft, (None, None))
            own = combine(time_ahead([items[draft]], store.clock)[0]).seconds
            summaries.append(draft_summary(rows[draft], items[draft], place, eta, own))
        left, _ = time_ahead([current], store.clock)
        # r8a: only a line can be held up by a full cache, and one walk of it says both numbers
        out_of_room = False
        if line:
            used, largest = cache_room(settings)
            out_of_room = used >= min(settings.effective_cache_cap_bytes, largest)
        return {
            "drafts": summaries,
            "current": {
                "name": mix.mix_name(conn),
                "songs": len(current),
                "left": len(left),
                "eta": combine(left).as_dict(),
            },
            "out_of_room": out_of_room,
        }

    def seam_unfinished(item: dict) -> bool:
        seam = item.get("seam")
        return bool(seam) and seam["state"]["status"] in {"none", "queued", "rendering"}

    def wake_the_worker() -> None:
        if store.prepare_links:
            store.start()

    def phrases_of(conn: sqlite3.Connection) -> dict[tuple[int, int], str]:
        phrases: dict[tuple[int, int], str] = {}
        for link in all_links(conn):
            phrases.setdefault((link.song_a, link.song_b), link.phrase)
        return phrases

    def library_now(conn: sqlite3.Connection) -> tuple[list, dict]:
        """Every analysed song the person hasn't ruled out. Loading them takes a second or two, and
        they only change when more songs are analysed, so one copy is kept."""
        from selecta.planner.reel import load_library
        from selecta.planner_core.vibes import traits_of

        never = never_played(conn)
        counts = _counts(conn)
        with library_rows.reading(conn) as source:
            vocal_cues = source.execute(
                "SELECT COUNT(*) FROM lyrics WHERE status IN ('synced','instrumental')"
            ).fetchone()[0]
            corrected = tuple(
                tuple(row) for row in source.execute("SELECT * FROM song_overrides")
            )
        stamp = (counts["analysed"], vocal_cues, tuple(sorted(never)), corrected)
        with library_lock:
            if library_cache.get("stamp") != stamp:
                songs = [song for song in load_library(conn, settings) if song.id not in never]
                with library_rows.reading(conn) as source:
                    years = {
                        row["id"]: row["year"]
                        for row in source.execute("SELECT id,year FROM songs")
                    }
                library_cache.update(
                    stamp=stamp, songs=songs, traits=traits_of(songs, years), ranked=None
                )
            return library_cache["songs"], library_cache["traits"]

    def music_ids(conn: sqlite3.Connection) -> set[int]:
        return library_reads.music_ids(conn)

    def seam_request_at(
        conn: sqlite3.Connection, position: int, draft: int | None = None
    ) -> SeamRequest:
        items = mix.read_mix(conn, store, draft)
        if not 1 <= position < len(items):
            raise HTTPException(404, "There's no seam there.")
        settings_now = items[position]["seam"]["settings"]
        return request_from(
            items[position - 1]["song_id"], items[position]["song_id"], settings_now
        )

    ctx.all_links = all_links
    ctx.analysed_or_404 = analysed_or_404
    ctx.connect = connect
    ctx.drafts_payload = drafts_payload
    ctx.library_cache = library_cache
    ctx.library_now = library_now
    ctx.mix_payload = mix_payload
    ctx.music_ids = music_ids
    ctx.never_played = never_played
    ctx.phrases_of = phrases_of
    ctx.read_with_windows = read_with_windows
    ctx.rendering_ahead = rendering_ahead
    ctx.seam_request_at = seam_request_at
    ctx.seam_unfinished = seam_unfinished
    ctx.songs_in_line = songs_in_line
    ctx.studio_request_at = studio_request_at
    ctx.wake_the_worker = wake_the_worker
