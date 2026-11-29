# SelectaDJ Engine Architecture: Local, Browser & Cloud

This document describes how SelectaDJ selects songs, orders sets, picks transitions, adapts to each account's taste (and opt-in Room guest reactions), and executes audio across **Local Desktop**, **On-Device Browser**, and **Cloud**.

## 1. Execution Tiers

| Capability | Local Desktop | On-Device Browser (`cloud.device_*`) | Cloud (`cloud.brain` + `cloud.hosted_brain`) |
| --- | --- | --- | --- |
| **Analysis** | Beat-This, S-KEY, LUFS, sections, chroma, WhisperX lyrics | On-device Beat-This ONNX + tempo, key, LUFS, sections, chroma (`cloud.device_analysis`, default ON) | Server-side full analysis + WhisperX word timing + Modal T4 GPU stems |
| **Set Ordering** | `planner_core.beam` (energy arc, tempo/key/timbre, phrase/word links, `SeamMemory`) | Same `planner_core.beam` via `POST /api/planning/order` when measured; artist-interleaved + crowd-loved + seeded fallback when offline | Same `planner_core.beam` over full workspace catalogue (`cloud.hosted_brain`, default ON) |
| **Edit -> Add Song** | Bridge-aware `before -> X -> after` scoring (`rank_candidates`) | Same bridge-aware ranking via `POST /api/planning/suggest` (`accountSuggest.ts`) + BPM/key badges in `Adder.tsx`; smart artist-declustering offline fallback | Same `POST /api/planning/suggest` over workspace facts |
| **Transition Rendering** | Full Python DSP + Rubber Band + audit/repair loop | Offline WebWorker DSP renderer + audit/repair (`cloud.device_render`, default ON) + hardware-gated ONNX stems (`cloud.browser_stems`, default ON) | Pre-rendered lossless audited seams (`cloud.studio_seams`, default ON) + R2 seam cache |

## 2. Harmonic & Musical Rules

Beyond standard Camelot same-key (`0`) and adjacent (`±1`) compatibility:

- **Whole-Tone Energy Lift (`+2` clockwise, same mode, e.g. `8A -> 10A`):** Rewarded on ascending energy segments (`beam.py`) and given reduced harmonic penalty on short overlaps (`<= 8` bars) in `choose.py`.
- **Brightening Diagonal (`+1` clockwise + Minor -> Major, e.g. `8A -> 9B`):** Shares nearly all scale notes while lifting mood from minor to major; rewarded on ascending segments and softened on short overlaps.
- **Perfect Fifth Power Leap (`+7` clockwise, same mode, e.g. `8A -> 3A`):** Rewarded on peak/late-set energy steps (`progress >= 0.45`) when paired with sharp cuts/drops (`bars <= 2`), while still penalized on long melodic overlaps.
- **Constant-Power Bass-Swap Headroom:** `bass_swap_blend` uses a `-1.5 dB` midpoint crossover dip (`0.58` per track at the swap beat) so coherent sub-bass kicks never double by `+3 dB`.

## 3. Transition Move Catalogue

### Beatmatched & Tempo-Bridged Moves (`seamless` family)
- `bass_swap_blend` — 8/16/32-bar beatmatched overlap trading the low end on a phrase line with constant-power headroom (and `one_drummer` high-band handoff when drum clash is detected).
- `filter_sweep` — High-pass out / low-pass in sweep with phrase-aligned bass trade.
- `loop_room` *(default ON)* — Loops A's last clean bars when an outro is too short for a natural blend.
- `tempo_bridge` *(default ON)* — Strips A to its beat and walks tempo over 16 bars to meet B untouched.
- `tempo_ramp` — Short pitch-fader drift overlap across wider tempo gaps (on request).

### Punchy & Open-Format Moves (`punchy` family)
- `drop_swap` *(default ON, also live in browser)* — Rides A to the phrase line with a 1-beat resonant high-pass reverb breath, kills A on beat 1, and slams straight into B's drop/chorus.
- `hp_tension_cut` *(default ON, also live in browser)* — Sweeps A's low end out over 2 bars (`70 Hz -> 460 Hz`) with resonant mid/high lift so energy stays high without bass mud, then snaps full-spectrum B in on beat 1.
- `vinyl_brake` *(default ON, true varispeed in Python & browser offline render)* — Quadratic turntable motor-off varispeed power-down over 2 beats (drops speed & pitch together cleanly without time-stretch artifacts) into B's downbeat.
- `loop_roll_build` *(default ON)* — Tightens A's final bar into accelerating `1/2 -> 1/4 -> 1/8 -> 1/8` beat rolls (`TransitionScript.extras`) with a resonant rising high-pass sweep straight into B's drop on beat 1.
- `cut_on_one`, `echo_out`, `delay_throw`, `reverb_wash` — Core phrase-aligned cuts and tempo-synced tails.

