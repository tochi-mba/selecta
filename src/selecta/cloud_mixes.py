"""SelectaDJ Cloud mixes: planned mixes made from Cloud Library songs (ADR-0418, AV-0418-03).

A Cloud mix is a chain of immutable revisions in the shared contract (`selecta.mix_contract`).
Each revision is stored as one protected, content-addressed row in the existing `artifacts`
table (`kind="mix_revision"`, `input_hash` = the revision id, with the contract under
`provenance.settings`), so no schema migration is needed, eviction never removes one
(`protected`), and the same contents
can never be written twice under different ids. An edit adds a revision; it never rewrites one.

Songs are the workspace's own live Cloud assets, checked in the same transaction. A seam is
planned from tempo and key only where a `song_facts` artifact for that file exists (keyed by the
file's SHA-256); otherwise it is an honest plain crossfade (`basis="unanalysed"`), and the player
or the hosted server works out each transition itself. Nothing here renders audio or touches
original bytes.

`CAPABILITIES` is the local versus Cloud map (AV-0418-01): what each side does, with the source
that does it; `capability_map` gives each row as the asking account has it, from its flags. A
Cloud row is `available`, `partial` (the note says which part), `desktop_only` or
`needs_sign_in`, the last two product decisions, never a promise of later work.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection, Engine

from selecta.mix_contract import (
    MAX_SONGS,
    ContractError,
    MixContract,
    SongFacts,
    SongRef,
    from_json,
    new_contract,
)
from selecta.persistence import db_now, new_id, transaction
from selecta.storage.schema import assets, upload_sessions
from selecta.work import provenance
from selecta.work.schema import artifacts

KIND = "mix_revision"
FACTS_KIND = "song_facts"
PRODUCER = "cloud.mix_create"


class CloudMixError(Exception):
    def __init__(self, code: str, message: str, status: int = 400, **extra: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.extra = extra


@dataclass(frozen=True)
class Capability:
    id: str
    label: str
    local: str  # one of `STATES`
    cloud: str
    local_source: str
    cloud_source: str | None
    note: str


STATES = ("available", "partial", "desktop_only", "needs_sign_in")
"""What a side does: all of it, some of it (the note says which), the Desktop app's alone by
design, or not without an account, by design. Nothing here is a promise of later work."""


CAPABILITIES: tuple[Capability, ...] = (
    Capability(
        "plan_mix", "Make a mix from your songs", "available", "available",
        "src/selecta/planner/reel.py", "src/selecta/cloud_mixes.py",
        "Cloud mixes keep the order you choose; with uploaded songs SelectaDJ can also choose it.",
    ),
    Capability(
        "shared_contract", "One mix contract", "available", "available",
        "src/selecta/mix_contract.py", "src/selecta/mix_contract.py",
        "Both sides describe a mix revision with the same frozen contract.",
    ),
    Capability(
        "revisions", "Edit without losing the earlier version", "available", "available",
        "src/selecta/mix.py", "src/selecta/cloud_mixes.py",
        "Local keeps drafts and Undo; the Cloud keeps every revision and can restore one.",
    ),
    Capability(
        "tempo_key_seams", "Seams planned from tempo and key", "available", "partial",
        "src/selecta/planner/choose.py", "src/selecta/mix_contract.py",
        "A saved Cloud mix plans from tempo and key where a song's measurements are known, and "
        "a plain crossfade otherwise; each transition is then worked out as the mix plays.",
    ),
    Capability(
        "rendered_seams", "Rendered, beat-matched transitions", "available", "partial",
        "src/selecta/seam_worker.py", "src/selecta/hosted_render.py",
        "With uploaded songs, SelectaDJ's servers render each transition, without stem moves. "
        "With music on your devices, transitions are worked out in your browser as it plays.",
    ),
    Capability(
        "seam_tools", "Editor, Seam Inspector and Studio lanes", "available", "desktop_only",
        "src/selecta/studio.py", None,
        "The Seam Inspector and Studio lanes are part of the Desktop app.",
    ),
    Capability(
        "mix_export", "Export a finished mix", "available", "partial",
        "src/selecta/export_validation.py", "src/selecta/hosted_render.py",
        "Your browser can export a mix it plays. With uploaded songs, SelectaDJ's servers export "
        "the mix exactly as it plays, as one lossless file.",
    ),
    Capability(
        "no_account", "Works with no account", "available", "needs_sign_in",
        "src/selecta/api.py", None,
        "SelectaDJ Cloud keeps your music and mixes with your account, so it needs you signed "
        "in. The Desktop app needs no account and never uploads.",
    ),
)


def _flag(flag_id: str) -> bool:
    from selecta import flags

    return flags.on(flag_id)


def _as_it_is(cap: Capability) -> Capability:
    """A row as this account has it now: from its flags (the Cloud app binds each request's
    answers), so a row never claims what the account can't do or hides what it can."""
    from dataclasses import replace

    hosted = _flag("cloud.hosted_render") and _flag("cloud.hosted_media")
    if cap.id == "rendered_seams":
        if not hosted:
            return replace(cap, cloud="partial", note=(
                "Transitions are worked out in your browser as the mix plays; uploading your "
                "songs lets SelectaDJ's servers render them ahead."))
        how = ("chosen and checked by the same planner as the Desktop app"
               if _flag("cloud.hosted_brain") else "placed the Desktop app's way")
        return replace(cap, note=(
            f"With uploaded songs, SelectaDJ's servers render each transition, {how}, without "
            "stem moves. With music on your devices, they are worked out in your browser."))
    if cap.id == "seam_tools" and _flag("cloud.account_mixes") and _flag("cloud.brain"):
        return replace(cap, cloud="partial", cloud_source="src/selecta/cloud_brain/mixes_routes.py",
                       note="Choose each transition's move in your mix; the Seam Inspector and "
                       "Studio lanes are part of the Desktop app.")
    if cap.id == "mix_export" and not hosted:
        return replace(cap, note="Your browser can export a mix it plays; uploading your songs "
                       "lets SelectaDJ's servers export it as one lossless file.")
    return cap


