"""What a seam is: the moves there are, how one is asked for, and what counts as good enough."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Iterable
from dataclasses import asdict, dataclass, fields

from selecta.audit.checks import AuditReport, Check, audit_facts
from selecta.config import ANALYSIS_VERSION
from selecta.lyrics.lrclib import Line

# STUDIO_SESSION, MOVE_FLAGS and move_on live in the planner core now, which plans with them, and
# NEAR_MISS beside its repair rule. They stay importable from here.
from selecta.planner_core.moves import MOVE_FLAGS, STUDIO_SESSION, craft_salt, move_on  # noqa: F401
from selecta.planner_core.repair import NEAR_MISS  # noqa: F401
from selecta.planner_core.repair import good_enough as _good_enough

RENDER_VERSION = 2

PREVIEW_SECONDS = 12.0

RIDES_BEFORE_OTHERS = 0.35

UNSURE_WORDS = "SelectaDJ can’t tell exactly when these words are sung, so it won’t cut on them."

PLACEMENTS_TO_TRY = 4

MOVES: dict[str, tuple[str, str]] = {
    "auto": ("Let SelectaDJ pick", "The best move for these two songs that passes its checks."),
    "bass_swap_blend": ("Blend", "Both songs play in time, and they trade the bass halfway."),
    "vocal_ride": ("Vocal ride", "B's band comes in under A's voice, before B starts singing."),
    "stem_studio": ("Your stems", "You chose which stems play when, in the studio."),
    "stem_arrange": (
        "Strip and land",
        "A strips down to its melody, B is teased, then B's bass and drums land.",
    ),
    "stem_intertwine": (
        "Intertwined stems",
        "Trade drums, bass and harmonic layers over sixteen bars, with vocals taking turns.",
    ),
    "filter_sweep": ("Filter sweep", "A filters away upward as B opens up."),
    "tempo_ramp": ("Tempo ramp", "Both songs drift to a shared speed for a short overlap."),
    "loop_room": (
        "Loop and blend",
        "A's last clean bars loop, so B can still come in slowly over them.",
    ),
    "tempo_bridge": (
        "Tempo bridge",
        "A, stripped to its beat, walks to B's speed over sixteen bars, then B comes in untouched.",
    ),
    "word_blend": ("Word blend", "A vocal ride that hands over on a phrase both songs share."),
    "word_exchange": (
        "Call and response",
        "The voices trade a phrase over B's band until B keeps it.",
    ),
    "phrase_roll": ("Phrase roll", "A's phrase repeats, faster and faster, into B singing it."),
    "word_cut": ("Word cut", "A sets a phrase up, and B sings it."),
    "cut_on_one": ("Cut", "A clean cut onto B's downbeat."),
    "echo_out": ("Echo out", "A's last beat rings on as B lands under it."),
    "delay_throw": ("Delay throw", "A's last word is thrown into a delay as B slams in."),
    "reverb_wash": ("Reverb wash", "A dissolves into a room as B arrives."),
    "drop_swap": (
        "Drop swap",
        "Rides A to the phrase line with a breath, then slams straight into B's drop.",
    ),
    "hp_tension_cut": (
        "Filter drop",
        "Sweeps A's low end away to build tension, then snaps B in full on beat one.",
    ),
    "vinyl_brake": (
        "Vinyl brake",
        "Powers A down like a turntable over two beats into B's downbeat.",
    ),
    "loop_roll_build": (
        "Loop roll",
        "Tightens A's final bar into accelerating beat rolls with a filter sweep into B's drop.",
    ),
    "double_drop": (
        "Double drop",
        "Aligns both builds so both drops land together on beat one with a clean bass handover.",
    ),
    "mashup": (
        "Mashup",
        "A's vocals ride B's beat for a whole verse or chorus, then B's own voice takes over.",
    ),
    "acapella_out": (
        "Vocals out",
        "A drops to its voice alone for a bar or two, then B slams in on the one.",
    ),
    "backspin": (
        "Backspin",
        "A spins backwards like a record, and B lands on the next downbeat.",
    ),
    "reverse_reverb": (
        "Reverse swell",
        "B's first beat swells in backwards out of a room, landing on its downbeat.",
    ),
}

WORD_MOVES = {"word_blend", "word_exchange", "phrase_roll", "word_cut"}

STEM_MOVES = WORD_MOVES | {
    "vocal_ride",
    "stem_intertwine",
    "stem_studio",
    "stem_arrange",
    "mashup",
    "acapella_out",
}


def moves_on() -> dict[str, tuple[str, str]]:
    """The moves this build can make, with their names and descriptions."""
    return {name: words for name, words in MOVES.items() if move_on(name)}


NOT_IN_THE_CHOOSER = {"stem_studio"}

SESSION_MOVES = {"stem_studio", "stem_arrange", STUDIO_SESSION}


@dataclass(frozen=True)
class SeamRequest:
    a: int
    b: int
    move: str = "auto"
    bars: int | None = None
    exit_bar: int | None = None
    entry_bar: int | None = None
    phrase: str | None = None
    soft: bool = False
    """Selecta chose this move, not the person, so if it doesn't pass, use whatever does."""
    shape: str | None = None
    """For the Seam Studio: which stems play when, as a person chose them."""
    leave_after: float | None = None
    """The seam into A lands this late, so this one can't start any sooner. Seconds into A."""

    @property
    def key(self) -> str:
        # r11: the request is frozen, so its key changes only with the flags that change what a
        # seam sounds like (`craft_salt`). It is kept on the instance with that salt (outside the
        # fields, so equality, hashing and asdict() don't see it), and requests rebuilt with the
        # same fields and salt share one worked out before. The text is unchanged.
        salt = craft_salt()
        cached = self.__dict__.get("_key")
        if cached is None or cached[0] != salt:
            # each value with its type, and floats by their text, so 1 and 1.0, True and 1,
            # or 0.0 and -0.0 (which json writes differently) never share a key
            values = tuple(map(self.__dict__.__getitem__, _REQUEST_FIELDS))
            same = (
                tuple(map(type, values)),
                tuple(repr(value) if type(value) is float else value for value in values),
                salt,
            )
            found = _KEYS.get(same)
            if found is None:
                found = self._compute_key(salt)
                if len(_KEYS) >= _KEYS_KEPT:
                    _KEYS.clear()
                _KEYS[same] = found
            cached = (salt, found)
            object.__setattr__(self, "_key", cached)
        return cached[1]

    def _compute_key(self, salt: str | None = None) -> str:
        fields = asdict(self)
        # seams from before these existed keep their keys, and their audio
        for name in ("shape", "leave_after"):
            if fields[name] is None:
                del fields[name]
        salt = craft_salt() if salt is None else salt
        # likewise every seam made with the flags as shipped: the salt is only there when not
        parts: list = [fields, ANALYSIS_VERSION, RENDER_VERSION, *([salt] if salt else [])]
        text = json.dumps(parts, sort_keys=True)
        return hashlib.sha256(text.encode()).hexdigest()[:20]


