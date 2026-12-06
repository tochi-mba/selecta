"""Cloud Lucy's one-click actions (flag `lucy.actions`, docs/engineering/lucy-actions.md).

When the person wants something done, Lucy asks with an action: a step whose operation does the
change, at tier "ask" (`policy.TIERS`). It is a WeftAI write with `approval` (ADR-0016), so it
does not run in her turn: it ends `waiting` with an approval request, and the person's click
decides. Selecta writes no pending logic of its own. At the end of each plan, each waiting
request becomes a row of `lucy_cloud_actions` and an `action.proposed` event (`after_plan`), and
the card's Accept resumes it with WeftAI's own rerun and the person's decision (`resume`).

- **What each kind does** is `cloud_actions_run`: the same store code as the page's own
  button, a re-check of what it changes, and a refusal in plain words when it is stale.
- **Proposals lead to actions.** A plan that proposes a change to the account mix
  (`proposals.change`) or a new mix (`proposals.new`) gets a `mix.apply` or `mix.playNew`
  action for its newest proposal, written by the host, not the model: the model is never shown
  those two operations (`HOST_KINDS`).
- **Resuming in another process.** A step may read earlier results by `$name`. The approval
  request holds what each reference resolved to, as JSON; `resume_record` keeps the step with
  each reference renamed to a seed holding exactly those items, so the rerun sees exactly the
  input the person approved, and runs it once.
- **Auto-apply.** With the person's "Apply my mix changes without asking" on (`cloud_settings`
  phase `auto_apply`), the kinds in `AUTO_KINDS` do not ask (`_ask_unless_auto`): they run in
  the turn, and their card arrives already applied, with Undo. Playback, rooms and song marks
  always ask.

Off (`lucy.actions` off for the account), no "ask" operation is offered (`include_for`), no host
action follows a proposal, and Lucy reads the browser's recipes as before (`cloud_weft.start`).
"""

from __future__ import annotations

import asyncio
import copy
import logging
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

import sqlalchemy as sa
from weftai import StepExecutionError, create_memory_plan_store, create_memory_store, ref, value
from weftai.refs.syntax import looks_like_ref
from weftai.schema.spec import (
    boolean_schema,
    enum_schema,
    integer_schema,
    object_schema,
    string_schema,
)

from selecta.authz.roles import WorkspaceAction
from selecta.lucy import cloud_actions_run as run
from selecta.lucy import cloud_actions_store as kept
from selecta.lucy import cloud_cards, policy
from selecta.persistence import transaction

log = logging.getLogger("selecta.lucy.cloud")

FLAG = "lucy.actions"
ACCOUNT_FLAGS = ("cloud.brain", "cloud.account_mixes")
"""With these on, Lucy reads and changes the account mix that plays (`run.account`)."""
OWN_FLAG = "lucy.actions_own"
"""Without the account mix, the actions that leave the mix alone are offered (`ACCOUNT_KINDS`)."""
TTL_MS = 24 * 60 * 60 * 1000
"""How long an action waits for the person before Accept is refused as expired."""
SESSION = "action"
KINDS = tuple(run.DO)
OP_OF: Mapping[str, str] = {"room.requests": "requests.answer"}
"""An action's operation where its name is taken: `room.requests` is the Rooms page's read of
the open room's requests (`cloud_ops`), so answering them is `requests.answer`. The action's
kind, which the card and its routes use, stays `room.requests`."""
KIND_OF: Mapping[str, str] = {op: kind for kind, op in OP_OF.items()}


def kind_of(operation: str) -> str:
    """The action kind an operation is, by its name (`OP_OF`)."""
    return KIND_OF.get(operation, operation)
ACCOUNT_KINDS = frozenset({kind for kind in KINDS if kind.startswith("mix.")}
                          | {"transitions.rate"})
