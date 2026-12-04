/** The browser half of engine audit C1: a transition must not start before the one into the same
 * song has ended.
 *
 * The planner is asked for a pair with the settle rule only (`leave_after` 30 s, the shortest a
 * song plays, LEAVE_AFTER_SECONDS), as before. When the answer's top choice starts inside the
 * previous seam, that is before native A has taken over from the clip that brought it in, the pair
 * is asked again with `leave_after` = that clip's `b_source_end` (where native A takes over, in A's
 * own seconds), and the second answer is used. The same rule runs on the server (the cloud half of
 * C1); both sides ask without the previous seam first, so a pair whose seams do not touch is
 * planned the same with or without it. Pure. */

import { LEAVE_AFTER_SECONDS } from '../dsp/seams';
import { aSourceStart } from '../dsp/render/script';
import { scriptFromJson } from '../dsp/render/scriptJson';
import type { CandidatesAnswer } from './deviceStudio';

/** How far inside the previous seam a start must be to count: less is rounding. */
const INSIDE_SECONDS = 1e-3;

/** Where the top choice leaves A, in A's seconds: its script's first second of A, or, with no
 * script, its exit cue. A cue is never earlier than the start, so a cue inside the previous seam
 * means the start is too; a cue past it says nothing, and the pair is not asked again. Null when
 * neither can be read. */
export function topStart(answer: CandidatesAnswer): number | null {
  const top = answer.options?.[0];
  if (!top) return null;
  if (top.script && typeof top.script === 'object') {
    try {
      return aSourceStart(scriptFromJson(JSON.stringify(top.script)));
    } catch {
      // read from the cue below
    }
  }
  const exit = Array.isArray(top.option?.exit_cue) ? top.option.exit_cue[1] : NaN;
  return Number.isFinite(exit) ? exit : null;
}

/** Whether the answer's top choice starts before `enteredUntil` (the previous seam's end in A). */
export function startsInside(answer: CandidatesAnswer, enteredUntil: number): boolean {
  const start = topStart(answer);
  return start !== null && start < enteredUntil - INSIDE_SECONDS;
}

/** The `leave_after` to ask again with: the previous seam's end, never under the settle rule. */
export function leaveAfterFor(enteredUntil: number): number {
  return Math.max(LEAVE_AFTER_SECONDS, enteredUntil);
}
