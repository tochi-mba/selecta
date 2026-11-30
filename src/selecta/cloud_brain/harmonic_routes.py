"""Harmonic matches from everything the account has measured (`cloud.harmonic_matches`).

The Desktop finds harmonic matches by sweeping its library pair by pair (`selecta discover
--exhaustive`), lists them (`GET /api/discoveries`), keeps a member's Yes and No (`POST
/api/discoveries/{id}/review`) and renders an audition in four steps (`/hear`). Cloud already
answers the list and the review for the account (`discovery_routes`); these routes add what a
Cloud account was missing, over the songs the cloud studio measured as well as those a device
measured (`engine_store.harmonic`):

- `POST /api/harmonic-matches/sweep` compares the songs not compared yet with every other, for
  at most a few seconds a call, and says how far it has got. The page calls it while it is open
  and songs are left; each call is resumable, and the list only ever grows.
- `GET /api/harmonic-matches/progress` says the same without comparing anything: songs
  compared, songs the cloud studio is still measuring, songs no one has measured yet.
- `POST /api/harmonic-matches/{discovery_id}/hear` says what the Desktop's audition plays, from
  the stored arrays: the chords read on both songs' matching bars, where those bars fall in each
  song, and how far apart their keys are. The browser plays them from the songs themselves
  (`web/src/cloud/harmonicAudition.ts`); nothing here hears or sends audio.

With `cloud.harmonic_background` on, the sweep runs in the maintenance leader instead
(`engine_store.harmonic_background`), never on the API: the sweep route answers the progress
without comparing anything, and reading the progress marks an account with songs left to compare,
so the background sweep visits it even if no measurement marked it.

Each route needs `cloud.harmonic_matches` (which needs `cloud.brain` and `discover.harmonic`) and
works in the caller's own workspace; the sweep needs library.write, the rest library.read.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import numpy as np
import sqlalchemy as sa
from fastapi import Depends, FastAPI, HTTPException, Request

from selecta.authz.roles import WorkspaceAction
from selecta.engine_store import EngineStore
from selecta.identity.tokens import Claims
from selecta.storage.artifacts import ArtifactStore

FLAG = "cloud.harmonic_matches"


def hearing(store: EngineStore, artifacts: ArtifactStore, discovery_id: int) -> dict[str, Any]:
    """What `discovery.hearing.make_audition` plays for one harmonic match, as numbers: the
    chords it reads from both songs' matching bars (B moved to A's key), each song's stretch and
    the bar starts within it, and B's chords in B's own key, so the browser can lay them under B
    as recorded. 404 when the match isn't this account's, 409 when a song can't be read."""
    from selecta.discovery.chords import chord_name, read_chords
    from selecta.engine_store import discovery
    from selecta.engine_store.songs import load_songs

    link = discovery.harmonic_link(store, discovery_id)
    if link is None:
        raise HTTPException(status_code=404, detail={"code": "not_found"})
    a_id, b_id, text = link
    payload = json.loads(text)
    found, _ = load_songs(store, artifacts, [a_id, b_id])
    songs = {song.id: song for song in found}
    a, b = songs.get(a_id), songs.get(b_id)
    if a is None or b is None or a.chroma_bars is None or b.chroma_bars is None:
        raise HTTPException(status_code=409, detail={"code": "not_measured"})
    bars, shift = int(payload["bars"]), int(payload.get("transpose") or 0)
    a_bar, b_bar = int(payload["a_bar"]), int(payload["b_bar"])
    a_at, a_end = float(payload["a_at"]), float(payload["a_end"])
    b_at, b_end = float(payload["b_at"]), float(payload["b_end"])
    chroma_a = a.chroma_bars[a_bar : a_bar + bars]
    chroma_b = np.roll(b.chroma_bars[b_bar : b_bar + bars], shift, axis=1)
    chords = read_chords(chroma_a + chroma_b)

    def starts(song: Any, bar: int, at: float) -> list[float]:
        times = np.asarray(song.bar_times[bar : bar + bars], dtype=float) - at
        return [round(float(value), 3) for value in times]

    return {
        "chords": [chord_name(root, minor) for root, minor in chords],
        "bar_starts": starts(a, a_bar, a_at),
        "seconds": round(a_end - a_at, 3),
        "semitones": shift - 12 if shift > 6 else shift,
        # the same chords where B has them: B was rolled by `shift` to meet A
        "b_chords": [chord_name((root - shift) % 12, minor) for root, minor in chords],
        "b_bar_starts": starts(b, b_bar, b_at),
        "b_seconds": round(b_end - b_at, 3),
        "a": {"song": a.id, "from": a_at, "to": a_end, "gain_db": round(a.gain_db, 2)},
        "b": {"song": b.id, "from": b_at, "to": b_end, "gain_db": round(b.gain_db, 2)},
    }


