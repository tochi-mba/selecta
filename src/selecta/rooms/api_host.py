"""Cloud HTTP routes for the host's room panel (ADR-0416).

The host is a signed-in account acting in its own workspace. Opening a room is Premium: it's
checked with the same targeting decision the site's feature list uses (`flags.cloud_gate`).
Everything after that acts on a room the host already has, which carries the plan limits copied
in when it opened, so a host who downgrades mid-party keeps the room until it ends while new
rooms are refused. Another account's room id gets exactly the answer a made-up one gets.

A plan without Rooms may open one room free (`rooms.first_free`, flag `rooms.first_free`). The
same gate lets it through while that room is available, because the account is entitled to
Rooms until it is used. Once it is used, opening another is refused as 403 `free_room_used`
rather than `plan_required`, so the page can say what happened. `GET /api/rooms/current` says
where the free room stands (`first_free`), and each room says whether it is the free one.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.engine import Engine

from selecta import flags
from selecta.billing import plans, stripe_sync
from selecta.flags import cloud_gate
from selecta.flags.rules import RulesCache
from selecta.identity.tokens import Claims
from selecta.persistence import db_now, transaction
from selecta.rooms import first_free, limits, tiers
from selecta.rooms.api_common import item_json, join_path, refusal, too_many
from selecta.rooms.errors import Refusal, RoomError
from selecta.rooms.host_features import GUEST_INVITE, SOCIAL
from selecta.rooms.service import Rooms
from selecta.rooms.settings import BOUNDS, RoomSettings
from selecta.rooms.store import Guest, Room
from selecta.rooms.views import HostView
from selecta.roomsocial import dedications as dedication_lines


class OpenBody(BaseModel):
    name: str = Field(max_length=200)
    settings: dict[str, Any] | None = Field(default=None, max_length=40)


class RotateBody(BaseModel):
    remove_everyone: bool = False


class PairBody(BaseModel):
    pairing_code: str = Field(max_length=32)


def settings_json(settings: RoomSettings) -> dict[str, Any]:
    raw = settings.to_json()
    # what the room opened with is the server's to keep, not a setting the host sees or sends
    raw.pop("opened_with", None)
    if not flags.on("rooms.votes"):
        raw["votes"] = False
    # ADR-0488: a feature this build has switched off reads as off in the room's settings
    for name, flag_id in SOCIAL.items():
        if not flags.on(flag_id):
            raw[name] = False
    if not flags.on(GUEST_INVITE):
        # `rooms.guest_invite` off: the setting is not there at all, as before it existed
        raw.pop("host_invite", None)
    return raw


def room_json(room: Room) -> dict[str, Any]:
    return {
        "id": room.id,
        "name": room.name,
        "status": room.status.value,
        "settings": settings_json(room.settings),
        "created_at": room.created_at,
        "ends_at": room.ends_at,
        "ended_at": room.ended_at,
        "end_reason": room.end_reason,
    }


def guest_json(guest: Guest) -> dict[str, Any]:
    return {"id": guest.id, "nickname": guest.nickname, "status": guest.status.value}



def host_json(view: HostView) -> dict[str, Any]:
    return {
        "room": room_json(view.room),
        "code": view.code,
        "join_path": join_path(view.code),
        "guests": [
            {
                "id": guest.guest_id,
                "nickname": guest.nickname,
                "status": guest.status.value,
                "joined_at": guest.joined_at,
                "last_seen_at": guest.last_seen_at,
                "online": guest.online,
            }
            for guest in view.guests
        ],
        "inbox": [item_json(item) for item in view.inbox],
        "coming_up": [item_json(item) for item in view.coming_up],
        "unfit": [item_json(item) for item in view.unfit],
        "renders_left": view.renders_left,
        "renders_apply": view.renders_apply,
        # the range each request limit may take, so the host's settings offer exactly these
        "bounds": {
            name: list(BOUNDS[name])
            for name in ("pending_per_guest", "requests_per_guest_per_hour", "pending_per_room")
        },
        "music_paused": view.music_paused,
        # ADR-0488: every line a guest could pick, so the host can hide the ones they don't want
        "dedication_lines": [
            {"id": line.id, "words": line.words}
            for line in dedication_lines.lines_for(dedication_lines.PARTY)
        ],
        "displays": view.displays,
        "screens": [
            {
                "id": screen.display_id,
                "label": screen.label,
                "paired_at": screen.paired_at,
                "last_seen_at": screen.last_seen_at,
                "online": screen.online,
            }
            for screen in view.screens
        ],
        "now": view.now,
        # `rooms.first_free`: this room is the host's one free room
        "first_free": view.first_free,
    }


def may_open(engine: Engine, found: Any, rules: RulesCache) -> str:
    """The workspace of `found` (a signed-in principal), when it may open a room now; else the
    page's own refusal (an HTTPException). A plan without Rooms whose free room is spent hears
    that, not only that Rooms are part of another plan. `POST /api/rooms` and Lucy's `room.open`
    action (`lucy.cloud_actions_run`) both ask this."""
    with transaction(engine, found.workspace.id) as conn:
        try:
            cloud_gate.require(conn, found, "rooms", rules)
        except HTTPException as refused:
            detail = refused.detail if isinstance(refused.detail, dict) else {}
            locked = detail.get("code") == "plan_required"
            spent = cloud_gate.first_room(conn, found, rules) if locked else None
            if spent is not None and spent.state == first_free.USED:
                # v3 names Plus and the Party Night Pass; before v3 the words stay as they were
                words = (tiers.free_room_used_words()
                         if plans.current_version() >= 3 else None)
                raise refusal(RoomError(Refusal.FREE_ROOM_USED, words)) from refused
            raise
    return found.workspace.id


def install_routes(
    app: FastAPI,
    *,
    engine: Engine,
    current_claims: Callable[..., Claims],
    principal_for: Callable[..., Any],
    rules: RulesCache,
    rooms: Callable[[], Rooms],
    limiter: limits.Limiter | None = None,
) -> None:
    limiter = limiter or limits.Limiter()

    def workspace(request: Request, claims: Claims, gate: str | None = None) -> str:
        found = principal_for(engine, claims, request.headers.get("x-workspace-id"))
        if gate is not None:
            with transaction(engine, found.workspace.id) as conn:
                cloud_gate.require(conn, found, gate, rules)
        return found.workspace.id

    def view(workspace_id: str, room_id: str) -> dict[str, Any]:
        try:
            return host_json(rooms().host_view(workspace_id, room_id))
        except RoomError as error:
            raise refusal(error) from error

    def opening(request: Request, claims: Claims) -> str:
        found = principal_for(engine, claims, request.headers.get("x-workspace-id"))
        return may_open(engine, found, rules)

    @app.post("/api/rooms", status_code=201)
    def open_room(
        body: OpenBody, request: Request, claims: Claims = Depends(current_claims)  # noqa: B008
    ) -> dict[str, Any]:
        workspace_id = opening(request, claims)
        try:
            opened = rooms().open_room(workspace_id, body.name, body.settings or {})
        except ValueError as error:
            raise HTTPException(
                status_code=422, detail={"code": "invalid_settings", "message": str(error)}
            ) from error
        except RoomError as error:
            raise refusal(error) from error
        return view(workspace_id, opened.room.id)

    @app.get("/api/rooms/current")
    def current_room(
        request: Request, claims: Claims = Depends(current_claims)  # noqa: B008
    ) -> dict[str, Any]:
        host = principal_for(engine, claims, request.headers.get("x-workspace-id"))
        workspace_id = host.workspace.id
        service = rooms()
        room = service.current_room(workspace_id)
        if room is not None:
            # The host's browser reads this on every page while a room is open (the shell's
            # room session), which is what keeps a browser-first room from ending for having
            # "no speaker" between mixes.
            service.host_seen(workspace_id, room.id)
        with transaction(engine, workspace_id) as conn:
            now = db_now(conn)
            entitlement = stripe_sync.effective_entitlement(conn, workspace_id, now)
            plan = plans.plan_for(entitlement.plan_id, entitlement.plan_version)
            free = first_free.terms(cloud_gate.first_room(conn, host, rules), plan)
            # plan catalogue v3: this month's rooms, their size and a Party Night Pass
            tier = tiers.standing(conn, workspace_id, plan, now)
        answer: dict[str, Any] = {"room": None if room is None else view(workspace_id, room.id)}
        if free is not None:
            # `rooms.first_free`: only said for a plan without Rooms, so everyone else's answer
            # is exactly as before
            answer["first_free"] = free
        if tier is not None:
            # only from v3 on, or with a pass, so a v2 answer is exactly as before
            answer["tier"] = tier
        return answer

    @app.get("/api/rooms/{room_id}")
    def room_panel(
        room_id: str, request: Request, claims: Claims = Depends(current_claims)  # noqa: B008
    ) -> dict[str, Any]:
        return view(workspace(request, claims), room_id)

    @app.patch("/api/rooms/{room_id}/settings")
    def room_settings(
        room_id: str,
        body: dict[str, Any],
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ) -> dict[str, Any]:
        workspace_id = workspace(request, claims)
        service = rooms()
        try:
            # laid over the room's settings under its row lock, never over an earlier read
            service.update_settings(workspace_id, room_id, body, partial=True)
        except ValueError as error:
            raise HTTPException(
                status_code=422, detail={"code": "invalid_settings", "message": str(error)}
            ) from error
        except RoomError as error:
            raise refusal(error) from error
        return view(workspace_id, room_id)

    def act(request: Request, claims: Claims, room_id: str, action: Callable[[Rooms, str], Any]):
        workspace_id = workspace(request, claims)
        try:
            action(rooms(), workspace_id)
        except RoomError as error:
            raise refusal(error) from error
        return view(workspace_id, room_id)

    @app.post("/api/rooms/{room_id}/lock")
    def lock_room(room_id: str, request: Request, claims: Claims = Depends(current_claims)):  # noqa: B008
        return act(request, claims, room_id, lambda r, ws: r.lock(ws, room_id))

    @app.post("/api/rooms/{room_id}/unlock")
    def unlock_room(room_id: str, request: Request, claims: Claims = Depends(current_claims)):  # noqa: B008
        return act(request, claims, room_id, lambda r, ws: r.unlock(ws, room_id))

    @app.post("/api/rooms/{room_id}/code")
    def new_code(
        room_id: str,
        body: RotateBody,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        return act(
            request,
            claims,
            room_id,
            lambda r, ws: r.rotate_code(ws, room_id, remove_everyone=body.remove_everyone),
        )

    @app.post("/api/rooms/{room_id}/end")
    def end_room(room_id: str, request: Request, claims: Claims = Depends(current_claims)):  # noqa: B008
        return act(request, claims, room_id, lambda r, ws: r.end_room(ws, room_id))

    @app.post("/api/rooms/{room_id}/requests/{request_id}/approve")
    def approve_request(
        room_id: str,
        request_id: str,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        return act(request, claims, room_id, lambda r, ws: r.approve(ws, room_id, request_id))

    @app.post("/api/rooms/{room_id}/requests/{request_id}/pass")
    def pass_request(
        room_id: str,
        request_id: str,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        return act(request, claims, room_id, lambda r, ws: r.pass_request(ws, room_id, request_id))

    @app.post("/api/rooms/{room_id}/guests/{guest_id}/approve")
    def approve_guest(
        room_id: str,
        guest_id: str,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        return act(request, claims, room_id, lambda r, ws: r.approve_guest(ws, room_id, guest_id))

    @app.post("/api/rooms/{room_id}/guests/{guest_id}/remove")
    def remove_guest(
        room_id: str,
        guest_id: str,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        return act(request, claims, room_id, lambda r, ws: r.remove_guest(ws, room_id, guest_id))

    @app.post("/api/rooms/{room_id}/guests/{guest_id}/ban")
    def ban_guest(
        room_id: str,
        guest_id: str,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        return act(request, claims, room_id, lambda r, ws: r.ban_guest(ws, room_id, guest_id))

    @app.post("/api/rooms/{room_id}/displays")
    def pair_display(
        room_id: str,
        body: PairBody,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        workspace_id = workspace(request, claims, "rooms.display")
        try:
            limiter.hit("display-confirm", workspace_id, limits.DISPLAY_CONFIRM_PER_WORKSPACE)
        except limits.Limited as error:
            raise too_many(error) from error
        try:
            rooms().confirm_pairing(workspace_id, room_id, body.pairing_code)
        except RoomError as error:
            raise refusal(error) from error
        return view(workspace_id, room_id)

    @app.delete("/api/rooms/{room_id}/displays")
    def unpair_displays(
        room_id: str, request: Request, claims: Claims = Depends(current_claims)  # noqa: B008
    ):
        return act(request, claims, room_id, lambda r, ws: r.unpair_displays(ws, room_id))

    @app.delete("/api/rooms/{room_id}/displays/{display_id}")
    def unpair_display(
        room_id: str,
        display_id: str,
        request: Request,
        claims: Claims = Depends(current_claims),  # noqa: B008
    ):
        return act(
            request,
            claims,
            room_id,
            lambda r, ws: r.unpair_displays(ws, room_id, display_id=display_id),
        )


__all__ = ["host_json", "install_routes", "may_open", "room_json"]
