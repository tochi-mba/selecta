"""Lucy's conversation routes in browser-first Cloud (ADR-0476, flag `lucy.cloud_conversation`).

The same paths and answers as local Lucy (`web/src/lucy/client.ts`), under `/api/lucy-cloud`, so
the page is reused through a transport and no route is owned by two flags. Each is scoped to the
signed-in principal's workspace and, for conversations, to the person: another person's or
another workspace's conversation answers exactly like a made-up id (404 `not_found`). Reads need
`mixes.read`; saving a proposal into a mix needs `mixes.edit`.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from selecta.ai import gateway, usage_units
from selecta.authz.roles import WorkspaceAction
from selecta.identity.tokens import Claims
from selecta.lucy import (
    cloud_agent,
    cloud_cansee,
    cloud_proposals,
    cloud_settings,
    cloud_store,
)
from selecta.lucy.cloud_proposals import ProposalError
from selecta.lucy.cloud_store import NotFound
from selecta.lucy.page_context import PageContext, expected_of
from selecta.persistence import transaction
from selecta.usage import meters

BASE = "/api/lucy-cloud"
MAX_TEXT = 4000


class NewConversation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(default="", max_length=200)
    scope: dict[str, Any] | None = None


class ConversationChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(default=None, max_length=200)
    archived: bool | None = None


class TurnBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    client_id: str = Field(min_length=1, max_length=64)
    text: str = Field(min_length=1, max_length=MAX_TEXT)
    expected_revision: str | None = Field(default=None, max_length=64)
    selection: dict[str, Any] | None = Field(default=None, max_length=4)
    # the playback device this was typed on (ADR-0476 item 22); unknown ids are ignored
    device_id: str | None = Field(default=None, max_length=36)
    # what the page shows (ADR-0490 phase 4): the page's word, checked before it is used
    page_context: PageContext | None = None


class RetryBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    turn: str = Field(min_length=1, max_length=64)


class EditBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected: str = Field(min_length=1, max_length=64)
    op: dict[str, Any] = Field(max_length=4)


class CurrentBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: str = Field(min_length=1, max_length=64)
    expected: str | None = Field(default=None, max_length=64)


class ApproveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: str = Field(min_length=1, max_length=64)
    hash: str = Field(min_length=1, max_length=64)
    action: str = Field(pattern="^(draft|draft_and_play)$")


class RatingBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rating: str = Field(pattern="^(up|down)$")


class CommitBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=1, max_length=400)
    idempotency_key: str = Field(min_length=1, max_length=64)
    confirm_play: bool | None = None


def _missing() -> HTTPException:
    return HTTPException(status_code=404, detail={"code": "not_found",
                                                  "message": "That conversation isn't here."})


def _refused(error: ProposalError) -> HTTPException:
    return HTTPException(status_code=error.status,
                         detail={"code": error.code, "message": error.message})


def busy_words(device: str | None) -> str:
    if device:
        return (f"Lucy is answering a message from {device}. Send this again when she's done; "
                "your words are kept.")
    return ("Lucy is answering another message. Send this again when she's done; your words "
            "are kept.")


def suggestions(conn, workspace_id: str) -> list[str]:
    """Three first asks drawn from the person's own library: its two biggest artists and the
    current mix, so the empty conversation starts from music they have."""
    import sqlalchemy as sa

    from selecta.local_media import versions
    from selecta.local_media.schema import local_song_availability, local_songs
    from selecta.lucy.cloud_tools import _current_mix_id, music_artists

    # one line per song, never its extra copies (ADR-0469 amendment 2)
    rows = conn.execute(
        versions.listed_songs(workspace_id, local_songs.c.id, local_songs.c.title,
                              local_songs.c.artist, local_songs.c.album, local_songs.c.duration_s,
                              local_songs.c.never_play)
    ).all()
    held = dict(conn.execute(
        sa.select(local_song_availability.c.song_id, sa.func.count())
        .where(local_song_availability.c.workspace_id == workspace_id)
        .where(local_song_availability.c.present.is_(True))
        .group_by(local_song_availability.c.song_id)
    ).all())
    songs = [{"id": int(r.id), "title": r.title, "artist": r.artist, "album": r.album,
              "duration_s": r.duration_s, "never": bool(r.never_play)} for r in rows]
    # music only, most held first: an author or a podcast is never a suggested mix
    artists = [name for name, _count in music_artists(songs, held, limit=2)]
    asks = []
    if len(artists) >= 2:
        asks.append(f"An hour of {artists[0]} and {artists[1]}")
    elif artists:
        asks.append(f"A short mix of {artists[0]}")
    # the mix Lucy's tools read: the account's current one, else the newest saved one
    if _current_mix_id(conn, workspace_id):
        asks += ["What's in my current mix?", "Take the slowest songs out of my mix"]
    elif artists:
        asks.append("Make a 30 minute mix to dance to")
    return asks[:3]


def status_of(choices: dict[str, Any], tier_label: str,
              asks: list[str] | None = None,
              cansee: cloud_cansee.CanSee | None = None) -> dict[str, Any]:
    """The local status shape, with the plan's Lucy level in place of a provider and model.
    `data_classes` (what SelectaDJ's AI provider is sent, and what it is not) is worked out
    from the data itself (`cloud_cansee`); with no `cansee` given it is what the plain tools
    send, with devices and Rooms on."""
    cansee = cloud_cansee.for_account() if cansee is None else cansee
    return {
        "enabled": choices["enabled"],
        "phases": choices["phases"],
        "provider": {
            "kind": "anthropic", "label": tier_label, "model": None, "base_url": None,
            "remote": True, "consented": True, "key_set": True, "mode": "full", "reason": None,
            "capabilities": {"streaming": True, "tools": True, "json_schema": True,
                             "context_tokens": None, "cancellation": True},
        },
        "budgets": {"max_cycles": 0, "max_steps": 0, "max_seconds": 0, "max_output_tokens": 0,
                    "spend_cap_usd": None},
        "privacy": {**choices["privacy"], "data_classes": cansee.data_classes()},
        "event_schema": cloud_store.EVENT_SCHEMA,
        "api_version": 1,
        "suggestions": asks or [],
    }


def _check_at_startup(app: FastAPI, engine: Engine) -> None:
    """Once the app has started (staging and production, or SELECTA_LUCY_SELF_CHECK=1): say
    whether Lucy can reach her models, on a thread, so start-up never waits on Anthropic."""
    import threading
    from contextlib import asynccontextmanager

    from selecta.lucy import cloud_health

    started = app.router.lifespan_context

    @asynccontextmanager
    async def with_check(application):
        async with started(application) as state:
            if cloud_health.wanted():
                threading.Thread(target=cloud_health.boot_check, args=(engine,), daemon=True,
                                 name="lucy-self-check").start()
            yield state

    app.router.lifespan_context = with_check


def install_routes(
    app: FastAPI,
    *,
    engine: Engine,
    current_claims: Callable[..., Claims],
    principal_for: Callable[..., Any],
    runner: cloud_agent.Runner | None = None,
) -> None:
    runner = runner or cloud_agent.RUNNER
    _check_at_startup(app, engine)
    from selecta.lucy import cloud_jobs_routes  # hooks, card reruns, the staff trace (phase 5)

    cloud_jobs_routes.install(app, engine=engine, current_claims=current_claims,
                              principal_for=principal_for)
    from selecta.lucy import cloud_actions_routes  # the action cards (`lucy.actions`)

    cloud_actions_routes.install(app, engine=engine, current_claims=current_claims,
                                 principal_for=principal_for)

    def actions_of(conn, principal, conversation_id: str) -> list[dict[str, Any]]:
        """The conversation's action cards; none while `lucy.actions` is off for the account."""
        from selecta.lucy import cloud_actions, cloud_actions_store, cloud_weft

        if not cloud_weft.flag_on(conn, principal.workspace.id,
                                  getattr(app.state, "flag_rules", None), cloud_actions.FLAG):
            return []
        return cloud_actions_store.for_conversation(conn, principal.workspace.id,
                                                    conversation_id)

    def read_only_of(conn, principal) -> dict[str, str]:
        """The action kinds this member may not act on, with the words their cards show
        (`cloud_actions.read_only`); empty while `lucy.actions` is off for the account."""
        from selecta.lucy import cloud_actions, cloud_weft

        if not cloud_weft.flag_on(conn, principal.workspace.id,
                                  getattr(app.state, "flag_rules", None), cloud_actions.FLAG):
            return {}
        return cloud_actions.read_only(principal,
                                       cloud_settings.choices(conn, principal.user.id))

    def who(request: Request, claims: Claims, action=WorkspaceAction.MIXES_READ):
        principal = principal_for(engine, claims, request.headers.get("x-workspace-id"))
        if not principal.can(action):
            raise HTTPException(status_code=403, detail={"code": "not_allowed"})
        return principal

    def mine(conn, principal, conversation_id: str):
        try:
            return cloud_store.conversation_row(conn, principal.workspace.id, principal.user.id,
                                                conversation_id)
        except NotFound as error:
            raise _missing() from error

    def proposal_row(conn, principal, revision_id: str):
        try:
            row = cloud_proposals.row_by_id(conn, principal.workspace.id, revision_id)
        except ProposalError as error:
            raise _refused(error) from error
        mine(conn, principal, row.conversation_id)
        return row

    def tier_label(conn, principal) -> str:
        from selecta.billing import plans, stripe_sync

        entitlement = stripe_sync.effective_entitlement(conn, principal.workspace.id)
        return meters.lucy_tier(plans.plan_for(entitlement.plan_id, entitlement.plan_version))

    def can_see(conn, principal) -> cloud_cansee.CanSee:
        return cloud_cansee.account_view(conn, principal,
                                         getattr(app.state, "flag_rules", None))

    @app.get("/api/lucy-cloud/status")
    def status(request: Request, claims: Claims = Depends(current_claims)):  # noqa: B008
        principal = who(request, claims)
        with transaction(engine, principal.workspace.id) as conn:
            return status_of(cloud_settings.choices(conn, principal.user.id),
                             tier_label(conn, principal),
                             suggestions(conn, principal.workspace.id),
                             cansee=can_see(conn, principal))

    @app.put("/api/lucy-cloud/settings")
    def settings(
        body: cloud_settings.LucyChoices, request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        principal = who(request, claims)
        with transaction(engine, principal.workspace.id) as conn:
            try:
                choices = cloud_settings.save(conn, principal.user.id, body)
            except ValueError as error:
                raise HTTPException(status_code=400, detail={
                    "code": "invalid_lucy_choice", "message": str(error)}) from error
            return status_of(choices, tier_label(conn, principal),
                             cansee=can_see(conn, principal))

    @app.get("/api/lucy-cloud/conversations")
    def conversations(
        request: Request, q: str = "", archived: int = 0,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        principal = who(request, claims)
        with transaction(engine, principal.workspace.id) as conn:
            return {"conversations": cloud_store.list_conversations(
                conn, principal.workspace.id, principal.user.id, q[:200], bool(archived))}

    @app.post("/api/lucy-cloud/conversations")
    def create(
        body: NewConversation, request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        principal = who(request, claims)
        with transaction(engine, principal.workspace.id) as conn:
            return cloud_store.create_conversation(
                conn, principal.workspace.id, principal.user.id, body.title, body.scope)

    @app.get("/api/lucy-cloud/conversations/{conversation}")
    def conversation(
        conversation: str, request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        principal = who(request, claims)
        ws = principal.workspace.id
        with transaction(engine, ws) as conn:
            row = mine(conn, principal, conversation)
            cloud_store.settle_stale(conn, ws, row.id, runner.alive_turns())
            cursor = cloud_store.cursor_of(conn, ws, row.id)
            shown = cloud_store.snapshot_messages(conn, ws, row.id, cursor)
            return {
                "conversation": cloud_store.get_conversation(conn, ws, principal.user.id,
                                                             row.id),
                "messages": shown,
                "more": bool(shown) and cloud_store.has_older(conn, ws, row.id, shown[0]["seq"]),
                "proposal": cloud_proposals.snapshot(conn, ws, row.id),
                "run": cloud_store.last_run(conn, ws, row.id),
                "permissions": [], "cards": [],
                "actions": actions_of(conn, principal, row.id),
                "actions_read_only": read_only_of(conn, principal),
                "cursor": cursor,
                "event_schema": cloud_store.EVENT_SCHEMA,
            }

    @app.get("/api/lucy-cloud/conversations/{conversation}/messages")
    def older(
        conversation: str, request: Request, before: int = 0,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        """An earlier page of a long conversation, oldest first."""
        principal = who(request, claims)
        ws = principal.workspace.id
        with transaction(engine, ws) as conn:
            mine(conn, principal, conversation)
            page = cloud_store.snapshot_messages(conn, ws, conversation, before=max(0, before))
            more = bool(page) and cloud_store.has_older(conn, ws, conversation, page[0]["seq"])
            return {"messages": page, "more": more}

    @app.patch("/api/lucy-cloud/conversations/{conversation}")
    def update(
        conversation: str, body: ConversationChange, request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        principal = who(request, claims)
        with transaction(engine, principal.workspace.id) as conn:
            try:
                return cloud_store.update_conversation(
                    conn, principal.workspace.id, principal.user.id, conversation,
                    body.title, body.archived)
            except NotFound as error:
                raise _missing() from error

    @app.delete("/api/lucy-cloud/conversations/{conversation}")
    def delete(
        conversation: str, request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        principal = who(request, claims)
        runner.stop(conversation)
        with transaction(engine, principal.workspace.id) as conn:
            try:
                cloud_store.delete_conversation(conn, principal.workspace.id,
                                                principal.user.id, conversation)
            except NotFound as error:
                raise _missing() from error
        return {"deleted": True, "drafts_kept": True}

    def device_of(conn, principal, device_id: str | None) -> tuple[str | None, str | None]:
        if not device_id:
            return None, None
        from selecta.playback import store as playback_store

        device = playback_store.load_device(conn, principal.workspace.id, device_id)
        if device is None or device.signed_out_at is not None:
            return None, None
        return device.id, device.name

    def shown_revision(conn, ws: str, conversation_id: str, revision: str | None) -> str | None:
        """The proposal revision the page says is on screen, only when it is this
        conversation's own; any other id is dropped, never refused."""
        if not revision:
            return None
        try:
            row = cloud_proposals.row_by_id(conn, ws, revision)
        except ProposalError:
            return None
        return row.id if row.conversation_id == conversation_id else None

    def start_turn(principal, conversation_id: str, client_id: str, text: str,
                   device_id: str | None = None, *, page: PageContext | None = None,
                   selection: dict[str, Any] | None = None,
                   expected_revision: str | None = None) -> dict:
        ws = principal.workspace.id
        with transaction(engine, ws) as conn:
            mine(conn, principal, conversation_id)
            expected = shown_revision(conn, ws, conversation_id,
                                      expected_of(expected_revision, page))
            choices = cloud_settings.choices(conn, principal.user.id)
            if not choices["enabled"] or not choices["phases"]["chat"]:
                raise HTTPException(status_code=403, detail={
                    "code": "lucy_off", "message": "Lucy is turned off in your settings."})
            found = cloud_store.turn_by_client(conn, ws, conversation_id, client_id)
            if found is not None:
                return {"turn": {"id": found.id, "seq": found.seq, "status": found.status},
                        "new": False, "run": found.run_id}
            # a turn a restart left behind no longer holds the conversation (item 34)
            cloud_store.settle_stale(conn, ws, conversation_id, runner.alive_turns())
        try:
            with transaction(engine, ws) as conn:
                device, device_name = device_of(conn, principal, device_id)
                # Lucy's month is the workspace's, whoever sends (`usage_units.lucy_zone`)
                zone = usage_units.lucy_zone(conn, ws)
                # the person's own setting, read once above: it decides which operations the
                # plan tool holds, so admission pins the tool the turn is really given
                plan = cloud_agent.admit(
                    conn, ws, conversation_id, text, timezone=zone,
                    rules=getattr(app.state, "flag_rules", None),
                    proposals_on=bool(choices["phases"]["proposals"]), page=page,
                )
                turn = cloud_store.add_turn(conn, ws, conversation_id, client_id, text,
                                            device, device_name)
                cloud_store.set_turn(conn, ws, turn["id"], run_id=plan.run_id)
        except gateway.TurnRefused as refused:
            message = refused.message
            if refused.code == "busy":
                with transaction(engine, ws) as conn:
                    message = busy_words(cloud_store.busy_with(conn, ws))
            raise HTTPException(status_code=409, detail={
                "code": refused.code, "message": message}) from refused
        except IntegrityError as clash:
            # the same send arrived twice at once (the first made the turn), or another device
            # got a turn into this conversation first (one in flight per conversation)
            with transaction(engine, ws) as conn:
                found = cloud_store.turn_by_client(conn, ws, conversation_id, client_id)
                other = cloud_store.busy_with(conn, ws) if found is None else None
            if found is not None:
                return {"turn": {"id": found.id, "seq": found.seq, "status": found.status},
                        "new": False, "run": found.run_id}
            raise HTTPException(status_code=409, detail={
                "code": "busy", "message": busy_words(other)}) from clash
        runner.start(cloud_agent.Job(
            engine=engine, workspace_id=ws, user_id=principal.user.id,
            conversation_id=conversation_id, turn_id=turn["id"], text=text, plan=plan,
            device_id=device, page=page, selection=selection if expected else None,
            expected_revision=expected,
            timezone=zone, proposals_on=choices["phases"]["proposals"],
            rules=getattr(app.state, "flag_rules", None),
            provider_factory=getattr(app.state, "lucy_cloud_provider", None)
            or cloud_agent.default_provider,
        ))
        return {"turn": turn, "new": True, "run": plan.run_id}

    @app.post("/api/lucy-cloud/conversations/{conversation}/turns")
    def send(
        conversation: str, body: TurnBody, request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        principal = who(request, claims)
        return start_turn(principal, conversation, body.client_id, body.text.strip(),
                          body.device_id, page=body.page_context, selection=body.selection,
                          expected_revision=body.expected_revision)

    @app.post("/api/lucy-cloud/conversations/{conversation}/retry")
    def retry(
        conversation: str, body: RetryBody, request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        principal = who(request, claims)
        with transaction(engine, principal.workspace.id) as conn:
            mine(conn, principal, conversation)
            turn = cloud_store.turn_row(conn, principal.workspace.id, body.turn)
            if turn is None or turn.conversation_id != conversation:
                raise _missing()
            text = turn.text
        return start_turn(principal, conversation, f"retry:{body.turn}:{cloud_agent.new_id()}"[:64],
                          text)

    @app.post("/api/lucy-cloud/conversations/{conversation}/stop")
    def stop(
        conversation: str, request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        principal = who(request, claims)
        with transaction(engine, principal.workspace.id) as conn:
            mine(conn, principal, conversation)
            active = cloud_store.active_turn(conn, principal.workspace.id, conversation)
            if active is not None:
                cloud_store.set_turn(conn, principal.workspace.id, active.id, status="stopping")
        return {"stopped": runner.stop(conversation) or active is not None}

    @app.get("/api/lucy-cloud/conversations/{conversation}/events.json")
    def events(
        conversation: str, request: Request, after: int = 0,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        principal = who(request, claims)
        with transaction(engine, principal.workspace.id) as conn:
            mine(conn, principal, conversation)
            return cloud_store.events_after(conn, principal.workspace.id, conversation,
                                            max(0, after))

    @app.get("/api/lucy-cloud/revisions/{revision}")
    def revision(
        revision: str, request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        principal = who(request, claims)
        with transaction(engine, principal.workspace.id) as conn:
            row = proposal_row(conn, principal, revision)
            return cloud_proposals.revision_json(conn, principal.workspace.id, row)

    @app.get("/api/lucy-cloud/revisions/{revision}/diff")
    def diff(
        revision: str, request: Request, against: str = "",
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        principal = who(request, claims)
        with transaction(engine, principal.workspace.id) as conn:
            row = proposal_row(conn, principal, revision)
            other = proposal_row(conn, principal, against)
            before = [int(i) for i in other.song_ids]
            titles = {s["song_id"]: s["title"] for s in cloud_proposals.revision_json(
                conn, principal.workspace.id, other)["snapshot"]["songs"]}
            return cloud_proposals.diff_ids(before, [int(i) for i in row.song_ids], titles)

    @app.get("/api/lucy-cloud/revisions/{revision}/readiness")
    def readiness(
        revision: str, request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        principal = who(request, claims)
        with transaction(engine, principal.workspace.id) as conn:
            row = proposal_row(conn, principal, revision)
            return cloud_proposals.readiness(len(row.song_ids))

    @app.post("/api/lucy-cloud/revisions/{revision}/edit")
    def edit(
        revision: str, body: EditBody, request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        principal = who(request, claims)
        with transaction(engine, principal.workspace.id) as conn:
            row = proposal_row(conn, principal, revision)
            try:
                return cloud_proposals.edit(conn, principal.workspace.id, row, body.expected,
                                            body.op)
            except ProposalError as error:
                raise _refused(error) from error

    @app.post("/api/lucy-cloud/proposals/{proposal}/current")
    def make_current(
        proposal: str, body: CurrentBody, request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        principal = who(request, claims)
        with transaction(engine, principal.workspace.id) as conn:
            row = proposal_row(conn, principal, body.revision)
            if row.conversation_id != proposal:
                raise _missing()
            return cloud_proposals.make_current(conn, principal.workspace.id, row)

    @app.post("/api/lucy-cloud/approvals")
    def approve(
        body: ApproveBody, request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        principal = who(request, claims, WorkspaceAction.MIXES_EDIT)
        with transaction(engine, principal.workspace.id) as conn:
            if not cloud_settings.choices(conn, principal.user.id)["phases"]["commit"]:
                raise HTTPException(status_code=403, detail={
                    "code": "lucy_off", "message": "Saving is turned off in Lucy's settings."})
            row = proposal_row(conn, principal, body.revision)
            try:
                return cloud_proposals.approve(conn, principal.workspace.id, row, body.hash,
                                               body.action)
            except ProposalError as error:
                raise _refused(error) from error

    @app.post("/api/lucy-cloud/commits")
    def commit(
        body: CommitBody, request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        principal = who(request, claims, WorkspaceAction.MIXES_EDIT)
        ws = principal.workspace.id
        with transaction(engine, ws) as conn:
            try:
                asked = cloud_proposals.read_token(body.token)
                proposal_row(conn, principal, asked["revision"])
                return cloud_proposals.commit(conn, ws, principal.user.id, body.token,
                                              body.idempotency_key, bool(body.confirm_play))
            except ProposalError as error:
                raise _refused(error) from error

    @app.get("/api/lucy-cloud/commits/{key}")
    def commit_result(
        key: str, request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        principal = who(request, claims)
        with transaction(engine, principal.workspace.id) as conn:
            row = cloud_proposals.by_commit_key(conn, principal.workspace.id, key)
            if row is None:
                raise _missing()
            mine(conn, principal, row.conversation_id)
            from selecta.engine_store import mix_import

            saved_draft = (
                mix_import.draft_id_for_recipe(conn, principal.workspace.id, row.saved_mix_id)
                if row.saved_mix_id and not row.played
                else None
            )
            return cloud_proposals.commit_answer(row, None, draft_id=saved_draft)

    @app.post("/api/lucy-cloud/messages/{message}/rating")
    def rate(
        message: str, body: RatingBody, request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        """Was this answer useful? Stored on the answer, for Lucy's evaluation; the latest
        press wins."""
        principal = who(request, claims)
        with transaction(engine, principal.workspace.id) as conn:
            conversation = cloud_store.rate(conn, principal.workspace.id, message, body.rating)
            if conversation is None:
                raise _missing()
            mine(conn, principal, conversation)
        return {"rating": body.rating}

    @app.get("/api/lucy-cloud/memory")
    def memory(request: Request, claims: Claims = Depends(current_claims)):  # noqa: B008
        """What Lucy is told she remembers: the house rules kept in What Lucy remembers, while
        that card is on for the account (`learning.lucy_memory`); they are forgotten there."""
        principal = who(request, claims)
        with transaction(engine, principal.workspace.id) as conn:
            sent = can_see(conn, principal).provider_receives()
            facts = house_rules(conn, principal)
        return {
            "facts": facts,
            "history": {"enabled": False, "events": 0, "top": [], "period": None},
            "provider_receives": sent,
        }

    def house_rules(conn, principal) -> list[dict[str, Any]]:
        import datetime as dt

        import sqlalchemy as sa

        from selecta.lucy import cloud_seeds, cloud_weft, policy
        from selecta.taste.schema import lucy_cloud_memory as kept

        ws = principal.workspace.id
        if not cloud_weft.flag_on(conn, ws, getattr(app.state, "flag_rules", None),
                                  cloud_seeds.MEMORY_FLAG):
            return []
        rows = conn.execute(
            sa.select(kept.c.id, kept.c.kind, kept.c.subject, kept.c.value, kept.c.updated_at)
            .where(kept.c.workspace_id == ws, kept.c.forgotten.is_(False))
            .order_by(kept.c.updated_at.desc(), kept.c.id).limit(cloud_seeds.RULES_SAID)
        ).all()
        return [{
            "id": row.id, "kind": "explicit", "subject": row.subject or "House rule",
            "value": policy.clean_text(row.value, 300),
            "label": policy.clean_text(row.value, 300),
            "source": {"from": "What Lucy remembers"}, "confidence": None,
            "conversation_id": None,
            "updated_at": dt.datetime.fromtimestamp(float(row.updated_at), dt.UTC).isoformat(),
        } for row in rows]


__all__ = ["BASE", "install_routes", "status_of"]
