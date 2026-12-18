"""Versions of one song in the metadata catalogue (ADR-0469 amendment 2).

A person's folders often hold the same recording more than once: two chart folders with the same
song, a FLAC and an MP3 of it, a copy with re-written tags, swapped collaborator credits, or a
DJ-mixed cut alongside the studio track. Each file has its own content hash, so each is its own
`local_songs` row, but the person has one song. Rows are grouped, never merged:

- Identical bytes are always one row (`UniqueConstraint(workspace_id, content_sha256)`), so the
  same file under two names or in two folders can never become two songs.
- A different file is a VERSION of another row when its normalised base title matches, its
  artist tokens overlap (handling case, accents, punctuation, featured credits and swapped
  collaborator order), and the durations are compatible (`same_recording_length`).
- Non-mixed recordings strictly beat DJ-mixed cuts (`(Mixed)` / `[Mixed]`) as the group's
  PRIMARY; among equal status, the earliest live row stays primary so existing ids in mixes,
  requests and rooms remain stable.
- Same name, clearly different length (a remix, a live take, an extended mix) or an explicit
  version marker (`Remix`, `Live`, `Acoustic`, `Extended`, `Reprise`, `Interlude`, ...) is a
  different song and stays its own primary.

Every listing a person sees (rooms' catalogue, counts, Lucy's tools, the browser catalogue)
shows primaries only, through `listed_songs`; any id that arrives (an old mix, an old request) is
resolved to its group with `primary_of` rather than history being rewritten.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from collections.abc import Iterable, Sequence
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from selecta.local_media.hashes_schema import local_song_hashes
from selecta.local_media.schema import local_songs
from selecta.local_media.versions_schema import local_song_versions_state
from selecta.persistence import db_now

log = logging.getLogger(__name__)

# Two files of one recording rarely differ by more than encoder padding and a trimmed silence;
# a radio edit against an extended mix differs by much more.
VERSION_TOLERANCE_S = 3.0

# A DJ-mixed cut (`(Mixed)` / `[Mixed]`) is commonly blended/trimmed shorter than the studio
# version; allow it to group with the unmixed recording while refusing tiny skits or megamixes.
MIXED_TOLERANCE_S = 120.0
MIXED_MIN_DURATION_S = 30.0

# Bumped whenever the grouping rule changes, so every workspace is regrouped once more.
# 1: same normalised title and artist, length within VERSION_TOLERANCE_S.
# 2: accent/punctuation/feat/version-tag normalisation, swapped collab artist overlap, and
#    non-mixed prioritised over (Mixed)/[Mixed] cuts.
RULE_VERSION = 2

GENERIC_TITLES = frozenset({"intro", "outro", "interlude", "skit", "track", "untitled"})

_PLACEHOLDER_ARTIST = re.compile(
    r"^(?:<?unknown(?:\s+artist)?>?|various(?:\s+artists?)?|va|artist|none|n/a|-)$",
    re.IGNORECASE,
)

_MIXED_MARKER = re.compile(r"[\(\[]\s*mixed\s*[\)\]]", re.IGNORECASE)

_TRAILING_DATE = re.compile(r"[\s_-]*\d{2}-\d{2}-\d{4}$")

# Leading track prefixes ("01. ", "01 - ", "016. ", disc+track "1 02 ", zero-padded "030 ")
# without corrupting numeric titles like "99", "1999", "24K Magic", or "4:44".
_LEADING_TRACK = re.compile(
    r"^(?:(?:\d\s+\d{2}\s+)|(?:0\d{2}\s+)|(?:\d{1,3}(?:\.\s*|_\s*|\)\s*|\s+[-\u2013\u2014]\s+)))+"
)

_FEAT_CLAUSE = re.compile(
    r"(?:\(|\[)?\b(?:feat\.?|ft\.?|featuring)\b[^)\]]*(?:\)|\])?",
    re.IGNORECASE,
)

_WITH_PAREN = re.compile(
    r"[\(\[]\s*\bwith\b[^)\]]*[\)\]]",
    re.IGNORECASE,
)

_FEAT_EXTRACT = re.compile(
    r"(?:feat\.?|ft\.?|featuring)\s+([^)\]]+)",
    re.IGNORECASE,
)

_WITH_EXTRACT = re.compile(
    r"[\(\[]\s*\bwith\b\s+([^)\]]+)[\)\]]",
    re.IGNORECASE,
)

_STRIP_TITLE_PARENS = (
    r"mixed",
    r"official\s*(?:music\s*)?video",
    r"official\s*audio",
    r"official\s*visualizer",
    r"official\s*lyric\s*video",
    r"lyric\s*video",
    r"lyrics?",
    r"visualizer",
    r"audio",
    r"explicit",
    r"clean",
    r"hq",
    r"hd",
    r"4k",
    r"remastered(?:\s*\d{4})?",
    r"single\s*version",
    r"radio\s*(?:version|edit)",
    r"album\s*version",
    r"from\s+[^)\]]*soundtrack",
)

_STRIP_TITLE_RES = tuple(
    re.compile(rf"[\(\[]\s*{pat}\s*[\)\]]", re.IGNORECASE) for pat in _STRIP_TITLE_PARENS
)

_ARTIST_SPLIT = re.compile(
    r"\s*(?:,|&|/|\bx\b|\bwith\b|\band\b|;|\+|\bfeat\.?\b|\bft\.?\b|\bfeaturing\b)\s*",
    re.IGNORECASE,
)

_ING_CONTRACTION = re.compile(r"\b([a-z]{3,})in['’]")
_NON_WORD = re.compile(r"[^\w\s]")
_SEPARATORS = (" - ", " \u2013 ", " \u2014 ")


def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def is_placeholder_artist(artist: str | None) -> bool:
    s = (artist or "").strip()
    return not s or bool(_PLACEHOLDER_ARTIST.match(s))


def is_mixed(title: str, *, file_name: str | None = None) -> bool:
    """Whether a title or file name explicitly marks a DJ-mixed cut (`(Mixed)` / `[Mixed]`).
    Never matches `Remix`, `Remixed`, or `Unmixed`."""
    if _MIXED_MARKER.search(title or ""):
        return True
    return bool(file_name and _MIXED_MARKER.search(file_name))


def _split_placeholder_artist(title: str) -> tuple[str, str]:
    for sep in _SEPARATORS:
        head, found, rest = title.partition(sep)
        if found and head.strip() and rest.strip() and not is_placeholder_artist(head):
            return rest.strip(), head.strip()
    return title, ""


def _strip_artist_prefix(title: str, artist: str) -> str:
    a_fold = artist.casefold()
    for sep in _SEPARATORS:
        head, found, rest = title.partition(sep)
        if found and head.strip().casefold() == a_fold and rest.strip():
            return rest.strip()
    return title


def resolve_artist_title(title: str, artist: str) -> tuple[str, str]:
    """Resolve placeholder artists ("Unknown Artist" with "Artist - Title" in title) and strip
    a repeated artist prefix from the title."""
    t = (title or "").strip()
    a = (artist or "").strip()
    if is_placeholder_artist(a):
        t, a = _split_placeholder_artist(t)
    if a:
        t = _strip_artist_prefix(t, a)
    return t, a


def normalize_title(title: str) -> str:
    """Canonical base title for song grouping, preserving distinct recording markers (Remix,
    Live, Acoustic, Extended, Reprise, Interlude, etc.)."""
    s = _strip_accents(title or "").lower()
    s = s.replace("_", " ").strip()
    s = _TRAILING_DATE.sub("", s).strip()
    stripped_track = _LEADING_TRACK.sub("", s).strip()
    if stripped_track:
        s = stripped_track
    s = _FEAT_CLAUSE.sub(" ", s)
    s = _WITH_PAREN.sub(" ", s)
    for pattern in _STRIP_TITLE_RES:
        s = pattern.sub(" ", s)
    s = _ING_CONTRACTION.sub(r"\1ing", s)
    s = _NON_WORD.sub("", s)
    return " ".join(s.split())


def title_key(title: str, artist: str = "") -> str:
    """Normalised title key for fast indexing and targeted regrouping."""
    resolved_t, _ = resolve_artist_title(title, artist)
    return normalize_title(resolved_t)


def _norm_artist_piece(piece: str) -> str:
    cleaned = _NON_WORD.sub("", piece).strip()
    return " ".join(cleaned.split())


def _token_from_part(part: str) -> str | None:
    norm = _norm_artist_piece(part)
    if len(norm) >= 2:
        return norm
    if not norm:
        sym = " ".join(part.split())
        if sym and not is_placeholder_artist(sym):
            return sym
    return None


def artist_tokens(artist: str, title: str = "") -> frozenset[str]:
    """Every normalised collaborator artist name from `artist` and any `feat.`/`with` clause in
    `title`. Symbol-only artists like "¥$" keep their trimmed lowercase form so they are never
    dropped; placeholder artists ("Unknown artist") yield an empty set."""
    resolved_t, resolved_a = resolve_artist_title(title, artist)
    if not resolved_a:
        return frozenset()
    combined = _strip_accents(resolved_a).lower().replace("_", " ")
    title_low = _strip_accents(resolved_t).lower().replace("_", " ")
    extras = _FEAT_EXTRACT.findall(title_low) + _WITH_EXTRACT.findall(title_low)
    if extras:
        combined = f"{combined}, {', '.join(extras)}"
    tokens = {tok for part in _ARTIST_SPLIT.split(combined) if (tok := _token_from_part(part))}
    if not tokens:
        fallback = " ".join(_strip_accents(resolved_a).lower().split())
        if fallback and not is_placeholder_artist(fallback):
            tokens.add(fallback)
    return frozenset(tokens)


def primary_artist(artist: str, title: str = "") -> str:
    """The first normalised artist token, or empty string for a placeholder artist."""
    _, resolved_a = resolve_artist_title(title, artist)
    if not resolved_a:
        return ""
    low = _strip_accents(resolved_a).lower().replace("_", " ")
    for part in _ARTIST_SPLIT.split(low):
        norm = _norm_artist_piece(part)
        if len(norm) >= 2:
            return norm
    tokens = artist_tokens(artist, title)
    return min(tokens) if tokens else ""


def name_key(title: str, artist: str) -> tuple[str, str]:
    """Normalised (base title, primary artist): the grouping key, never an identity."""
    resolved_t, resolved_a = resolve_artist_title(title, artist)
    return normalize_title(resolved_t), primary_artist(resolved_a, resolved_t)


def same_length(one: float | None, other: float | None) -> bool:
    if one is None or other is None:
        return True
    return abs(float(one) - float(other)) <= VERSION_TOLERANCE_S


def same_recording_length(
    one: float | None,
    other: float | None,
    *,
    one_mixed: bool = False,
    other_mixed: bool = False,
) -> bool:
    """Whether two durations can belong to the same recording. Normal pairs must stay within
    `VERSION_TOLERANCE_S`; a DJ-mixed cut paired with an unmixed track may be trimmed shorter
    by up to `MIXED_TOLERANCE_S` (provided the mixed cut is at least `MIXED_MIN_DURATION_S`)."""
    if one is None or other is None:
        return True
    if one_mixed == other_mixed:
        return abs(float(one) - float(other)) <= VERSION_TOLERANCE_S
    mixed_len = float(one) if one_mixed else float(other)
    clean_len = float(other) if one_mixed else float(one)
    if mixed_len < MIXED_MIN_DURATION_S:
        return False
    if mixed_len <= clean_len:
        return (clean_len - mixed_len) <= MIXED_TOLERANCE_S
    return (mixed_len - clean_len) <= VERSION_TOLERANCE_S


def same_song(
    title_a: str,
    artist_a: str,
    dur_a: float | None,
    title_b: str,
    artist_b: str,
    dur_b: float | None,
    *,
    file_name_a: str | None = None,
    file_name_b: str | None = None,
) -> bool:
    """Whether two track descriptions represent the same recording."""
    ta, aa = resolve_artist_title(title_a, artist_a)
    tb, ab = resolve_artist_title(title_b, artist_b)
    nta, ntb = normalize_title(ta), normalize_title(tb)
    if not nta or nta != ntb:
        return False
    toks_a = artist_tokens(aa, ta)
    toks_b = artist_tokens(ab, tb)
    if nta in GENERIC_TITLES:
        pa, pb = primary_artist(aa, ta), primary_artist(ab, tb)
        if not pa or pa != pb:
            return False
    elif (toks_a or toks_b) and not (toks_a & toks_b):
        return False
    return same_recording_length(
        dur_a,
        dur_b,
        one_mixed=is_mixed(title_a, file_name=file_name_a),
        other_mixed=is_mixed(title_b, file_name=file_name_b),
    )


def listed_songs(workspace_id: str, *columns: Any) -> sa.Select:
    """The songs a person sees: live primaries only. Every listing, search and count goes through
    here, so no surface can show the extra copy of a song."""
    chosen = columns or (local_songs,)
    return (
        sa.select(*chosen)
        .where(local_songs.c.workspace_id == workspace_id)
        .where(local_songs.c.deleted_at.is_(None))
        .where(local_songs.c.duplicate_of.is_(None))
    )


class Primaries:
    """The live primaries of a workspace by normalised title, for choosing a new row's group."""

    def __init__(self) -> None:
        self.by_title: dict[str, list[tuple[int, str, str, float | None]]] = {}

    def match(self, title: str, artist: str, duration: float | None) -> int | None:
        key = title_key(title, artist)
        if not key:
            return None
        for song_id, p_title, p_artist, p_length in self.by_title.get(key, []):
            if same_song(p_title, p_artist, p_length, title, artist, duration):
                return song_id
        return None

    def add(self, song_id: int, title: str, artist: str, duration: float | None) -> None:
        key = title_key(title, artist)
        if key:
            self.by_title.setdefault(key, []).append((song_id, title, artist, duration))


