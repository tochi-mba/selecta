"""The key-moved blend (`cloud.key_moved_blend`, `planner_core.chord_answers`).

Two songs the member said line up once the incoming one is moved some semitones get the blend on
their shared bars (`chord_answers.lined_cues`), made by the move's own recipe, with the incoming
song moved that far while it plays under the outgoing one. The move is pitch only: one Rubber Band
pass with the voice's formants kept (`render.dsp.stretch_to_warp`), so every beat stays where the
blend's own timing puts it and the tempo match is untouched.

Why it is made this way:

- The incoming song is moved from its very first sample, so nobody hears it change key on the way
  in: it arrives in the outgoing song's key, which is the overlap the audition played the member
  ("both at once", `discovery.hearing`) before they said yes.
- The outgoing song is never touched, so the song the room is listening to never changes key.
- It goes back to its own key in one step on a downbeat once the outgoing song has gone: the first
  bar line at or after the overlap's end where it is not mid-line (where its sung words are known),
  else the overlap's end, which is where its shared bars end. Songs change key on a bar line
  between phrases, and a DJ player's key shift steps. A glide back over a bar or two would bend
  every held note and voice through the pitches in between, which is heard as the record slowing
  down or speeding up, and nothing else is playing by then to cover it.
- The step is a 40 ms equal-power crossfade from the moved audio to the song as it plays unmoved,
  ending on the downbeat (`render.script.KeyMove`): the downbeat itself, and everything after it, is
  exactly the song without the move, so the clip still joins the song's own file sample for sample.
- At most `MOST_SEMITONES` either way, the smaller way round, as the audition moved it.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

from selecta.analysis.song import Cue, SongInfo
from selecta.planner_core.chord_answers import MOST_SEMITONES, moved_words
from selecta.planner_core.recipes import MakeScript, Recipe
from selecta.render.script import KeyMove, TransitionScript

KEY_RETURN_FADE = 0.04
"""Seconds the step back takes, ending on the downbeat: short enough to be heard as one step, long
enough not to click."""
JOIN_SECONDS = 0.03
"""The clip's last 30 ms join the incoming song's own file (`render.engine.in_context`, the
browser's `renderedSeam.ts`), so the song is back in its own key before them."""


@dataclass(frozen=True)
class KeyMoved:
    """A blend's recipe with the incoming song moved `semitones` while it plays under the outgoing
    one. Called as any recipe is, so every studio that makes a candidate's script makes this."""

    make: MakeScript
    semitones: int

    def __call__(
        self, a: SongInfo, b: SongInfo, exit_cue: Cue, entry_cue: Cue, bars: int, **options
    ) -> TransitionScript | None:
        script = self.make(a, b, exit_cue, entry_cue, bars, **options)
        return None if script is None else key_moved(script, a, b, self.semitones)


def keyed(recipe: Recipe, semitones: int) -> Recipe:
    """`recipe` with the incoming song moved `semitones` (`KeyMoved`), under the same name, so
    the move is still a blend everywhere a move is named, counted or rated."""
    return replace(recipe, make=KeyMoved(recipe.make, int(semitones)))


def back_at(script: TransitionScript, b: SongInfo) -> float | None:
    """The clip second the incoming song is back in its own key: the first of its bar lines from
    the overlap's end where it isn't mid-line, else the overlap's end. None when the clip has no
    bar line there before its last join."""
    end = float(script.overlap[1])
    latest = float(script.duration) - JOIN_SECONDS
    warp = script.b.warp
    bars = np.asarray(b.bar_times, dtype=np.float64)
    inside = bars[(bars >= warp.source[0]) & (bars <= warp.source[-1])]
    lines = [float(t) for t in np.atleast_1d(warp.output_at(inside)) if end - 1e-3 <= t <= latest]
    if not lines:
        return None
    for line in lines:
        if not (b.vocals_known and b.mid_line(float(warp.source_at(line)))):
            return line
    return lines[0]


def key_moved(
    script: TransitionScript, a: SongInfo, b: SongInfo, semitones: int
) -> TransitionScript | None:
    """`script` with its incoming song moved `semitones` until `back_at`, or None where it can't
    be: a move past `MOST_SEMITONES`, or no downbeat to step back on before the clip ends."""
    if semitones == 0:
        return script
    if abs(semitones) > MOST_SEMITONES:
        return None
    back = back_at(script, b)
    if back is None:
        return None
    script.b.key_move = KeyMove(float(semitones), back, KEY_RETURN_FADE)
    script.meta["key_move"] = {
        "semitones": int(semitones),
        "back": back,
        "words": moved_words(a, b, semitones),
    }
    return script


__all__ = ["KEY_RETURN_FADE", "KeyMoved", "back_at", "key_moved", "keyed"]