_REQUEST_FIELDS = tuple(field.name for field in fields(SeamRequest))
# r11: keys already worked out, by their request's fields. A library's seams number in the
# thousands; past this many the memo starts again rather than grow without end.
_KEYS: dict[tuple, str] = {}
_KEYS_KEPT = 50_000


class CannotRender(ValueError):
    """This move can't work on these two songs. The message says why, in plain words."""


CHECK_WORDS = {
    "beat alignment": ("Beats line up", "Beats drift apart"),
    "vocal overlap": ("Vocals take turns", "Two voices clash"),
    "phrase integrity": ("Nothing cut mid-line", "A line gets cut off"),
    "quiet time": ("No gap in the sound", "There's a quiet gap"),
    "entry level": ("B doesn't jump out", "B comes in too loud"),
    "level fall": ("The level holds up", "The level drops after the seam"),
    "low end clash": ("Clean low end", "Two bass lines fight"),
    "harmony": ("Keys sit together", "The keys clash"),
    "true peak": ("No clipping", "It clips"),
    "stretch": ("Tempo change is gentle", "Tempo is stretched too far"),
}


def _plain_checks(report: AuditReport) -> list[dict]:
    return [
        {
            "name": check.name,
            "passed": check.passed,
            "text": CHECK_WORDS.get(check.name, (check.name, check.name))[0 if check.passed else 1],
            "value": f"{check.value}{check.unit}",
        }
        for check in report.checks
    ]