def primaries(conn: Connection, workspace_id: str) -> Primaries:
    found = Primaries()
    rows = conn.execute(
        listed_songs(
            workspace_id, local_songs.c.id, local_songs.c.title, local_songs.c.artist,
            local_songs.c.duration_s,
        ).order_by(local_songs.c.id)
    )
    for row in rows:
        found.add(int(row.id), row.title, row.artist, row.duration_s)
    return found


def _primary_sort_key(row: Any) -> tuple[int, int]:
    """Non-mixed strictly beats mixed; among equal status, earliest id stays primary."""
    return (1 if is_mixed(row.title) else 0, int(row.id))


def _collect_filter_titles(
    only_titles: set[str] | None,
    only_names: set[tuple[str, str]] | None,
) -> set[str] | None:
    if only_titles is None and only_names is None:
        return None
    titles = {t for t in (only_titles or ()) if t}
    for t, a in only_names or ():
        tk = title_key(t, a)
        if tk:
            titles.add(tk)
    return titles


def _collect_version_component(group_rows: list[Any], visited: list[bool], start: int) -> list[Any]:
    component: list[Any] = []
    stack = [start]
    visited[start] = True
    while stack:
        r1 = group_rows[stack.pop()]
        component.append(r1)
        for j, r2 in enumerate(group_rows):
            if not visited[j] and same_song(
                r1.title, r1.artist, r1.duration_s, r2.title, r2.artist, r2.duration_s
            ):
                visited[j] = True
                stack.append(j)
    return component


