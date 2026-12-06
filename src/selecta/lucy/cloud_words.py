"""What Cloud Lucy says and notes around a turn (ADR-0476): which kind of turn the words ask
for, the built-in answer when no model runs, the limit and plan-change sentences, the short
note of tool work an answer keeps for later turns, and the follow-up asks.

Split out of `cloud_agent` (ADR-0490, LR-0490-04); `cloud_agent` still exports these names.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import sqlalchemy as sa

from selecta.ai import usage_units, usage_windows
from selecta.ai.allowance import month_resets_at
from selecta.ai.registry import RequestClass
from selecta.ai.schema import ai_runs
from selecta.billing import plans
from selecta.lucy import cloud_limits, cloud_tools, cloud_world
from selecta.persistence import db_now, transaction

if TYPE_CHECKING:
    from selecta.lucy.cloud_agent import Job

CUT_OFF = ("(Your last reply was cut off before you finished. Think briefly, then answer "
           "or make the proposal now, in few words.)")
LAST_ROUND = ("\n(This is your last round of work for this message: answer now, and make the "
              "proposal if you have the songs for it.)")
NOTE_CHARS = 700
# A length is a number and a unit that ends there: "2 hours", "90min", "2h30", never "2 house
# tracks" or "10 minor-key songs" (the unit must not run on into another word). The words are
# English and, for the languages people most often write to Lucy in besides it, Spanish, French,
# Portuguese, German and Italian (to-do T-20261125-0eb4); in any other language a turn is an
# everyday one, which never refuses anyone (a used-up allowance steps down).
_HOURS = r"(?:hours?|hrs?|h|horas?|heures?|stunden?|std|ore|ora)(?![^\W\d_])"
_MINUTES = r"(?:minutes?|mins?|minutos?|minuten?|minuti)(?![^\W\d_])"
_MAKE = (r"make|build|create|plan|start"
         r"|haz|hazme|hacer|crea|créame|creame|arma|ármame|armame|prepara|prepárame|preparame"
         r"|fais|faire|crée|créer|prépare|préparer|planifie"
         r"|faz|faça|faca|fazer|cria|crie|criar|monta|monte|montar|prepare"
         r"|mach|mache|machen|erstell|erstelle|erstellen|bau|baue|plane"
         r"|fai|fammi|creami|preparami|pianifica")
_MIX = (r"mix|set|playlist|mezcla|sesión|sesion|lista|mélange|melange|liste|sessão|sessao"
        r"|mistura|mischung|scaletta")
PLANNING = re.compile(
    rf"\b(?:{_MAKE})\b.{{0,40}}\b(?:{_MIX})\b"
    rf"|\b\d+(?:\.\d+)?[\s-]*(?:{_HOURS}|{_MINUTES})",
    re.IGNORECASE,
)
_COUNT = {name: number for number, name in enumerate(
    "one two three four five six seven eight nine ten eleven twelve".split(), start=1)}
ASKED_HOURS = re.compile(
    rf"\b(\d+(?:\.\d+)?|{'|'.join(_COUNT)})[\s-]*{_HOURS}", re.IGNORECASE)
ASKED_MINUTES = re.compile(rf"\b(\d+(?:\.\d+)?)[\s-]*{_MINUTES}", re.IGNORECASE)
LONG_EVENT = re.compile(
    r"\b(all[\s-]night(?:er)?|all[\s-]day|(?:whole|entire) (?:night|evening|day|party|event)"
    r"|wedding|festival|boda|mariage|casamento|hochzeit|matrimonio|toda la noche"
    r"|toute la nuit|noite toda|noite inteira|ganze nacht|tutta la notte)\b",
    re.IGNORECASE,
)
DEEP_PLAN_MINUTES = 120
"""A whole new mix this long or longer, or for a named long event, is a deep plan."""
QUESTION = re.compile(
    r"^\W*(?:what|whats|who|whos|whose|which|when|where|how\s+(?:long|many|much)"
    # a word that only opens a question (an unaccented "que" or "cuando" also opens requests)
    r"|qué|quién|cuál|cuándo|dónde|cuánt[oa]s?"
    r"|quoi|qui|quel(?:le)?s?|quand|où|combien|c'est\s+quoi|qu'est-ce"
    r"|o\s+que|qual|quais|quem|quando|onde|quant[oa]s?"
    r"|was\s+(?:ist|läuft|kommt|spielt)|wer|welche[rsnm]?|wann|wo|wie\s+(?:lange|viele?)"
    r"|cosa|che\s+cosa|chi|qual[ei]|dove)(?!\w)",
    re.IGNORECASE,
)
QUICK_WORDS = 8
"""A question this short that asks for no new mix is a quick turn."""

# Lucy is never described in turns, whichever allowance the account is on (ADR-0484 rule 4):
# a failed message is given back on both, so "any of your allowance" is true on both.
BUSY_WORDS = ("Lucy is busy right now. Try again in a moment; this didn't use any of your "
              "allowance, and your mixes and music are unaffected.")
DOWN_WORDS = ("Lucy can't answer right now because of a problem on SelectaDJ's side. Your "
              "mixes and music are safe, and this didn't use any of your allowance.")


def asked_minutes(text: str) -> float:
    """The longest length the words ask for, in minutes: "2 hours 30 min" is 150, "three hour"
    is 180, and words that name no length are 0."""
    hours = [float(_COUNT.get(found.lower()) or found) for found in ASKED_HOURS.findall(text)]
    minutes = [float(found) for found in ASKED_MINUTES.findall(text)]
    return max(hours, default=0.0) * 60 + max(minutes, default=0.0)


def request_class(text: str | None) -> RequestClass:
    """Which of the four kinds of turn the plans sell these words ask for (ADR-0404).

    - A whole new mix, or anything naming a length, is a planning turn; one of two hours or
      more, or for a long event (a wedding, a festival, all night), is a deep plan.
    - A short question that asks for no new mix ("what's playing next?") is a quick turn.
    - Everything else is an everyday turn.

    Every class is answered by the plan's own model, so this only decides which allowance the
    turn counts against (`ai.allowance.BUCKETS`). A wrong guess never refuses a turn on its
    own: a used-up allowance steps down to the next one (`ai.allowance.STEP_DOWN`).
    """
    words = (text or "").strip()
    if not words:
        return RequestClass.EVERYDAY
    if PLANNING.search(words):
        long = asked_minutes(words) >= DEEP_PLAN_MINUTES or LONG_EVENT.search(words)
        return RequestClass.DEEP_PLAN if long else RequestClass.PLANNING
    if len(words.split()) <= QUICK_WORDS and QUESTION.search(words):
        return RequestClass.QUICK
    return RequestClass.EVERYDAY


def _resets_words(job: Job) -> str:
    """The first day of the month after the turn's month, as "1 December". The turn's month is
    already the account's own (`gateway.plan_turn` reads it in the account's time zone), so UTC
    here only turns that month into a date and the day is right in every zone."""
    when = dt.datetime.fromtimestamp(month_resets_at(job.plan.month, "UTC"), dt.UTC)
    return f"{when.day} {when:%B}"


def _reset_words(meter: dict | None, window: str) -> str | None:
    line = meter.get(window) if meter else None
    words = line.get("back_words") if line else None
    return f"at {words}" if words and words[0].isdigit() else words


def _lighter_notice(job: Job) -> str | None:
    with transaction(job.engine, job.workspace_id) as conn:
        now = db_now(conn)
        meter = usage_units.read_model(conn, job.workspace_id, now=now)
        reset = _reset_words(meter, "session")
        if not reset:
            return None
        ends_at = meter["session"]["resets_at"]
        first = conn.scalar(
            sa.select(ai_runs.c.id)
            .where(
                ai_runs.c.workspace_id == job.workspace_id,
                ai_runs.c.limited == "lighter",
                ai_runs.c.started_at >= ends_at - usage_windows.SESSION_SECONDS,
                ai_runs.c.started_at < ends_at,
            )
            .order_by(ai_runs.c.started_at, ai_runs.c.id)
            .limit(1)
        )
    if first == job.plan.run_id:
        return f"A lighter Lucy is answering until this session ends {reset}."
    return None


def builtin_why(job: Job) -> str:
    """Why no model answers this turn, in one or two honest sentences."""
    limited = job.plan.limited
    if limited == "allowance":
        # The month's allowance on an account still measured by the month. Lucy is never
        # described in turns (ADR-0484 rule 4), so this is a share, as the meter shows it.
        why = (f"You've used this month's share of Lucy on your plan, so I can't think this "
               f"one through. It comes back on {_resets_words(job)}.")
    elif limited == "spend" and getattr(job.plan, "enforced", False):
        # The same monthly ceiling for an account on the session and week allowance, where it
        # is a backstop above the weekly limit (ADR-0482 rule 9) and turns mean nothing.
        why = (f"You've reached your plan's monthly safety limit on Lucy's AI, which sits above "
               f"your weekly allowance, so I can't think this one through. It comes back on "
               f"{_resets_words(job)}.")
    elif limited == "spend":
        # The plan's monthly dollar ceiling, not the month's share: some of the share may well
        # be left, so saying it is used up would be untrue. Both start again with the
        # account's month.
        why = (f"You've reached your plan's monthly limit on Lucy's AI, which is separate from "
               f"the share your meter shows, so I can't think this one through. It comes back "
               f"on {_resets_words(job)}.")
    elif limited in {"session", "week"}:
        with transaction(job.engine, job.workspace_id) as conn:
            now = db_now(conn)
            meter = usage_units.read_model(conn, job.workspace_id, now=now)
            off = cloud_limits.switched_off(conn, job.workspace_id, now=now)
        reset = _reset_words(meter, limited)
        if off:
            # nothing was used up: staff switched Lucy's AI off for this account
            why = ("Lucy's AI is switched off for this account, so I can't think this one "
                   "through. SelectaDJ support can tell you why.")
        else:
            why = f"You've used all of Lucy's allowance for this {limited}."
            if reset:
                why += f" It comes back {reset}."
    elif limited == "platform":
        why = "Lucy's AI is very busy right now, so I can't think this one through."
    else:
        why = "Lucy's AI isn't reachable right now, so I can't think this one through."
    return why


def builtin_words(job: Job, ctx: cloud_tools.CloudCtx) -> str:
    """What Lucy says when no model answers this turn: why, and what still works."""
    why = builtin_why(job)
    found = cloud_tools.search_songs(ctx, query=job.text, limit=5)
    songs = found.get("songs") or []
    if songs:
        listed = "; ".join(f"{s['title']} - {s['artist']}" for s in songs)
        return f"{why} I looked for your words in your library and found: {listed}."
    return f"{why} Your mixes and music are unaffected, and Make a Mix still works."


def follow_ups(ctx: cloud_tools.CloudCtx, notes: list[str]) -> list[str]:
    """At most two next asks, and only after work they continue: a proposal can be made
    shorter or calmer; songs found can become a mix. Small talk gets none."""
    if ctx.proposed:
        return ["Make it shorter", "Leave out the slowest songs"]
    if any(note.startswith("search_songs") and "=" in note for note in notes):
        return ["Make a mix from these"]
    return []


TURN_CAP_WORDS = ("(I stopped here: one message can only do so much work, and this one "
                  "reached that limit. The reply so far stands; send another message and I'll "
                  "carry on from it.)")
"""The note after the reply so far when a message reaches the most work one message may do."""
TURN_CAP_ALONE = ("(I stopped here: one message can only do so much work, and this one "
                  "reached that limit. Send another message and I'll carry on.)")
"""The same note when nothing was said yet: a round that calls a tool writes no reply (its
words are working notes), so there is no reply so far to promise."""
OLD_TURN_CAP = "(I stopped here: that was as much work as one message allows.)"
"""The note for an account still measured by the month (ADR-0484 rule 4)."""


def cap_words(enforced: bool, said: str) -> str:
    """The note a message ends with at its cap, given what the reply has said so far."""
    if not enforced:
        return OLD_TURN_CAP
    return TURN_CAP_WORDS if said.strip() else TURN_CAP_ALONE


def tier_words(tier: str) -> str:
    """Lucy's level on a plan, in the words the settings page uses (`usage.meters.lucy_tier`)."""
    from selecta.usage import meters

    try:
        return meters.lucy_tier(plans.plan_for(tier))
    except plans.UnknownPlan:
        return "Lucy"