"""The kinds that need the account mix (`ACCOUNT_FLAGS`): they change it, or rate a transition
the cloud prepared. An account without it is offered the rest (song marks, rooms, moving the
music), and its mix changes stay proposals, as before."""
HOST_KINDS = frozenset({"mix.apply", "mix.playNew"})
"""Written by the host after a proposal; never offered to the model."""
AUTO_KINDS = frozenset({"mix.apply", "mix.playNext", "mix.saveDraft", "mix.steer",
                        "mix.transition", "mix.lock"})
"""What the auto-apply setting lets run in the turn. Everything else always asks."""
PAGE_KINDS = frozenset({"playback.moveTo"})
"""Carried out by the card's page, which says how it went (`/done`)."""
PERMISSIONS: Mapping[str, WorkspaceAction] = {
    **{kind: WorkspaceAction.MIXES_EDIT for kind in KINDS if kind.startswith(("mix.", "room."))},
    "songs.neverPlay": WorkspaceAction.LIBRARY_WRITE,
    "songs.favourite": WorkspaceAction.LIBRARY_WRITE,
    "transitions.rate": WorkspaceAction.LIBRARY_WRITE,
    "playback.moveTo": WorkspaceAction.MIXES_READ,
}
"""The workspace permission each kind needs, as the page's own route does."""
NOT_ALLOWED_WORDS = "Only someone who can change this account's music can do this."
SAVING_OFF_WORDS = "Saving is turned off in Lucy's settings."


def read_only(principal: Any, choices: Mapping[str, Any]) -> dict[str, str]:
    """The kinds this member may not act on, each with the words its card shows instead of
    buttons: the same checks the action routes make (`not_allowed`, and `lucy_off` for a mix
    kind with saving off), so a card is read-only from the start, not after a refused press."""
    shut: dict[str, str] = {}
    for kind in KINDS:
        if not principal.can(PERMISSIONS.get(kind, WorkspaceAction.MIXES_EDIT)):
            shut[kind] = NOT_ALLOWED_WORDS
        elif kind.startswith("mix.") and not choices["phases"]["commit"]:
            shut[kind] = SAVING_OFF_WORDS
    return shut
NOT_DONE = "SelectaDJ couldn't do that just now. Try again."
ACTED = value(object_schema({"message": string_schema()}))
SEED_TYPES = {"tracks", "mixSongs", "requests"}


# The operations ---------------------------------------------------------------------------------


def _ask_unless_auto(check: Mapping[str, Any]) -> bool:
    """An auto-apply kind asks unless the person's setting says to apply without asking."""
    return not bool(getattr(check.get("ctx"), "auto_apply", False))


def _items(found: Any) -> list[Any]:
    return list(getattr(found, "items", None) or ())


def _song_of(item: Any) -> int:
    found = getattr(item, "song_id", None)
    return int(found if found is not None else item.id)


def _label(item: Any) -> str:
    return f"{policy.clean_text(item.artist, 80)} - {policy.clean_text(item.title, 80)}"


def _one(found: Any, what: str) -> Any:
    items = _items(found)
    if len(items) != 1:
        raise run.Refusal(f"Give exactly one {what}.")
    return items[0]


def _position(ctx: Any, item: Any) -> int:
    """The 1-based place of a song in the current mix: its own when it is a mix song."""
    place = getattr(item, "position", None)
    if isinstance(place, int):
        return place
    mix = ctx.data.current_mix()
    song = _song_of(item)
    for one in mix.songs if mix is not None else ():
        if one.song_id == song:
            return one.position
    raise run.Refusal("That song isn't in your mix.")


def _pair(ctx: Any, found: Any) -> tuple[int, int]:
    """The two songs of a transition: two given in order, or one and the song before it."""
    items = _items(found)
    if len(items) == 2:
        return _song_of(items[0]), _song_of(items[1])
    if len(items) == 1:
        place = _position(ctx, items[0])
        mix = ctx.data.current_mix()
        if mix is not None and 2 <= place <= len(mix.songs):
            return mix.songs[place - 2].song_id, mix.songs[place - 1].song_id
    raise run.Refusal("Name the transition by its two songs, or the song it leads into.")