def _group_rows_by_title(rows: list[Any]) -> tuple[dict[str, list[Any]], dict[int, int | None]]:
    by_title: dict[str, list[Any]] = {}
    desired: dict[int, int | None] = {}
    for row in rows:
        tk = title_key(row.title, row.artist)
        if tk:
            by_title.setdefault(tk, []).append(row)
        else:
            desired[int(row.id)] = None
    return by_title, desired


def _compute_desired_groups(rows: list[Any]) -> dict[int, int | None]:
    by_title, desired = _group_rows_by_title(rows)
    for group_rows in by_title.values():
        if len(group_rows) == 1:
            desired[int(group_rows[0].id)] = None
            continue
        visited = [False] * len(group_rows)
        for i in range(len(group_rows)):
            if visited[i]:
                continue
            comp = _collect_version_component(group_rows, visited, i)
            comp.sort(key=_primary_sort_key)
            primary_id = int(comp[0].id)
            desired[primary_id] = None
            for member in comp[1:]:
                desired[int(member.id)] = primary_id
    return desired


def _apply_desired_groups(
    conn: Connection,
    workspace_id: str,
    rows: list[Any],
    desired: dict[int, int | None],
) -> dict[str, int]:
    made = {"checked": len(rows), "now_versions": 0, "now_songs": 0, "moved": 0}
    for row in rows:
        row_id = int(row.id)
        want = desired.get(row_id)
        had = int(row.duplicate_of) if row.duplicate_of is not None else None
        if want == had:
            continue
        conn.execute(
            local_songs.update()
            .where(local_songs.c.workspace_id == workspace_id)
            .where(local_songs.c.id == row_id)
            .values(duplicate_of=want)
        )
        key = "now_versions" if had is None else ("now_songs" if want is None else "moved")
        made[key] += 1
    return made


