"""Song-level deduplication helpers for planned cloud uploads."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import TYPE_CHECKING

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from selecta.storage.schema import upload_sessions

if TYPE_CHECKING:
    from selecta.storage.uploads import FileSpec, PlannedFile, Status

LOSSLESS_EXTENSIONS = frozenset({"flac", "wav", "wave", "aif", "aiff", "aifc", "alac"})


def spec_song_info(spec: FileSpec) -> tuple[str, str, float | None, str]:
    from selecta.local_media import versions
    from selecta.storage.catalogue_link import UNKNOWN_ARTIST, title_and_artist

    fn_title, fn_artist = title_and_artist(spec.name)
    raw_title = (spec.title or "").strip() or fn_title
    raw_artist = (spec.artist or "").strip()
    if not raw_artist or versions.is_placeholder_artist(raw_artist):
        raw_artist = fn_artist
    if raw_artist == UNKNOWN_ARTIST:
        raw_artist = ""
    return raw_title, raw_artist, spec.duration_s, spec.name


def is_lossless_name(name: str) -> bool:
    _stem, dot, ext = (name or "").rpartition(".")
    return bool(dot) and ext.lower() in LOSSLESS_EXTENSIONS


def dedupe_batch_songs(
    conn: Connection,
    workspace_id: str,
    results: list[PlannedFile],
    files: Sequence[FileSpec],
    *,
    active_statuses: frozenset[Status],
    venue_id: str | None = None,
) -> list[PlannedFile]:
    """Deduplicate song-level copies (different bytes/formats, mixed vs clean, case/collab
    order) within the batch and against active upload sessions."""
    from selecta.local_media import versions
    from selecta.storage.catalogue_link import title_and_artist

    eligible: list[tuple[int, int, str, str, float | None, str, bool]] = []
    for pos, result in enumerate(results):
        if (
            result.session is None
            or result.refused is not None
            or result.duplicate_of is not None
            or result.same_as is not None
        ):
            continue
        spec = files[result.index]
        title, artist, dur, fn = spec_song_info(spec)
        nt = versions.title_key(title, artist)
        toks = versions.artist_tokens(artist, title)
        if not nt or not toks:
            continue
        eligible.append((
            pos,
            result.index,
            title,
            artist,
            dur,
            fn,
            versions.is_mixed(title, file_name=fn),
        ))
    if not eligible:
        return results

    # 1. Check against active sessions already in flight for the workspace.
    live_rows = conn.execute(
        sa.select(
            upload_sessions.c.id,
            upload_sessions.c.display_name,
        )
        .where(upload_sessions.c.workspace_id == workspace_id)
        .where(
            upload_sessions.c.venue_id == venue_id
            if venue_id is not None
            else upload_sessions.c.venue_id.is_(None)
        )
        .where(upload_sessions.c.status.in_([status.value for status in active_statuses]))
        .order_by(upload_sessions.c.created_at, upload_sessions.c.id)
    ).all()
    live_parsed: list[tuple[str, str, str, bool, str]] = []
    for row in live_rows:
        lt, la = title_and_artist(row.display_name)
        l_nt = versions.title_key(lt, la)
        if l_nt and versions.artist_tokens(la, lt):
            live_parsed.append((
                str(row.id),
                lt,
                la,
                versions.is_mixed(lt, file_name=row.display_name),
                str(row.display_name),
            ))

    out = list(results)
    remaining: list[tuple[int, int, str, str, float | None, str, bool]] = []
    for item in eligible:
        pos, _idx, title, artist, dur, fn, cand_mixed = item
        matched_live: str | None = None
        for lid, lt, la, live_mixed, lfn in live_parsed:
            # Never suppress a clean upload because an active session is (Mixed).
            if not cand_mixed and live_mixed:
                continue
            if versions.same_song(
                lt, la, None, title, artist, dur, file_name_a=lfn, file_name_b=fn
            ):
                matched_live = lid
                break
        if matched_live is not None:
            out[pos] = replace(out[pos], same_as=matched_live, same_song=True)
        else:
            remaining.append(item)

    # 2. Deduplicate within the batch itself: non-mixed > lossless > larger > earlier index.
    n = len(remaining)
    if n < 2:
        return out
    visited = [False] * n
    for i in range(n):
        if visited[i]:
            continue
        component = [remaining[i]]
        stack = [i]
        visited[i] = True
        while stack:
            cur = stack.pop()
            _, _, t1, a1, d1, fn1, _ = remaining[cur]
            for j in range(n):
                if visited[j]:
                    continue
                _, _, t2, a2, d2, fn2, _ = remaining[j]
                if versions.same_song(
                    t1, a1, d1, t2, a2, d2, file_name_a=fn1, file_name_b=fn2
                ):
                    visited[j] = True
                    stack.append(j)
                    component.append(remaining[j])
        if len(component) < 2:
            continue
        component.sort(
            key=lambda c: (
                1 if c[6] else 0,
                0 if is_lossless_name(c[5]) else 1,
                -(out[c[0]].session.declared_size if out[c[0]].session else 0),
                c[1],
            )
        )
        winner_session = out[component[0][0]].session
        if winner_session is None:
            continue
        for loser in component[1:]:
            lpos = loser[0]
            out[lpos] = replace(out[lpos], same_as=winner_session.id, same_song=True)
    return out