def _plan_change(job: Job) -> str | None:
    """Said once, on the first turn after the plan changed: which level answers now."""
    import sqlalchemy as sa

    from selecta.ai.schema import ai_runs
    from selecta.lucy.cloud_schema import lucy_cloud_turns

    with transaction(job.engine, job.workspace_id) as conn:
        before = conn.execute(
            sa.select(ai_runs.c.tier)
            .select_from(lucy_cloud_turns.join(ai_runs, ai_runs.c.id == lucy_cloud_turns.c.run_id))
            .where(lucy_cloud_turns.c.workspace_id == job.workspace_id)
            .where(lucy_cloud_turns.c.conversation_id == job.conversation_id)
            .where(lucy_cloud_turns.c.id != job.turn_id)
            .order_by(lucy_cloud_turns.c.seq.desc())
            .limit(1)
        ).scalar()
    now = job.plan.tier.value
    if before is None or before == now:
        return None
    return (f"Your plan changed, so {tier_words(now)} answers from here on; "
            "the conversation so far is kept.")


def _tell(messages: list[dict], note: str) -> None:
    """Add a note to the last message (the person's, or the tool results), keeping turns
    alternating as the providers need."""
    last = messages[-1]
    if isinstance(last.get("content"), list):
        last["content"] = [*last["content"], {"type": "text", "text": note}]
    else:
        last["content"] = f"{last.get('content') or ''}\n\n{note}"