def regroup_versions(
    conn: Connection,
    workspace_id: str,
    *,
    only_names: set[tuple[str, str]] | None = None,
    only_titles: set[str] | None = None,
) -> dict[str, int]:
    """Re-evaluate live rows' groups with today's rule and write only what changed.

    When `only_titles` (or legacy `only_names`) is provided, only rows matching those normalised
    base titles are evaluated (O(batch) instead of O(N^2) during multi-batch imports). Within
    each connected component of matching versions, non-mixed beats `(Mixed)` / `[Mixed]` and
    the earliest id wins ties.
    """
    filter_titles = _collect_filter_titles(only_titles, only_names)
    rows = conn.execute(
        sa.select(
            local_songs.c.id, local_songs.c.title, local_songs.c.artist,
            local_songs.c.duration_s, local_songs.c.duplicate_of,
        )
        .where(local_songs.c.workspace_id == workspace_id)
        .where(local_songs.c.deleted_at.is_(None))
        .order_by(local_songs.c.id)
    ).all()
    if filter_titles is not None:
        rows = [row for row in rows if title_key(row.title, row.artist) in filter_titles]
    desired = _compute_desired_groups(rows)
    made = _apply_desired_groups(conn, workspace_id, rows, desired)
    if made["now_versions"] or made["now_songs"] or made["moved"]:
        log.info(
            "song versions regrouped for workspace %s: %d checked, %d became versions of an "
            "earlier song, %d became songs of their own, %d moved to another song",
            workspace_id, made["checked"], made["now_versions"], made["now_songs"], made["moved"],
        )
    return made


