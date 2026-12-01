"""Routing a Lucy turn by its kind and its page (ADR-0490 phase 4, `selecta.lucy.core.routing`).

Two closed questions on `weftai.decisions`, each behind a gate that fails open to what every turn
did before: an everyday turn shown the common operations. With `lucy.hybrid_routing` on, the
routing map serves each kind on its own model; off (the default), every kind of a plan is still
served by that plan's one model.
"""

from __future__ import annotations

import pytest
from weftai.decisions import Answers

from selecta import flags
from selecta.ai import registry
from selecta.ai.registry import (
    DEFAULT_DEPLOYMENTS,
    DEFAULT_ROUTING,
    HYBRID_ROUTING,
    RequestClass,
    Tier,
)
from selecta.ai.routing import choose
from selecta.lucy import cloud_ops, cloud_route, cloud_weft
from selecta.lucy.core import routing
from selecta.lucy.core.routing import RuleDecider, Signals
from selecta.persistence import transaction

DEPLOYMENTS = {deployment.id: deployment for deployment in DEFAULT_DEPLOYMENTS}
SLICES = {"rooms": frozenset({"room.requests"}), "edit": frozenset({"seams.audit"})}


def routed(text: str = "", surface: str | None = None, *, rerun: bool = False,
           slices=SLICES, decider=None) -> routing.Route:
    return routing.route(Signals(text=text, surface=surface, rerun=rerun), slices=slices,
                         decider=decider or cloud_route.DECIDER)


@pytest.mark.parametrize(("text", "kind", "asked"), [
    ("what's playing next?", routing.QUICK, RequestClass.QUICK),
    ("swap the third song for something calmer", routing.STEER, RequestClass.EVERYDAY),
    ("Make me a 45 minute mix to dance to", routing.PLAN, RequestClass.PLANNING),
    ("Plan a three hour mix for my wedding", routing.DEEP_PLAN, RequestClass.DEEP_PLAN),
])
def test_each_kind_of_message_is_routed_as_cloud_classes_it(text, kind, asked):
    found = routed(text)
    assert (found.turn_class, found.request_class, found.sure) == (kind, asked, True)
    assert found.model and found.slice == ""


def test_a_card_rerun_needs_no_model_at_all():
    found = routed("Make me a 45 minute mix", rerun=True)
    assert found.turn_class == routing.RERUN and found.request_class is None
    assert not found.model


def test_an_unsure_or_silent_decider_fails_open_to_an_everyday_turn():
    unsure = RuleDecider(lambda _text: (routing.DEEP_PLAN, 0.4))
    found = routed("a long party", decider=unsure)
    assert (found.turn_class, found.request_class, found.sure) == (
        routing.STEER, RequestClass.EVERYDAY, False)

    class Broken:
        async def decide(self, state, questions):
            raise RuntimeError("a decider must not raise, and if it does nothing breaks")

    assert routed("what's next?", decider=Broken()).turn_class == routing.STEER

    class Silent:
        async def decide(self, state, questions):
            return Answers()

    silent = routed("what's next?", "rooms", decider=Silent())
    assert (silent.turn_class, silent.slice) == (routing.STEER, "")
    raising = RuleDecider(lambda _text: 1 / 0)
    assert routed("anything", decider=raising).turn_class == routing.STEER


def test_a_page_with_operations_of_its_own_gets_its_slice_and_no_other_page_does():
    assert routed("weave the requests in", "rooms").slice == "rooms"
    assert routed("weave the requests in", "listen").slice == ""
    assert routed("weave the requests in", None).slice == ""
    assert routed("weave the requests in", "rooms", slices={}).slice == ""  # flag off


def test_a_slice_adds_only_its_own_operations():
    class Op:
        def __init__(self, name: str) -> None:
            self.name = name

    names = ["tracks.search", "room.requests", "seams.audit"]
    for chosen, expected in [("", ["tracks.search"]),
                             ("rooms", ["tracks.search", "room.requests"]),
                             ("edit", ["tracks.search", "seams.audit"])]:
        include = routing.include_with(lambda _op: True, SLICES, chosen)
        assert [name for name in names if include(Op(name))] == expected
    narrow = routing.include_with(lambda op: op.name != "room.requests", SLICES, "rooms")
    assert not narrow(Op("room.requests"))  # the base predicate still has the last word


def test_the_questions_are_atomic_closed_and_can_abstain():
    batch = routing.questions(["rooms"])
    turn, page = batch.questions
    assert turn.options == routing.TURN_CLASSES and turn.abstain == "unsure"
    assert page.options == ("rooms", "none") and page.abstain == "unsure"
    assert all(question.prompt.count("?") == 1 for question in batch.questions)
    assert len(routing.questions([]).questions) == 1


