"""Cloud upload routes over the tenant-scoped multipart upload protocol."""

from __future__ import annotations

import os
import tempfile
import threading
from collections.abc import Callable, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.engine import Connection, Engine

from selecta.admin import state as emergency_state
from selecta.billing import plans, stripe_sync
from selecta.business import terms, upload_rights
from selecta.identity.route_access import principal_of
from selecta.identity.tokens import Claims
from selecta.persistence import transaction
from selecta.storage import personal_rights, upload_checks, upload_identity, upload_preview
from selecta.storage.artifacts import Buckets
from selecta.storage.failures import storage_failure
from selecta.storage.ids import is_id, require_id
from selecta.storage.objects import ObjectClient, R2Error
from selecta.storage.ports import (
    DuplicatePort,
    PlanLimits,
    PlanLimitsPort,
    QuotaPort,
)
from selecta.storage.ports import (
    QuotaExceeded as UploadQuotaExceeded,
)
from selecta.storage.r2 import R2Client
from selecta.storage.sandbox import Busy, probe_in_sandbox
from selecta.storage.schema import assets, upload_sessions
from selecta.storage.uploads import (
    BatchTooLarge,
    FileSpec,
    InvalidState,
    Outcome,
    PlannedFile,
    Probe,
    SessionNotFound,
    Uploads,
    UploadSession,
)
from selecta.usage import ledger, observability, quota

UPLOAD_NOT_FOUND = {"code": "upload_not_found"}
GENERIC_REJECTION = upload_checks.GENERIC_REJECTION


class UploadFileInput(BaseModel):
    name: str = Field(min_length=1, max_length=512)
    size: int = Field(gt=0)
    content_type: str | None = Field(default=None, max_length=127)
    sha256: str | None = Field(default=None, min_length=64, max_length=64)
    # The catalogue song this file is for and its audio id (`storage.upload_identity`); with
    # the flag off both are dropped unread.
    song_id: int | None = Field(default=None, gt=0)
    audio_id: str | None = Field(default=None, max_length=67)
    # Optional display metadata (from client-side tags or filename) for song-level deduplication.
    title: str | None = Field(default=None, max_length=512)
    artist: str | None = Field(default=None, max_length=512)
    duration_s: float | None = Field(default=None, gt=0)


def _file_spec(item: UploadFileInput) -> FileSpec:
    values = item.model_dump()
    if not upload_identity.on():
        values.pop("song_id")
        values.pop("audio_id")
    return FileSpec(**values)


class PlanUploadsRequest(BaseModel):
    files: list[UploadFileInput] = Field(max_length=500)
    # The business venue these files are for, when uploaded from a venue page (ADR-0448).
    venue_id: str | None = Field(default=None, max_length=36)


def _own_venue(conn, workspace_id: str, venue_id: str | None) -> str | None:
    """The venue when it is one of this workspace's, else None (never another tenant's)."""
    if not venue_id:
        return None
    from selecta.business.schema import venues

    return conn.execute(select(venues.c.id).where(
        venues.c.workspace_id == workspace_id, venues.c.id == venue_id)).scalar()


class PartsRequest(BaseModel):
    part_numbers: list[int] = Field(min_length=1, max_length=100)


class ChecksRequest(BaseModel):
    """The uploads a page is waiting on a worker's check for (`storage.upload_check_worker`)."""

    ids: list[str] = Field(min_length=1, max_length=upload_checks.MOST_AT_ONCE)


# The most unfinished uploads one `POST /api/uploads/clear` lets go: each still ends its staged
# upload in object storage, one after another, so a request stays a few seconds at most.
CLEAR_AT_ONCE = 50


class ClearRequest(BaseModel):
    """Unfinished uploads to let go together (`storage.clear_uploads_together`)."""

    ids: list[str] = Field(min_length=1, max_length=CLEAR_AT_ONCE)