def normalise(kind: str, given: Any, ctx: Any) -> dict[str, Any]:
    """A step's resolved input as the plain values its action runs with (song ids, positions),
    so the executor never depends on how the model wrote it."""
    if kind in HOST_KINDS:
        return {"revision": str(given["revision"])}
    if kind == "mix.saveDraft":
        songs = [_song_of(item) for item in _items(given.get("from"))]
        return {"songs": songs or None, "name": policy.clean_text(given.get("name"), 60)}
    if kind == "mix.playNext":
        return {"song": _song_of(_one(given.get("song"), "song to play next"))}
    if kind in ("mix.skipTo", "mix.lock"):
        item = _one(given.get("song"), "song")
        args = {"song": _song_of(item), "position": _position(ctx, item)}
        if kind == "mix.lock":
            args["locked"] = given.get("locked") is not False
        return args
    if kind == "mix.steer":
        steer = {"direction": str(given.get("direction") or "hold"),
                 "songs": int(given.get("songs") or 4)}
        if given.get("minutes"):
            steer["minutes"] = int(given["minutes"])
        return steer
    if kind in ("mix.transition", "transitions.rate"):
        first, into = _pair(ctx, given.get("pair"))
        extra = ({"move": str(given.get("move"))} if kind == "mix.transition"
                 else {"rating": str(given.get("rating"))})
        return {"from": first, "into": into, **extra}
    if kind in ("songs.neverPlay", "songs.favourite"):
        songs = list(dict.fromkeys(_song_of(item) for item in _items(given.get("songs"))))
        if not songs:
            raise run.Refusal("Name the songs first.")
        on = "never" if kind == "songs.neverPlay" else "favourite"
        return {"songs": songs[:run.MOST_SONGS], on: given.get(on) is not False}
    if kind == "room.open":
        return {"name": policy.clean_text(given.get("name"), 200) or "Lucy's room",
                "preset": given.get("preset") or None}
    if kind == "room.requests":
        songs = list(dict.fromkeys(_song_of(item) for item in _items(given.get("requests"))))
        return {"songs": songs, "decision": str(given.get("decision") or "accept")}
    if kind == "playback.moveTo":
        return {"device": policy.clean_text(given.get("device"), 60)}
    return {}


def _outcome(ctx: Any, step: str, refused: run.Refusal) -> None:
    held = getattr(ctx, "action_outcomes", None)
    if isinstance(held, dict):
        held[step] = {"stale": refused.stale, "message": refused.message}


def _runner(kind: str) -> Callable[[Any], Any]:
    """The operation's `run`: the action itself, once the person accepted it (or the setting
    applies it in the turn). What the card needs is kept on the context; the model reads one
    sentence."""

    def act(call: Any) -> dict[str, str]:
        from selecta.lucy.cloud_ops import _for_card

        ctx = call.ctx
        try:
            args = normalise(kind, call.input, ctx)
            done = run.DO[kind](run.env_of(ctx), args)
        except run.Refusal as refused:
            _outcome(ctx, call.step.id, refused)
            _for_card(call, "refusals", refused.message)
            raise StepExecutionError(call.step.id, call.step.operation, refused.message) from None
        except sa.exc.SQLAlchemyError as problem:
            log.exception("Cloud Lucy: the action %s could not be done", kind)
            _outcome(ctx, call.step.id, run.Refusal(NOT_DONE))
            _for_card(call, "refusals", NOT_DONE)
            raise StepExecutionError(call.step.id, call.step.operation, NOT_DONE) from problem
        held = getattr(ctx, "action_results", None)
        if isinstance(held, dict):
            held[call.step.id] = {**done, "args": args}
        return {"message": str(done.get("message") or "Done.")}

    return act


def _previewer(kind: str) -> Callable[[Any], Any]:
    def show(call: Any) -> dict[str, Any]:
        from selecta.lucy import cloud_actions_preview

        args = normalise(kind, call.input, call.ctx)
        return cloud_actions_preview.describe(kind, args, run.env_of(call.ctx))

    return show


