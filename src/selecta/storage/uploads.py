"""Uploads: always multipart, finished by the server, paid for with a quota reservation (§5.2).

R2 can't enforce a size when it signs an upload URL, so the server owns the one step that
matters, completion. The steps, each keyed by the upload session's id so repeating one gives the
same outcome:

1. **Plan** (`plan_batch`): up to 500 files. For each, check the plan's per-file size, reserve
   its bytes, flag duplicates, make an upload session, and start an R2 multipart upload in the
   staging bucket.
2. **Transfer**: the browser asks for presigned part URLs (`presign_parts`) and uploads 8 MiB
   parts straight to R2. After a refresh it lists what already arrived (`uploaded_parts`).
3. **Finish** (`complete`): the server lists every part, checks the total is exactly the
   declared, reserved size and the parts are split as planned, then completes the upload itself.
   Anything else is aborted and its reservation released.
4. **Accept or reject** (`accept`, `reject`): after `ingest.validate` has probed the file, a
   good one is copied into the originals bucket, becomes an asset and its reservation becomes
   committed usage; a bad one is deleted, its reservation released, and the reason kept.

`expire_sessions` cleans up sessions nobody touched for two days: asking for parts (`keep_alive`)
moves a session's expiry and its storage hold on, never past the week the staging bucket keeps an
unfinished multipart upload (`UNFINISHED_LIFETIME`), so a long song paused part way carries on
from its last part. Session statuses: planned (no multipart upload yet: R2 was unreachable while
planning; `start` retries), uploading, completing, completed, checking (a worker is checking the
file, `storage.upload_checks`), then accepted, rejected, aborted or expired.

Every method takes the caller's connection and runs inside the caller's transaction. Calls to R2
happen inside it too, so a failure leaves the database as it was; any R2 object left behind by a
rolled-back transaction is cleared by the staging bucket's lifecycle rules.
"""

from __future__ import annotations

import logging
import math
import re
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from selecta.persistence import db_now, lock_rows, new_id
from selecta.storage import upload_identity as identity
from selecta.storage.artifacts import DEFAULT_BUCKETS, MAX_URL_TTL, Buckets
from selecta.storage.keys import original_key, staging_key
from selecta.storage.names import DEFAULT_CONTENT_TYPE, content_type, display_name, sha256_hex
from selecta.storage.objects import ObjectClient, Part, R2Error, R2NotFound
from selecta.storage.parts import MAX_FILE_BYTES, PART_SIZE, check_parts, plan_parts
from selecta.storage.ports import (
    DuplicatePort,
    PlanLimits,
    PlanLimitsPort,
    QuotaExceeded,
    QuotaPort,
)
from selecta.storage.schema import assets, upload_sessions

log = logging.getLogger(__name__)

SESSION_TTL = 2 * 24 * 3600
# What the staging bucket keeps of an unfinished multipart upload (infra/r2/lifecycle.tf.json;
# tests/test_cloud_r2_lifecycle.py holds the two equal). A session still taking parts is never
# promised longer than its parts live, less an hour so it ends before R2 drops them.
UNFINISHED_LIFETIME = 7 * 24 * 3600
UNFINISHED_MARGIN = 3600
# `keep_alive` writes only when it moves an expiry on by at least this much, not on every ask.
KEEP_ALIVE_STEP = 3600
PART_URL_TTL = MAX_URL_TTL
MAX_BATCH = 500
MAX_PRESIGN_BATCH = 100
MAX_ERROR_LENGTH = 500
# The refusal code of a song longer than the plan takes (stable: Upload music groups by it).
PLAN_DURATION = "plan_duration"
EXPIRED_REASON = "This upload took too long and expired; please upload the file again."
ALREADY_STORED = "This file is already in your library."
# R2 errors at completion that mean the parts themselves are wrong, not that R2 is unwell.
BAD_PARTS = frozenset({"InvalidPart", "InvalidPartOrder", "EntityTooSmall", "EntityTooLarge"})
FORMAT_TYPES = {
    "mp3": "audio/mpeg",
    "flac": "audio/flac",
    "wav": "audio/wav",
    "aiff": "audio/aiff",
    "m4a": "audio/mp4",
    "mp4": "audio/mp4",
    "aac": "audio/aac",
    "ogg": "audio/ogg",
    "opus": "audio/ogg",
}


class Status(StrEnum):
    PLANNED = "planned"
    UPLOADING = "uploading"
    COMPLETING = "completing"
    COMPLETED = "completed"
    CHECKING = "checking"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    ABORTED = "aborted"
    EXPIRED = "expired"


