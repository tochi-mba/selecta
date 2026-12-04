"""Move variations: the best version of each move for each pair (docs/research/move-variations.md).

The owner, reel dj-craft-2: "every backspin isnt exactly the same... we should not only be using
just the best move but the best variation of that move. granular control".

Each move with variations has a few dimensions (a backspin's length, its throw, a hand drag, where
it lands), each with a few choices, today's shape always among them. A chooser per move reads the
pair's facts at the two cues (`moment.Moment`) and gives every choice its evidence: each fact that
argues for or against a choice moves it by a named amount. The best choice of each dimension
makes the variation; today's choice starts `HEAD_START` ahead, so weak evidence keeps today's
sound.

- Never random. The same two songs at the same cues give the same variation, which device mode
  needs: it fetches a script later by its place in a ranked list (`cloud_brain.planning`).
- A recipe asks for its variation only with its flag on (`vary.<move>`, `FLAGS`); with it off the
  recipe builds exactly today's script. With it on and today's shape chosen, the script differs
  only by what `META_KEY` records.
- The planner counts how well the variation fits (`scoring_bonus`, beside the move's context
  bonus in `choose._score`), so a move whose best variation fits well climbs and one whose best
  variation fits badly drops; its plain words join the transition's reasons.

Pure: reads only `SongInfo` facts, like the rest of the planner core.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from selecta import flags
from selecta.analysis.song import Cue, SongInfo
from selecta.planner_core.variations.moment import Moment, moment_for

META_KEY = "variations"
"""Where a script records the variations it was made with: one entry per move or finishing pass,
`{"name", "words", ...params}`."""
HEAD_START = 0.12
"""How far today's choice starts ahead of the others in each dimension: more than one nudge
(`exits.SOME`), less than one clear reason (`exits.CLEAR`), so a single weak fact never changes
how a move sounds."""
BASE_FIT = 0.5
VARIATION_WEIGHT = 0.1
"""How much a variation's fit moves its move's score (`scoring_bonus`): at most about 0.04
either way, less than a playbook's preference (0.06)."""
STANDARD_FIT = BASE_FIT + HEAD_START
"""Every dimension on today's choice with no evidence either way: a bonus of exactly 0."""

FLAGS: Mapping[str, str] = {
    "backspin": "vary.backspin",
    "vinyl_brake": "vary.vinyl_brake",
    "reverse_reverb": "vary.reverse_reverb",
    "acapella_out": "vary.acapella_out",
    "echo_out": "vary.echo_out",
    "delay_throw": "vary.delay_throw",
    "reverb_wash": "vary.reverb_wash",
    "filter_sweep": "vary.filter_sweep",
    "bass_swap_blend": "vary.bass_swap_blend",
    "hp_tension_cut": "vary.hp_tension_cut",
    "loop_roll_build": "vary.loop_roll_build",
    "drop_swap": "vary.drop_swap",
    "low_duck": "vary.low_duck",
    "tone_match": "vary.tone_match",
}
"""Each move's (or finishing pass's) variations flag."""


@dataclass(frozen=True)
class Choice:
    """One way of setting one dimension of a move. `evidence` is what the pair's facts say for
    it (positive) or against it (negative); `words` say it plainly, empty for today's choice."""

    key: str
    params: Mapping[str, Any]
    words: str = ""
    evidence: float = 0.0
    standard: bool = False

    @property
    def weight(self) -> float:
        return self.evidence + (HEAD_START if self.standard else 0.0)