_SONGS = "a song: $found[1], $mix[3], $playing"
# No action's words say that it waits for the person: the plan prompt's action paragraph says
# it once for all of them (`cloud_prompt._PLAN_ACTIONS`, sent whenever they are offered), and
# WeftAI's effect line says it for each one that always asks. Every word here goes out on every
# turn (tests/test_lucy_cloud_facts_ops.py holds the tool to a size).
DEFINITIONS: tuple[tuple[str, str, Any, list[dict[str, Any]]], ...] = (
    ("mix.apply", "Apply Lucy's proposed change to the mix that plays.",
     object_schema({"revision": string_schema()}), []),
    ("mix.playNew", "Play Lucy's proposed new mix, after this song or now.",
     object_schema({"revision": string_schema()}), []),
    ("mix.saveDraft", "Save songs as a draft in My Mixes (left out: the current mix).",
     object_schema({"from": ref(description="the songs, e.g. $picked").optional(),
                    "name": string_schema().optional()}),
     [{"input": {"from": "$picked", "name": "Sunday warm-up"}}]),
    ("mix.playNext", "Put one song right after the song playing now.",
     object_schema({"song": ref(description=_SONGS)}), [{"input": {"song": "$found[1]"}}]),
    ("mix.skipTo", "Jump to a song of the current mix now.",
     object_schema({"song": ref(description="a song of the current mix, e.g. $mix[5]")}),
     [{"input": {"song": "$mix[5]"}}]),
    ("mix.steer",
     "Add songs after the one playing that build up (lift), hold steady (hold) or cool "
     "down (calm); `minutes` adds them until they fill that long instead.",
     object_schema({"direction": enum_schema("lift", "hold", "calm"),
                    "songs": integer_schema().min(1).max(8).optional(),
                    "minutes": integer_schema().min(1).max(180).optional()}),
     [{"input": {"direction": "lift", "songs": 4}}]),
    ("mix.transition",
     "Choose the move into a song of the current mix (for example bass_swap_blend, "
     "echo_out, filter_sweep, cut_on_one or auto).",
     object_schema({"pair": ref(description="the transition: $nextSeam, $mix[4,5] or the "
                                            "song it leads into"),
                    "move": string_schema()}),
     [{"input": {"pair": "$nextSeam", "move": "echo_out"}}]),
    ("mix.lock",
     "Keep a song of the current mix in its place through later changes (locked false lets "
     "it go).",
     object_schema({"song": ref(description="a song of the current mix, e.g. $mix[1]"),
                    "locked": boolean_schema().optional()}),
     [{"input": {"song": "$mix[1]"}}]),
    ("songs.neverPlay", "Mark songs never play (never false lets them play again).",
     object_schema({"songs": ref(description="the songs, e.g. $found"),
                    "never": boolean_schema().optional()}),
     [{"input": {"songs": "$found[2]"}}]),
    ("songs.favourite", "Mark songs as favourites (favourite false takes them out).",
     object_schema({"songs": ref(description="the songs, e.g. $playing"),
                    "favourite": boolean_schema().optional()}),
     [{"input": {"songs": "$playing"}}]),
    ("transitions.rate", "Rate a prepared transition good or bad, as the editor's buttons do.",
     object_schema({"pair": ref(description="the transition: $nextSeam or $mix[4,5]"),
                    "rating": enum_schema("good", "bad")}),
     [{"input": {"pair": "$nextSeam", "rating": "good"}}]),
    ("room.open",
     "Open a room guests can join to request songs (preset: House Party, Dinner Chill or "
     "Family Clean).",
     object_schema({"name": string_schema(), "preset": string_schema().optional()}),
     [{"input": {"name": "Friday night", "preset": "House Party"}}]),
    ("room.end", "End the person's open room.", object_schema({}), []),
    ("room.requests",
     "Take (accept) or turn down (decline) songs guests asked for in the open room.",
     object_schema({"requests": ref(description="room requests, e.g. $requests[1,2]"),
                    "decision": enum_schema("accept", "decline")}),
     [{"input": {"requests": "$requests[1]", "decision": "accept"}}]),
    ("playback.moveTo", "Move the music to another of the person's open devices, by its name.",
     object_schema({"device": string_schema()}), [{"input": {"device": "Kitchen speaker"}}]),
)


