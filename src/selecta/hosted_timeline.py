"""A hosted mix's timeline: the parts the player plays in order (`hosted_render.mix_state`).

Each song plays from where the seam into it hands over (its `b_source_end`) to where the seam out
of it takes over (its `a_source_start`), and each ready seam's clip plays between them. A seam that
isn't ready leaves the two songs back to back; so does a made seam whose cues don't fit the song
(one starting inside the seam before it, C1), which is then said as failed, with why, and not
counted ready. Moved out of
`hosted_render` unchanged, so song edits (`planner.song_edits`) can play a song as several spans
here without touching the rest of the mix's state.

The helpers it reads (`_cues`, `gain_db`, `_sign`, `_first_key`) stay in `hosted_render`, read
through the module when the timeline is made.

A seam clip's part is as long as the clip itself, in whole samples (`clip_seconds`): the worker
records the clip's own length (`cues.frames`, T-20261125-2813), so the parts after it start
where it really ends. A clip made before that has only its length to 4 decimals, which can be 2
samples longer than the clip; the player and the export never play past a file's last sample,
so nothing is heard either way.

In the export's timeline (`files`), each part after the first says how it meets the one before
(`join`), for the export's worker
(`workers.export_join`), which joins exactly as the browser plays: `"seam"` between a song and a
ready seam's clip (the player's 30 ms linear crossfade, the song carrying on past its cue or
starting before it by the join's samples), `"edit"` between two spans of one song, and `"fade"`
between two songs whose hand-off failed: the player's three-second fallback fade
(`engine/scheduler.ts fadeInto`), centred on the cut, so the song before ends `FADE / 2` early
and the song after starts `FADE / 2` in, each read on through the fade (T-20261204-d395).

With `planner.song_edits` (and `cloud.brain`, whose song facts it reads) the export's timeline
(`files`) plays each song that leaves the mix's next song as its edit: one song part per span,
asked of `planner_core.song_edits` with the same song facts, cues and earlier songs' lengths the
browser asks `POST /api/planning/edits` with as it plays the mix, so the export is the mix as it
was heard. As playback asks (`engine/schedulerEdits.ts askEdit` and `settledAt`), a song that
came in through a failed hand-off is asked from the end of the fade into it, and one that leaves
through a failed hand-off up to where the fade out of it begins. `edit_facts` reads those facts
once per timeline, and only when an edit is asked.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from typing import Any

from selecta import flags, hosted_render
from selecta.analysis.song import SongInfo
from selecta.config import SAMPLE_RATE
from selecta.planner_core import song_edits
from selecta.render.edited_native import FADE_RAMP_SECONDS as FADE

log = logging.getLogger(__name__)

BRAIN = "cloud.brain"
TOO_SOON = ("This transition would start before the one into this song ends, so the two songs "
            "play straight through here.")
"""Why a made seam that starts inside the previous one is not played (C1); the worker's own words
for one it can't make (`workers.engine_core.TOO_SOON`)."""
NO_FIT = "This transition's timing doesn't fit the song, so the two songs play straight through."


def clip_seconds(row, seconds: float) -> float:
    """A seam clip's length: its own whole samples where the worker recorded them (`frames`, at
    `config.SAMPLE_RATE`), else the 4-decimal `seconds` an older clip was given (module notes)."""
    try:
        provenance = row["provenance"] if row is not None else None
    except (KeyError, TypeError):  # a row read without its provenance
        provenance = None
    settings = provenance.get("settings") if isinstance(provenance, Mapping) else None
    cues = settings.get("cues") if isinstance(settings, Mapping) else None
    frames = cues.get("frames") if isinstance(cues, Mapping) else None
    if isinstance(frames, int) and not isinstance(frames, bool) and frames > 0:
        return frames / SAMPLE_RATE
    return round(seconds, 4)


def edit_facts(engine, workspace_id: str, songs, client, buckets
               ) -> Callable[[dict[str, Any]], SongInfo | None] | None:
    """Each song's facts for its edit (module notes), read on first use, or None with
    `planner.song_edits` or `cloud.brain` off. A song without facts plays straight."""
    if not (song_edits.on() and flags.on(BRAIN)):
        return None
    read: dict[str, SongInfo] | None = None

    def facts(song: dict[str, Any]) -> SongInfo | None:
        nonlocal read
        if read is None:
            read = _read_facts(engine, workspace_id, songs, client, buckets)
        return read.get(str(song.get("sha256") or "").lower())

    return facts


def _read_facts(engine, workspace_id: str, songs, client, buckets) -> dict[str, SongInfo]:
    from selecta.engine_store import EngineStore
    from selecta.engine_store.songs import load_songs
    from selecta.hosted_brain import catalogue_ids
    from selecta.storage.artifacts import R2ArtifactStore

    try:
        store = EngineStore(engine, workspace_id)
        ids = catalogue_ids(store, [str(song.get("sha256") or "") for song in songs])
        wanted = list(dict.fromkeys(ids.values()))
        found, missing = load_songs(store, R2ArtifactStore(client, buckets), wanted)
        by_id = dict(zip([one for one in wanted if one not in set(missing)], found, strict=True))
        return {sha: by_id[song_id] for sha, song_id in ids.items() if song_id in by_id}
    except Exception:  # noqa: BLE001 - an edit is never worth an export: the songs play straight
        log.warning("song facts for the export's edits failed in workspace %s", workspace_id,
                    exc_info=True)
        return {}


