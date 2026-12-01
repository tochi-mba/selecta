"""Which slice of a bundle a turn is shown, and which kind of model answers it (ADR-0490 ph. 4).

Two closed questions are asked of every turn, in one round trip (`weftai.decisions.Batch`):

- `turn_class`: a quick lookup, mixing and steering, a whole-mix plan, a deep plan, or a card
  rerun. The class picks the model through the routing map (`selecta.ai.registry`): quick
  lookups on the small model at low effort, mixing and steering on the middle one, deep plans
  on the largest where the plan has it, and a card rerun on no model at all.
- `surface_slice`: which page's own operations the turn is offered beside the common ones
  (`Bundle.bound(include=...)`). A page with no operations of its own adds none, so most turns
  are shown exactly the tool they always were.

The answers come from a `Decider`. The one here, `RuleDecider`, answers from the words and the
page with the host's own rules and never calls a model, so routing costs nothing and is the
same every time; a model-backed decider can replace it behind the same questions. Each answer
passes a `Gate` that fails open: an unanswered or unsure question gives the verdict that means
"do what the code did before", an everyday turn on the common operations.

Nothing here keeps state, reads a database or knows a profile's operation names: the host
passes its slices (surface to operation names) and its classifier.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from weftai.decisions import Answer, Answers, AnyQuestion, Batch, Gate, choice

from selecta.ai.registry import RequestClass

QUICK, STEER, PLAN, DEEP_PLAN, RERUN = "quick", "steer", "plan", "deep_plan", "rerun"
TURN_CLASSES = (QUICK, STEER, PLAN, DEEP_PLAN, RERUN)
UNSURE = "unsure"
NO_SLICE = "none"

REQUEST_CLASS: Mapping[str, RequestClass | None] = {
    QUICK: RequestClass.QUICK,
    STEER: RequestClass.EVERYDAY,
    PLAN: RequestClass.PLANNING,
    DEEP_PLAN: RequestClass.DEEP_PLAN,
    RERUN: None,
}
"""A turn class as the routing map's request class. None: no model answers it."""
FROM_REQUEST_CLASS: Mapping[RequestClass, str] = {
    one: name for name, one in REQUEST_CLASS.items() if one is not None}

TURN_GATE = Gate(threshold=0.6, fail_open=STEER)
"""Below this the turn is an everyday one: what every turn was before routing."""
SLICE_GATE = Gate(threshold=0.5, fail_open=NO_SLICE)
"""Below this the turn gets the common operations only."""

Classify = Callable[[str], tuple[str, float]]
"""The host's rule for a message's words: a turn class and how sure it is, 0 to 1."""


def questions(surfaces: Sequence[str]) -> Batch:
    """The turn's two questions. `surfaces` are the pages with operations of their own."""
    batch = Batch().add(choice(
        "turn_class", "Which kind of Lucy turn does this message ask for?",
        list(TURN_CLASSES), abstain=UNSURE,
        criteria="quick: a short lookup question; steer: change or play what is there; "
                 "plan: a whole new mix; deep_plan: a long mix or a whole event; rerun: a "
                 "saved plan run again from its card, with no new words."))
    if surfaces:
        batch.add(choice(
            "surface_slice", "Which page's own operations does this turn need?",
            [*surfaces, NO_SLICE] if NO_SLICE not in surfaces else list(surfaces),
            abstain=UNSURE))
    return batch


@dataclass(frozen=True)
class Signals:
    """What a turn is routed on. Everything here is already the host's own reading."""

    text: str = ""
    surface: str | None = None
    rerun: bool = False

    def state(self) -> str:
        return json.dumps({"text": self.text, "surface": self.surface, "rerun": self.rerun},
                          sort_keys=True)

    @classmethod
    def from_state(cls, state: str) -> Signals:
        try:
            raw = json.loads(state)
        except (TypeError, ValueError):
            return cls()
        if not isinstance(raw, dict):
            return cls()
        surface = raw.get("surface")
        return cls(text=str(raw.get("text") or ""),
                   surface=surface if isinstance(surface, str) else None,
                   rerun=raw.get("rerun") is True)