def _right_now(job: Job, rooms: bool = True, data: Any = None) -> str:
    """Fresh state for this message (items 22-25): read now, never remembered. With the turn's
    `cloud_port.CloudData`, the song playing is named by itself and its place in the current
    mix (`cloud_seeds.playing_words`); without it, the block says only how far in it is."""
    with transaction(job.engine, job.workspace_id) as conn:
        state = cloud_world.snapshot(conn, job.workspace_id, job.user_id, job.device_id)
    if data is not None and state.get("speaker"):
        from selecta.lucy import cloud_seeds

        state["playing"] = cloud_seeds.playing_words(data, getattr(job, "page", None))
    return cloud_world.words(state, rooms)


def _note(name: str, arguments: Any, text: str) -> str:
    """A short memory of one tool call for later turns: the ids and names it returned."""
    try:
        body = json.loads(text)
    except ValueError:
        return name
    songs = _songs_in(body)
    listed = ", ".join(
        f"{s['id']}={s['title']} - {s['artist']}" + (f" ({s['min']} min)" if s.get("min") else "")
        for s in songs[:12]
    )
    if body.get("proposal"):
        return f"{name}: proposed {body['proposal']['songs']} songs"
    args = json.dumps(arguments, ensure_ascii=False)[:80] if arguments else ""
    return f"{name}({args}): {listed or body.get('error') or 'done'}"


