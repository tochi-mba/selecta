"""Transition recipes. Each one is a small function that builds a TransitionScript from song facts
alone, so any studio can render what the planner core chose. Word moves need word timing from the
separated voice, so they live in `selecta.styles.wordplay`, outside the core.

Every script a recipe from `all_recipes` makes goes through the finishing pass
(`planner_core.finish`), and only the moves this build has on are listed (`moves.move_on`); a cut is
core, so it is always there."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Protocol

from selecta import flags
from selecta.analysis.song import Cue, SongInfo
from selecta.render.script import TransitionScript


class MakeScript(Protocol):
    def __call__(
        self, a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int, **options
    ) -> TransitionScript | None: ...


@dataclass(frozen=True)
class Room:
    """Where a move that builds its own overlap puts it, so the planner scores what will really
    play together rather than A's natural bars before the exit."""

    b_enters_bar: int
    """A's bar (in its own count) where B's first downbeat lands."""
    overlap_bars: int
    """How many bars both songs sound together."""
    loop_bars: int
    """How many of A's bars play under B, for the harmony guess."""


class FindRoom(Protocol):
    def __call__(
        self, a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int
    ) -> Room | None: ...


class StyleFit(Protocol):
    """How much the planner wants the move for this pair, 0 to 1 (`move_fit._style_fit`).
    `gap`: the tempo gap the move is judged on (folded for a beatmatched move)."""

    def __call__(self, a: SongInfo, b: SongInfo, bars: int, gap: float) -> float: ...


class ContextBonus(Protocol):
    """What the move adds for this exact musical moment (`move_fit._context_move_bonus`).
    `playbook`: the pair's genre playbook (`playbooks.Playbook`), or None."""

    def __call__(
        self,
        a: SongInfo,
        b: SongInfo,
        exit_cue: Cue,
        entry_cue: Cue,
        bars: int,
        gap: float,
        blend_gap: float,
        playbook: object | None,
    ) -> float: ...


@dataclass(frozen=True)
class Recipe:
    name: str
    make: MakeScript
    beatmatched: bool
    lengths: tuple[int, ...] = (0,)
    needs_vocal_info: bool = False
    max_gap: float | None = None
    description: str = ""
    options: dict = field(default_factory=dict)
    on_request: bool = False
    """Only made when a person asks for this move by name, never offered by the planner."""
    room: FindRoom | None = None
    """For a move that makes its own overlap from clean bars of A: where that room is for a cue
    pair, or None where the move doesn't belong. A's side is then free of singing by design."""
    fit: StyleFit | None = None
    """The move's own fit, for a move that knows it; None reads the table in `move_fit`."""
    bonus: ContextBonus | None = None
    """The move's own bonus for the moment, for a move that knows it; None reads `move_fit`."""


