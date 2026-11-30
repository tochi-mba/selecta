"""Which "Ask Lucy here" hooks a page shows (ADR-0490 phase 5, flag `lucy.page_hooks`).

Each hook is one closed question about the page ("is something playing to steer from?"),
answered from the page's context by the host's own rules, never a model, in one round
(`weftai.decisions.Batch`). Each answer passes a `Gate` that fails closed to "no hook": an
unanswered or unsure question shows nothing, which is what the page did before hooks. A page
shows at most `MOST` hooks, in the order below.

The answer is only ids: the page words each hook itself (`web/src/lucy/hooks.ts`), with the
names it already shows. Nothing here reads the database, and a hook only fills Lucy's box with
words and the page's context: the turn it starts checks every id as any turn does.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from weftai.decisions import Answer, Answers, Batch, Gate, noul

from selecta.lucy.page_context import PageContext

MOST = 2
GATE = Gate(threshold=0.6, fail_open=False)
"""Below this a hook is not shown: the page as it was."""


@dataclass(frozen=True)
class Hook:
    id: str
    surface: str
    prompt: str
    sure: Callable[[PageContext], float]
    """How sure the rules are that this hook helps on this page, 0 to 1."""


def _playing(page: PageContext) -> float:
    return 0.9 if page.playing_song_id is not None else 0.0


def _seam(page: PageContext) -> float:
    return 0.9 if page.selected_seam_index is not None else 0.0


def _no_seam(page: PageContext) -> float:
    return 0.8 if page.selected_seam_index is None else 0.0


def _picked(page: PageContext) -> float:
    return 0.9 if len(page.selected()) >= 2 else 0.0


def _room(page: PageContext) -> float:
    return 0.9 if page.room_id else 0.0


def _always(_page: PageContext) -> float:
    return 0.7


HOOKS: Sequence[Hook] = (
    Hook("listen_steer", "listen", "Is a song playing that Lucy could steer the next ones from?",
         _playing),
    Hook("listen_bridge", "listen", "Is there a next transition Lucy could smooth?", _playing),
    Hook("edit_seam", "edit", "Does the page point at one transition to look at?", _seam),
    Hook("edit_audit", "edit", "Is this a mix whose transitions Lucy could check?", _no_seam),
    Hook("library_sequence", "library", "Are two or more songs selected to put in order?",
         _picked),
    Hook("library_tidy", "library", "Is this a library Lucy could check for tidying?", _always),
    Hook("rooms_weave", "rooms", "Is a room open whose requests Lucy could weave in?", _room),
    Hook("rooms_energy", "rooms", "Is a room open whose energy Lucy could keep up?", _room),
)


def questions(surface: str) -> Batch:
    batch = Batch()
    for hook in HOOKS:
        if hook.surface == surface:
            batch.add(noul(hook.id, hook.prompt))
    return batch


def _answers(page: PageContext, batch: Batch) -> Answers:
    found = []
    by_id = {hook.id: hook for hook in HOOKS}
    for question in batch.questions:
        try:
            sure = min(1.0, max(0.0, float(by_id[question.id].sure(page))))
        except Exception:  # noqa: BLE001 - an unanswered question shows no hook
            continue
        found.append(Answer(question.id, "noul", sure >= 0.5, max(sure, 1.0 - sure)))
    return Answers(found)


def shown(page: PageContext | None) -> list[str]:
    """The hooks this page shows, by id, best first."""
    surface = page.known_surface if page is not None else None
    if page is None or surface is None:
        return []
    batch = questions(surface)
    answers = _answers(page, batch)
    return [question.id for question in batch.questions
            if GATE.decide(answers, question.id, True)][:MOST]


__all__ = ["GATE", "HOOKS", "MOST", "Hook", "questions", "shown"]