def ensure_regrouped(conn: Connection, workspace_id: str) -> dict[str, int] | None:
    """Regroup this workspace once under the current rule, then never again until the rule
    changes: existing data is repaired on the first load after a deploy. None when it already
    was. Callers must be allowed to change the library; a viewer's read never writes."""
    done = conn.execute(
        sa.select(local_song_versions_state.c.rule_version)
        .where(local_song_versions_state.c.workspace_id == workspace_id)
    ).first()
    if done is not None and int(done.rule_version) >= RULE_VERSION:
        return None
    made = regroup_versions(conn, workspace_id)
    now = db_now(conn)
    if done is None:
        conn.execute(local_song_versions_state.insert().values(
            workspace_id=workspace_id, rule_version=RULE_VERSION, regrouped_at=now))
    else:
        conn.execute(
            local_song_versions_state.update()
            .where(local_song_versions_state.c.workspace_id == workspace_id)
            .values(rule_version=RULE_VERSION, regrouped_at=now)
        )
    log.info("song versions checked for workspace %s under rule %d", workspace_id, RULE_VERSION)
    return made


def groups_of(conn: Connection, workspace_id: str, song_ids: Iterable[int]) -> dict[int, list[int]]:
    """For each id asked about: every live id in its group, primary first."""
    wanted = sorted({int(song_id) for song_id in song_ids})
    if not wanted:
        return {}
    roots = {
        int(row.id): int(row.duplicate_of) if row.duplicate_of is not None else int(row.id)
        for row in conn.execute(
            sa.select(local_songs.c.id, local_songs.c.duplicate_of)
            .where(local_songs.c.workspace_id == workspace_id)
            .where(local_songs.c.id.in_(wanted))
        )
    }
    members: dict[int, list[int]] = {root: [root] for root in set(roots.values())}
    if members:
        for row in conn.execute(
            sa.select(local_songs.c.id, local_songs.c.duplicate_of)
            .where(local_songs.c.workspace_id == workspace_id)
            .where(local_songs.c.deleted_at.is_(None))
            .where(local_songs.c.duplicate_of.in_(sorted(members)))
            .order_by(local_songs.c.id)
        ):
            members[int(row.duplicate_of)].append(int(row.id))
    return {song_id: members[root] for song_id, root in roots.items()}


