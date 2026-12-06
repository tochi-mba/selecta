"""Lucy's one-click actions without a database: the ask tier, the card words, the prompt and
settings wording, the resume record, and that the flag off leaves the tool exactly as it was
(docs/engineering/lucy-actions.md, flag `lucy.actions`)."""

from __future__ import annotations

import pytest
from weftai.schema.spec import object_schema, string_schema

from selecta.lucy import (
    cloud_actions,
    cloud_cards,
    cloud_facts,
    cloud_ops,
    cloud_prompt,
    cloud_settings,
    cloud_weft,
    policy,
)
from selecta.lucy.core import cards
from selecta.lucy.core.bundle import Builder


def test_ask_is_a_tier_a_turn_may_offer_but_never_runs_on_its_own():
    assert "ask" in policy.TIERS
    assert "ask" not in policy.AUTONOMOUS and "ask" not in policy.NEVER_TOOLS


def test_an_ask_operation_is_an_idempotent_write_that_waits_with_its_preview():
    b = Builder("test")
    seen = []
    made = b.define("thing.do", "Does it.", object_schema({"x": string_schema()}),
                    cloud_actions.ACTED, lambda run: {"message": "ok"}, tier="ask",
                    preview=lambda run: seen.append(run) or {"title": "Do it"})
    assert made.effects == "write" and made.approval == "always"
    assert made.annotations["idempotent"] is True and made.annotations["destructive"] is False
    assert made.preview is not None
    rule = b.define("thing.maybe", "Maybe.", object_schema({}), cloud_actions.ACTED,
                    lambda run: {"message": "ok"}, tier="ask",
                    approval=cloud_actions._ask_unless_auto)
    assert callable(rule.approval)
    with pytest.raises(ValueError, match="only an ask-tier"):
        b.define("thing.read", "Reads.", object_schema({}), cloud_actions.ACTED,
                 lambda run: {"message": "ok"}, tier="propose", approval="always")
    assert b.build().tier_of("thing.do") == "ask"


def test_auto_apply_lets_only_its_kinds_run_in_the_turn():
    on, off = type("Ctx", (), {"auto_apply": True})(), type("Ctx", (), {"auto_apply": False})()
    assert cloud_actions._ask_unless_auto({"input": {}, "ctx": on}) is False
    assert cloud_actions._ask_unless_auto({"input": {}, "ctx": off}) is True
    bundle = cloud_ops.bundle()
    for kind in cloud_actions.KINDS:
        operation = bundle.registry().get(cloud_actions.OP_OF.get(kind, kind))
        if kind in cloud_actions.AUTO_KINDS:
            assert callable(operation.approval), kind
        else:
            assert operation.approval == "always", kind
    assert {"mix.skipTo", "playback.moveTo", "room.open", "room.end", "room.requests",
            "songs.neverPlay", "songs.favourite", "transitions.rate"}.isdisjoint(
        cloud_actions.AUTO_KINDS)


def test_every_kind_is_an_ask_operation_with_card_words():
    bundle = cloud_ops.bundle()
    for kind in cloud_actions.KINDS:
        name = cloud_actions.OP_OF.get(kind, kind)
        assert bundle.tier_of(name) == "ask", kind
        assert cloud_actions.kind_of(name) == kind
        assert bundle.title_of(name) == cloud_cards.ACTION_STEP_TITLES[kind]
        assert kind in cloud_cards.ACTION_TITLES and kind in cloud_actions.PERMISSIONS
        options = cloud_cards.action_options(kind)
        assert options and options[0]["primary"] and all(
            one["id"] in ("apply", "after_this_song", "now", "save", "accept")
            for one in options)
        assert kind in cloud_actions.run.UNDO or kind in cloud_cards.NO_UNDO, kind
    assert [one["id"] for one in cloud_cards.action_options("mix.playNew")] == [
        "after_this_song", "now"]
    assert cloud_cards.action_options("mix.apply")[0]["label"] == "Apply"
    assert cloud_cards.action_options("mix.playNext")[0]["label"] == "Play next"


def test_a_waiting_step_shows_as_waiting_not_failed():
    assert cards.status_of({"status": "waiting"}) == "waiting"
    assert cards.status_of({"status": "error"}) == "failed"
    assert cloud_cards.skipped_words(
        "Held until step 'a' is approved or declined; writes run in order.") == (
        cloud_cards.WAITS_FOR_YOU)
    assert cloud_cards.skipped_words("Declined by the person.") == cloud_cards.DECLINED
    payload = cards.card_payload(cloud_ops.bundle(), None, {
        "id": "a", "operation": "mix.playNext", "status": "waiting", "count": None,
        "approval": {"id": "req1"}})
    assert payload["status"] == "waiting" and payload["approval"] == "req1"
    assert payload["title"] == "Asking you: play a song next"


