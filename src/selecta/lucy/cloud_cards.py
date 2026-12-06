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
WAITS_FOR_YOU = "it waits for your answer on an earlier step"
DECLINED = "you said no to it"
"""Why a step never ran. Each follows the page's own "Skipped because"."""


def skipped_words(reason: Any) -> str | None:
    """Why a step was skipped or stopped, for the person, from the runtime's own reason (which
    names the step it depended on). None when the step was not skipped."""
    if not reason:
        return None
    said = str(reason).casefold()
    if "waiting for approval" in said or "held until" in said:
        return WAITS_FOR_YOU
    if "declined by the person" in said:
        return DECLINED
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


# Action cards (`cloud_actions`, flag `lucy.actions`) ---------------------------------------------
# What each kind of action is called on its card, the step card's title while it waits, and its
# buttons. The page draws only these words; the operation names stay out of sight.

ACTION_TITLES: dict[str, str] = {
    "mix.apply": "Change your mix",
    "mix.playNew": "Play a new mix",
    "mix.saveDraft": "Save as a draft",
    "mix.playNext": "Play a song next",
    "mix.skipTo": "Skip to a song",
    "mix.steer": "Steer the rest of your mix",
    "mix.transition": "Change a transition",
    "mix.lock": "Keep a song in place",
    "songs.neverPlay": "Never play these songs",
    "songs.favourite": "Favourite these songs",
    "transitions.rate": "Rate a transition",
    "room.open": "Open a room",
    "room.end": "End your room",
    "room.requests": "Answer room requests",
    "playback.moveTo": "Move the music",
}
"""The card headline for each kind; an action's own `title` may say more (its song or room)."""

ACTION_STEP_TITLES: dict[str, str] = {
    kind: f"Asking you: {title[0].lower()}{title[1:]}" for kind, title in ACTION_TITLES.items()
}
"""The step card's title for an action step: it asks, it does not do."""

OPTION_LABELS: dict[str, str] = {
    "apply": "Apply",
    "after_this_song": "Play after this song",
    "now": "Play now",
    "save": "Save",
    "accept": "Accept",
}

ACCEPT_LABELS: dict[str, str] = {
    "mix.playNext": "Play next",
    "mix.skipTo": "Skip to it",
    "mix.steer": "Steer",
    "mix.transition": "Use this move",
    "mix.lock": "Keep it there",
    "songs.neverPlay": "Never play",
    "songs.favourite": "Favourite",
    "transitions.rate": "Rate it",
    "room.open": "Open the room",
    "room.end": "End the room",
    "room.requests": "Answer them",
    "playback.moveTo": "Move the music",
}
"""The main button of a kind whose one option is `accept`, in the kind's own words."""

STALE_WORDS = "Your mix changed since. Ask Lucy to redo it."
"""A mix action refused because the mix is no longer the one it was made against."""
CHANGED_WORDS = "This changed since Lucy asked. Ask Lucy to redo it."
"""Any other action refused because what it changes is no longer as it was."""
NOT_LATEST = ("Your mix has changed since, so this can't be undone here. Undo in the editor, "
              "or ask Lucy.")
REPLACED_UNDO = "A later change replaced this one, so it can't be undone here."
NO_UNDO: dict[str, str] = {
    "mix.skipTo": "Skipping can't be undone; ask Lucy to go back to a song.",
    "room.end": "An ended room can't be opened again; open a new one.",
    "room.requests": "A guest's song once answered can't be taken back here.",
    "playback.moveTo": "Nothing was playing on another device, so there is nowhere to move "
                       "the music back to.",
}
"""Why a kind has no Undo, said on its card."""


def action_options(kind: str) -> list[dict[str, Any]]:
    """The buttons of an action card, the main one first."""
    if kind == "mix.apply":
        ids = ["apply"]
    elif kind == "mix.playNew":
        ids = ["after_this_song", "now"]
    elif kind == "mix.saveDraft":
        ids = ["save"]
    else:
        ids = ["accept"]
    return [{"id": one, "primary": at == 0,
             "label": ACCEPT_LABELS.get(kind, OPTION_LABELS[one]) if one == "accept"
             else OPTION_LABELS[one]}
            for at, one in enumerate(ids)]


def action_title(kind: str, about: str | None = None) -> str:
    """An action's headline: the kind's own words, and what it is about when that is short."""
    title = ACTION_TITLES.get(kind, "Do this")
    shown = policy.clean_text(about, 120) if about else ""
    return f"{title}: {shown}" if shown else title


__all__ = ["ACCEPT_LABELS", "ACTION_STEP_TITLES", "ACTION_TITLES", "CHANGED_WORDS",
           "DID_NOT_WORK", "EARLIER_FAILED", "EARLIER_SKIPPED", "NOT_FOLLOWED", "NOT_LATEST",
           "NOT_REACHED", "NO_UNDO", "NO_VIEW", "OPTION_LABELS", "REPLACED_UNDO", "STALE_WORDS",
           "STOPPED", "action_options", "action_title", "bare", "family", "for_person",
           "listed", "skipped_words"]