def primary_of(conn: Connection, workspace_id: str, song_id: int) -> int:
    """The id a person knows this song by: its group's primary (itself when it is one)."""
    row = conn.execute(
        sa.select(local_songs.c.duplicate_of)
        .where(local_songs.c.workspace_id == workspace_id)
        .where(local_songs.c.id == int(song_id))
    ).first()
    if row is None or row.duplicate_of is None:
        return int(song_id)
    return int(row.duplicate_of)


def duplicate_parents(
    conn: Connection, workspace_id: str, song_ids: Iterable[int]
) -> dict[int, int | None]:
    """Current `duplicate_of` parent for each given song id in one query."""
    wanted = sorted({int(song_id) for song_id in song_ids})
    if not wanted:
        return {}
    rows = conn.execute(
        sa.select(local_songs.c.id, local_songs.c.duplicate_of)
        .where(local_songs.c.workspace_id == workspace_id)
        .where(local_songs.c.id.in_(wanted))
    )
    return {
        int(row.id): (int(row.duplicate_of) if row.duplicate_of is not None else None)
        for row in rows
    }


def _collect_usable_candidates(
    candidates: Sequence[tuple[int, str, str, float | None, str | None]],
) -> tuple[list[tuple[int, str, str, float | None, str | None, str, bool]], set[str]]:
    usable: list[tuple[int, str, str, float | None, str | None, str, bool]] = []
    wanted_titles: set[str] = set()
    for index, title, artist, duration_s, file_name in candidates:
        resolved_t, resolved_a = resolve_artist_title(title, artist)
        nt = normalize_title(resolved_t)
        if not nt or not artist_tokens(resolved_a, resolved_t):
            continue
        usable.append((
            index, resolved_t, resolved_a, duration_s, file_name, nt,
            is_mixed(title, file_name=file_name),
        ))
        wanted_titles.add(nt)
    return usable, wanted_titles


def find_cloud_song_duplicates(
    conn: Connection,
    workspace_id: str,
    candidates: Sequence[tuple[int, str, str, float | None, str | None]],
    *,
    venue_id: str | None = None,
) -> dict[int, str]:
    """For each `(index, title, artist, duration_s, file_name)` candidate with a real artist and
    title, find an existing live cloud asset of the same song in `workspace_id`.

    Upgrade rule: when the incoming candidate is NOT mixed (`not is_mixed`) and EVERY existing
    cloud copy of that song IS mixed (`(Mixed)` / `[Mixed]`), it is NOT flagged as a duplicate
    so the member can upload the clean studio recording.
    """
    from selecta.storage.schema import assets

    usable, wanted_titles = _collect_usable_candidates(candidates)
    if not usable:
        return {}

    venue_clause = (
        assets.c.venue_id == venue_id if venue_id is not None else assets.c.venue_id.is_(None)
    )
    hashes = sa.union(
        sa.select(
            local_songs.c.id.label("song_id"),
            local_songs.c.content_sha256.label("sha"),
        )
        .where(local_songs.c.workspace_id == workspace_id)
        .where(local_songs.c.deleted_at.is_(None)),
        sa.select(
            local_song_hashes.c.song_id,
            local_song_hashes.c.content_sha256.label("sha"),
        ).where(local_song_hashes.c.workspace_id == workspace_id),
    ).subquery()

    rows = conn.execute(
        sa.select(
            local_songs.c.id,
            local_songs.c.title,
            local_songs.c.artist,
            local_songs.c.duration_s,
            assets.c.id.label("asset_id"),
            assets.c.created_at.label("asset_created_at"),
        )
        .select_from(
            hashes.join(
                local_songs,
                sa.and_(
                    local_songs.c.workspace_id == workspace_id,
                    local_songs.c.id == hashes.c.song_id,
                    local_songs.c.deleted_at.is_(None),
                ),
            ).join(
                assets,
                sa.and_(
                    assets.c.workspace_id == workspace_id,
                    assets.c.sha256 == hashes.c.sha,
                    assets.c.deleted_at.is_(None),
                    venue_clause,
                ),
            )
        )
        .order_by(assets.c.created_at, assets.c.id)
    ).all()

    by_title: dict[str, list[Any]] = {}
    for row in rows:
        tk = title_key(row.title, row.artist)
        if tk in wanted_titles:
            by_title.setdefault(tk, []).append(row)
    if not by_title:
        return {}

    found: dict[int, str] = {}
    for index, title, artist, duration_s, file_name, nt, cand_mixed in usable:
        matched = _match_cloud_asset(
            by_title.get(nt, ()), title, artist, duration_s, file_name, cand_mixed
        )
        if matched is not None:
            found[index] = matched
    return found