def all_recipes() -> dict[str, Recipe]:
    """Recipes the planner can pick from bar cues. Word cuts need word timing from a lyric link,
    so `selecta.styles.wordplay` is reached through the word-link search instead. Each move's own
    flag decides whether it is listed (a cut always is), and each recipe's scripts are finished
    (`planner_core.finish`)."""
    from selecta.planner_core.finish import finished
    from selecta.planner_core.moves import move_on
    from selecta.planner_core.recipes.blend import (
        bass_swap_blend,
        double_drop,
        filter_sweep,
        tempo_ramp,
    )
    from selecta.planner_core.recipes.exits import (
        cut_on_one,
        delay_throw,
        drop_swap,
        echo_out,
        hp_tension_cut,
        loop_roll_build,
        reverb_wash,
        vinyl_brake,
    )

    recipes = [
        Recipe("cut_on_one", cut_on_one, False, description="Cut on the downbeat"),
        Recipe("echo_out", echo_out, False, description="Echo A out, B lands under the tail"),
        Recipe(
            "delay_throw",
            delay_throw,
            False,
            needs_vocal_info=True,
            description="Throw A's last word into a delay, then slam B in",
        ),
        Recipe("reverb_wash", reverb_wash, False, description="Wash A in reverb as B arrives"),
        Recipe(
            "bass_swap_blend",
            bass_swap_blend,
            True,
            lengths=(4, 8, 16, 32),
            description="Beatmatched blend, trading the bass on a phrase line",
        ),
        Recipe(
            "filter_sweep",
            filter_sweep,
            True,
            lengths=(8, 16),
            description="A filters up and away as B opens up",
        ),
        Recipe(
            "tempo_ramp",
            tempo_ramp,
            True,
            lengths=(8, 4) if flags.on("planner.smart_routing") else (4,),
            max_gap=0.16,
            description="Ride both songs to a shared tempo for an overlap",
            on_request=True,
        ),
    ]
    # moves still waiting for the owner's ears: with their flag off they don't exist, so nothing
    # the planner enumerates changes
    if flags.on("move.loop_room"):
        from selecta.planner_core.recipes.loop import loop_room, loop_room_fits

        recipes.append(
            Recipe(
                "loop_room",
                loop_room,
                True,
                lengths=(8, 16),
                description="Loop A's last clean bars to make room for a long blend",
                room=loop_room_fits,
            )
        )
    if flags.on("move.tempo_bridge"):
        from selecta.planner_core.recipes.bridge import BRIDGE_BARS, tempo_bridge, tempo_bridge_fits

        recipes.append(
            Recipe(
                "tempo_bridge",
                tempo_bridge,
                True,
                lengths=(BRIDGE_BARS,),
                max_gap=BRIDGE_GATE_GAP,
                description="Carry A's stripped loop to B's tempo, then bring B in untouched",
                room=tempo_bridge_fits,
            )
        )
    if flags.on("move.drop_swap"):
        recipes.append(
            Recipe(
                "drop_swap",
                drop_swap,
                False,
                description=(
                    "Ride A to the phrase line with a breath, then slam straight into B's drop"
                ),
            )
        )
    if flags.on("move.hp_tension_cut"):
        recipes.append(
            Recipe(
                "hp_tension_cut",
                hp_tension_cut,
                False,
                description="Sweep A's low end out for tension, then snap B in full on beat one",
            )
        )
    if flags.on("move.vinyl_brake"):
        recipes.append(
            Recipe(
                "vinyl_brake",
                vinyl_brake,
                False,
                description="Power A down like a turntable over two beats into B's downbeat",
            )
        )
    if flags.on("move.loop_roll_build"):
        recipes.append(
            Recipe(
                "loop_roll_build",
                loop_roll_build,
                False,
                description="Tighten A's final bar into accelerating beat rolls into B's drop",
            )
        )
    if flags.on("move.double_drop"):
        recipes.append(
            Recipe(
                "double_drop",
                double_drop,
                True,
                lengths=(8, 16),
                description=(
                    "Align both builds so both drops land together on beat one "
                    "with clean bass handover"
                ),
            )
        )
    recipes += _craft_recipes()
    # every move answers to its own flag, the core ones too; a cut can't be turned off
    return {
        recipe.name: replace(recipe, make=finished(recipe.make))
        for recipe in recipes
        if recipe.name == "cut_on_one" or move_on(recipe.name)
    }


def _craft_recipes() -> list[Recipe]:
    """The DJ craft moves (docs/research/dj-craft-2.md), each listed only with its flag on. Each
    module's lane decides its lengths, fit and bonus; a recipe that makes no script for a pair is
    stepped over as any other is."""
    recipes: list[Recipe] = []
    # a stem move needs stems too: a `flags.bound` block naming only `stems` leaves the move's own
    # answer as shipped, so its `requires` is checked here as well
    if flags.on("move.mashup") and flags.on("stems"):
        from selecta.planner_core.recipes.mashup import (
            mashup,
            mashup_bonus,
            mashup_fit_score,
            mashup_room,
        )

        recipes.append(
            Recipe(
                "mashup",
                mashup,
                True,
                lengths=(16, 32),
                description="A's vocals ride B's beat for a section, then B's voice takes over",
                room=mashup_room,
                fit=mashup_fit_score,
                bonus=mashup_bonus,
            )
        )
    if flags.on("move.acapella_out") and flags.on("stems"):
        from selecta.planner_core.recipes.acapella import (
            acapella_bonus,
            acapella_fit,
            acapella_out,
            acapella_room,
        )

        recipes.append(
            Recipe(
                "acapella_out",
                acapella_out,
                False,
                description="A drops to its voice alone for a bar or two, then B slams in",
                room=acapella_room,
                fit=acapella_fit,
                bonus=acapella_bonus,
            )
        )
    if flags.on("move.backspin"):
        from selecta.planner_core.recipes.spins import backspin, backspin_bonus, backspin_fit

        recipes.append(
            Recipe(
                "backspin",
                backspin,
                False,
                description="Spin A backwards like a record, B on the next downbeat",
                fit=backspin_fit,
                bonus=backspin_bonus,
            )
        )
    if flags.on("move.reverse_reverb"):
        from selecta.planner_core.recipes.spins import (
            reverse_reverb,
            reverse_reverb_bonus,
            reverse_reverb_fit,
        )

        recipes.append(
            Recipe(
                "reverse_reverb",
                reverse_reverb,
                False,
                description="B's first beat swells in backwards out of a room onto its downbeat",
                fit=reverse_reverb_fit,
                bonus=reverse_reverb_bonus,
            )
        )
    return recipes


BRIDGE_GATE_GAP = 0.085
"""Loose enough for the bridge's own gate (`recipes.bridge`), which measures the stretch exactly."""