@dataclass(frozen=True)
class Variation:
    """The chosen version of a move for one pair: its choices' parameters, how well it fits
    (0 to 1, `STANDARD_FIT` for today's shape with no evidence), and plain words."""

    move: str
    name: str
    params: Mapping[str, Any]
    fit: float
    words: str
    choices: tuple[str, ...] = field(default=())

    @property
    def standard(self) -> bool:
        return not self.words

    def record(self) -> dict[str, Any]:
        """What a script records under `META_KEY[move]`."""
        return {"name": self.name, "words": self.words, **dict(self.params)}

    def __getitem__(self, key: str) -> Any:
        return self.params[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self.params.get(key, default)


def pick(choices: Sequence[Choice]) -> Choice:
    """The choice with the most weight; the first of equals (today's choice is listed first)."""
    best = choices[0]
    for choice in choices[1:]:
        if choice.weight > best.weight + 1e-9:
            best = choice
    return best


def compose(move: str, dimensions: Sequence[Sequence[Choice]], noun: str) -> Variation:
    """The variation made of each dimension's best choice. Its fit is `BASE_FIT` plus the mean
    weight of the chosen choices; its words list the choices that are not today's, or say it is
    the standard `noun`."""
    chosen = [pick(choices) for choices in dimensions if choices]
    params: dict[str, Any] = {}
    for choice in chosen:
        params.update(choice.params)
    fit = BASE_FIT + (sum(c.weight for c in chosen) / len(chosen) if chosen else HEAD_START)
    fit = min(max(fit, 0.0), 1.0)
    changed = [c.words for c in chosen if not c.standard and c.words]
    words = ", ".join(changed)
    name = "-".join(c.key for c in chosen)
    return Variation(
        move=move,
        name=name if changed else "standard",
        params=params,
        fit=round(fit, 4),
        words=words,
        choices=tuple(c.key for c in chosen),
    )


Chooser = Callable[[Moment], Variation | None]


def _choosers() -> Mapping[str, Chooser]:
    from selecta.planner_core.variations import blends, exits, voice

    return {
        "backspin": exits.backspin,
        "vinyl_brake": exits.vinyl_brake,
        "reverse_reverb": exits.reverse_reverb,
        "echo_out": exits.echo_out,
        "delay_throw": exits.delay_throw,
        "reverb_wash": exits.reverb_wash,
        "hp_tension_cut": exits.hp_tension_cut,
        "loop_roll_build": exits.loop_roll_build,
        "drop_swap": exits.drop_swap,
        "acapella_out": voice.acapella_out,
        "filter_sweep": blends.filter_sweep,
        "bass_swap_blend": blends.bass_swap_blend,
    }


def vary_on(move: str) -> bool:
    """Whether this build varies the move (its `vary.<move>` flag)."""
    flag = FLAGS.get(move)
    return flag is not None and flags.on(flag)


_CACHE: dict[tuple, tuple[object, ...]] = {}
_CACHE_MOST = 4096


def choose(
    move: str, a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int
) -> Variation | None:
    """The move's best variation for A into B at these cues, or None: the move has no variations
    or its flag is off (the recipe then builds today's shape). The planner asks for every
    candidate and the recipe again for the one it makes, so answers are kept, holding both songs
    and the flag answers they were made under, so a kept answer is only reused for the very same
    songs and flags."""
    if not vary_on(move):
        return None
    chooser = _choosers().get(move)
    if chooser is None:
        return None
    states, answers = flags.effective(), flags.bound_answers()
    key = (move, id(a), id(b), a.id, b.id, exit_cue, entry_cue, int(bars))
    kept = _CACHE.get(key)
    if (
        kept is not None
        and kept[0] is a
        and kept[1] is b
        and kept[2] is states
        and kept[3] is answers
    ):
        return kept[4]  # type: ignore[return-value]
    found = chooser(moment_for(a, b, exit_cue, entry_cue, bars, move))
    if len(_CACHE) >= _CACHE_MOST:
        _CACHE.clear()
    _CACHE[key] = (a, b, states, answers, found)
    return found


def scoring_bonus(
    move: str, a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int
) -> tuple[float, str]:
    """What the move's best variation adds to its score, and its words for the reasons ("" for
    today's shape or no variations)."""
    found = choose(move, a, b, exit_cue, entry_cue, bars)
    if found is None:
        return 0.0, ""
    return round(VARIATION_WEIGHT * (found.fit - STANDARD_FIT), 4), found.words


def recorded(meta: Mapping[str, Any], variation: Variation | None) -> dict[str, Any]:
    """`meta` with the variation recorded under `META_KEY`, or `meta` as it was without one."""
    if variation is None:
        return dict(meta)
    listed = meta.get(META_KEY)
    entries = dict(listed) if isinstance(listed, Mapping) else {}
    entries[variation.move] = variation.record()
    return {**meta, META_KEY: entries}


__all__ = [
    "BASE_FIT",
    "FLAGS",
    "HEAD_START",
    "META_KEY",
    "STANDARD_FIT",
    "VARIATION_WEIGHT",
    "Choice",
    "Moment",
    "Variation",
    "choose",
    "compose",
    "moment_for",
    "pick",
    "recorded",
    "scoring_bonus",
    "vary_on",
]
