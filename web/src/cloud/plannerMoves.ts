import type { SeamMove } from '../dsp/seamScript';

/** Each move the account's planner can name (src/selecta/planner_core/recipes/__init__.py
 * `all_recipes`), and the move this browser's live engine plays for it (dsp/seamScript.ts), or
 * null where the live engine can't play it honestly. A null move is passed over for the planner's
 * next-ranked choice (cloud/accountSeams.ts). The one table; docs/engineering/device-to-account.md
 * repeats it. Word moves (`styles.wordplay`) and stem moves are never in the planner's list for a
 * pair, and a name not here is passed over too. */
export const PLANNER_MOVES: Readonly<Record<string, { live: SeamMove; beatmatched: boolean } | null>> = {
  // blend.py: the overlap ends on the exit bar, equal-power gains over 65 percent of it, one low
  // end traded on a bar line; the live move is the same, B stretched to A's tempo for the overlap
  bass_swap_blend: { live: 'bass_swap_blend', beatmatched: true },
  // blend.py: the same bass trade, A's highpass 30 Hz to 2 kHz, B's lowpass 300 Hz to 20 kHz
  filter_sweep: { live: 'filter_sweep', beatmatched: true },
  // exits.py: a declicked cut at the exit cue, B from its entry cue; the live cut is the same
  cut_on_one: { live: 'cut_on_one', beatmatched: false },
  // exits.py: A's last beat into an in-time echo as B lands; the live return is the same recipe
  echo_out: { live: 'echo_out', beatmatched: false },
  // exits.py: A's last two beats into a room as A fades over a beat; the live wash is the same
  reverb_wash: { live: 'reverb_wash', beatmatched: false },
  // exits.py: 1-beat resonant high-pass breath into B's drop/chorus; live seamScript plays it
  drop_swap: { live: 'drop_swap', beatmatched: false },
  // exits.py: 2-bar high-pass low-end sweep building tension, then B snaps in full on beat 1
  hp_tension_cut: { live: 'hp_tension_cut', beatmatched: false },
  // exits.py: the turntable brake, A's speed and pitch falling together into a cut; the live
  // engine plays the same brake (seamScript.ts rate events)
  vinyl_brake: { live: 'vinyl_brake', beatmatched: false },
  // exits.py: A's last bar repeated in ever shorter slices; the live engine cannot repeat a
  // playing song (it would play a filter drop under this name), so only the rendered path plays it
  loop_roll_build: null,
  // double_drop plays as a beatmatched bass-swap blend live when not made ahead, and the record
  // says so (accountSeams.ts playAsPlanned writes the swap on the schedule's `degraded`)
  double_drop: { live: 'bass_swap_blend', beatmatched: true },
  // blend.py rides both songs to a shared tempo; the live engine never changes the playing song's speed
  tempo_ramp: null,
  // exits.py throws A's last sung word into a delay; the browser knows no word timing
  delay_throw: null,
  // loop.py repeats A's last clean bars under B (move.loop_room); the live engine cannot loop a
  // playing song, so only the rendered path (dsp/render/) plays it, from the planner's script
  loop_room: null,
  // bridge.py walks A's tempo to B's over sixteen bars (move.tempo_bridge); the live engine never
  // changes the playing song's speed, so only the rendered path plays it, from the script
  tempo_bridge: null,
  // mashup.py lays A's separated voice over B's beat for a whole section (move.mashup), and
  // acapella.py leaves A's voice alone before B slams in (move.acapella_out): both play from A's
  // vocal stem, which the live engine has no way to split while it plays, so only the rendered path
  mashup: null,
  acapella_out: null,
  // spins.py plays A backwards (move.backspin) or B's first beat reversed through a room
  // (move.reverse_reverb); the live engine cannot read a song backwards, so only the rendered path
  backspin: null,
  reverse_reverb: null,
};

/** The live move for a planner move, or null when it has none. */
export function liveMoveFor(move: string): { live: SeamMove; beatmatched: boolean } | null {
  return Object.prototype.hasOwnProperty.call(PLANNER_MOVES, move) ? PLANNER_MOVES[move] : null;
}
