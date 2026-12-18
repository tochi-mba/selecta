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

_Candidate = tuple[int, int, str, str, float | None, str, bool]
_LiveSession = tuple[str, str, str, bool, str]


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


def _is_dedupe_eligible(result: PlannedFile) -> bool:
    return (
        result.session is not None
        and result.refused is None
        and result.duplicate_of is None
        and result.same_as is None
    )


def _collect_eligible(
    results: list[PlannedFile], files: Sequence[FileSpec]
) -> list[_Candidate]:
    from selecta.local_media import versions

    eligible: list[_Candidate] = []
    for pos, result in enumerate(results):
        if not _is_dedupe_eligible(result):
            continue
        title, artist, dur, fn = spec_song_info(files[result.index])
        if not versions.title_key(title, artist) or not versions.artist_tokens(artist, title):
            continue
        eligible.append((
            pos, result.index, title, artist, dur, fn, versions.is_mixed(title, file_name=fn)
        ))
    return eligible


def _load_live_sessions(
    conn: Connection,
    workspace_id: str,
    active_statuses: frozenset[Status],
    venue_id: str | None,
) -> list[_LiveSession]:
    from selecta.local_media import versions
    from selecta.storage.catalogue_link import title_and_artist

    venue_clause = (
        upload_sessions.c.venue_id == venue_id
        if venue_id is not None
        else upload_sessions.c.venue_id.is_(None)
    )
    live_rows = conn.execute(
        sa.select(upload_sessions.c.id, upload_sessions.c.display_name)
        .where(upload_sessions.c.workspace_id == workspace_id)
        .where(venue_clause)
        .where(upload_sessions.c.status.in_([status.value for status in active_statuses]))
        .order_by(upload_sessions.c.created_at, upload_sessions.c.id)
    ).all()
    parsed: list[_LiveSession] = []
    for row in live_rows:
        lt, la = title_and_artist(row.display_name)
        if versions.title_key(lt, la) and versions.artist_tokens(la, lt):
            parsed.append((
                str(row.id), lt, la,
                versions.is_mixed(lt, file_name=row.display_name), str(row.display_name),
            ))
    return parsed


def _match_live_session(item: _Candidate, live_parsed: list[_LiveSession]) -> str | None:
    from selecta.local_media import versions

    _pos, _idx, title, artist, dur, fn, cand_mixed = item
    for lid, lt, la, live_mixed, lfn in live_parsed:
        # Never suppress a clean upload because an active session is (Mixed).
        if not cand_mixed and live_mixed:
            continue
        if versions.same_song(lt, la, None, title, artist, dur, file_name_a=lfn, file_name_b=fn):
            return lid
    return None


def _same_candidate(a: _Candidate, b: _Candidate) -> bool:
    from selecta.local_media import versions

    return versions.same_song(
        a[2], a[3], a[4], b[2], b[3], b[4], file_name_a=a[5], file_name_b=b[5]
    )


def _group_components(remaining: list[_Candidate]) -> list[list[_Candidate]]:
    n = len(remaining)
    visited = [False] * n
    components: list[list[_Candidate]] = []
    for i in range(n):
        if visited[i]:
            continue
        comp = [remaining[i]]
        stack = [i]
        visited[i] = True
        while stack:
            cur = stack.pop()
            for j in range(n):
                if not visited[j] and _same_candidate(remaining[cur], remaining[j]):
                    visited[j] = True
                    stack.append(j)
                    comp.append(remaining[j])
        if len(comp) >= 2:
            components.append(comp)
    return components


def _candidate_rank(c: _Candidate, out: list[PlannedFile]) -> tuple[int, int, int, int]:
    session = out[c[0]].session
    size = session.declared_size if session else 0
    return (1 if c[6] else 0, 0 if is_lossless_name(c[5]) else 1, -size, c[1])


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
    eligible = _collect_eligible(results, files)
    if not eligible:
        return results

    live_parsed = _load_live_sessions(conn, workspace_id, active_statuses, venue_id)
    out = list(results)
    remaining: list[_Candidate] = []
    for item in eligible:
        matched = _match_live_session(item, live_parsed)
        if matched is not None:
            out[item[0]] = replace(out[item[0]], same_as=matched, same_song=True)
        else:
            remaining.append(item)

    if len(remaining) < 2:
        return out
    for comp in _group_components(remaining):
        comp.sort(key=lambda c: _candidate_rank(c, out))
        winner = out[comp[0][0]].session
        if winner is None:
            continue
        for loser in comp[1:]:
            out[loser[0]] = replace(out[loser[0]], same_as=winner.id, same_song=True)
    return out