def _count_of(text: str) -> int | None:
    try:
        body = json.loads(text)
    except ValueError:
        return None
    songs = _songs_in(body)
    return len(songs) if songs or "songs" in body or "results" in body else None


def _songs_in(body: dict) -> list[dict]:
    """The songs a tool answer holds: one search, several searches, or the mix."""
    if isinstance(body.get("results"), list):
        return [s for one in body["results"] for s in (one.get("songs") or [])]
    return body.get("songs") or (body.get("mix") or {}).get("order") or []


def _error_of(text: str) -> str:
    try:
        return str(json.loads(text).get("error") or "That didn't work.")[:300]
    except ValueError:
        return "That didn't work."


# The plan path (`lucy.cloud_plans`, ADR-0490): the same notes, follow-ups and host sentences,
# read from typed step results and never from JSON text.

NEW_MIX_KIND = "new mix"
"""`cloud_port.NEW_MIX`: what a proposal's `kind` says for a brand new mix."""
NOTE_LABELS = 8
"""Songs one plan step's note names, so a later turn knows what a result held."""


@dataclass(frozen=True)
class StepDone:
    """One plan step as it ended, from the runtime's own typed result."""

    step: str
    op: str
    status: str
    """completed, failed, skipped or cancelled (`core.cards.status_of`)."""
    kind: str | None = None
    """collection or value, for a step that completed."""
    type: str | None = None
    """The collection's name (`tracks`, `mixSongs`, `mixes`) when the result is one."""
    count: int | None = None
    value: Any = None
    """A value result: a count, or what a proposal made (songs, minutes, kind)."""
    labels: tuple[str, ...] = ()
    """The first few items as "artist - title", for the note."""
    query: str | None = None
    """What a `tracks.search` step searched for, cleaned, when it named something."""
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.status == "completed"

    @property
    def proposal(self) -> Mapping[str, Any] | None:
        """What a proposal step made, or None for any other step."""
        if self.ok and self.op.startswith("proposals.") and isinstance(self.value, Mapping):
            return self.value
        return None