def test_cloud_offers_room_operations_only_on_the_rooms_slice():
    common = cloud_weft.binding(proposals_on=True, dialect="loose", ops="trimmed")
    rooms = cloud_weft.binding(proposals_on=True, dialect="loose", ops="trimmed",
                               slice=cloud_ops.ROOM_SLICE)
    offered = {op.name for op in cloud_ops.bundle().operations if rooms.include(op)}
    assert cloud_ops.ROOM_ONLY <= offered
    assert not any(common.include(op) for op in cloud_ops.bundle().operations
                   if op.name in cloud_ops.ROOM_ONLY)
    assert "room.requests" not in common.text.description
    assert common.version != rooms.version
    # a turn admitted on the rooms slice finds the same tool again from its pinned version
    assert cloud_weft.binding_for(rooms.version, True).slice == cloud_ops.ROOM_SLICE
    assert cloud_weft.binding(proposals_on=True, slice="nowhere").slice == ""


# The routing map ------------------------------------------------------------------------------


@pytest.fixture
def hybrid():
    flags.use("+lucy.cloud_conversation +cloud.local_media +lucy.hybrid_routing")
    yield
    flags.use(None)


def test_by_default_free_and_standard_have_one_model_and_premium_routes_by_kind():
    assert not registry.hybrid_routing_on()
    assert registry.default_routing() is DEFAULT_ROUTING
    for tier, chain in {"free": "haiku-low", "standard": "sonnet-medium"}.items():
        assert {ids[0] for ids in DEFAULT_ROUTING[tier].values()} == {chain}
    # Premium by turn class in every build since 2026-11-30, the same map the flag gives it
    assert DEFAULT_ROUTING["premium"] == HYBRID_ROUTING["premium"]


def test_the_hybrid_map_routes_each_kind_down_never_up(hybrid):
    assert registry.default_routing() is HYBRID_ROUTING
    registry.validate_routing_map(HYBRID_ROUTING, DEPLOYMENTS, require_eval=False)
    version = registry.RoutingVersion(1, registry.normalise_map(HYBRID_ROUTING))
    model = {(tier, kind): choose(DEPLOYMENTS, version, tier, kind, "w").deployment
             for tier in Tier for kind in RequestClass}
    for tier in Tier:
        quick = model[(tier, RequestClass.QUICK)]
        # a quick lookup is cheap by its model and its effort; thinking is never switched off
        assert (quick.model_id, quick.effort) == ("claude-haiku-5-5", "low")
    assert {d.model_id for (tier, _kind), d in model.items() if tier is Tier.FREE} == {
        "claude-haiku-5-5"}
    for tier in (Tier.STANDARD, Tier.PREMIUM):
        for kind in (RequestClass.EVERYDAY, RequestClass.PLANNING):
            assert model[(tier, kind)].model_id == "claude-sonnet-5-5"
    assert model[(Tier.STANDARD, RequestClass.DEEP_PLAN)].model_id == "claude-sonnet-5-5"
    assert model[(Tier.PREMIUM, RequestClass.DEEP_PLAN)].model_id == "claude-opus-5-5"


def test_cloud_admits_the_class_the_rules_give_with_routing_on_or_off(hybrid, cloud_engine):
    text = "Plan a three hour mix for my wedding"
    with transaction(cloud_engine) as conn:
        found, asked = cloud_route.route(conn, "w", None, text)
        assert (found.turn_class, asked) == (routing.DEEP_PLAN, RequestClass.DEEP_PLAN)
        flags.use("+lucy.cloud_conversation +cloud.local_media")
        _found, off = cloud_route.route(conn, "w", None, "what's next?")
        assert off is RequestClass.QUICK  # off: exactly `request_class`, served by one model


def test_switching_routing_moves_an_untouched_map_both_ways_and_keeps_an_admins(cloud_engine):
    with transaction(cloud_engine) as conn:
        registry.seed_defaults(conn)
        assert registry.active_routing(conn).map == registry.normalise_map(DEFAULT_ROUTING)
    flags.use("+lucy.hybrid_routing")
    try:
        with transaction(cloud_engine) as conn:
            assert registry.seed_defaults(conn).routing_version == 2
            assert registry.active_routing(conn).map == registry.normalise_map(HYBRID_ROUTING)
    finally:
        flags.use(None)
    with transaction(cloud_engine) as conn:
        assert registry.seed_defaults(conn).routing_version == 3
        assert registry.active_routing(conn).map == registry.normalise_map(DEFAULT_ROUTING)
        chosen = registry.normalise_map(HYBRID_ROUTING)
        chosen["premium"]["everyday"] = ["opus-high"]
        registry.create_routing_version(conn, chosen, "staff", "Opus for Premium everyday",
                                        activate=True, require_eval=False)
    flags.use("+lucy.hybrid_routing")
    try:
        with transaction(cloud_engine) as conn:
            assert registry.seed_defaults(conn).routing_version is None
            assert registry.active_routing(conn).map == chosen
    finally:
        flags.use(None)