## 3.5 Transition Decision Variables & Failure-Mode Guards

Every transition candidate is weighed across 10 real-world DJ variables before rendering, and verified by the audio audit/repair loop (`audit/checks.py` + `planner_core/repair.py`, up to 4 automatic retries + guaranteed clean cut fallback):

1. **Grid confidence & tempo stability:** Shaky/live-drummer grids disable beatmatched blends and prefer reverb/cuts.
2. **Tempo gap & half/double-time folding:** `<= 3%` natural blends, `3–8%` stretched blends or `tempo_bridge`, `> 8%` tempo-free open-format exits.
3. **Section-level chroma harmony + Camelot lifts:** Whole-song key labels plus bar-level spectral roughness (`_predicted_clash`) and `+2` / `+1M` / `+7` energy lifts.
4. **Vocal activity & hook-in-fade:** Blocks overlapping vocals, prevents fading in hooks, protects mid-line phrasing, and adapts echo/wash tail length to B's vocal runway.
5. **Drum / percussion clash (`rhythm.py`):** Enables `one_drummer` phrase-aligned high+low handoff when dense percussion would clash.
6. **Sub-bass density & constant-power headroom:** Adapts swap bar to `low_share_bars` with a `-1.5 dB` crossover dip.
7. **Cue roles & drop-entry protection:** Penalizes `drop_swap` / `loop_roll_build` into low-energy intros, and penalizes `vinyl_brake` over active singing.
8. **Loudness, quiet time & peak safety:** Every rendered clip is audited for entry level (`<= 2.5 dB`), level fall (`<= 3.5 dB`), quiet time, true peak (`<= -1 dBTP`), and stretch (`<= 8%`).
9. **Set-wide move variety (`beam.py`):** Prevents repeating signature FX (`vinyl_brake`, `loop_roll_build`, `drop_swap`, `hp_tension_cut`, `echo_out`, `reverb_wash`) back-to-back and gently varies long blend streaks.
10. **Per-account & opt-in crowd taste (`SeamMemory`):** Dynamically weights moves and pairs from account ratings and opt-in room guest reactions.

### Stem & Wordplay Moves
- `vocal_ride`, `stem_arrange` ("Strip and land"), `stem_intertwine` ("Intertwined stems"), `stem_studio`.
- `word_blend`, `word_exchange`, `phrase_roll`, `word_cut`.

## 4. Per-Account & Opt-In Room-Guest Adaptive Learning

Each account's DJ engine dynamically transforms based on its own transition ratings and (optionally) live Room guest reactions:

1. **Per-Account `SeamMemory` Everywhere:**
   - Rating a seam Good/Bad (`POST /api/seams/{key}/rate`) updates `SeamMemory` (`move_factor`, `taste`, `pair_value`, `learned_fit`).
   - All Cloud planning endpoints — `POST /api/planning/candidates`, `POST /api/planning/candidates/script`, `POST /api/planning/order`, and `POST /api/planning/suggest` — load `_memory(store)` so personal ratings immediately reshape move selection and track ordering.
   - `GET /api/memory/ratings` exposes `taste` (per-move multipliers around `1.0`) and `summary` (including `crowd_blends`), which `web/src/cloud/accountTaste.ts` feeds into browser-side `chooseMove` (`web/src/dsp/seamScript.ts`).
2. **Per-Room `learn_from_guests` Toggle:**
   - `RoomSettings.learn_from_guests` (default `true`, configurable in both `RoomStart.tsx` when opening a room and live in `RoomSocial.tsx` under **Together**) lets the host decide per room whether guests' **"Loved that blend"** reactions feed into the host's long-term `crowd_marks` and `SeamMemory`.
   - When **off** (e.g. a private gig or one-off party), guests still see live reaction counts and the night's recap, with **zero** effect on the host's personal DJ engine.
   - When **on**, `SeamMemory.learn_crowd_blends` folds bounded room-blend signals into pair values and clean move taste without ever overriding the host's explicit personal dislikes.