def register(b: Any) -> None:
    """Add every action to the Cloud bundle at tier "ask" (`core.bundle.Builder.define`)."""
    for kind, description, schema, examples in DEFINITIONS:
        b.define(OP_OF.get(kind, kind), description, schema, ACTED, _runner(kind),
                 tier="ask",
                 title=cloud_cards.ACTION_STEP_TITLES[kind], family="other",
                 examples=examples or None,
                 approval=_ask_unless_auto if kind in AUTO_KINDS else "always",
                 preview=_previewer(kind))


def on_for(conn: Any, workspace_id: str, rules: Any) -> bool:
    """Whether this account's turns are offered the actions: `lucy.actions` on, with the
    account mix in use (`account_on`) or `lucy.actions_own` on. Which ones is `account_on`'s:
    all of them with the account mix, else only those that leave the mix alone."""
    from selecta.lucy.cloud_weft import flag_on

    return flag_on(conn, workspace_id, rules, FLAG) and (
        account_on(conn, workspace_id, rules) or flag_on(conn, workspace_id, rules, OWN_FLAG))


def account_on(conn: Any, workspace_id: str, rules: Any) -> bool:
    """Whether the account mix is in use (`ACCOUNT_FLAGS`), so the mix actions
    (`ACCOUNT_KINDS`) can be offered: they change the mix that plays."""
    from selecta.lucy.cloud_weft import flag_on

    return all(flag_on(conn, workspace_id, rules, flag_id) for flag_id in ACCOUNT_FLAGS)


def include_for(allowed: Callable[[Any], bool], *, actions: bool,
                account: bool = True) -> Callable[[Any], bool]:
    """Which operations a turn is offered: an action only with `lucy.actions` on for the
    account (and never one the host writes), one that needs the account mix only with it
    (`account`); everything else as `allowed` says."""
    from selecta.lucy import cloud_ops

    bundle = cloud_ops.bundle()

    def include(operation: Any) -> bool:
        if bundle.tier_of(operation.name) == "ask":
            kind = kind_of(operation.name)
            return (actions and operation.name not in HOST_KINDS
                    and (account or kind not in ACCOUNT_KINDS))
        return allowed(operation)

    return include


# Resuming in another process --------------------------------------------------------------------


def resume_record(step: Mapping[str, Any], request: Mapping[str, Any]) -> dict[str, Any]:
    """What the accept route needs to run a waiting step again: the step, with each `$name` it
    read renamed to a seed holding exactly what that reference resolved to (as the approval
    request recorded it), and the request itself."""
    seeds: dict[str, Any] = {}

    def walk(written: Any, resolved: Any) -> Any:
        if (isinstance(written, str) and looks_like_ref(written) and isinstance(resolved, dict)
                and isinstance(resolved.get("items"), list)):
            name = f"seed_{len(seeds) + 1}"
            seeds[name] = {"type": str(resolved.get("type") or ""),
                           "items": copy.deepcopy(resolved["items"])}
            return f"${name}"
        if isinstance(written, dict) and isinstance(resolved, dict):
            return {key: walk(child, resolved.get(key)) for key, child in written.items()}
        if isinstance(written, list) and isinstance(resolved, list):
            return [walk(child, resolved[at] if at < len(resolved) else None)
                    for at, child in enumerate(written)]
        return written

    rewritten = {"id": str(step.get("id")), "op": str(step.get("op")),
                 "input": walk(step.get("input") or {}, request.get("input"))}
    if isinstance(step.get("note"), str):
        rewritten["note"] = step["note"]
    return {"step": rewritten, "request": dict(request), "seeds": seeds}


def _model_of(type_name: str) -> Any:
    from selecta.lucy.cloud_port import MixSong, Track
    from selecta.lucy.cloud_requests import RoomRequest

    return {"tracks": Track, "mixSongs": MixSong, "requests": RoomRequest}.get(type_name)