def test_with_the_flag_off_the_tool_is_exactly_the_one_before():
    off = cloud_weft.binding(proposals_on=True)
    same = cloud_weft.binding(proposals_on=True, actions=False)
    on = cloud_weft.binding(proposals_on=True, actions=True)
    assert off.version == same.version and off.text.description == same.text.description
    assert not off.actions and on.actions and on.version != off.version
    for kind in cloud_actions.KINDS:
        name = cloud_actions.OP_OF.get(kind, kind)
        assert not off.include(cloud_ops.bundle().registry().get(name)), kind
    # the model is never shown the two operations the host writes after a proposal
    shown = [kind for kind in cloud_actions.KINDS
             if on.include(cloud_ops.bundle().registry().get(cloud_actions.OP_OF.get(kind,
                                                                                     kind)))]
    assert set(shown) == set(cloud_actions.KINDS) - cloud_actions.HOST_KINDS
    # proposals off: no actions either, and the tool is the proposals-off one
    quiet = cloud_weft.binding(proposals_on=False, actions=True)
    assert not quiet.actions
    assert quiet.version == cloud_weft.binding(proposals_on=False).version
    # a pinned version finds its tool again, actions and all
    assert cloud_weft.binding_for(on.version, True).actions


def test_the_prompt_says_an_action_waits_for_the_click_and_is_unchanged_when_off():
    facts = cloud_facts.defaults()
    before = cloud_prompt.plan_instructions(facts)
    assert before == cloud_prompt.plan_instructions(facts, actions=False)
    assert "waits for their click" not in before and "Not now" not in before
    acting = cloud_prompt.plan_instructions(facts, actions=True)
    assert "ask with an action" in acting and "waits for their click" in acting
    assert "never say it is done" in acting
    assert "apply mix changes without asking" not in acting
    auto = cloud_prompt.plan_instructions(facts, actions=True, auto_apply=True)
    assert "apply mix changes without asking" in auto and "Undo" in auto
    assert cloud_weft.prompt_version() == cloud_prompt.PLAN_PROMPT_VERSION
    assert cloud_weft.prompt_version(True) == cloud_prompt.PLAN_PROMPT_VERSION_ACTIONS
    # the plain tools' words never change with it
    assert cloud_prompt.instructions(facts) == cloud_prompt.INSTRUCTIONS
    assert "—" not in cloud_prompt.STATIC_TEXT


def test_without_the_account_mix_only_the_actions_that_leave_the_mix_alone_are_offered():
    every = cloud_weft.binding(proposals_on=True, actions=True)
    own = cloud_weft.binding(proposals_on=True, actions=True, account=False)
    assert own.actions and not own.account and own.version != every.version
    registry = cloud_ops.bundle().registry()
    shown = {kind for kind in cloud_actions.KINDS
             if own.include(registry.get(cloud_actions.OP_OF.get(kind, kind)))}
    assert shown == {"songs.neverPlay", "songs.favourite", "room.open", "room.end",
                     "room.requests", "playback.moveTo"}
    assert not shown & cloud_actions.ACCOUNT_KINDS
    # the reads and proposals are those of the tool with every action
    for operation in cloud_ops.bundle().operations:
        if cloud_ops.bundle().tier_of(operation.name) != "ask":
            assert own.include(operation) == every.include(operation), operation.name
    found = cloud_weft.binding_for(own.version, True)
    assert found.actions and not found.account
    # with the actions off, `account` changes nothing
    assert cloud_weft.binding(proposals_on=True, account=False).version == (
        cloud_weft.binding(proposals_on=True).version)
    facts = cloud_facts.defaults()
    words = cloud_prompt.plan_instructions(facts, actions=True, account=False, auto_apply=True)
    assert "ask with an action" in words and "move the music to another device" in words
    for mix_words in ("skip to a song", "steer the rest", "apply mix changes without asking",
                      "Play after this song", "gets a card in this chat to apply it"):
        assert mix_words not in words, mix_words
    assert cloud_weft.prompt_version(True, False) == (
        cloud_prompt.PLAN_PROMPT_VERSION_ACTIONS_OWN)
    assert "—" not in words


def test_the_auto_apply_setting_is_off_by_default_and_says_what_always_asks():
    assert "auto_apply" in cloud_settings.PHASES
    assert cloud_settings.DEFAULTS["phases"]["auto_apply"] is False
    words = cloud_settings.AUTO_APPLY_WORDS
    assert "without asking" in words and "always ask" in words and "Undo" in words