class _QuotaAdapter(QuotaPort):
    def reserve(self, conn: Connection, workspace_id: str, size: int, session_id: str) -> str:
        try:
            return quota.reserve(conn, workspace_id, size, session_id).id
        except quota.QuotaExceeded as error:
            raise UploadQuotaExceeded(
                workspace_id, size, error.usage.available_bytes, str(error)
            ) from error

    def reserve_many(
        self, conn: Connection, workspace_id: str, wanted: Sequence[tuple[str, int]]
    ) -> list[str | UploadQuotaExceeded]:
        return [
            UploadQuotaExceeded(workspace_id, size, found.usage.available_bytes, str(found))
            if isinstance(found, quota.QuotaExceeded) else found.id
            for found, (_session_id, size) in zip(
                quota.reserve_many(conn, workspace_id, wanted), wanted, strict=True)
        ]

    def commit(self, conn: Connection, reservation_id: str) -> None:
        quota.commit(conn, reservation_id)

    def renew(self, conn: Connection, reservation_id: str, until: float) -> None:
        quota.renew(conn, reservation_id, until)

    def revive(self, conn: Connection, reservation_id: str) -> None:
        try:
            quota.revive(conn, reservation_id)
        except quota.QuotaExceeded as error:
            raise UploadQuotaExceeded(
                error.usage.workspace_id, error.requested, error.usage.available_bytes,
                str(error),
            ) from error

    def release(self, conn: Connection, reservation_id: str) -> None:
        quota.release(conn, reservation_id)


class _LimitsAdapter(PlanLimitsPort):
    def limits(self, conn: Connection, workspace_id: str) -> PlanLimits:
        entitlement = stripe_sync.effective_entitlement(conn, workspace_id)
        plan = plans.plan_for(entitlement.plan_id, entitlement.plan_version)
        return PlanLimits(plan.max_upload_bytes, float(plan.max_upload_seconds))


class _DuplicateAdapter(DuplicatePort):
    def find_by_sha256(self, conn: Connection, workspace_id: str, sha256: str) -> str | None:
        found = conn.execute(
            select(assets.c.id)
            .where(assets.c.workspace_id == workspace_id)
            .where(assets.c.sha256 == sha256)
            .where(assets.c.deleted_at.is_(None))
            .limit(1)
        ).scalar_one_or_none()
        if found is None and upload_identity.on():
            # the same song already uploaded under another of its file hashes
            found = upload_identity.cloud_copy_of_hash(conn, workspace_id, sha256)
        return found

    def find_by_sha256s(
        self, conn: Connection, workspace_id: str, sha256s: Sequence[str]
    ) -> dict[str, str]:
        wanted = sorted(set(sha256s))
        found: dict[str, str] = {}
        for start in range(0, len(wanted), upload_identity.HASHES_AT_ONCE):
            for sha, asset_id in conn.execute(
                select(assets.c.sha256, assets.c.id)
                .where(assets.c.workspace_id == workspace_id)
                .where(assets.c.sha256.in_(wanted[start : start + upload_identity.HASHES_AT_ONCE]))
                .where(assets.c.deleted_at.is_(None))
                .order_by(assets.c.created_at, assets.c.id)
            ):
                found.setdefault(sha, asset_id)
        missing = [sha for sha in wanted if sha not in found]
        if missing and upload_identity.on():
            found.update(upload_identity.cloud_copies_of_hashes(conn, workspace_id, missing))
        return found

    def find_by_songs(
        self,
        conn: Connection,
        workspace_id: str,
        candidates: Sequence[tuple[int, str, str, float | None, str | None]],
        *,
        venue_id: str | None = None,
    ) -> dict[int, str]:
        from selecta.local_media import versions

        return versions.find_cloud_song_duplicates(
            conn, workspace_id, candidates, venue_id=venue_id
        )


def uploads_for(client: ObjectClient) -> Uploads:
    """The upload protocol over `client`, with the Cloud's quota, plan limits and duplicate
    checks: what the routes use, and the worker gateway when it applies a check."""
    return Uploads(
        client,
        quota=_QuotaAdapter(),
        limits=_LimitsAdapter(),
        duplicates=_DuplicateAdapter(),
        buckets=_buckets(),
    )


def _session_json(session: UploadSession) -> dict[str, Any]:
    return {
        "id": session.id,
        "name": session.display_name,
        "size": session.declared_size,
        "content_type": session.content_type,
        "sha256": session.sha256,
        "part_size": session.part_size,
        "part_count": session.part_count,
        "status": session.status.value,
        "expires_at": session.expires_at,
        "duplicate_of": session.duplicate_of,
        "error": session.error,
        # only an upload that named its song (storage.upload_identity) says which
        **({"song_id": session.song_id} if session.song_id is not None else {}),
    }


def _planned_json(result: PlannedFile) -> dict[str, Any]:
    return {
        "index": result.index,
        "name": result.name,
        "refused": result.refused,
        "duplicate_of": result.duplicate_of,
        "same_as": result.same_as,
        "session": _session_json(result.session) if result.session else None,
        **({"same_song": True} if result.same_song else {}),
        **({"refusal_code": result.refusal_code} if result.refusal_code else {}),
    }


