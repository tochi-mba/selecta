"""Upload checks on a worker, not on the Cloud API (`storage.upload_check_worker`).

The check of an uploaded file (`storage.sandbox`: sniff, header, a full bounded decode and the
tags, in a sandboxed child) and its audio id take real processor time. On a small API instance
that time is the whole service's: Render holds every process of a service to one CPU share, so
while a member uploaded 2,000 songs `/api/status` took up to 18 seconds. With this flag on the API
only records that the bytes arrived and hands the check to a worker:

1. `POST /api/uploads/{id}/complete` finishes the multipart upload as before (`Uploads.complete`),
   then `hand_over` queues one `upload.check` job (cpu-light pool, interactive lane; the
   idempotency key is the upload's id, so a second complete makes no second job) and marks the
   upload "checking". The answer says `checking`.
2. A worker claims it, downloads the staged file through a link the gateway signs for this job
   alone (`signed_input`: the job's own upload, in its own workspace, while it is checking), runs
   exactly the same sandboxed check with the same limits and refusal codes, works out the audio id
   when the API asked for it, and completes the job with what it found (`workers.upload_check`).
3. The gateway reads that result strictly inside the transaction that marks the job succeeded
   (`applier`, `verdict_from`: only fields of the right shape, the server's own words for a
   refusal; anything else fails the job), and once that has committed applies it in a
   transaction of its own (`keep_or_refuse`, so a storage copy never holds the lane clocks):
   the same acceptance as the API's own check (`settle`: originals copy, asset, catalogue song,
   committed storage, staged file deleted, tag and ISRC readings) or the same refusal, an
   `upload.checked` event for the member's pages, and the song's analysis queued as before.
4. A check whose job is over with its upload still checking is settled by whoever looks next
   (`settle_unfinished`): the page's status read, a second complete, or the maintenance leader's
   sweep. A job that succeeded is applied from the result it keeps (the gateway stopped before
   applying it, or an older gateway had no applier); one that ended without a result (attempts
   used up, cancelled, quarantined) is refused as `upload_check_failed`. Nothing is ever kept
   without its check, and nothing waits for ever.

The flags that decide acceptance (song identity, audio identity, tag readings, hosted analysis)
are read by the API when it queues the check and travel in the job, so the gateway accepts under
the API's answers. With the flag off, or when the job cannot be queued, the API checks the file
itself exactly as before.
"""

from __future__ import annotations

import functools
import logging
from collections.abc import Callable, Iterable, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection, Engine

from selecta.storage import upload_identity
from selecta.storage.uploads import (
    ENDED,
    Outcome,
    Probe,
    Status,
    Uploads,
    UploadSession,
)

log = logging.getLogger(__name__)

FLAG = "storage.upload_check_worker"
JOB_TYPE = "upload.check"
TOPIC = "upload.checked"
GENERIC_REJECTION = "The uploaded file could not be safely read as supported audio."
UNREADABLE = "unreadable_audio"
CHECK_FAILED = "upload_check_failed"
CHECK_FAILED_WORDS = (
    "SelectaDJ could not finish checking this file. Upload it again to try once more."
)
DECIDED_FLAGS = (
    "storage.upload_identity",
    "library.audio_identity",
    "business.content_controls",
    "business.licensing",
    "cloud.hosted_render",
)
"""Flags the acceptance reads, answered by the API when it queues the check."""
MOST_AT_ONCE = 100
"""Uploads one status read may ask about."""


def on() -> bool:
    from selecta import flags

    try:
        return flags.on(FLAG)
    except KeyError:
        return False


def idempotency_key(session_id: str) -> str:
    return f"upload-check:{session_id}"


def decided_flags() -> dict[str, bool]:
    from selecta import flags

    answers: dict[str, bool] = {}
    for flag_id in DECIDED_FLAGS:
        try:
            answers[flag_id] = flags.on(flag_id)
        except KeyError:
            continue
    return answers


@contextmanager
def _decided(ref: Mapping[str, Any]):
    from selecta import flags

    answers = ref.get("flags")
    known = flags.effective()
    bound = ({key: bool(value) for key, value in answers.items() if key in known}
             if isinstance(answers, Mapping) else None)
    with flags.bound(bound):
        yield


def spec_for(session: UploadSession):
    """The job for one upload's check: what the worker needs and nothing it could misuse."""
    from selecta.scheduling.policy import Lane
    from selecta.work.enqueue import JobSpec

    return JobSpec(
        workspace_id=session.workspace_id,
        type=JOB_TYPE,
        input_ref={
            "session_id": session.id,
            "staged": session.staging_key,
            "size": int(session.declared_size),
            "sha256": session.sha256,
            "audio_id": upload_identity.on() and upload_identity._audio_on(),
            "flags": decided_flags(),
        },
        idempotency_key=idempotency_key(session.id),
        lane=Lane.INTERACTIVE,
    )