def _seed(store: Any, seeds: Mapping[str, Any]) -> None:
    for name, entry in seeds.items():
        model = _model_of(str(entry.get("type")))
        if model is None:
            raise run.Refusal(cloud_cards.CHANGED_WORDS, stale=True)
        try:
            items = tuple(model.model_validate(one) for one in entry.get("items") or [])
        except ValueError as problem:
            raise run.Refusal(cloud_cards.CHANGED_WORDS, stale=True) from problem
        store.set(SESSION, {
            "id": name, "operation": "seed", "kind": "collection", "type": entry["type"],
            "data": items, "items": items, "count": len(items), "notices": (),
            "storedAt": time.time() * 1000})


@dataclass
class ActionCtx:
    """What an action's operation and the card hooks ask of the accept route's run."""

    data: Any
    action_id: str | None = None
    action_base: str | None = None
    action_option: str | None = None
    rooms: Any = None
    principal: Any = None
    rules: Any = None
    auto_apply: bool = False
    job: Any = None
    steps_run: int = 0
    attempt: int = 1
    finished_steps: set[str] = field(default_factory=set)
    said: dict[str, list[str]] = field(default_factory=dict)
    refusals: dict[str, str] = field(default_factory=dict)
    action_results: dict[str, dict[str, Any]] = field(default_factory=dict)
    action_outcomes: dict[str, dict[str, Any]] = field(default_factory=dict)

    def emit(self, type: str, payload: dict, step: str | None = None) -> None:
        """The step's own cards: the action card says how it went."""


@dataclass
class Resumed:
    """How a resume ended: the action's new status and what its card says."""

    status: str
    result: dict[str, Any] | None = None
    error: str | None = None
    code: str | None = None
    """A refusal the route answers with 409 (`expired`, `not_waiting`) before any status."""
    run_on_page: dict[str, Any] | None = None
    undo: dict[str, Any] | None = None


def resume(ctx: ActionCtx, row: Any, decision: str) -> Resumed:
    """Run a waiting action's step again with the person's decision, through WeftAI's rerun:
    the kept step and request, its seeds stored again, writes allowed, run once."""
    from selecta.lucy import cloud_ops

    record = row.resume if isinstance(row.resume, Mapping) else {}
    step, request = record.get("step"), record.get("request")
    if not isinstance(step, Mapping) or not isinstance(request, Mapping):
        return Resumed("failed", error="This action can't be run any more. Ask Lucy again.")
    store = create_memory_store()
    try:
        _seed(store, record.get("seeds") or {})
    except run.Refusal as refused:
        return Resumed("stale", error=refused.message)
    step_id = str(step["id"])
    plans = create_memory_plan_store()
    plans.set(SESSION, {"steps": [dict(step)], "outcome": {step_id: "waiting"},
                        "approvals": {step_id: dict(request)}, "storedAt": time.time() * 1000})
    runtime = cloud_ops.bundle().runtime(store=store, plans=plans, limits={
        "maxParallel": 1, "maxSteps": 4, "stepTimeoutMs": 20_000, "planTimeoutMs": 25_000})
    result = asyncio.run(runtime.execute({"rerun": step_id, "steps": []}, {
        "ctx": ctx, "session": {"id": SESSION}, "allowWrites": True,
        "decisions": {str(request["id"]): decision}}))
    return _ended(ctx, result, step_id, decision)