def _songs_words(count: int | None) -> str:
    return "1 song" if count == 1 else f"{count or 0} songs"


def _things_words(done: StepDone) -> str:
    if done.type == "mixes":
        return "1 mix" if done.count == 1 else f"{done.count or 0} mixes"
    return _songs_words(done.count)


def plan_note(done: StepDone) -> str | None:
    """A short memory of one plan step for later turns: the operation, the name its result is
    stored under, how many it held and the first few. None for a step that never ran."""
    if done.status == "failed":
        return f"{done.op} ${done.step}: failed ({(done.error or 'it did not work')[:120]})"
    if not done.ok:
        return None
    made = done.proposal
    if made is not None:
        return (f"{done.op}: proposed {made.get('songs')} songs, about {made.get('minutes')} "
                f"minutes ({made.get('kind')})")
    if done.kind == "collection":
        note = f"{done.op} ${done.step}: {_things_words(done)}"
        shown = done.labels[:NOTE_LABELS]
        if not shown:
            return note
        more = (done.count or 0) - len(shown)
        return f"{note}: {'; '.join(shown)}" + (f" and {more} more" if more > 0 else "")
    return f"{done.op} ${done.step}: {str(done.value)[:80]}"


def plan_follow_ups(ctx: cloud_tools.CloudCtx, ran: list[StepDone]) -> list[str]:
    """`follow_ups` for the plan path: the same asks, after the same kinds of work."""
    if ctx.proposed:
        return ["Make it shorter", "Leave out the slowest songs"]
    if any(done.ok and done.op == "tracks.search" and done.count for done in ran):
        return ["Make a mix from these"]
    return []


def plan_host_words(ran: list[StepDone]) -> str:
    """What the host says for a plan that ran when the model may not be asked again (the
    message reached its cost limit): the proposal made, or how many songs were found. Empty
    when the plan made or found nothing worth a sentence."""
    made = next((done.proposal for done in reversed(ran) if done.proposal is not None), None)
    if made is not None:
        what = ("a new mix" if made.get("kind") == NEW_MIX_KIND
                else "a change to your current mix")
        after = "" if made.get("kind") == NEW_MIX_KIND else ", which would then have"
        return (f"I proposed {what}{after}: {_songs_words(made.get('songs'))}, about "
                f"{made.get('minutes')} minutes. It is in the Your mix pane, and nothing is "
                "saved until you press Save.")
    found = next((done for done in reversed(ran)
                  if done.ok and done.type == "tracks" and done.count is not None), None)
    if found is None:
        return ""
    about = f' for "{found.query}"' if found.query else ""
    if not found.count:
        return f"I found no songs{about} in your library."
    return f"I found {_songs_words(found.count)}{about} in your library."


def plan_already_ran(ran: list[StepDone]) -> str:
    """Told to the next model after a step-down: what this message's plans already did, so it
    uses those results by name and does not do the work again."""
    lines = [note for note in (plan_note(done) for done in ran if done.ok) if note]
    if not lines:
        return ""
    return ("(Work already done for this message, before a restart: " + " | ".join(lines[-12:])
            + ". Those results are still stored under their names; use them, do not run the "
            "same steps again, and do not propose the same thing twice.)")
