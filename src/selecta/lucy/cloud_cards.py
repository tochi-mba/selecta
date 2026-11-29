"""What a plan step's activity card says to the person, in Cloud (ADR-0490).

A step's result is written for the model. Its error may name an operation, a field or a stored
result; its notices may tell the model what to do next; and it counts how many items the model
was shown. A card is read by a person, so `for_person` puts the person's words in the places
of a card that hold sentences, and takes out what only the model needs:

- **A step that did not work** says the operation's own plain sentence when it has one for the
  person (`cloud_port.Refused.person`), else one of two sentences written here: the steps
  could not be followed at all (`NOT_FOLLOWED`), or this one did not work (`DID_NOT_WORK`).
- **A step that never ran** says why in words that follow "Skipped because".
- **Notices** are only the ones written for a person (`cloud_port.Said.person`).
- **The count** is the whole result. How many of them the model was shown is left out: a Cloud
  card draws no list, so "showing 30 of 400" would read as if only 30 were looked at.
- **The mini view** is the plain one while the card carries nothing to draw, so a card never
  says "0 songs" or "unknown" about a result it simply was not given.

Only sentences written for a person reach a card. What the model is told does not change, and
the card's `op` stays the operation's name, which the page keeps out of sight (it is how a turn
is measured, `tools/lucy_eval_metrics.py`).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from selecta.lucy import policy

NOT_FOLLOWED = ("SelectaDJ could not follow these steps as Lucy wrote them, so none of them "
                "ran.")
"""A plan that was refused before anything ran: every step of it gets this."""
DID_NOT_WORK = "SelectaDJ could not do this step the way Lucy asked for it."
"""A step that ran and failed for a reason only the model can act on."""
NO_VIEW = "other"
"""The card family whose mini view draws nothing it was not given (`LucyVisuals.tsx`)."""

EARLIER_FAILED = "an earlier step did not work"
EARLIER_SKIPPED = "an earlier step was skipped"
STOPPED = "the work was stopped"
NOT_REACHED = "the steps before it did not finish"
"""Why a step never ran. Each follows the page's own "Skipped because"."""


def skipped_words(reason: Any) -> str | None:
    """Why a step was skipped or stopped, for the person, from the runtime's own reason (which
    names the step it depended on). None when the step was not skipped."""
    if not reason:
        return None
    said = str(reason).casefold()
    if "cancel" in said or "abort" in said:
        return STOPPED
    if "was skipped" in said:
        return EARLIER_SKIPPED
    if "failed" in said:
        return EARLIER_FAILED
    return NOT_REACHED


def family(payload: dict) -> str:
    """The family a card is drawn with: its own while it has something to draw, else the plain
    one."""
    if not payload.get("visual"):
        return NO_VIEW
    return payload.get("family") or NO_VIEW


def for_person(payload: dict, *, refusal: str | None = None,
               notices: Iterable[str] = ()) -> dict:
    """A step's card for the person: `payload` as the runtime made it, with the person's words.

    `refusal` is the sentence the step's own operation left for the person when it refused, or
    the host's when the steps never ran; `notices` are the ones written for a person. Neither
    is looked for in `payload`, whose sentences were written for the model."""
    card = dict(payload)
    status = card.get("status")
    if status == "failed":
        card["error"] = policy.clean_text(refusal, 400) if refusal else DID_NOT_WORK
    elif "error" in card:
        card["error"] = None
    if "skipped_because" in card or status in ("skipped", "cancelled"):
        card["skipped_because"] = skipped_words(card.get("skipped_because"))
    card["notices"] = [policy.clean_text(words, 300) for words in notices if words]
    if "returned" in card:
        card["returned"] = None
    if "capped" in card:
        card["capped"] = False
    card["family"] = family(card)
    return card


def bare(payload: dict) -> dict:
    """The least a card can say: what the step is and how it ended, with none of the runtime's
    own sentences. For a card `for_person` could not make, so that a fault in the card's words
    can neither end a turn nor put the model's words on the page."""
    status = payload.get("status")
    count = payload.get("count")
    return {
        "op": payload.get("op"), "family": NO_VIEW, "title": payload.get("title"),
        "status": status, "attempt": payload.get("attempt", 1),
        "count": count if isinstance(count, int) and not isinstance(count, bool) else None,
        "note": None, "notices": [], "visual": {},
        "error": DID_NOT_WORK if status == "failed" else None,
    }


def listed(step: dict) -> dict:
    """One step of `plan.started`, as the page first draws its card."""
    return {**step, "family": family(step)}


__all__ = ["DID_NOT_WORK", "EARLIER_FAILED", "EARLIER_SKIPPED", "NOT_FOLLOWED", "NOT_REACHED",
           "NO_VIEW", "STOPPED", "bare", "family", "for_person", "listed", "skipped_words"]