def install(
    app: FastAPI,
    *,
    engine: Any,
    current_claims: Callable[..., Claims],
    principal_for: Callable[..., Any],
    artifacts: Callable[[], ArtifactStore],
    rules: Any = None,
) -> None:
    """Mount the account's harmonic sweep, its progress and hearing a match."""

    def background() -> bool:
        from selecta.engine_store import harmonic_background

        return harmonic_background.on()

    def remember_due(store: EngineStore) -> None:
        """Mark the account for the background sweep, keeping an earlier mark's time."""
        from selecta.engine_store.sweep_due_schema import harmonic_sweep_due
        from selecta.persistence import db_now

        with store.write() as connection:
            known = connection.execute(sa.select(harmonic_sweep_due.c.workspace_id).where(
                harmonic_sweep_due.c.workspace_id == store.workspace_id)).first()
            if known is None:
                from selecta.engine_store.harmonic_background import mark_due

                mark_due(connection, store.workspace_id, db_now(connection))

    def store_for(request: Request, claims: Claims, action: WorkspaceAction) -> EngineStore:
        principal = principal_for(engine, claims, request.headers.get("x-workspace-id"))
        if not principal.can(action):
            raise HTTPException(status_code=403, detail={"code": "not_allowed"})
        if rules is not None:
            from selecta.flags import cloud_gate
            from selecta.persistence import transaction

            with transaction(engine, principal.workspace.id) as connection:
                cloud_gate.require(connection, principal, FLAG, rules)
        return EngineStore(engine, principal.workspace.id)

    @app.get("/api/harmonic-matches/progress")
    def harmonic_progress(
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> dict[str, Any]:
        from selecta.engine_store import harmonic

        store = store_for(request, claims, WorkspaceAction.LIBRARY_READ)
        found = harmonic.progress(store)
        if background() and found["swept"] + found["unreadable"] < found["songs"]:
            remember_due(store)
        return found

    @app.post("/api/harmonic-matches/sweep")
    def harmonic_sweep(
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> dict[str, Any]:
        """Compare songs for a few seconds; call again while `swept` is short of `songs`."""
        from selecta.engine_store import harmonic

        store = store_for(request, claims, WorkspaceAction.LIBRARY_WRITE)
        if background():
            # cloud.harmonic_background: compared by the maintenance leader, never here
            found = harmonic.progress(store)
            if found["swept"] + found["unreadable"] < found["songs"]:
                remember_due(store)
            return {**found, "swept_now": 0, "background": True}
        return harmonic.catch_up(store, artifacts())

    @app.post("/api/harmonic-matches/{discovery_id}/hear")
    def harmonic_hear(
        discovery_id: str,  # a number; read after the workspace check
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> dict[str, Any]:
        store = store_for(request, claims, WorkspaceAction.LIBRARY_READ)
        if not discovery_id.isdigit() or len(discovery_id) > 12:
            raise HTTPException(status_code=404, detail={"code": "not_found"})
        return hearing(store, artifacts(), int(discovery_id))


__all__ = ["FLAG", "hearing", "install"]