class RuleDecider:
    """Answers the routing questions from the host's own rules; never a model, never raises.

    `classify` reads the words (the host's rules, for Cloud `cloud_words.request_class`). A card
    rerun is always a rerun. The slice is the page's own when it has operations of its own: the
    page's word is enough, since a slice only offers reads of the account's own data."""

    def __init__(self, classify: Classify) -> None:
        self.classify = classify

    def answer(self, signals: Signals, asked: Sequence[AnyQuestion]) -> Answers:
        try:
            return Answers([one for one in (self._one(signals, q) for q in asked) if one])
        except Exception:  # noqa: BLE001 - a decider must not raise: unanswered fails open
            return Answers()

    def _one(self, signals: Signals, question: AnyQuestion) -> Answer | None:
        if question.id == "turn_class":
            if signals.rerun:
                return Answer("turn_class", "choice", RERUN, 1.0, {RERUN: 1.0})
            name, sure = self.classify(signals.text)
            if name not in TURN_CLASSES or name == RERUN:
                return Answer("turn_class", "choice", UNSURE, 1.0, {UNSURE: 1.0})
            sure = min(1.0, max(0.0, float(sure)))
            return Answer("turn_class", "choice", name, sure, {name: sure})
        if question.id == "surface_slice":
            options = getattr(question, "options", ())
            if signals.surface in options:
                return Answer("surface_slice", "choice", signals.surface, 1.0,
                              {signals.surface: 1.0})
            return Answer("surface_slice", "choice", NO_SLICE, 1.0, {NO_SLICE: 1.0})
        return None

    async def decide(self, state: str, asked: Sequence[AnyQuestion]) -> Answers:
        return self.answer(Signals.from_state(state), asked)


@dataclass(frozen=True)
class Route:
    """One turn's route: its class, the request class it is routed as (None: no model), the
    page slice it is shown ("" for the common operations), and whether each answer cleared
    its gate (False means it fell back to what the code did before)."""

    turn_class: str
    request_class: RequestClass | None
    slice: str
    sure: bool
    slice_sure: bool

    @property
    def model(self) -> bool:
        """Whether a model answers this turn at all."""
        return self.request_class is not None


def _ask(decider: Any, signals: Signals, batch: Batch) -> Answers:
    """The decider's answers now. The rule decider is asked directly; any other decider is
    asked on a loop of its own (the routes that admit a turn run on worker threads)."""
    if isinstance(decider, RuleDecider):
        return decider.answer(signals, batch.questions)
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        try:
            return asyncio.run(batch.ask(decider, signals.state()))
        except Exception:  # noqa: BLE001 - routing never fails a turn
            return Answers()
    return Answers()  # inside a running loop: decide as before rather than block it


def route(signals: Signals, *, slices: Mapping[str, frozenset[str]] | None = None,
          decider: Any) -> Route:
    """Where this turn goes. `slices` maps a surface to the operations only it adds."""
    surfaces = sorted(slices or {})
    batch = questions(surfaces)
    answers = _ask(decider, signals, batch)
    answered = answers.choice("turn_class", UNSURE)
    turn_class = TURN_GATE.decide(answers, "turn_class", answered)
    if turn_class not in TURN_CLASSES:
        turn_class = TURN_GATE.fail_open
    picked = answers.choice("surface_slice", NO_SLICE) if surfaces else NO_SLICE
    slice_name = SLICE_GATE.decide(answers, "surface_slice", picked) if surfaces else NO_SLICE
    if slice_name not in (slices or {}):
        slice_name = NO_SLICE
    return Route(
        turn_class=turn_class, request_class=REQUEST_CLASS[turn_class],
        slice="" if slice_name == NO_SLICE else slice_name,
        sure=turn_class == answered, slice_sure=slice_name == picked,
    )


def include_with(base: Callable[[Any], bool], slices: Mapping[str, frozenset[str]],
                 chosen: str) -> Callable[[Any], bool]:
    """`base` narrowed to the common operations plus the chosen slice's own: an operation that
    belongs to some page's slice is offered only on that page."""
    owned = frozenset().union(*slices.values()) if slices else frozenset()
    extra = slices.get(chosen, frozenset()) if chosen else frozenset()

    def include(operation: Any) -> bool:
        if operation.name in owned and operation.name not in extra:
            return False
        return base(operation)

    return include


__all__ = ["DEEP_PLAN", "FROM_REQUEST_CLASS", "PLAN", "QUICK", "REQUEST_CLASS", "RERUN",
           "SLICE_GATE", "STEER", "TURN_CLASSES", "TURN_GATE", "Route", "RuleDecider",
           "Signals", "include_with", "questions", "route"]