def _match_cloud_asset(
    rows: Sequence[Any],
    title: str,
    artist: str,
    duration_s: float | None,
    file_name: str | None,
    cand_mixed: bool,
) -> str | None:
    clean_asset: str | None = None
    mixed_asset: str | None = None
    for row in rows:
        if not same_song(
            row.title, row.artist, row.duration_s, title, artist, duration_s, file_name_b=file_name
        ):
            continue
        if is_mixed(row.title):
            mixed_asset = mixed_asset or str(row.asset_id)
        else:
            clean_asset = clean_asset or str(row.asset_id)
    return clean_asset if clean_asset is not None else (mixed_asset if cand_mixed else None)


def cloud_group_copies(
    conn: Connection,
    workspace_id: str,
    song_ids: Iterable[int],
) -> dict[int, bool]:
    """For each `song_id` whose version group has at least one live personal cloud upload,
    return `{song_id: has_clean_copy}` where `has_clean_copy` is True when at least one live
    upload belongs to a non-`(Mixed)` song in the group."""
    from selecta.storage.schema import assets

    groups = groups_of(conn, workspace_id, song_ids)
    if not groups:
        return {}
    all_member_ids = sorted({mid for mids in groups.values() for mid in mids})
    hashes = sa.union(
        sa.select(
            local_songs.c.id.label("song_id"),
            local_songs.c.content_sha256.label("sha"),
        ).where(
            local_songs.c.workspace_id == workspace_id,
            local_songs.c.id.in_(all_member_ids),
            local_songs.c.deleted_at.is_(None),
        ),
        sa.select(
            local_song_hashes.c.song_id,
            local_song_hashes.c.content_sha256.label("sha"),
        ).where(
            local_song_hashes.c.workspace_id == workspace_id,
            local_song_hashes.c.song_id.in_(all_member_ids),
        ),
    ).subquery()

    rows = conn.execute(
        sa.select(local_songs.c.id, local_songs.c.title)
        .select_from(
            hashes.join(
                local_songs,
                sa.and_(
                    local_songs.c.workspace_id == workspace_id,
                    local_songs.c.id == hashes.c.song_id,
                    local_songs.c.deleted_at.is_(None),
                ),
            ).join(
                assets,
                sa.and_(
                    assets.c.workspace_id == workspace_id,
                    assets.c.sha256 == hashes.c.sha,
                    assets.c.deleted_at.is_(None),
                    assets.c.venue_id.is_(None),
                ),
            )
        )
    ).all()

    clean_members: set[int] = set()
    any_members: set[int] = set()
    for row in rows:
        sid = int(row.id)
        any_members.add(sid)
        if not is_mixed(row.title):
            clean_members.add(sid)

    result: dict[int, bool] = {}
    for sid, mids in groups.items():
        if any(mid in any_members for mid in mids):
            result[sid] = any(mid in clean_members for mid in mids)
    return result


def find_cloud_song_duplicate(
    conn: Connection,
    workspace_id: str,
    *,
    title: str,
    artist: str,
    duration_s: float | None = None,
    file_name: str | None = None,
    venue_id: str | None = None,
) -> str | None:
    """Single-candidate form of `find_cloud_song_duplicates`."""
    found = find_cloud_song_duplicates(
        conn,
        workspace_id,
        [(0, title, artist, duration_s, file_name)],
        venue_id=venue_id,
    )
    return found.get(0)


__all__ = [
    "GENERIC_TITLES",
    "MIXED_MIN_DURATION_S",
    "MIXED_TOLERANCE_S",
    "RULE_VERSION",
    "VERSION_TOLERANCE_S",
    "artist_tokens",
    "cloud_group_copies",
    "duplicate_parents",
    "ensure_regrouped",
    "find_cloud_song_duplicate",
    "find_cloud_song_duplicates",
    "groups_of",
    "is_mixed",
    "is_placeholder_artist",
    "listed_songs",
    "name_key",
    "normalize_title",
    "primaries",
    "primary_artist",
    "primary_of",
    "regroup_versions",
    "resolve_artist_title",
    "same_length",
    "same_recording_length",
    "same_song",
    "title_key",
]