def _ended(ctx: ActionCtx, result: Mapping[str, Any], step_id: str, decision: str) -> Resumed:
    issues = result.get("issues") or []
    if issues:
        code = str(issues[0].get("code") or "")
        if code == "approval.expired":
            return Resumed("pending", code="expired",
                           error="This waited too long. Ask Lucy to redo it.")
        if code == "approval.not_waiting":
            return Resumed("pending", code="not_waiting",
                           error="This was already answered, on this or another device.")
        return Resumed("stale", error=cloud_cards.CHANGED_WORDS)
    ended = next((one for one in result.get("steps") or [] if one["id"] == step_id), None)
    if ended is None:
        return Resumed("failed", error=NOT_DONE)
    if ended["status"] == "ok":
        done = ctx.action_results.get(step_id) or {"message": "Done."}
        return _done(done, kind_of(ended["operation"]))
    if ended["status"] == "error":
        said = ctx.action_outcomes.get(step_id) or {}
        status = "stale" if said.get("stale") else "failed"
        return Resumed(status, error=said.get("message") or NOT_DONE)
    if ended["status"] == "skipped" and decision == "decline":
        return Resumed("declined")
    if ended["status"] == "waiting":
        return Resumed("stale", error=cloud_cards.CHANGED_WORDS)
    return Resumed("failed", error=NOT_DONE)


def _done(done: Mapping[str, Any], kind: str) -> Resumed:
    result = {"message": str(done.get("message") or "Done.")}
    if isinstance(done.get("next_up"), Mapping):
        result["next_up"] = dict(done["next_up"])
    page = done.get("run_on_page") if isinstance(done.get("run_on_page"), Mapping) else None
    return Resumed("applying" if page else "applied", result=result, run_on_page=page,
                   undo=undo_of(done, kind))


def undo_of(done: Mapping[str, Any], kind: str | None = None) -> dict[str, Any]:
    """The row's `undo`: whether the card offers Undo, why not when it doesn't, and its data."""
    data = done.get("undo")
    if isinstance(data, Mapping) and data:
        return {"available": True, "data": dict(data)}
    reason = cloud_cards.NO_UNDO.get(kind or "", "Nothing changed, so there is nothing to undo.")
    return {"available": False, "reason": reason, "data": None}


# The end of each plan ---------------------------------------------------------------------------


def _parts(kind: str, preview: Any) -> dict[str, Any]:
    """The card's title, summary, preview and what it was made against, from the request's
    preview (`cloud_actions_preview.describe`); the kind's own words when there is none."""
    shown = preview if isinstance(preview, Mapping) else {}
    return {"title": shown.get("title") or cloud_cards.action_title(kind),
            "summary": shown.get("summary") or "",
            "preview": shown.get("card") if isinstance(shown.get("card"), Mapping) else None,
            "base": shown.get("base"), "target": shown.get("target") or ""}


def _row(turn: Any, conn: Any, kind: str, action_id: str, **values: Any) -> Any:
    job = turn.job
    return kept.insert(conn, job.workspace_id, id=action_id, plan_id=turn.plan_id,
                       conversation_id=job.conversation_id, turn_id=job.turn_id,
                       user_id=job.user_id, kind=kind,
                       options=cloud_cards.action_options(kind), **values)


def keep_step(turn: Any, step: Mapping[str, Any], written: Mapping[str, Any] | None) -> str:
    """Keep one action step of a plan that ended, tell its conversation, and say what the model
    should know of it. A waiting step becomes a pending action; one the setting applied in the
    turn becomes an applied one, with Undo."""
    kind = kind_of(step["operation"])
    job = turn.job
    written = written or {"id": step["id"], "op": kind, "input": {}}
    with transaction(job.engine, job.workspace_id) as conn:
        if step["status"] == "waiting" and isinstance(step.get("approval"), Mapping):
            request = step["approval"]
            parts = _parts(kind, request.get("preview"))
            row = _row(turn, conn, kind, str(request["id"]), status="pending",
                       resume=resume_record(written, request), **parts)
            others = kept.replace_older(conn, job.workspace_id, kind, parts["target"], row.id)
            said = (f"{step['id']}: an action card is waiting for the person: "
                    f"{row.title}. Nothing has happened until they click it.")
        elif step["status"] == "ok" and step["id"] in turn.action_results:
            done = turn.action_results[step["id"]]
            ended = _done(done, kind)
            row = _row(turn, conn, kind, uuid.uuid4().hex, status=ended.status,
                       title=cloud_cards.action_title(kind), summary=ended.result["message"],
                       preview=None, base=None, target="",
                       resume={"step": dict(written), "request": None, "seeds": {}},
                       result=ended.result, undo=ended.undo, run_on_page=ended.run_on_page)
            others = kept.end_earlier_undo(conn, job.workspace_id, kind, row.id)
            said = (f"{step['id']}: applied at once by the person's setting: "
                    f"{ended.result['message']} The card offers Undo.")
        else:
            return ""
        for other in others:
            kept.tell(conn, job.workspace_id, other)
    turn.events.emit(kept.PROPOSED, {"action": kept.action_json(row)}, plan=turn.plan_id)
    return said