def capability_map() -> list[dict[str, Any]]:
    """The local versus Cloud map for this account, each row computed from its flags."""
    return [
        {
            "id": cap.id,
            "label": cap.label,
            "local": cap.local,
            "cloud": cap.cloud,
            "note": cap.note,
        }
        for cap in map(_as_it_is, CAPABILITIES)
    ]


def _live_songs(
    conn: Connection, workspace_id: str, asset_ids: Sequence[str]
) -> dict[str, SongRef]:
    wanted = sorted(set(asset_ids))
    if not wanted:
        return {}
    rows = conn.execute(
        sa.select(
            assets.c.id,
            assets.c.sha256,
            assets.c.duration_s,
            upload_sessions.c.display_name,
        )
        .select_from(
            assets.outerjoin(
                upload_sessions,
                sa.and_(
                    upload_sessions.c.id == assets.c.id,
                    upload_sessions.c.workspace_id == assets.c.workspace_id,
                ),
            )
        )
        .where(
            assets.c.workspace_id == workspace_id,
            assets.c.deleted_at.is_(None),
            assets.c.id.in_(wanted),
        )
    ).mappings().all()
    hashes = [row["sha256"] for row in rows if row["sha256"]]
    facts = _facts(conn, workspace_id, hashes)
    return {
        row["id"]: SongRef(
            source="cloud",
            id=row["id"],
            title=row["display_name"] or "Untitled",
            duration=row["duration_s"],
            sha256=row["sha256"],
            facts=facts.get(row["sha256"] or "", SongFacts()),
        )
        for row in rows
    }