def fallback_order(
    a: int, b: int, can_ride: bool, used: Counter[str], can_strip: bool = False
) -> list[str]:
    """What to try when a planned move can't work, with the rest of the mix in mind. Whatever the
    mix has used least comes first, so a fallback doesn't add to what it already has plenty of.
    Reverb stays last of the effects, because the listener doesn't care for it."""
    from selecta import flags

    total = sum(used.values())
    rides_full = used["vocal_ride"] >= max(1.0, RIDES_BEFORE_OTHERS * total)
    # tempo_ramp is not a fallback: every rated one was disliked
    blend_pool = (
        ("filter_sweep", "bass_swap_blend", "double_drop", "loop_room", "tempo_bridge")
        if flags.on("planner.smart_routing")
        else ("filter_sweep", "bass_swap_blend")
    )
    blends = sorted(blend_pool, key=lambda move: used[move])
    effect_pool = (
        ("drop_swap", "hp_tension_cut", "echo_out", "delay_throw", "loop_roll_build", "vinyl_brake")
        if flags.on("planner.smart_routing")
        else ("delay_throw", "echo_out")
    )
    effects = sorted(
        effect_pool,
        key=lambda move: (used[move], hashlib.sha1(f"{a}{b}{move}".encode()).digest()),
    )
    ride = ["vocal_ride"] if can_ride else []
    strip = ["stem_arrange"] if can_strip else []
    middle = [*blends, *ride, *strip] if rides_full else [*ride, *strip, *blends]
    return [move for move in (*middle, *effects, "reverb_wash") if move_on(move)]


def good_enough(report: AuditReport) -> bool:
    """Passed, or only a near miss on checks that have proved stricter than the ear. The beat
    check misreads syncopated drums, so a near miss still beats going silent - but of the rated
    seams, every one that shipped with a warning was disliked, so a near miss is only played
    when not even a clean cut can be had. The rule itself is the planner core's."""
    return _good_enough(audit_facts(report))


def _what_failed(report: AuditReport) -> str:
    names = ", ".join(check.name for check in report.failures)
    return f"It didn't pass: {names}"


def usable_settings(seam: dict | None) -> dict:
    """A seam's saved settings, with a move this build can't make read as "Let Selecta pick".
    Nothing saved is changed, so turning the move back on brings the choice back."""
    seam = seam or {}
    move = seam.get("move")
    if move and not move_on(move):
        return {**seam, "move": "auto"}
    return seam


def request_from(a: int, b: int, seam: dict | None) -> SeamRequest:
    seam = usable_settings(seam)
    return SeamRequest(
        a=a,
        b=b,
        move=seam.get("move") or "auto",
        bars=seam.get("bars"),
        exit_bar=seam.get("exit_bar"),
        entry_bar=seam.get("entry_bar"),
        phrase=seam.get("phrase"),
        soft=bool(seam.get("soft", False)),
        shape=seam.get("shape"),
        leave_after=seam.get("leave_after"),
    )


def failed_checks(checks: Iterable[Check]) -> list[str]:
    return [check.name for check in checks if not check.passed]


def line_from(data: list) -> Line:
    return Line(float(data[0]), float(data[1]), str(data[2]))