def timeline(workspace_id, songs, seams, playback, client, buckets, *, files=False,
             facts: Callable[[dict[str, Any]], SongInfo | None] | None = None):
    """The mix as the player plays it: each song from where the seam into it hands over to where
    the seam out of it takes over, and each ready seam's clip between them (module notes).
    `facts` (`edit_facts`): each song's facts for its edit, in the export's timeline."""
    from selecta.hosted_pairs import file_key as file_of

    # read through the module now, so a test that replaces one is heard here too
    _cues, _first_key, _sign = hosted_render._cues, hosted_render._first_key, hosted_render._sign
    gain_db = hosted_render.gain_db
    parts: list[dict[str, Any]] = []
    start = 0.0
    faded = False  # the export's: the hand-off into this song failed, so it fades in
    recent = song_edits.Recent()
    for index, song in enumerate(songs):
        file_key = file_of(workspace_id, song["id"], playback.get(song["id"]))
        seam = seams[index] if index < len(seams) else None
        cues = _cues(seam["row"]) if seam is not None and seam["state"] == "ready" else None
        end = float(song["duration_s"] or 0.0)
        if cues is not None and start < cues[0] <= end:
            end = cues[0]
        else:
            if cues is not None:
                # made, but it can't play where it is: said as a failed hand-off, never counted
                # ready while the player drops it (C1)
                seam.update(state="failed", why=TOO_SOON if cues[0] <= start else NO_FIT)
            cues = None
        # in the export, a failed hand-off is the player's fade, centred on the cut (module notes)
        fades_out = files and cues is None and index + 1 < len(songs)
        first, last = (FADE / 2 if faded else start), (end - FADE / 2 if fades_out else end)
        # the browser asks for a song's edit as it plans the hand-off out of it, from where the way
        # in stopped touching it to where the way out begins (song_edits.Recent)
        asked = facts is not None and files and (cues is not None or fades_out)
        found = facts(song) if asked else None
        entered, leave = (FADE if faded else start), (end - FADE if fades_out else end)
        edit = recent.ask(found, str(song["id"]), entered, leave) if found is not None else None
        spans = edit.spans if edit is not None else ((first, last),)
        url = _sign(client, buckets, file_key, workspace_id) if file_key else None
        for number, (lo, hi) in enumerate(spans):
            lo, hi = (first if number == 0 else lo), (last if number == len(spans) - 1 else hi)
            joined = "edit" if number else "seam" if parts and parts[-1]["kind"] == "seam" else None
            joined = joined or ("fade" if faded else None)
            joined = joined if files else None
            parts.append({"kind": "song", "asset_id": song["id"], "name": song["display_name"],
                          "from_s": round(lo, 4), "seconds": round(max(0.0, hi - lo), 4),
                          "gain_db": gain_db(song.get("loudness")), "url": url,
                          "file": "lossless" if file_key else "preparing",
                          **({"join": joined} if joined else {})})
            if files:
                parts[-1]["_file"] = {"key": file_key, "sha256": song.get("file_sha256")}
        if cues is not None:
            key = _first_key(seam["row"]["keys"])
            parts.append({"kind": "seam", "index": index, "from_s": 0.0,
                          "seconds": clip_seconds(seam["row"], cues[2]), "move": seam.get("move"),
                          "url": _sign(client, buckets, key, workspace_id) if key else None})
            if files:
                parts[-1].update(join="seam", _file={"key": key, "sha256": seam["row"]["checksum"]})
            start = cues[1]
        else:
            start = 0.0
        faded = fades_out
    public = [{k: v for k, v in seam.items() if k != "row"} for seam in seams]
    ready = sum(1 for seam in seams if seam["state"] == "ready")
    analysed = sum(1 for song in songs if song.get("analysis_key"))
    failed = sum(1 for seam in seams if seam["state"] in ("failed", "refused"))
    # a hand-off whose render failed plays as the two songs back to back, said on the page, so
    # one failure never keeps the rest of the mix from playing
    waiting = len(seams) - ready - failed
    return {
        "parts": parts, "seams": public,
        "counts": {"seams_ready": ready, "seams_failed": failed, "seams": len(seams),
                   "songs_analysed": analysed,
                   "songs": len(songs),
                   # one per song: an edit's later spans are the same song's file
                   "files_ready": sum(1 for p in parts if p["kind"] == "song"
                                      and p.get("join") != "edit" and p["url"])},
        "complete": waiting == 0 and all(p["url"] for p in parts),
    }


__all__ = ["clip_seconds", "edit_facts", "timeline"]