def _facts(conn: Connection, workspace_id: str, hashes: Sequence[str]) -> dict[str, SongFacts]:
    wanted = sorted({h for h in hashes if h})
    if not wanted:
        return {}
    found: dict[str, SongFacts] = {}
    # Primary source: engine_store.analysis joined with local_songs (worker & device facts).
    try:
        from selecta.engine_store.schema import analysis
        from selecta.local_media.schema import local_songs

        with conn.begin_nested():
            rows = conn.execute(
                sa.select(
                    local_songs.c.content_sha256,
                    analysis.c.bpm,
                    analysis.c.camelot,
                    analysis.c.energy,
                )
                .select_from(
                    local_songs.join(
                        analysis,
                        sa.and_(
                            analysis.c.song_id == local_songs.c.id,
                            analysis.c.workspace_id == local_songs.c.workspace_id,
                        ),
                    )
                )
                .where(
                    local_songs.c.workspace_id == workspace_id,
                    local_songs.c.deleted_at.is_(None),
                    local_songs.c.content_sha256.in_(wanted),
                )
            ).all()
        for sha, bpm, camelot, energy in rows:
            if sha and (bpm is not None or camelot is not None or energy is not None):
                found[str(sha)] = SongFacts(
                    bpm=float(bpm) if isinstance(bpm, (int, float)) else None,
                    camelot=str(camelot) if isinstance(camelot, str) and camelot else None,
                    energy=float(energy) if isinstance(energy, (int, float)) else None,
                )
    except sa.exc.SQLAlchemyError:
        pass
    # Secondary source: succeeded analyse.song job results before engine_store backfill runs.
    missing = [sha for sha in wanted if sha not in found]
    if missing:
        try:
            from selecta.hosted_render import analysis_hash
            from selecta.work.schema import jobs

            by_input = {analysis_hash(sha): sha for sha in missing}
            with conn.begin_nested():
                job_rows = conn.execute(
                    sa.select(jobs.c.result).where(
                        jobs.c.workspace_id == workspace_id,
                        jobs.c.type == "analyse.song",
                        jobs.c.state == "succeeded",
                    )
                ).scalars()
            for result in job_rows:
                if not isinstance(result, dict):
                    continue
                sha = by_input.get(str(result.get("input_hash") or ""))
                if not sha or sha in found:
                    continue
                bpm = result.get("bpm")
                camelot = result.get("camelot")
                energy = result.get("energy")
                if any(v is not None for v in (bpm, camelot, energy)):
                    found[sha] = SongFacts(
                        bpm=float(bpm) if isinstance(bpm, (int, float)) else None,
                        camelot=str(camelot) if isinstance(camelot, str) and camelot else None,
                        energy=float(energy) if isinstance(energy, (int, float)) else None,
                    )
        except sa.exc.SQLAlchemyError:
            pass
    # Legacy/test compatibility: explicit `song_facts` artifacts still override if present.
    rows = conn.execute(
        sa.select(artifacts.c.input_hash, artifacts.c.provenance).where(
            artifacts.c.workspace_id == workspace_id,
            artifacts.c.kind == FACTS_KIND,
            artifacts.c.input_hash.in_(wanted),
        )
    ).all()
    for input_hash, record in rows:
        values = (record or {}).get("facts") or {}
        bpm = values.get("bpm")
        energy = values.get("energy")
        found[input_hash] = SongFacts(
            bpm=float(bpm) if isinstance(bpm, (int, float)) else None,
            camelot=values.get("camelot") if isinstance(values.get("camelot"), str) else None,
            energy=float(energy) if isinstance(energy, (int, float)) else None,
        )
    return found


def _songs(conn: Connection, workspace_id: str, asset_ids: Sequence[str]) -> list[SongRef]:
    if not isinstance(asset_ids, (list, tuple)) or not all(
        isinstance(item, str) and item for item in asset_ids
    ):
        raise CloudMixError("invalid_songs", "Choose songs from your Cloud Library.")
    if len(asset_ids) < 2:
        raise CloudMixError("too_few_songs", "A mix needs at least two songs.")
    if len(asset_ids) > MAX_SONGS:
        raise CloudMixError("too_many_songs", f"A mix holds at most {MAX_SONGS} songs.")
    live = _live_songs(conn, workspace_id, asset_ids)
    missing = [asset_id for asset_id in asset_ids if asset_id not in live]
    if missing:
        raise CloudMixError(
            "song_not_found",
            "Some songs are not in your Cloud Library.",
            status=404,
            missing=sorted(set(missing)),
        )
    return [live[asset_id] for asset_id in asset_ids]


def revision_provenance(contract: MixContract, user_id: str) -> dict[str, Any]:
    """A virtual mix artifact's source hashes, parent, producer and immutable contents.

    Song hashes retain their order (and repeats). The parent is a distinct input on edits;
    the creator is audit metadata, not a revision input, so different editors cannot
    silently change a content-addressed revision's identity.
    """
    return provenance.build(
        inputs={
            "songs": [song.sha256 for song in contract.songs],
            **({"parent": contract.parent} if contract.parent is not None else {}),
        },
        versions={"mix_contract": contract.version, "producer": PRODUCER},
        settings={"by": user_id, "contract": contract.to_json()},
    )


def _store(conn: Connection, workspace_id: str, contract: MixContract, user_id: str) -> None:
    made = revision_provenance(contract, user_id)
    provenance.check(KIND, made)
    now = db_now(conn)
    conn.execute(
        artifacts.insert().values(
            id=new_id(),
            workspace_id=workspace_id,
            kind=KIND,
            input_hash=contract.revision,
            keys=[],
            checksum=contract.revision,
            size_bytes=0,
            provenance=made,
            protected=True,
            created_at=now,
            last_used_at=now,
        )
    )


def _all_revisions(conn: Connection, workspace_id: str) -> list[tuple[MixContract, float]]:
    rows = conn.execute(
        sa.select(artifacts).where(
            artifacts.c.workspace_id == workspace_id, artifacts.c.kind == KIND
        )
    ).all()
    found = []
    for row in rows:
        try:
            provenance.check_output(row)
            contract = from_json(row.provenance["settings"]["contract"])
            found.append((contract, float(row.created_at)))
        except (provenance.ProvenanceInvalid, ContractError, KeyError, TypeError, ValueError):
            continue  # damaged or incorrectly attributed rows are never served as mixes
    return found


