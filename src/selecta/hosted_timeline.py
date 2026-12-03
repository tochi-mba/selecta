"""A hosted mix's timeline: the parts the player plays in order (`hosted_render.mix_state`).

Each song plays from where the seam into it hands over (its `b_source_end`) to where the seam out
of it takes over (its `a_source_start`), and each ready seam's clip plays between them. A seam that
isn't ready, or whose cues don't fit the song, leaves the two songs back to back. Moved out of
`hosted_render` unchanged, so song edits (`planner.song_edits`) can play a song as several spans
here without touching the rest of the mix's state.

The helpers it reads (`_cues`, `gain_db`, `_sign`, `_first_key`) stay in `hosted_render`, read
through the module when the timeline is made.
"""

from __future__ import annotations

from typing import Any

from selecta import hosted_render


def timeline(workspace_id, songs, seams, playback, client, buckets, *, files=False):
    """The mix as the player plays it: each song from where the seam into it hands over to where
    the seam out of it takes over, and each ready seam's clip between them (module notes)."""
    from selecta.hosted_pairs import file_key as file_of

    # read through the module now, so a test that replaces one is heard here too
    _cues, _first_key, _sign = hosted_render._cues, hosted_render._first_key, hosted_render._sign
    gain_db = hosted_render.gain_db
    parts: list[dict[str, Any]] = []
    start = 0.0
    for index, song in enumerate(songs):
        file_key = file_of(workspace_id, song["id"], playback.get(song["id"]))
        seam = seams[index] if index < len(seams) else None
        cues = _cues(seam["row"]) if seam is not None and seam["state"] == "ready" else None
        end = float(song["duration_s"] or 0.0)
        if cues is not None and start < cues[0] <= end:
            end = cues[0]
        else:
            cues = None
        parts.append({"kind": "song", "asset_id": song["id"], "name": song["display_name"],
                      "from_s": round(start, 4), "seconds": round(max(0.0, end - start), 4),
                      "gain_db": gain_db(song.get("loudness")),
                      "url": _sign(client, buckets, file_key, workspace_id) if file_key else None,
                      "file": "lossless" if file_key else "preparing"})
        if files:
            parts[-1]["_file"] = {"key": file_key, "sha256": song.get("file_sha256")}
        if cues is not None:
            key = _first_key(seam["row"]["keys"])
            parts.append({"kind": "seam", "index": index, "from_s": 0.0,
                          "seconds": round(cues[2], 4), "move": seam.get("move"),
                          "url": _sign(client, buckets, key, workspace_id) if key else None})
            if files:
                parts[-1]["_file"] = {"key": key, "sha256": seam["row"]["checksum"]}
            start = cues[1]
        else:
            start = 0.0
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
                   "files_ready": sum(1 for p in parts if p["kind"] == "song" and p["url"])},
        "complete": waiting == 0 and all(p["url"] for p in parts),
    }


__all__ = ["timeline"]