# --- what the worker found ----------------------------------------------------------------------


@dataclass(frozen=True)
class Verdict:
    """A kept file's probe and audio id, or a refusal's code and words."""

    probe: Probe | None = None
    audio_id: str | None = None
    code: str | None = None
    reason: str | None = None


def verdict_of_error(error: BaseException) -> Verdict:
    """The verdict on a probe that raised: a sandbox refusal keeps its code and words, anything
    else is the generic refusal (never a 500, never kept)."""
    from selecta.storage.audio_check import Rejected

    if isinstance(error, Rejected):
        return Verdict(code=error.code, reason=str(error))
    return Verdict(code=UNREADABLE, reason=GENERIC_REJECTION)


def probe_json(probe: Probe) -> dict[str, Any]:
    return {
        "format": probe.format, "duration_s": probe.duration_s, "sample_rate": probe.sample_rate,
        "channels": probe.channels, "sha256": probe.sha256, "size": probe.size,
        "explicit_tag": probe.explicit_tag, "isrc_tag": probe.isrc_tag, "tags": probe.tags,
    }


def verdict_from(result: Any) -> Verdict:
    """A worker's answer, read strictly. `ValueError` when it isn't one."""
    from selecta.storage.audio_check import MESSAGES
    from selecta.storage.sandbox import EXPLICIT_TAGS, _isrc, _tags

    if not isinstance(result, Mapping) or not isinstance(result.get("ok"), bool):
        raise ValueError("An upload check's answer is an object that says ok.")
    if not result["ok"]:
        code = result.get("code")
        if code in MESSAGES:
            return Verdict(code=str(code), reason=MESSAGES[code])
        return Verdict(code=UNREADABLE, reason=GENERIC_REJECTION)
    found = result.get("probe")
    if not isinstance(found, Mapping):
        raise ValueError("An upload check that kept the file says what it found.")
    try:
        size = found.get("size")
        probe = Probe(
            str(found["format"]), float(found["duration_s"]), int(found["sample_rate"]),
            int(found["channels"]), str(found["sha256"]),
            None if size is None else int(size),
            explicit_tag=tag if (tag := found.get("explicit_tag")) in EXPLICIT_TAGS else None,
            isrc_tag=_isrc(found.get("isrc_tag")),
            tags=_tags(found.get("tags")),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("An upload check's probe is not one.") from error
    return Verdict(probe=probe, audio_id=upload_identity.clean_audio_id(result.get("audio_id")))


# --- accepting or refusing ------------------------------------------------------------------------


def settle(conn: Connection, uploads: Uploads, workspace_id: str, session_id: str,
           verdict: Verdict) -> Outcome:
    """Keep or refuse one checked upload, the same for the API's own check and a worker's."""
    from selecta.business import upload_rights
    from selecta.business.content.store import record_upload_tag
    from selecta.persistence import db_now

    if verdict.probe is None:
        return uploads.reject(conn, session_id, verdict.reason or GENERIC_REJECTION,
                              workspace_id=workspace_id, code=verdict.code or UNREADABLE)
    probe = verdict.probe
    outcome = uploads.accept(conn, session_id, probe, workspace_id=workspace_id,
                             audio_id=verdict.audio_id)
    if outcome.asset_id and probe.explicit_tag:
        record_upload_tag(conn, workspace_id, outcome.asset_id, probe.explicit_tag,
                          now=db_now(conn))
    if outcome.asset_id and probe.isrc_tag:
        upload_rights.record_isrc(conn, workspace_id, outcome.asset_id, probe.isrc_tag,
                                  actor=f"upload:{session_id}", now=db_now(conn))
    return outcome


def rejection_code(outcome: Outcome) -> str | None:
    """The code a refused upload answers with."""
    if outcome.status is not Status.REJECTED:
        return None
    if outcome.error == upload_identity.MISMATCH_WORDS:
        return upload_identity.MISMATCH
    return outcome.session.refusal_code


def event_payload(outcome: Outcome) -> dict[str, Any]:
    session = outcome.session
    return {
        "upload": session.id,
        "status": session.status.value,
        "asset_id": outcome.asset_id,
        "rejection_code": rejection_code(outcome),
        # the refusal's own words, the same the complete answer gives
        "error": outcome.error,
        **({"song_id": session.song_id} if session.song_id is not None else {}),
    }


def _emit(conn: Connection, workspace_id: str, outcome: Outcome) -> None:
    from selecta.persistence import db_now
    from selecta.work import outbox

    outbox.emit(conn, TOPIC, workspace_id, event_payload(outcome), db_now(conn))


def analyse_accepted(engine: Engine, store: Any, workspace_id: str, asset_id: str) -> None:
    """Hosted processing starts at upload (`selecta.hosted_render`, cloud.hosted_render)."""
    from selecta import flags, hosted_render

    if not flags.on(hosted_render.FLAG):
        return
    hosted_render.on_upload_accepted(engine, hosted_render.Work(store), workspace_id, asset_id)


def keep_or_refuse(engine: Engine, store: Any, uploads_for: Callable[[], tuple[Uploads, Any]],
                   workspace_id: str, ref: Mapping[str, Any], verdict: Verdict) -> Outcome | None:
    """Apply a worker's verdict to its upload, in a transaction of its own, then queue a kept
    song's analysis. Never raises: an upload left checking is settled by the next look at it
    (`settle_unfinished`), from the result its job keeps."""
    from selecta.persistence import transaction

    session_id = str(ref.get("session_id"))
    uploads, client = uploads_for()
    try:
        with _decided(ref):
            with transaction(engine, workspace_id) as conn:
                session = uploads.get(conn, session_id, workspace_id=workspace_id)
                if session.status in ENDED:
                    return None  # cancelled, expired or settled already: nothing to change
                outcome = settle(conn, uploads, workspace_id, session_id, verdict)
                _emit(conn, workspace_id, outcome)
            if outcome.asset_id is not None:
                analyse_accepted(engine, store, workspace_id, outcome.asset_id)
        return outcome
    except Exception:  # noqa: BLE001 - the job's result stays, and the next look applies it
        log.exception("The check of upload %s is not applied yet", session_id)
        return None
    finally:
        getattr(client, "close", lambda: None)()


def applier(engine: Engine, store: Any, uploads_for: Callable[[], tuple[Uploads, Any]]):
    """The gateway's `ResultApplier` for `upload.check` (`JobStore.register_applier`).

    Inside the job's fenced transaction it only reads the answer strictly, so a garbled one fails
    the job; the file is kept or refused once that transaction has committed
    (`keep_or_refuse`). That transaction holds every lane's clock, and keeping a file copies it
    in storage, so the copy never holds up the rest of the fleet's claims."""
    from selecta.persistence import after_commit
    from selecta.work.errors import ResultRejected

    def apply(conn: Connection, job: Any, result: Any, _context: Any) -> None:
        ref = job.input_ref if isinstance(job.input_ref, Mapping) else {}
        if not isinstance(ref.get("session_id"), str):
            raise ResultRejected("An upload check names no upload.")
        try:
            verdict = verdict_from(result)
        except ValueError as error:
            raise ResultRejected(str(error), "engine_bug") from error
        workspace_id = job.workspace_id
        after_commit(conn, lambda: keep_or_refuse(engine, store, uploads_for, workspace_id, ref,
                                                  verdict))

    return apply


# --- handing a check over, and checks that ended without a result -------------------------------


def _latest_jobs(conn: Connection, workspace_id: str,
                 session_ids: Iterable[str]) -> dict[str, Any]:
    from selecta.work.schema import jobs

    keys = {idempotency_key(session_id): session_id for session_id in session_ids}
    if not keys:
        return {}
    rows = conn.execute(
        sa.select(jobs.c.idempotency_key, jobs.c.state, jobs.c.created_at, jobs.c.result,
                  jobs.c.input_ref)
        .where(jobs.c.workspace_id == workspace_id, jobs.c.type == JOB_TYPE,
               jobs.c.idempotency_key.in_(list(keys)))
        .order_by(jobs.c.created_at)
    ).all()
    return {keys[row.idempotency_key]: row for row in rows}  # the newest last, so it wins


def _ended_without_result(row: Any) -> bool:
    from selecta.work.model import UNSUCCESSFUL

    return row is None or row.state in {str(state) for state in UNSUCCESSFUL}


def settle_unfinished(conn: Connection, uploads: Uploads, workspace_id: str,
                      sessions: Iterable[UploadSession],
                      on_kept: Callable[[str, str], None] | None = None) -> dict[str, Outcome]:
    """Settle the checking uploads whose check job is over: one that ended without a result is
    refused, and one that succeeded without its result applied (a store with no applier) is
    kept or refused by that result. Returns the new outcome of each one settled."""
    checking = [session for session in sessions if session.status is Status.CHECKING]
    latest = _latest_jobs(conn, workspace_id, [session.id for session in checking])
    settled: dict[str, Outcome] = {}
    for session in checking:
        row = latest.get(session.id)
        outcome: Outcome | None = None
        if row is not None and row.state == "succeeded":
            try:
                verdict = verdict_from(row.result)
            except ValueError:
                verdict = None
            if verdict is not None:
                ref = row.input_ref if isinstance(row.input_ref, Mapping) else {}
                with _decided(ref):
                    outcome = settle(conn, uploads, workspace_id, session.id, verdict)
                if outcome.asset_id is not None and on_kept is not None:
                    from selecta.persistence import after_commit

                    after_commit(conn, functools.partial(on_kept, workspace_id,
                                                         outcome.asset_id))
        if outcome is None and (_ended_without_result(row) or row.state == "succeeded"):
            outcome = uploads.reject(conn, session.id, CHECK_FAILED_WORDS,
                                     workspace_id=workspace_id, code=CHECK_FAILED)
        if outcome is None:
            continue
        _emit(conn, workspace_id, outcome)
        settled[session.id] = outcome
    return settled


def hand_over(engine: Engine, store: Any, uploads: Uploads, workspace_id: str,
              session: UploadSession,
              on_kept: Callable[[str, str], None] | None = None) -> Outcome | None:
    """Queue the check of a completed upload and mark it checking. The outcome to answer with,
    or None when the job could not be queued (the caller then checks the file itself)."""
    from selecta.persistence import transaction

    if session.status is Status.CHECKING:
        with transaction(engine, workspace_id) as conn:
            fresh = uploads.get(conn, session.id, workspace_id=workspace_id)
            if fresh.status is not Status.CHECKING:
                accepted = fresh.status is Status.ACCEPTED
                return Outcome(fresh, asset_id=fresh.id if accepted else None)
            row = _latest_jobs(conn, workspace_id, [session.id]).get(session.id)
            if row is not None and row.state not in _terminal():
                return Outcome(fresh)
            if row is not None:
                return settle_unfinished(conn, uploads, workspace_id, [fresh],
                                         on_kept)[session.id]
    try:
        store.enqueue(spec_for(session))
    except Exception:  # noqa: BLE001 - the API checks the file itself rather than leave it
        log.exception("The check of upload %s could not be queued", session.id)
        return None
    with transaction(engine, workspace_id) as conn:
        return Outcome(uploads.mark_checking(conn, session.id, workspace_id=workspace_id))


def _terminal() -> set[str]:
    from selecta.work.model import TERMINAL

    return {str(state) for state in TERMINAL}


def statuses(engine: Engine, uploads: Uploads, workspace_id: str, session_ids: list[str],
             on_kept: Callable[[str, str], None] | None = None) -> list[dict[str, Any]]:
    """Where each of these uploads is, for the pages waiting on checks; a check that ended
    without a result is refused here first. Unknown ids are left out."""
    from selecta.persistence import transaction
    from selecta.storage.schema import upload_sessions

    wanted = list(dict.fromkeys(session_ids))[:MOST_AT_ONCE]
    if not wanted:
        return []
    with transaction(engine, workspace_id) as conn:
        rows = conn.execute(
            sa.select(upload_sessions).where(upload_sessions.c.workspace_id == workspace_id,
                                             upload_sessions.c.id.in_(wanted))
        ).mappings().all()
        sessions = [UploadSession.from_row(row) for row in rows]
        refused = settle_unfinished(conn, uploads, workspace_id, sessions, on_kept)
        sessions = [refused[session.id].session if session.id in refused else session
                    for session in sessions]
    answers = []
    for session in sessions:
        outcome = refused.get(session.id) or Outcome(
            session, asset_id=session.id if session.status is Status.ACCEPTED else None)
        answers.append(event_payload(outcome))
    return answers


def sweep_unfinished(engine: Engine, uploads: Uploads, limit: int = 200,
                     on_kept: Callable[[str, str], None] | None = None) -> int:
    """The maintenance leader's pass: settle every checking upload whose check is over, so a
    refused file's storage is released even when no page is open."""
    from selecta.persistence import transaction
    from selecta.storage.schema import upload_sessions

    with transaction(engine) as conn:
        found = conn.execute(
            sa.select(upload_sessions.c.workspace_id, upload_sessions.c.id)
            .where(upload_sessions.c.status == Status.CHECKING.value)
            .order_by(upload_sessions.c.updated_at).limit(limit)
        ).all()
    by_workspace: dict[str, list[str]] = {}
    for workspace_id, session_id in found:
        by_workspace.setdefault(workspace_id, []).append(session_id)
    refused = 0
    for workspace_id, ids in by_workspace.items():
        with transaction(engine, workspace_id) as conn:
            sessions = [UploadSession.from_row(row) for row in conn.execute(
                sa.select(upload_sessions).where(upload_sessions.c.id.in_(ids))).mappings()]
            refused += len(settle_unfinished(conn, uploads, workspace_id, sessions, on_kept))
    return refused


__all__ = [
    "CHECK_FAILED",
    "FLAG",
    "GENERIC_REJECTION",
    "JOB_TYPE",
    "TOPIC",
    "Verdict",
    "applier",
    "hand_over",
    "keep_or_refuse",
    "probe_json",
    "settle",
    "settle_unfinished",
    "spec_for",
    "statuses",
    "sweep_unfinished",
    "verdict_from",
    "verdict_of_error",
]