def revisions(conn: Connection, workspace_id: str, mix_id: str) -> list[MixContract]:
    chain = [c for c, _at in _all_revisions(conn, workspace_id) if c.mix_id == mix_id]
    return sorted(chain, key=lambda contract: (contract.number, contract.revision))


def _with_availability(conn: Connection, workspace_id: str, contract: MixContract) -> dict:
    live = _live_songs(conn, workspace_id, [song.id for song in contract.songs])
    body = contract.to_json()
    for song in body["songs"]:
        song["available"] = song["id"] in live
    return body


def create(
    engine: Engine, workspace_id: str, user_id: str, name: str, asset_ids: Sequence[str]
) -> dict[str, Any]:
    with transaction(engine, workspace_id) as conn:
        songs = _songs(conn, workspace_id, asset_ids)
        try:
            contract = new_contract(new_id(), name or "", "cloud", songs)
        except ContractError as error:
            raise CloudMixError("invalid_mix", str(error)) from error
        _store(conn, workspace_id, contract, user_id)
        return _with_availability(conn, workspace_id, contract)


def edit(
    engine: Engine,
    workspace_id: str,
    user_id: str,
    mix_id: str,
    *,
    base_revision: str,
    asset_ids: Sequence[str] | None = None,
    name: str | None = None,
    restore: str | None = None,
) -> dict[str, Any]:
    """A new revision made from the latest one. `base_revision` must be the latest, so an edit
    made from an older view is refused (`stale_revision`) instead of silently overwriting."""
    with transaction(engine, workspace_id) as conn:
        if conn.dialect.name == "postgresql":
            conn.execute(
                sa.select(artifacts.c.id)
                .where(artifacts.c.workspace_id == workspace_id, artifacts.c.kind == KIND)
                .with_for_update()
            ).all()
        chain = revisions(conn, workspace_id, mix_id)
        if not chain:
            raise CloudMixError("mix_not_found", "That mix is not in this account.", 404)
        latest = chain[-1]
        if base_revision != latest.revision:
            raise CloudMixError(
                "stale_revision",
                "This mix changed since you opened it. Reload it to see the newest version.",
                409,
                latest=latest.revision,
            )
        if restore is not None:
            earlier = next((c for c in chain if c.revision == restore), None)
            if earlier is None:
                raise CloudMixError("revision_not_found", "That version is not in this mix.", 404)
            ids = [song.id for song in earlier.songs]
            name = earlier.name if name is None else name
        else:
            ids = list(asset_ids) if asset_ids is not None else [s.id for s in latest.songs]
        songs = _songs(conn, workspace_id, ids)
        try:
            contract = latest.edited(songs=songs, name=None if name is None else name.strip())
        except ContractError as error:
            raise CloudMixError("invalid_mix", str(error)) from error
        try:
            with conn.begin_nested():
                _store(conn, workspace_id, contract, user_id)
        except sa.exc.IntegrityError as error:
            current = revisions(conn, workspace_id, mix_id)
            raise CloudMixError(
                "stale_revision",
                "This mix changed since you opened it. Reload it to see the newest version.",
                409,
                latest=current[-1].revision if current else latest.revision,
            ) from error
        return _with_availability(conn, workspace_id, contract)


def read(engine: Engine, workspace_id: str, mix_id: str) -> dict[str, Any]:
    with transaction(engine, workspace_id) as conn:
        chain = revisions(conn, workspace_id, mix_id)
        if not chain:
            raise CloudMixError("mix_not_found", "That mix is not in this account.", 404)
        return {
            "mix": _with_availability(conn, workspace_id, chain[-1]),
            "history": [
                {"revision": c.revision, "number": c.number, "name": c.name, "songs": len(c.songs)}
                for c in reversed(chain)
            ],
        }


def list_mixes(engine: Engine, workspace_id: str) -> list[dict[str, Any]]:
    with transaction(engine, workspace_id) as conn:
        latest: dict[str, tuple[MixContract, float]] = {}
        for contract, at in _all_revisions(conn, workspace_id):
            held = latest.get(contract.mix_id)
            if held is None or contract.number > held[0].number:
                latest[contract.mix_id] = (contract, at)
    ordered = sorted(latest.values(), key=lambda pair: (-pair[1], pair[0].mix_id))
    return [
        {
            "mix_id": contract.mix_id,
            "name": contract.name,
            "revision": contract.revision,
            "number": contract.number,
            "songs": len(contract.songs),
            "intelligent_seams": contract.intelligent_seams,
            "updated_at": at,
        }
        for contract, at in ordered
    ]


__all__ = [
    "CAPABILITIES",
    "FACTS_KIND",
    "KIND",
    "Capability",
    "CloudMixError",
    "capability_map",
    "create",
    "edit",
    "list_mixes",
    "read",
    "revision_provenance",
    "revisions",
]