ACTIVE = frozenset({
    Status.PLANNED, Status.UPLOADING, Status.COMPLETING, Status.COMPLETED, Status.CHECKING,
})
TRANSFERRED = frozenset({Status.COMPLETED, Status.CHECKING})
"""Every byte arrived and the staged object is exactly the declared size: ready to be checked."""
ENDED = frozenset({Status.ACCEPTED, Status.REJECTED, Status.ABORTED, Status.EXPIRED})


class UploadError(Exception):
    """Something about an upload that the caller should show or handle."""


class SessionNotFound(UploadError, LookupError):
    """No upload session with that id (in that workspace)."""


class InvalidState(UploadError):
    """The session isn't at a step where that can happen."""


class BatchTooLarge(UploadError, ValueError):
    """More files than one batch may plan."""


LOSSLESS_EXTENSIONS = frozenset({"flac", "wav", "wave", "aif", "aiff", "aifc", "alac"})


def _spec_song_info(spec: FileSpec) -> tuple[str, str, float | None, str]:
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


def _is_lossless_name(name: str) -> bool:
    _stem, dot, ext = (name or "").rpartition(".")
    return bool(dot) and ext.lower() in LOSSLESS_EXTENSIONS


@dataclass(frozen=True)
class FileSpec:
    """One file as the browser describes it, before anything is trusted."""

    name: str
    size: int
    content_type: str | None = None
    sha256: str | None = None
    # The catalogue song it is for and its audio id, read only with storage.upload_identity.
    song_id: int | None = None
    audio_id: str | None = None
    # Optional display metadata (from client-side tags or filename) for song-level deduplication.
    title: str | None = None
    artist: str | None = None
    duration_s: float | None = None


@dataclass(frozen=True)
class UploadSession:
    id: str
    workspace_id: str
    display_name: str
    declared_size: int
    content_type: str
    sha256: str | None
    part_size: int
    upload_id: str | None
    staging_key: str
    status: Status
    reservation_id: str | None
    duplicate_of: str | None
    error: str | None
    created_at: float
    updated_at: float
    expires_at: float
    song_id: int | None = None
    refusal_code: str | None = None

    @property
    def part_count(self) -> int:
        return plan_parts(self.declared_size, self.part_size).part_count

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> UploadSession:
        values = {name: row[name] for name in cls.__dataclass_fields__}
        values["status"] = Status(values["status"])
        return cls(**values)


@dataclass(frozen=True)
class PlannedFile:
    """What planning made of one file: a session, or the reason there isn't one.

    `duplicate_of` is something the workspace already has with the same SHA-256 (ask: skip or
    keep both; skipping is `cancel`). `same_as` is another live upload session sending the same
    file, from this batch or another tab.
    """

    index: int
    name: str
    session: UploadSession | None = None
    refused: str | None = None
    duplicate_of: str | None = None
    same_as: str | None = None
    refusal_code: str | None = None
    same_song: bool = False


@dataclass(frozen=True)
class Probe:
    """What `ingest.validate` found by reading the staged file itself."""

    format: str
    duration_s: float
    sample_rate: int
    channels: int
    sha256: str
    size: int | None = None
    explicit_tag: str | None = None
    """`explicit`, `clean` or `unknown` from the file's advisory tags (ADR-0450), when read."""
    isrc_tag: str | None = None
    """The ISRC from the file's tags (ADR-0449), normalised, when it has one."""
    tags: dict[str, str] | None = None
    """The file's own title, artist, album, genre and year, those it has (`sandbox._tags`)."""

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[a-z0-9]{1,16}", self.format or ""):
            raise ValueError("A probe's format is a short lower-case name such as 'mp3'.")
        if not re.fullmatch(r"[0-9a-f]{64}", self.sha256 or ""):
            raise ValueError("A probe's sha256 is 64 lower-case hex digits.")
        if not (math.isfinite(self.duration_s) and self.duration_s > 0):
            raise ValueError("A probe's duration must be a positive number of seconds.")
        if self.sample_rate <= 0 or self.channels <= 0:
            raise ValueError("A probe's sample rate and channel count must be positive.")


@dataclass(frozen=True)
class Outcome:
    session: UploadSession
    asset_id: str | None = None

    @property
    def status(self) -> Status:
        return self.session.status

    @property
    def error(self) -> str | None:
        return self.session.error


def _size_text(size: int) -> str:
    if size >= 1_000_000_000:
        return f"{size / 1_000_000_000:.1f}".rstrip("0").rstrip(".") + " GB"
    return f"{max(1, round(size / 1_000_000))} MB"


def _minutes_text(seconds: float) -> str:
    minutes = max(1, round(seconds / 60))
    return f"{minutes} minute" + ("" if minutes == 1 else "s")