async def after_plan(turn: Any, result: Mapping[str, Any], steps: list[Any],
                     proposed_before: int) -> str:
    """At the end of a plan: keep each action its steps asked for, follow the plan's newest
    proposal with its action, and return what the model should read about them."""
    said: list[str] = []
    written = {str(one.get("id")): one for one in steps if isinstance(one, Mapping)}
    for step in result.get("steps") or []:
        if kind_of(step["operation"]) in KINDS:
            said.append(_kept(turn, step, written.get(step["id"])))
    said.append(await _follow_proposal(turn, proposed_before))
    lines = [line for line in said if line]
    return ("\n" + "\n".join(lines)) if lines else ""


def _kept(turn: Any, step: Mapping[str, Any], written: Mapping[str, Any] | None) -> str:
    try:
        return keep_step(turn, step, written)
    except Exception:  # noqa: BLE001 - an action that cannot be kept never ends the turn
        log.exception("Cloud Lucy: an action could not be kept")
        return (f"{step['id']}: the action could not be shown to the person. Say so; nothing "
                "was changed.")


async def _follow_proposal(turn: Any, before: int) -> str:
    """The plan's newest proposal, as its action: `mix.apply` for a change to the account mix,
    `mix.playNew` for a new mix. Only with the account mix in use (`turn.data.ctx.account`)."""
    cloud = turn.data.ctx
    made = list(dict.fromkeys(cloud.proposed[before:]))
    if not made or not getattr(cloud, "account", False):
        return ""
    from selecta.lucy import cloud_proposals

    with transaction(cloud.engine, cloud.workspace_id) as conn:
        try:
            row = cloud_proposals.row_by_id(conn, cloud.workspace_id, made[-1])
        except cloud_proposals.ProposalError:
            return ""
    kind = ("mix.apply" if row.mix_id == run.ACCOUNT
            else "mix.playNew" if row.mix_id is None else None)
    if kind is None:
        return ""
    step = {"id": f"act_{uuid.uuid4().hex[:10]}", "op": kind, "input": {"revision": row.id},
            "note": cloud_cards.action_title(kind)}
    ran = await turn.runtime.execute({"steps": [step]}, {
        "ctx": turn, "session": {"id": turn.session}, "allowWrites": True})
    for ended in ran.get("steps") or []:
        if ended["id"] not in turn.finished_steps:
            from selecta.lucy.core import cards

            payload = cards.card_payload(turn.bundle, None, ended, turn.attempt)
            turn.emit(f"step.{payload['status']}", payload, step=ended["id"])
        if ended["status"] in ("waiting", "ok"):
            return _kept(turn, ended, step)
        if ended["status"] == "error":
            words = (turn.action_outcomes.get(ended["id"]) or {}).get("message") or NOT_DONE
            return f"Applying the proposal to the mix did not work: {words}"
    return ""


__all__ = ["ACCOUNT_FLAGS", "ACCOUNT_KINDS", "AUTO_KINDS", "ActionCtx", "DEFINITIONS", "FLAG",
           "HOST_KINDS", "KINDS", "KIND_OF", "NOT_ALLOWED_WORDS", "OP_OF", "OWN_FLAG", "PAGE_KINDS",
           "PERMISSIONS", "Resumed", "SAVING_OFF_WORDS", "SESSION", "TTL_MS", "account_on",
           "after_plan", "include_for", "keep_step", "kind_of", "normalise", "on_for",
           "read_only", "register", "resume", "resume_record", "undo_of"]