def _probe_audio(path: Path, known: tuple[int, str] | None = None) -> Probe:
    """Validate a staged upload in the sandbox (`storage.sandbox`): content sniffing, header
    caps, a full bounded decode, in a child process with hard limits. Raises `Rejected`.
    `known` is the size and SHA-256 the download measured as it wrote the file."""
    return probe_in_sandbox(path, known=known)


def _r2_client() -> R2Client:
    account_id = os.environ.get("SELECTA_R2_ACCOUNT_ID", "").strip()
    access_key = os.environ.get("SELECTA_R2_ACCESS_KEY_ID", "").strip()
    secret_key = os.environ.get("SELECTA_R2_SECRET_ACCESS_KEY", "").strip()
    if not all((account_id, access_key, secret_key)):
        raise HTTPException(status_code=503, detail={"code": "storage_not_configured"})
    from selecta.storage.sigv4 import Credentials

    jurisdiction = os.environ.get("SELECTA_R2_JURISDICTION", "eu").strip().lower()
    return R2Client(
        account_id,
        Credentials(access_key, secret_key),
        jurisdiction=None if jurisdiction == "default" else jurisdiction,
        http=_shared_http(),
    )


R2_TIMEOUT_S = 60.0
_http_lock = threading.Lock()
_http: httpx.Client | None = None


def _shared_http() -> httpx.Client:
    """The process's one HTTP client for R2. Every route that touches storage makes an
    `R2Client` per request (uploads, playback, proxying, hosted renders, artwork), and a client
    of its own each time meant a new TLS context: reading the certificate bundle again, 378 ms
    of processor time on Windows (2026-11-30), and a fresh handshake with R2 for its first
    call. Shared, the bundle is read once and connections are kept alive between requests.
    `httpx.Client` is safe across threads; the keys stay in each `R2Client`'s signer, so a
    change of keys in the environment still takes effect on the next request. An `R2Client`
    does not close a client it was given, so `close()` on one leaves this open."""
    global _http
    with _http_lock:
        if _http is None or _http.is_closed:
            _http = httpx.Client(timeout=R2_TIMEOUT_S, follow_redirects=False)
        return _http


DEPLOYED_ENVIRONMENTS = ("staging", "production")


def default_bucket(kind: str, environment: str | None = None) -> str:
    """The bucket OpenTofu creates for `kind` (`infra/cloudflare/main.tf`): `selecta-ENV-KIND` in
    a deployed environment (`SELECTA_ENV`), else the development stack's `sel-KIND`."""
    stage = (os.environ.get("SELECTA_ENV", "") if environment is None else environment)
    stage = stage.strip().lower()
    return f"selecta-{stage}-{kind}" if stage in DEPLOYED_ENVIRONMENTS else f"sel-{kind}"


def _bucket(kind: str) -> str:
    return (os.environ.get(f"SELECTA_R2_BUCKET_{kind.upper()}", "").strip()
            or default_bucket(kind))


def _buckets() -> Buckets:
    return Buckets(
        originals=_bucket("originals"),
        derived=_bucket("derived"),
        exports=_bucket("exports"),
        staging=_bucket("staging"),
    )


def r2_client() -> R2Client:
    """Create a configured R2 client for other Cloud storage route modules."""
    return _r2_client()


def buckets() -> Buckets:
    """Resolve the configured private R2 bucket names."""
    return _buckets()