class Uploads:
    """The upload protocol for one R2 account. Share one per process."""

    def __init__(
        self,
        client: ObjectClient,
        *,
        quota: QuotaPort,
        limits: PlanLimitsPort,
        duplicates: DuplicatePort | None = None,
        buckets: Buckets = DEFAULT_BUCKETS,
        max_workers: int = 8,
    ) -> None:
        self.client = client
        self.quota = quota
        self.limits = limits
        self.duplicates = duplicates
        self.buckets = buckets
        self.max_workers = max(1, max_workers)

    # -- reading sessions -------------------------------------------------------------------

    def get(
        self, conn: Connection, session_id: str, *, workspace_id: str | None = None
    ) -> UploadSession:
        return self._load(conn, session_id, workspace_id, lock=False)

    def active_sessions(self, conn: Connection, workspace_id: str) -> list[UploadSession]:
        """Sessions still in flight, oldest first, so a refreshed page can pick them up again."""
        query = (
            sa.select(upload_sessions)
            .where(upload_sessions.c.workspace_id == workspace_id)
            .where(upload_sessions.c.status.in_([status.value for status in ACTIVE]))
            .order_by(upload_sessions.c.created_at)
        )
        return [UploadSession.from_row(row) for row in conn.execute(query).mappings()]

    # -- 1. plan ----------------------------------------------------------------------------

    def plan_batch(
        self, conn: Connection, workspace_id: str, files: Sequence[FileSpec],
        *, uploaded_by: str | None = None, venue_id: str | None = None,
    ) -> list[PlannedFile]:
        """Plan up to 500 files, one result per file in the order given. `uploaded_by` is the
        person uploading; the kept asset records it (an organisation names its uploader).
        `venue_id` is the business venue the files are for (ADR-0448 per-venue storage)."""
        files = list(files)
        if len(files) > MAX_BATCH:
            raise BatchTooLarge(
                f"Upload at most {MAX_BATCH} files at a time; this was {len(files)}."
            )
        if not files:
            return []
        limits = self.limits.limits(conn, workspace_id)
        now = db_now(conn)
        results: list[PlannedFile] = []
        for index, spec in enumerate(files):
            name = display_name(spec.name)
            refusal = self._refusal(spec.size, limits)
            if refusal:
                results.append(PlannedFile(index, name, refused=refusal))
                continue
            sha = sha256_hex(spec.sha256)
            duplicate_of = song_id = None
            if spec.song_id is not None and identity.on():
                song_id = identity.plan_song(conn, workspace_id, spec.song_id, sha,
                                             identity.clean_audio_id(spec.audio_id))
                if song_id is None:
                    results.append(PlannedFile(index, name, refused=identity.MISMATCH_WORDS,
                                               refusal_code=identity.MISMATCH))
                    continue
                duplicate_of = identity.cloud_copy(conn, workspace_id, song_id)
            session_id = new_id()
            session = UploadSession(
                id=session_id,
                workspace_id=workspace_id,
                display_name=name,
                declared_size=spec.size,
                content_type=content_type(spec.content_type),
                sha256=sha,
                part_size=PART_SIZE,
                upload_id=None,
                staging_key=staging_key(session_id),
                status=Status.PLANNED,
                reservation_id=None,
                duplicate_of=duplicate_of,
                error=None,
                created_at=now,
                updated_at=now,
                expires_at=now + SESSION_TTL,
                song_id=song_id,
            )
            results.append(PlannedFile(index, name, session, None, duplicate_of))
        results = self._flag_duplicates(conn, workspace_id, results, files, venue_id=venue_id)
        results = self._reserve_all(conn, workspace_id, results)
        kept = [r.session for r in results if r.session is not None]
        live = self._live_sessions_with(conn, workspace_id, {s.sha256 for s in kept if s.sha256})
        in_batch: dict[str, str] = {}
        for position, result in enumerate(results):
            sha = result.session.sha256 if result.session is not None else None
            if sha:
                # another live upload of the same bytes: an earlier file of this batch first
                same_as = in_batch.get(sha) or live.get(sha)
                in_batch.setdefault(sha, result.session.id)
                results[position] = replace(result, same_as=same_as)
        results = self._dedupe_batch_songs(conn, workspace_id, results, files, venue_id=venue_id)
        # R2 first, then every session in one insert at the status it ended up at: no update
        # per file (2026-12-06; a plan was eleven statements a file before)
        started = self._start_all(kept)
        rows = []
        for position, result in enumerate(results):
            if result.session is not None:
                session = started.get(result.session.id, result.session)
                results[position] = replace(result, session=session)
                rows.append({f: getattr(session, f) for f in UploadSession.__dataclass_fields__}
                            | {"uploaded_by": uploaded_by, "venue_id": venue_id})
        if rows:
            conn.execute(sa.insert(upload_sessions), rows)
        return results

    def _flag_duplicates(
        self,
        conn: Connection,
        workspace_id: str,
        results: list[PlannedFile],
        files: Sequence[FileSpec] = (),
        *,
        venue_id: str | None = None,
    ) -> list[PlannedFile]:
        """Name what the workspace already has with each file's bytes or song identity, for
        "skip or keep both", asking once for the whole plan."""
        if self.duplicates is None:
            return results
        asking = [r.session.sha256 for r in results
                  if r.session is not None and r.session.sha256 and r.duplicate_of is None]
        known = self.duplicates.find_by_sha256s(conn, workspace_id, asking) if asking else {}
        flagged: list[PlannedFile] = []
        for result in results:
            found = known.get(result.session.sha256 or "") if result.session else None
            if found and result.duplicate_of is None:
                result = replace(result, duplicate_of=found,
                                 session=replace(result.session, duplicate_of=found))
            flagged.append(result)

        find_by_songs = getattr(self.duplicates, "find_by_songs", None)
        if callable(find_by_songs) and files:
            candidates = []
            for result in flagged:
                if result.session is None or result.duplicate_of is not None:
                    continue
                spec = files[result.index]
                title, artist, dur, fn = _spec_song_info(spec)
                candidates.append((result.index, title, artist, dur, fn))
            if candidates:
                song_dupes = find_by_songs(conn, workspace_id, candidates, venue_id=venue_id)
                if song_dupes:
                    updated: list[PlannedFile] = []
                    for result in flagged:
                        found = song_dupes.get(result.index)
                        if found and result.duplicate_of is None and result.session is not None:
                            result = replace(
                                result,
                                duplicate_of=found,
                                session=replace(result.session, duplicate_of=found),
                            )
                        updated.append(result)
                    return updated
        return flagged

    def _dedupe_batch_songs(
        self,
        conn: Connection,
        workspace_id: str,
        results: list[PlannedFile],
        files: Sequence[FileSpec],
        *,
        venue_id: str | None = None,
    ) -> list[PlannedFile]:
        """Deduplicate song-level copies (different bytes/formats, mixed vs clean, case/collab
        order) within the batch and against active upload sessions."""
        from selecta.local_media import versions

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
            title, artist, dur, fn = _spec_song_info(spec)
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
            .where(upload_sessions.c.status.in_([status.value for status in ACTIVE]))
            .order_by(upload_sessions.c.created_at, upload_sessions.c.id)
        ).all()
        live_parsed: list[tuple[str, str, str, bool, str]] = []
        for row in live_rows:
            from selecta.storage.catalogue_link import title_and_artist

            lt, la = title_and_artist(row.display_name)
            l_nt = versions.title_key(lt, la)
            if l_nt and versions.artist_tokens(la, lt):
                live_parsed.append((
                    str(row.id), lt, la, versions.is_mixed(lt, file_name=row.display_name),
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
                    lt, la, None, title, artist, dur,
                    file_name_a=lfn, file_name_b=fn,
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
                    0 if _is_lossless_name(c[5]) else 1,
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

    def _reserve_all(
        self, conn: Connection, workspace_id: str, results: list[PlannedFile]
    ) -> list[PlannedFile]:
        """Hold every planned file's bytes under one quota lock, in order. A file that no longer
        fits is refused with the code `quota`, so the page says "no room" in its own words and
        offers the way out; the rest carry their reservation."""
        wanted = [(r.session.id, r.session.declared_size) for r in results if r.session]
        if not wanted:
            return results
        held = iter(self.quota.reserve_many(conn, workspace_id, wanted))
        answered: list[PlannedFile] = []
        for result in results:
            if result.session is None:
                answered.append(result)
                continue
            reservation = next(held)
            if isinstance(reservation, QuotaExceeded):
                answered.append(PlannedFile(result.index, result.name, refused=str(reservation),
                                            refusal_code="quota"))
            else:
                answered.append(replace(
                    result, session=replace(result.session, reservation_id=reservation)))
        return answered

    def start(
        self, conn: Connection, session_id: str, *, workspace_id: str | None = None
    ) -> UploadSession:
        """Create the multipart upload for a session planning couldn't start. Repeatable."""
        session = self._load(conn, session_id, workspace_id, lock=True)
        if session.status is not Status.PLANNED:
            return session
        if session.expires_at <= db_now(conn):
            raise InvalidState("This upload has expired; please upload the file again.")
        upload_id = self.client.create_multipart_upload(
            self.buckets.staging, session.staging_key, content_type=session.content_type
        )
        return self._update(conn, session, status=Status.UPLOADING, upload_id=upload_id)

    # -- 2. transfer ------------------------------------------------------------------------

    def keep_alive(self, conn: Connection, session: UploadSession) -> UploadSession:
        """A session still being sent stays alive: asking for its parts moves its expiry, and
        its storage hold with it, to two days from now. Never past what the staging bucket keeps
        of an unfinished upload (counted from the session's start, which is no later than its
        multipart upload's), so carrying on days later sends only what is missing. Before
        2026-12-06 only the last byte extended a session, and a long song paused for two days
        was sent again from the start. A session already past its expiry is left to end."""
        if session.status is not Status.UPLOADING:
            return session
        now = db_now(conn)
        if session.expires_at <= now:
            return session
        until = min(now + SESSION_TTL,
                    session.created_at + UNFINISHED_LIFETIME - UNFINISHED_MARGIN)
        if until < session.expires_at + KEEP_ALIVE_STEP:
            return session
        session = self._update(conn, session, now=now, expires_at=until)
        if session.reservation_id:
            self.quota.renew(conn, session.reservation_id, until)
        return session

    def presign_parts(
        self, session: UploadSession, part_numbers: Sequence[int], *, ttl: int = PART_URL_TTL
    ) -> dict[int, str]:
        """Presigned `PUT` URLs for up to 100 parts at a time, by part number. The URLs are
        secrets until they expire: hand them to the browser, never log them."""
        if session.status is not Status.UPLOADING or not session.upload_id:
            raise InvalidState(f"Parts can't be sent to an upload that is {session.status}.")
        numbers = sorted(set(part_numbers))
        if not numbers or len(numbers) > MAX_PRESIGN_BATCH:
            raise ValueError(f"Ask for 1 to {MAX_PRESIGN_BATCH} parts at a time.")
        count = session.part_count
        if numbers[0] < 1 or numbers[-1] > count:
            raise ValueError(f"This file has parts 1 to {count}.")
        if not 1 <= ttl <= MAX_URL_TTL:
            raise ValueError(f"Part URLs last 1 to {MAX_URL_TTL} seconds.")
        bucket = self.buckets.staging
        plan = plan_parts(session.declared_size, session.part_size)
        # Each URL signs its part's exact length: R2 can't cap a part's size any other way, and
        # an unsigned length would let the holder park up to 5 GiB per part in staging.
        return {
            number: self.client.presign_upload_part(
                bucket,
                session.staging_key,
                session.upload_id,
                number,
                ttl,
                content_length=plan.last_part_size if number == count else plan.part_size,
            )
            for number in numbers
        }

    def uploaded_parts(self, session: UploadSession) -> list[Part]:
        """The parts R2 already has, so a refreshed page sends only the rest."""
        if session.status not in {Status.UPLOADING, Status.COMPLETING} or not session.upload_id:
            return []
        try:
            return self.client.list_parts(
                self.buckets.staging, session.staging_key, session.upload_id
            )
        except R2NotFound:
            return []

    # -- 3. finish --------------------------------------------------------------------------

    def complete(
        self, conn: Connection, session_id: str, *, workspace_id: str | None = None
    ) -> Outcome:
        """Check what arrived and complete the upload on the server. Calling it again returns the
        same outcome; R2 errors worth retrying are raised, leaving the session as it was."""
        session = self._load(conn, session_id, workspace_id, lock=True)
        if session.status is Status.ACCEPTED:
            return Outcome(session, asset_id=session.id)
        if session.status in TRANSFERRED or session.status in ENDED:
            return Outcome(session)
        if session.expires_at <= db_now(conn):
            # Its reservation has run out with it (spec 5.3), so it can't become an asset now.
            return self._finish(conn, session, Status.EXPIRED, EXPIRED_REASON)
        if session.status is Status.PLANNED or not session.upload_id:
            return self._finish(conn, session, Status.ABORTED, "No data arrived for this file.")
        bucket, key = self.buckets.staging, session.staging_key
        session = self._update(conn, session, status=Status.COMPLETING)
        try:
            parts = self.client.list_parts(bucket, key, session.upload_id)
        except R2NotFound:
            # Already completed by an earlier call whose transaction was lost, or aborted.
            return self._settle(conn, session)
        problem = check_parts(parts, session.declared_size, session.part_size)
        if problem:
            return self._finish(conn, session, Status.ABORTED, problem)
        try:
            self.client.complete_multipart_upload(bucket, key, session.upload_id, parts)
        except R2NotFound:
            return self._settle(conn, session)
        except R2Error as exc:
            if exc.code not in BAD_PARTS:
                raise
            return self._finish(
                conn, session, Status.ABORTED, "The file's parts didn't fit together."
            )
        return self._settle(conn, session)

    def _settle(self, conn: Connection, session: UploadSession) -> Outcome:
        """The multipart upload is over: completed if the staged object is exactly the declared
        size (checked with a HEAD, so a part replaced after listing can't slip through)."""
        try:
            head = self.client.head_object(self.buckets.staging, session.staging_key)
        except R2NotFound:
            reason = "The upload was lost before it finished; please upload the file again."
            return self._finish(conn, session, Status.ABORTED, reason)
        if head.size != session.declared_size:
            reason = "The finished file wasn't the size that was declared."
            return self._finish(conn, session, Status.ABORTED, reason)
        now = db_now(conn)
        session = self._update(
            conn,
            session,
            now=now,
            status=Status.COMPLETED,
            error=None,
            expires_at=now + SESSION_TTL,
        )
        # the bytes stay held as long as the session waits for its check, so a check that runs
        # late never finds the storage it needs already given back
        if session.reservation_id:
            self.quota.renew(conn, session.reservation_id, now + SESSION_TTL)
        return Outcome(session)

    # -- 4. accept or reject ----------------------------------------------------------------

    def accept(
        self, conn: Connection, session_id: str, probe: Probe, *, workspace_id: str | None = None,
        audio_id: str | None = None,
    ) -> Outcome:
        """Keep a validated file: copy it to the originals bucket, record the asset, and turn
        the reservation into committed usage. The asset takes the session's id, so a retry
        copies to the same key and finds the same row. `audio_id` is the one the server read
        from the staged bytes (`storage.upload_identity`)."""
        session = self._load(conn, session_id, workspace_id, lock=True)
        if session.status is Status.ACCEPTED:
            return Outcome(session, asset_id=session.id)
        if session.status not in TRANSFERRED:
            raise InvalidState(
                f"Only a completed upload can be accepted; this one is {session.status}."
            )
        if probe.size is not None and probe.size != session.declared_size:
            reason = "The file changed size while it was being checked."
            return self._finish(conn, session, Status.REJECTED, reason)
        if session.sha256 is not None and probe.sha256 != session.sha256:
            reason = "The file contents changed while they were being checked."
            return self._finish(conn, session, Status.REJECTED, reason)
        limits = self.limits.limits(conn, session.workspace_id)
        if limits.max_duration_s is not None and probe.duration_s > limits.max_duration_s:
            reason = (
                f"This song is {_minutes_text(probe.duration_s)} long, over your plan's "
                f"{_minutes_text(limits.max_duration_s)} limit."
            )
            return self._finish(conn, session, Status.REJECTED, reason, code=PLAN_DURATION)
        if session.song_id is not None and identity.on():
            reason = identity.accept_refusal(
                conn, session.workspace_id, session.song_id, probe.sha256, audio_id)
            if reason:
                return self._finish(conn, session, Status.REJECTED, reason, code=identity.MISMATCH)
        if session.reservation_id:
            # A hold that lapsed before the check ran (an upload carried on days later) is taken
            # again, before anything is copied; with no room left the song is refused as "no
            # room", in the words the page has for it, never as a reservation it can't commit.
            try:
                self.quota.revive(conn, session.reservation_id)
            except QuotaExceeded as exc:
                return self._finish(conn, session, Status.REJECTED, str(exc), code="quota")
        asset_id = session.id
        key = original_key(session.workspace_id, asset_id)
        if not self._copy_to_originals(session, key, probe):
            reason = "The uploaded file was lost before it could be kept; please upload it again."
            return self._finish(conn, session, Status.REJECTED, reason)
        now = db_now(conn)
        known = conn.execute(sa.select(assets.c.id).where(assets.c.id == asset_id)).first()
        if known is None:
            uploader, for_venue = conn.execute(sa.select(
                upload_sessions.c.uploaded_by, upload_sessions.c.venue_id).where(
                upload_sessions.c.id == session.id)).one()
            conn.execute(
                sa.insert(assets).values(
                    id=asset_id,
                    uploaded_by=uploader,
                    venue_id=for_venue,
                    workspace_id=session.workspace_id,
                    original_key=key,
                    size=session.declared_size,
                    sha256=probe.sha256,
                    format=probe.format,
                    duration_s=float(probe.duration_s),
                    sample_rate=int(probe.sample_rate),
                    channels=int(probe.channels),
                    created_at=now,
                )
            )
        # the song joins the account's catalogue at once, so the Library lists it (staging
        # walkthrough item 13); the stored file stays accepted whatever happens here
        from selecta.storage.catalogue_link import register_upload

        register_upload(
            conn, session.workspace_id, sha256=probe.sha256, file_name=session.display_name,
            duration_s=float(probe.duration_s), codec=probe.format,
            sample_rate=int(probe.sample_rate), song_id=session.song_id, audio_id=audio_id,
            tags=probe.tags,
        )
        if session.reservation_id:
            self.quota.commit(conn, session.reservation_id)
        session = self._update(conn, session, now=now, status=Status.ACCEPTED, error=None)
        self._delete_staged(session)
        self._end_superseded(conn, session, probe.sha256)
        return Outcome(session, asset_id=asset_id)

    def _end_superseded(self, conn: Connection, kept: UploadSession, sha: str) -> None:
        """Other uploads of these same bytes in the workspace that are still taking parts could
        only send again what is now stored: they end, their storage holds go back, and Unfinished
        uploads stops listing a song that is already in the library (2026-11-25 walkthrough). A
        session another transaction holds is skipped and ends with its expiry instead."""
        rows = conn.execute(lock_rows(
            sa.select(upload_sessions)
            .where(upload_sessions.c.workspace_id == kept.workspace_id)
            .where(upload_sessions.c.sha256 == sha)
            .where(upload_sessions.c.id != kept.id)
            .where(upload_sessions.c.status.in_([Status.PLANNED.value, Status.UPLOADING.value]))
        )).mappings().all()
        for row in rows:
            self._finish(conn, UploadSession.from_row(row), Status.ABORTED, ALREADY_STORED)

    def _copy_to_originals(self, session: UploadSession, key: str, probe: Probe) -> bool:
        """Copy the staged file to `key`. False if neither the staged file nor an earlier copy
        is there any more."""
        originals = self.buckets.originals
        try:
            self.client.copy_object(
                self.buckets.staging,
                session.staging_key,
                originals,
                key,
                size=session.declared_size,
                content_type=FORMAT_TYPES.get(probe.format, DEFAULT_CONTENT_TYPE),
                metadata={"sha256": probe.sha256},
            )
        except R2NotFound:
            pass
        # An earlier attempt may have copied it and removed the staged file before its
        # transaction was lost.
        try:
            head = self.client.head_object(originals, key)
        except R2NotFound:
            return False
        if head.size != session.declared_size:
            raise UploadError(f"The original for upload {session.id} isn't the size it should be.")
        if head.metadata.get("sha256") != probe.sha256:
            raise UploadError(
                f"The original for upload {session.id} doesn't have the expected content hash."
            )
        return True

    def reject(
        self, conn: Connection, session_id: str, reason: str, *, workspace_id: str | None = None,
        code: str | None = None,
    ) -> Outcome:
        """Refuse a file that failed validation: delete it, release its bytes, keep the reason
        and its stable `code` (`audio_check`'s refusal codes)."""
        session = self._load(conn, session_id, workspace_id, lock=True)
        if session.status is Status.ACCEPTED:
            raise InvalidState("This upload was already accepted; delete the song instead.")
        if session.status in ENDED:
            return Outcome(session)
        return self._finish(conn, session, Status.REJECTED, reason or "This file couldn't be used.",
                            code=code)

    def mark_checking(
        self, conn: Connection, session_id: str, *, workspace_id: str | None = None
    ) -> UploadSession:
        """A completed upload whose check was handed to a worker (`storage.upload_checks`).
        Repeatable; any other status is left as it is."""
        session = self._load(conn, session_id, workspace_id, lock=True)
        if session.status is not Status.COMPLETED:
            return session
        return self._update(conn, session, status=Status.CHECKING)

    def cancel(
        self,
        conn: Connection,
        session_id: str,
        reason: str = "Cancelled.",
        *,
        workspace_id: str | None = None,
    ) -> Outcome:
        """Stop an upload the person no longer wants (skip a duplicate, close the dialog)."""
        session = self._load(conn, session_id, workspace_id, lock=True)
        if session.status is Status.ACCEPTED:
            raise InvalidState("This upload was already accepted; delete the song instead.")
        if session.status in ENDED:
            return Outcome(session)
        return self._finish(conn, session, Status.ABORTED, reason)

    # -- maintenance ------------------------------------------------------------------------

    def expire_sessions(
        self, conn: Connection, now: float | None = None, *, limit: int = 200
    ) -> int:
        """End sessions past their expiry: discard what was staged and release their bytes.
        Runs across workspaces, so call it from maintenance with a role that sees them all.
        Sessions another transaction holds are skipped and picked up next time."""
        moment = db_now(conn) if now is None else now
        query = lock_rows(
            sa.select(upload_sessions)
            .where(upload_sessions.c.status.in_([status.value for status in ACTIVE]))
            .where(upload_sessions.c.expires_at <= moment)
            .order_by(upload_sessions.c.expires_at)
            .limit(limit)
        )
        rows = conn.execute(query).mappings().all()
        for row in rows:
            self._finish(conn, UploadSession.from_row(row), Status.EXPIRED, EXPIRED_REASON)
        return len(rows)

    # -- plumbing ---------------------------------------------------------------------------

    @staticmethod
    def _refusal(size: Any, limits: PlanLimits) -> str | None:
        if not isinstance(size, int) or isinstance(size, bool):
            return "This file's size wasn't given."
        if size < 1:
            return "This file is empty."
        cap = min(limits.max_file_bytes, MAX_FILE_BYTES)
        if size > cap:
            return f"This file is {_size_text(size)}, over the {_size_text(cap)} limit per file."
        return None

    @staticmethod
    def _live_sessions_with(
        conn: Connection, workspace_id: str, shas: set[str]
    ) -> dict[str, str]:
        """A live upload session for each of these file hashes that has one (the oldest), in one
        read for the whole plan."""
        if not shas:
            return {}
        query = (
            sa.select(upload_sessions.c.sha256, upload_sessions.c.id)
            .where(upload_sessions.c.workspace_id == workspace_id)
            .where(upload_sessions.c.sha256.in_(sorted(shas)))
            .where(upload_sessions.c.status.in_([status.value for status in ACTIVE]))
            .order_by(upload_sessions.c.created_at, upload_sessions.c.id)
        )
        found: dict[str, str] = {}
        for sha, session_id in conn.execute(query):
            found.setdefault(sha, session_id)
        return found

    def _start_all(self, sessions: list[UploadSession]) -> dict[str, UploadSession]:
        """Create multipart uploads for planned sessions, several at once, before they are
        written. A session R2 couldn't start stays planned; `start` tries again when the browser
        asks for its parts."""
        pending = [session for session in sessions if session.status is Status.PLANNED]
        if not pending:
            return {}
        bucket = self.buckets.staging

        def create(session: UploadSession) -> str | None:
            try:
                return self.client.create_multipart_upload(
                    bucket, session.staging_key, content_type=session.content_type
                )
            except R2Error as exc:
                log.warning("Couldn't start upload %s yet: %s", session.id, exc.code or exc.status)
                return None

        workers = min(self.max_workers, len(pending))
        if workers == 1:
            upload_ids = [create(session) for session in pending]
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                upload_ids = list(pool.map(create, pending))
        return {
            session.id: replace(session, status=Status.UPLOADING, upload_id=upload_id)
            for session, upload_id in zip(pending, upload_ids, strict=True)
            if upload_id
        }

    def _finish(
        self, conn: Connection, session: UploadSession, status: Status, reason: str,
        *, code: str | None = None,
    ) -> Outcome:
        """End a session that won't become an asset: discard staged data, release its bytes."""
        self._discard(session)
        if session.reservation_id:
            self.quota.release(conn, session.reservation_id)
        changes: dict[str, Any] = {"status": status, "error": reason[:MAX_ERROR_LENGTH]}
        if code:
            changes["refusal_code"] = code[:32]
        session = self._update(conn, session, **changes)
        return Outcome(session)

    def _discard(self, session: UploadSession) -> None:
        """Abort the multipart upload and delete the staged object. Best effort: if R2 is down,
        the staging bucket's lifecycle rules remove both within days (`UNFINISHED_LIFETIME`)."""
        if not session.upload_id:
            return
        bucket, key = self.buckets.staging, session.staging_key
        try:
            self.client.abort_multipart_upload(bucket, key, session.upload_id)
        except R2Error as exc:
            log.warning("Couldn't abort upload %s: %s", session.id, exc.code or exc.status)
        self._delete_staged(session)

    def _delete_staged(self, session: UploadSession) -> None:
        try:
            self.client.delete_object(self.buckets.staging, session.staging_key)
        except R2Error as exc:
            log.warning("Couldn't delete staged upload %s: %s", session.id, exc.code or exc.status)

    @staticmethod
    def _load(
        conn: Connection, session_id: str, workspace_id: str | None, *, lock: bool
    ) -> UploadSession:
        query = sa.select(upload_sessions).where(upload_sessions.c.id == session_id)
        if workspace_id is not None:
            query = query.where(upload_sessions.c.workspace_id == workspace_id)
        if lock:
            query = query.with_for_update()
        row = conn.execute(query).mappings().first()
        if row is None:
            raise SessionNotFound(f"There's no upload session {session_id!r}.")
        return UploadSession.from_row(row)

    @staticmethod
    def _update(
        conn: Connection, session: UploadSession, *, now: float | None = None, **values: Any
    ) -> UploadSession:
        values["updated_at"] = db_now(conn) if now is None else now
        conn.execute(
            sa.update(upload_sessions).where(upload_sessions.c.id == session.id).values(**values)
        )
        return replace(session, **values)