def test_a_resume_record_renames_each_reference_to_exactly_what_it_resolved_to():
    step = {"id": "next", "op": "mix.playNext", "input": {"song": "$found[2]"},
            "note": "Play it next"}
    track = {"id": 7, "title": "Ye", "artist": "Burna Boy", "album": None, "minutes": 4.0,
             "never_play": False, "where": "cloud", "bpm": None, "key": None, "energy": None,
             "genre": None, "family": None, "year": None}
    request = {"id": "r1", "stepId": "next", "operation": "mix.playNext",
               "input": {"song": {"type": "tracks", "count": 1, "items": [track]}},
               "requestedAt": 1}
    kept = cloud_actions.resume_record(step, request)
    assert kept["step"] == {"id": "next", "op": "mix.playNext", "input": {"song": "$seed_1"},
                            "note": "Play it next"}
    assert kept["seeds"] == {"seed_1": {"type": "tracks", "items": [track]}}
    assert kept["request"] == request
    plain = cloud_actions.resume_record(
        {"id": "a", "op": "mix.apply", "input": {"revision": "rev"}},
        {"id": "r2", "input": {"revision": "rev"}})
    assert plain["step"]["input"] == {"revision": "rev"} and plain["seeds"] == {}


def test_a_kept_seed_resolves_to_the_approved_input_exactly(monkeypatch):
    import asyncio
    import time

    from weftai import create_memory_plan_store, create_memory_store

    from selecta.lucy.cloud_port import Track

    # The approval request records every field of the song, as the model dumps it: a field
    # added to Track (b6ec6cb3 added blendable, intro_bars and outro_bars) is in both sides.
    track = Track(id=7, title="Ye", artist="Burna Boy", minutes=4.0, bpm=120.0, key="8A",
                  energy=3).model_dump()
    request = {"id": "r1", "stepId": "next", "operation": "mix.playNext",
               "input": {"song": {"type": "tracks", "count": 1, "items": [track]}},
               "requestedAt": int(time.time() * 1000)}
    kept = cloud_actions.resume_record(
        {"id": "next", "op": "mix.playNext", "input": {"song": "$found[1]"}}, request)
    store = create_memory_store()
    cloud_actions._seed(store, kept["seeds"])
    plans = create_memory_plan_store()
    plans.set(cloud_actions.SESSION, {"steps": [kept["step"]], "outcome": {"next": "waiting"},
                                      "approvals": {"next": request},
                                      "storedAt": time.time() * 1000})
    ran = []
    monkeypatch.setitem(cloud_actions.run.DO, "mix.playNext",
                        lambda env, args: ran.append(args) or {"message": "ok", "undo": None})
    monkeypatch.setattr(cloud_actions.run, "env_of", lambda ctx: None)
    ctx = cloud_actions.ActionCtx(data=None)
    runtime = cloud_ops.bundle().runtime(store=store, plans=plans)
    result = asyncio.run(runtime.execute({"rerun": "next", "steps": []}, {
        "ctx": ctx, "session": {"id": cloud_actions.SESSION}, "allowWrites": True,
        "decisions": {"r1": "approve"}}))
    assert result["steps"][0]["status"] == "ok", result["text"]
    assert ran == [{"song": 7}]
    assert ctx.action_results["next"]["message"] == "ok"


def test_a_steer_can_fill_a_number_of_minutes():
    """`mix.steer` with `minutes` adds songs until they fill that long (T-20261201-a46f): the
    steered songs in order, as many as reach it; a song with no length counts four minutes."""
    from selecta.lucy import cloud_actions_preview, cloud_actions_run

    pool = [{"id": 1, "duration_s": 180.0}, {"id": 2, "duration_s": 240.0},
            {"id": 3, "duration_s": None}, {"id": 4, "duration_s": 300.0}]
    assert cloud_actions_run.filled([1, 2, 3, 4], pool, 7) == [1, 2]
    assert cloud_actions_run.filled([1, 2, 3, 4], pool, 8) == [1, 2, 3]
    assert cloud_actions_run.filled([3, 4], pool, 4) == [3]
    assert cloud_actions_run.filled([1, 2], pool, 60) == [1, 2]  # all there is
    schema = next(spec for spec in cloud_actions.DEFINITIONS if spec[0] == "mix.steer")[2]
    assert "minutes" in str(schema)

    class Mix:
        def _mix_state(self, _env):
            return [], [1, 2], 0

    real = cloud_actions_preview._mix_state
    cloud_actions_preview._mix_state = Mix()._mix_state
    try:
        shown = cloud_actions_preview._steer(None, {"direction": "lift", "songs": 4,
                                                   "minutes": 30})
        plain = cloud_actions_preview._steer(None, {"direction": "calm", "songs": 3})
    finally:
        cloud_actions_preview._mix_state = real
    assert shown["summary"] == ("Adds songs after the song playing now, about 30 minutes of "
                                "them, that build up.")
    assert plain["summary"] == "Adds up to 3 songs after the song playing now that cool down."