def install_routes(
    app: FastAPI,
    *,
    engine: Engine,
    current_claims: Callable[..., Claims],
    principal_for: Callable[..., Any],
    object_client_factory: Callable[[], ObjectClient] = _r2_client,
    probe: Callable[[Path, tuple[int, str] | None], Probe] = _probe_audio,
) -> None:
    """Add Cloud upload endpoints. Every session lookup and write is scoped to the principal."""

    @contextmanager
    def service():
        client = object_client_factory()
        try:
            yield uploads_for(client), client
        finally:
            close = getattr(client, "close", None)
            if callable(close):
                close()

    def workspace(request: Request, claims: Claims):
        principal = principal_of(principal_for, engine, request, claims)
        return principal.workspace.id

    def uploader(request: Request, claims: Claims) -> str | None:
        """The uploading person, or None for a principal with no person (a service or test
        principal): the upload then records no uploader."""
        found = principal_of(principal_for, engine, request, claims)
        return getattr(getattr(found, "user", None), "id", None)

    def refuse_if_restricted(workspace_id: str) -> None:
        """Staff suspended this workspace's uploads (the repeat-infringer policy, §12.3)."""
        with transaction(engine, workspace_id) as conn:
            restricted = emergency_state.uploads_restricted(conn, workspace_id)
        if restricted:
            raise HTTPException(
                status_code=403,
                detail={"code": "uploads_restricted",
                        "message": "Uploads are suspended for this account."},
            )

    def map_error(error: Exception) -> HTTPException:
        if isinstance(error, SessionNotFound):
            return HTTPException(status_code=404, detail=dict(UPLOAD_NOT_FOUND))
        if isinstance(error, quota.ReservationClosed):
            # never the reservation's id: the page starts the song's upload afresh
            return HTTPException(status_code=409, detail={
                "code": "upload_expired",
                "message": "This upload ran out of time before it could be kept.",
            })
        if isinstance(error, (InvalidState, ValueError)):
            return HTTPException(
                status_code=400, detail={"code": "invalid_upload", "message": str(error)}
            )
        if isinstance(error, R2Error):
            return storage_failure(engine, error)
        return HTTPException(status_code=500, detail={"code": "upload_failed"})

    @app.post("/api/uploads/plan", status_code=201)
    def plan_uploads(
        body: PlanUploadsRequest,
        request: Request,
        claims: Claims = Depends(current_claims),
    ):
        workspace_id = workspace(request, claims)
        refuse_if_restricted(workspace_id)
        try:
            with transaction(engine, workspace_id) as conn:
                upload_rights.require_batch(conn, workspace_id,
                                            request.headers.get(upload_rights.HEADER),
                                            len(body.files))
                # cloud.move_to_cloud: a personal workspace agrees once first
                rights_needed = personal_rights.needed(conn, workspace_id)
        except upload_rights.AttestationRequired as error:
            raise HTTPException(status_code=403, detail={
                "code": error.code, "message": str(error),
                "statement": terms.UPLOAD_STATEMENT,
                "statement_version": terms.CURRENT_UPLOAD_STATEMENT_VERSION,
            }) from error
        if rights_needed:
            raise personal_rights.refusal()
        # Read before the plan's transaction: on SQLite a second one would wait on the first.
        uploaded_by = uploader(request, claims)
        try:
            with service() as (uploads, _client):
                with transaction(engine, workspace_id) as conn:
                    venue_id = _own_venue(conn, workspace_id, body.venue_id)
                    results = uploads.plan_batch(
                        conn,
                        workspace_id,
                        [_file_spec(item) for item in body.files],
                        uploaded_by=uploaded_by,
                        venue_id=venue_id,
                    )
        except BatchTooLarge as error:
            raise HTTPException(status_code=422, detail={"code": "batch_too_large"}) from error
        except UploadQuotaExceeded as error:
            raise HTTPException(
                status_code=413,
                detail={"code": "storage_quota_exceeded", "message": str(error)},
            ) from error
        except (R2Error, ValueError) as error:
            raise map_error(error) from error
        return {"uploads": [_planned_json(item) for item in results]}

    upload_preview.install(app, engine=engine, current_claims=current_claims,
                           workspace=workspace, refuse_if_restricted=refuse_if_restricted,
                           limits=_LimitsAdapter())
    # before GET /api/uploads/{session_id}, so `rights` is never read as an upload's id
    personal_rights.install(app, engine=engine, current_claims=current_claims,
                            principal_for=principal_for)

    @app.get("/api/uploads")
    def list_uploads(
        request: Request,
        claims: Claims = Depends(current_claims),
    ):
        workspace_id = workspace(request, claims)
        with transaction(engine, workspace_id) as conn:
            rows = conn.execute(
                select(upload_sessions)
                .where(upload_sessions.c.workspace_id == workspace_id)
                .order_by(upload_sessions.c.created_at.desc())
                .limit(500)
            ).mappings()
            sessions = [UploadSession.from_row(row) for row in rows]
        return {"uploads": [_session_json(item) for item in sessions]}

    @app.get("/api/uploads/{session_id}")
    def get_upload(
        session_id: str,
        request: Request,
        claims: Claims = Depends(current_claims),
    ):
        require_id(session_id, UPLOAD_NOT_FOUND)
        workspace_id = workspace(request, claims)
        try:
            with service() as (uploads, _client):
                with transaction(engine, workspace_id) as conn:
                    session = uploads.get(conn, session_id, workspace_id=workspace_id)
                    if session.status.value == "planned":
                        session = uploads.start(conn, session_id, workspace_id=workspace_id)
                parts = uploads.uploaded_parts(session)
        except (SessionNotFound, InvalidState, R2Error, ValueError) as error:
            raise map_error(error) from error
        return {
            "upload": _session_json(session),
            "uploaded_parts": [
                {"number": part.number, "etag": part.etag, "size": part.size} for part in parts
            ],
        }

    @app.post("/api/uploads/{session_id}/parts")
    def presign_parts(
        session_id: str,
        body: PartsRequest,
        request: Request,
        claims: Claims = Depends(current_claims),
    ):
        require_id(session_id, UPLOAD_NOT_FOUND)
        workspace_id = workspace(request, claims)
        refuse_if_restricted(workspace_id)
        try:
            with service() as (uploads, _client):
                with transaction(engine, workspace_id) as conn:
                    session = uploads.get(conn, session_id, workspace_id=workspace_id)
                    if session.status.value == "planned":
                        session = uploads.start(conn, session_id, workspace_id=workspace_id)
                    # still being sent: the session and its storage hold live on
                    session = uploads.keep_alive(conn, session)
                urls = uploads.presign_parts(session, body.part_numbers)
        except (SessionNotFound, InvalidState, R2Error, ValueError) as error:
            raise map_error(error) from error
        if urls:
            # These are authorizations for browser PUTs, not proof that R2 received a part.
            with transaction(engine, workspace_id) as conn:
                observability.observe(
                    conn, workspace_id, ledger.Kind.OBJECT_WRITE_AUTH_OPS, len(urls),
                    source="presigned_multipart_put_issued", ref=session_id,
                )
        return {"part_urls": {str(number): url for number, url in urls.items()}}

    @app.post("/api/uploads/{session_id}/complete")
    def complete_upload(
        session_id: str,
        request: Request,
        claims: Claims = Depends(current_claims),
    ):
        require_id(session_id, UPLOAD_NOT_FOUND)
        workspace_id = workspace(request, claims)
        try:
            with service() as (uploads, client):
                with transaction(engine, workspace_id) as conn:
                    outcome = uploads.complete(conn, session_id, workspace_id=workspace_id)
                    if outcome.status.value not in ("completed", "checking"):
                        return _outcome_json(outcome)
                    session = outcome.session
                if upload_checks.on():
                    # storage.upload_check_worker: a worker checks it; the answer says checking
                    handed = upload_checks.hand_over(engine, jobs(), uploads, workspace_id,
                                                     session, _analyse_upload)
                    if handed is not None:
                        return _outcome_json(handed,
                                             rejection_code=upload_checks.rejection_code(handed))
                with tempfile.TemporaryDirectory(prefix="selecta-upload-") as temporary:
                    staged_path = Path(temporary) / "source.audio"
                    downloaded = client.get_object(
                        uploads.buckets.staging, session.staging_key, staged_path
                    )
                    with transaction(engine, workspace_id) as conn:
                        observability.observe(
                            conn, workspace_id, ledger.Kind.OBJECT_READ_OPS, 1,
                            source="server_staging_get_completed", ref=session_id,
                        )
                        observability.observe(
                            conn, workspace_id, ledger.Kind.OBJECT_READ_BYTES,
                            int(downloaded.size), source="server_staging_get_completed",
                            ref=session_id,
                        )
                    try:
                        # the download hashed the file as it wrote it: not read again to hash
                        verdict = upload_checks.Verdict(probe=probe(
                            staged_path, (int(downloaded.size), downloaded.sha256)))
                    except Busy as busy:
                        # No verdict on the file: it stays completed and unchecked, and the
                        # same call later checks it (`storage.upload_check_queue`).
                        raise HTTPException(
                            status_code=429,
                            detail={"code": busy.code, "message": str(busy),
                                    "retry_after_s": busy.retry_after_s},
                            headers={"Retry-After": str(busy.retry_after_s)},
                        ) from busy
                    except Exception as error:  # noqa: BLE001 - a generic refusal, not a 500
                        # A sandbox refusal carries its own code and words; anything else
                        # the probe raised is a generic refusal, never a 500.
                        verdict = upload_checks.verdict_of_error(error)
                        with transaction(engine, workspace_id) as conn:
                            outcome = upload_checks.settle(conn, uploads, workspace_id,
                                                           session_id, verdict)
                        return _outcome_json(outcome, rejection_code=verdict.code)
                    verdict = upload_checks.Verdict(
                        probe=verdict.probe, audio_id=upload_identity.audio_id_of(staged_path))
                    with transaction(engine, workspace_id) as conn:
                        outcome = upload_checks.settle(conn, uploads, workspace_id, session_id,
                                                       verdict)
        except (SessionNotFound, InvalidState, R2Error, ValueError) as error:
            raise map_error(error) from error
        if outcome.asset_id:
            _analyse_upload(workspace_id, outcome.asset_id)
        if outcome.error == upload_identity.MISMATCH_WORDS:
            return _outcome_json(outcome, rejection_code=upload_identity.MISMATCH)
        # a refusal's own code (no room, from a lapsed hold that could not be taken again)
        return _outcome_json(outcome, rejection_code=upload_checks.rejection_code(outcome))

    def jobs():
        """The process's one job store for the work uploads start (analysis, worker checks)."""
        if not job_store:
            from selecta.admin.state import DbWorkControls
            from selecta.business.weight import business_policy
            from selecta.work.cloud_ports import CloudJobEntitlements
            from selecta.work.store import JobStore

            job_store.append(JobStore(
                engine, business_policy(), entitlements=CloudJobEntitlements(engine),
                controls=DbWorkControls()))
        return job_store[0]

    def _analyse_upload(workspace_id: str, asset_id: str) -> None:
        """Hosted processing starts at upload (`selecta.hosted_render`, cloud.hosted_render)."""
        upload_checks.analyse_accepted(engine, jobs(), workspace_id, asset_id)

    job_store: list = []

    @app.post("/api/uploads/checks")
    def upload_checks_status(
        body: ChecksRequest,
        request: Request,
        claims: Claims = Depends(current_claims),
    ):
        """Where uploads a worker is checking stand, many at once, so a page waiting on checks
        asks once for all of them (`storage.upload_check_worker`)."""
        if not upload_checks.on():
            raise HTTPException(status_code=404, detail={"code": "not_found"})
        workspace_id = workspace(request, claims)
        ids = [item for item in body.ids if len(item) <= 64]
        try:
            with service() as (uploads, _client):
                found = upload_checks.statuses(engine, uploads, workspace_id, ids,
                                               _analyse_upload)
        except (R2Error, ValueError) as error:
            raise map_error(error) from error
        return {"uploads": found}

    @app.delete("/api/uploads/{session_id}")
    def cancel_upload(
        session_id: str,
        request: Request,
        claims: Claims = Depends(current_claims),
    ):
        require_id(session_id, UPLOAD_NOT_FOUND)
        workspace_id = workspace(request, claims)
        try:
            with service() as (uploads, _client):
                with transaction(engine, workspace_id) as conn:
                    outcome = uploads.cancel(conn, session_id, workspace_id=workspace_id)
        except (SessionNotFound, InvalidState, R2Error, ValueError) as error:
            raise map_error(error) from error
        return _outcome_json(outcome)

    @app.post("/api/uploads/clear")
    def clear_uploads(
        body: ClearRequest,
        request: Request,
        claims: Claims = Depends(current_claims),
    ):
        """Let several unfinished uploads go in one request, each exactly as
        `DELETE /api/uploads/{session_id}` would (Upload music's Clear them,
        `storage.clear_uploads_together`). Each ends in its own transaction, so one already
        accepted, already gone or another account's leaves the rest cleared. The answer names
        only the ones let go, so another account's id reads exactly as a missing one."""
        workspace_id = workspace(request, claims)
        cleared: list[str] = []
        try:
            with service() as (uploads, _client):
                for session_id in dict.fromkeys(item for item in body.ids if is_id(item)):
                    try:
                        with transaction(engine, workspace_id) as conn:
                            uploads.cancel(conn, session_id, workspace_id=workspace_id)
                    except (SessionNotFound, InvalidState):
                        continue
                    cleared.append(session_id)
        except (R2Error, ValueError) as error:
            raise map_error(error) from error
        return {"cleared": cleared}


def _outcome_json(outcome: Outcome, *, rejection_code: str | None = None) -> dict[str, Any]:
    answer = {
        "upload": _session_json(outcome.session),
        "asset_id": outcome.asset_id,
        "status": outcome.status.value,
        "error": outcome.error,
    }
    if rejection_code is not None and outcome.status.value == "rejected":
        answer["rejection_code"] = rejection_code
    return answer


__all__ = ["install_routes"]
