<!-- Design for Lucy's one-click actions (approved by the owner 2026-12-01). Status: in progress. WeftAI 0.8.0 approvals: tochi-mba/weftai-python#47 and tochi-mba/weftai#19. -->

# Lucy acts in SelectaDJ: one-click actions in her chat, merged live into what is playing

## Context
The owner asked Lucy to cut the old songs after the one playing. She proposed cutting songs 10 to 30, then said "check it in the Your mix pane, then press Save". The owner wants three things:
- a widget inside the chat to accept her change;
- Lucy able to ask for many kinds of actions;
- an accepted change to the playing mix that merges cleanly, so the next song is the new next song.

What the code does today:
- **Two mixes.** Cloud Lucy reads and edits browser **recipes**, but the mix that plays is the **account mix** (the engine_store `queue`, `cloud.account_mixes`, on by default). The two can drift, so she can propose against the wrong mix (`cloud_tools.py:236-252`, `cloud_port.py:373-389`).
- **Save doesn't touch what plays.** On a change proposal it writes only a recipe revision plus a draft (`mix_import.sync_committed_mix(played=False)`).
- **Save and play loses work.** It rewrites the queue with every seam dropped, then restarts from song 1 (`Lucy.tsx:325-330`).
- **The player doesn't re-plan.** Its scheduler plans the next song once, about 1 s into the current one, and nothing clears that plan when the mix changes (`engine/scheduler.ts:636-640, 755-757`). So the old next song still plays. Removing songs before the playing one also leaves the engine's index wrong.
- **Other devices get a banner.** A speaker that is another device gets "X made a new mix: Play it now / Keep playing", and Play it now plays from the top (`useAccountMix.tsx:95-115, 166-186`).
- **What already exists to build on:**
  - safe save checks: approve and commit, a 300 s token, an idempotency key, refusal of a stale mix (`cloud_proposals.py:274-391`);
  - local Lucy's inline `PermissionCard` (`LucyCards.tsx:263-326`);
  - the self-contained `Approve` component (`LucyApprove.tsx`).
- **WeftAI 0.7.0 cannot pause a plan for a person.**
  - A step ends only `ok | error | skipped`, and `beforeStep` can only veto, as an error. It also runs under the 10 s step timeout.
  - `confirmWrites` is "planned" in `agentweft/docs/design-notes.md:88` (idea #4).
  - The owner wants WeftAI improved and released, so any project can do this, and Selecta then plugs it in (owner, 2026-12-01). **Part A builds approvals into WeftAI 0.8.0; Part B uses it in Selecta.**

Owner decisions (2026-12-01):
- one click applies, with Undo after, and no dialog;
- a setting "Apply my mix changes without asking", off by default;
- actions: change the playing mix, play a new mix now, play next / skip to, save as draft, plus any other genuinely useful ones.

## Part A: WeftAI 0.8.0, approvals (Python `weftai-python` and TypeScript `agentweft`, in lockstep)

**Rules of those repos:**
- **No subagents there** (their `AGENTS.md`): I write it myself.
- **Same version in both repos (ADR-0002, `AGENTS.md`).**
- **Checks to pass:**
  - Python: `just verify`, which runs ruff, basedpyright strict + `--verifytypes`, and pytest at 100% coverage.
  - TypeScript: vitest, biome and tsc.
  - Both: the parity checks (`weftai/tools/parity.md`, `weftai/tools/surface.json`).
- **Files stay at 1,000 lines or fewer.**
- **Leave the old checkouts alone.** Both main checkouts are 4 commits behind and hold someone's uncommitted em-dash edits. I leave them as they are and work in fresh worktrees from `origin/main`: `../weftai-python-approvals`, `../agentweft-approvals`.

**ADR-0016 "Approvals: a write that waits for a person"** (Python `docs/adr`; TypeScript records it in `agentweft/docs/design-notes.md` and marks idea #4 done). The API, mirrored in both languages:
- **Marking a write as needing approval.**
  - Operation option `approval`: `"always" | "never" | (args, ctx) -> bool`.
  - Runtime option `confirmWrites: bool | (step) -> bool`: the one-flag form, meaning every write asks unless its operation says `"never"`.
  - An optional read-only `preview(args, ctx)` on an operation describes the change for the person (for example: −21 songs, next up X). It runs inside limits, and its errors become a plain sentence.
- **New step status `"waiting"`.** It is added to the four places the status is defined (`weftai/executor/types.py:55`, `weftai/plan/rerun.py:24`, `weftai/trace.py`, TS `agentweft/executor/types.ts:19`).
  - A waiting write does not run. Its `StepResult` carries `approval: {id, operation, args, fingerprint, note, preview?, expiresAt?}`. The fingerprint is a sha256 of the operation and its resolved args.
  - Steps that depend on it are `skipped` with "Waits for approval of step 'x'." (`_skip_if_blocked`).
  - Later writes are **held**, as `skipped` with "Held until step 'x' is decided", so writes still happen in plan order.
  - Reads that don't depend on it run normally.
- **What `execute` returns.** It gains `pending: ApprovalRequest[]`. The model text renders `x: waiting for approval - <note>` and adds one sentence: "Nothing in a waiting step has happened; the person decides." The formatter gets a branch and a budget rule for it.
- **New hook `onStepWaiting`.** Selecta's cards map it.
- **`PlanRecord.outcome` records `waiting`.** The stored record keeps each pending request.
- **Resume.** The same rerun entry point resumes a plan: `execute({"rerun": planId, "steps": []}, {decisions: {approvalId: "approve" | "decline"}})`.
  - Approved waiting writes run once, bypassing approval for that step only. Held and dependent steps then run, and `ok` steps are reused.
  - Declined writes become `skipped` ("Declined by the person.") along with their dependents.
  - Steps with no decision stay `waiting`.
  - A write that already ran is never repeated (`rerun.write_would_repeat`).
- **New issue codes**, documented in `weftai/docs/plan-format.md` and `agentweft/docs/plan-format.md`:
  - `approval.unknown`;
  - `approval.not_waiting`;
  - `approval.changed` (the args fingerprint differs from what was approved);
  - `approval.expired` (from `approvalTtlMs`).
- **Across processes.** The host passes its own `PlanStore` and results store (ADR-0015). The docs show the pattern with a worked example, and `weftai-testing` gets helpers (`approve_all`, `decide`).
- **Other packages.**
  - `weftai-mcp`: pending approvals come back as structured content with the note.
  - `weftai-cli`: prints waiting steps.
  - `providers`: unchanged unless the surface check needs exports.
- **Version 0.8.0 everywhere.**
  - Python: the root and package `pyproject.toml` files, the exact pins, `VERSION`, `weftai/tools/surface.json`, `uv.lock`, and a towncrier fragment.
  - TypeScript: a changeset, then `sync-version`.
- **The npm 0.7.0 release never went out.** npm still says 0.6.0, and the "Version packages" PR #18 merged without a publish. I'll find out why from the release run (likely `NPM_TOKEN`). 0.8.0 then publishes cleanly (npm goes 0.6.0 → 0.8.0, explained in the changelog).
- **Release.** One PR per repo. The owner merges them.
  - Python: a `v0.8.0` tag runs `release.yml`, which publishes to PyPI with trusted publishing.
  - TypeScript: merging the changesets "Version packages" PR publishes to npm.
  - **Pushing the tag and merging the version PR make public releases, so I'll ask the owner at that moment.**

## Part B: Selecta plugs it in

### 1. Lucy asks; the person accepts (server)
- **Pin and tier.**
  - Pin `weftai==0.8.0` in `pyproject.toml` and `uv.lock`.
  - Add tier `ask` to `policy.TIERS` (`src/selecta/lucy/policy.py`). It is not autonomous and not a never-tool.
  - `Builder.define` (`lucy/core/bundle.py:216-239`) maps `ask` to a WeftAI write with `approval` set and `idempotent: True`, and fills `note` and `preview` for the card.
  - `lucy/core/cards.py:32-39` `status_of` gains `waiting`, shown as "Waiting for you", not "failed".
- **Each action is a real WeftAI operation** that does the change when it runs (§2). WeftAI holds it at `waiting` until the person decides, so Selecta writes no separate "pending" logic.
- **End of turn.** For each `pending` request, Selecta stores a row in a new table `lucy_cloud_actions` and sends `action.proposed`.
  - Migration: Alembic on SQLite and PostgreSQL, with row-level security like the other `lucy_cloud_*` tables, and a tenant-isolation test.
  - Columns: id = the approval id, plan id, workspace, conversation, kind, summary, preview, base, status, result, undo, idempotency key, times.
  - The plan itself is kept (`lucy_cloud_plans`, `TurnPlans`, already stored with its seeds).
  - The conversation snapshot returns `actions` (today `cards: []`, `cloud_routes.py:312`).
- **Accept** (`POST /api/lucy-cloud/actions/{id}/accept {idempotency_key, option}`) resumes the stored plan as `cloud_plans.rerun()` does: load it, re-seed the results, call `execute` with `decisions={id: "approve"}` and writes allowed.
  - The operation re-checks its base (for example the mix order fingerprint) and refuses as `stale` in words.
  - The same key again replays the first answer.
- **The other routes.**
  - `decline` resumes the plan with `decline`.
  - `undo` runs the action's inverse (§2).
  - Each checks the workspace permission (`MIXES_EDIT` for mix kinds, the rooms permission for rooms) and `lucy.actions`.
  - Each sends `action.updated`.
- **Replaced actions.** A newer pending action of the same kind and target marks the older one `replaced`, and accepting it gives `approval.not_waiting`.
- **Lucy learns what happened.** A seed / world fact (`cloud_seeds.py`) tells her next turn what was accepted, declined, undone or failed.
- **Prompt and cards.** `cloud_prompt.py`: ask with an action when the person wants something done; it waits for their click; never say it is done. `cloud_cards.py` gets words for each kind.
- **Auto-apply.** The setting (§5) passes `confirmWrites` as a predicate that returns false for the server kinds that are safe to auto-apply, so those run in the turn itself and the card shows Applied + Undo.

### 2. The actions (all on day one), and where each one runs
| Kind (operation) | What Accept does | Runs | Undo |
|---|---|---|---|
| `mix.apply` (from `proposals.change`) | Writes the account mix order with `reordered()` (seams and locks kept where the pair survives) and remembers it for Undo | server, then live merge (§4) | `/mix/undo` when this change is still the latest, else disabled with the reason |
| `mix.playNew` (from `proposals.new`) | Options **After this song** (default; the new mix's first song comes next) or **Now**; the old mix becomes a draft | server writes the order; the speaker merges | puts the previous mix back |
| `mix.saveDraft` | Saves the mix as a draft in My Mixes | server | deletes the draft |
| `mix.playNext {song}` | Puts the song right after the playing one | server (order) | removes it |
| `mix.skipTo {position}` | Jumps to that song now; whether it blends or cuts follows the player's own rule | server queues the command on the account's playback session (the channel remotes already use), which the speaker follows | none (said on the card) |
| `mix.steer {energy shape, length}` | `POST /steer` (the rest builds up / cools down / fills to N min) | server | previous steering |
| `mix.transition {position, move}` | Chooses the move into that song (`POST /mix/{i}/seam`) | server | previous move |
| `mix.lock {song}` | Keeps a song in place through later changes | server | unlock |
| `songs.neverPlay` / `songs.favourite` | Marks or unmarks the song | server | inverse |
| `transitions.rate {pair, good/bad}` | Rates it as the editor's Good/Bad does | server | clears the rating |
| `room.open {name, preset}` / `room.end` | Opens or ends the room (same refusals as the page) | server | ends / none |
| `room.requests {accept/decline ids}` | Takes or turns down guests' songs (joins with `keep_position`, as today) | server | inverse |
| `playback.moveTo {device}` | Moves playback to another open device (existing move offer) | playback session command, as for skipTo | move back |
| `memory.remember` | unchanged (`save` tier) | | |

Server kinds call the same store functions as the page's own routes (`cloud_brain/mixes_routes.py`, rooms lifecycle, facts), never new copies.

### 3. Lucy edits the mix that plays
- With `cloud.account_mixes` on, `cloud_tools.current_recipe` and `CloudData.current_mix` read the **account mix** (`mix.read_mix` / `payload`). The base becomes the order fingerprint (the `x-mix-order` string), not a recipe revision.
- `proposals.change` returns a `mix.apply` action.
- Save-and-play's `sync_committed_mix(played=True)` keeps seams using `reordered()` instead of `write_queue(seam=None)`.
- She is told which song is playing (she already reads "song 9 is playing") and its position, so a change "after this one" is applied relative to it.

### 4. Live merge in the player (web)
- **New `mergeProgramme(next, playing)`** in `web/src/cloud/deviceMusicPlayer.ts` and `engine/scheduler.ts`:
  1. Find the playing song in the new order by song id, taking the position nearest its old index, and **remap the engine's index**.
  2. **Playing song removed:** it keeps playing, untouched. Next is whatever slid into its place, the same rule as local `player.ts:549/773/925`. If nothing did, next is the following song, and at the end of the mix it ends as it does today.
  3. If the **planned next** differs from the new next, cancel the plan when its transition hasn't started and re-plan. If a crossfade is already under way, let it finish, then merge from the incoming song.
  4. Re-planning close to the switch point when the new seam isn't ready uses the scheduler's existing fallback (worked out live / cut). It never goes silent and never restarts.
- **Studio follow and cloud seams already re-prepare.** I'll check that the pair (playing song → new next) is prepared first.
- **Remote speaker.** The speaker's `follow` (`usePlaybackDevice.ts:228-262`) uses the same merge. `publishProgramme` still reports position.
- **Banner change.** `mix.current` carries `origin` (`lucy`, `device`, `undo`) and `keep_playing`. The speaker merges silently and shows a short toast: "Mix updated. Next: Rihanna - Umbrella", with Undo. The "made a new mix" banner stays only for a whole new mix from another device without After this song.

### 5. The card in Lucy's chat (web)
- **New `ActionCard`** (in `views/LucyCards.tsx` or a sibling file; files stay under 1,000 lines) is shown inline in `LucyTranscript.tsx`, the drawer and the booth.
  - **Pending:** one main button (Apply / Play after this song / Save / Accept), the other options, and Not now. For a mix change it shows a small preview (−21 songs, 82 → 61, next up: X).
  - **Then:** Applying… → Applied (Next up: X, plus Undo) / Declined / Stale ("Your mix changed since. Ask Lucy to redo it", with a button that sends that message) / Replaced / Failed (reason + Try again) / Not allowed (a member without rights sees it read-only).
- **Undo** lasts until the next change to the same thing.
- **Behaviour.**
  - Idempotency keys are kept in sessionStorage, as `LucyApprove` does.
  - Cards stay in step across devices through the events.
  - Offline: the button says it needs a connection.
  - The Your mix pane stays as the place to look over and edit a proposal before applying.
- **Setting.** "Apply my mix changes without asking" goes in Lucy's settings (`cloud_settings.py` phase `auto_apply`, off by default).
  - With it on, server-run kinds (mix.apply, playNext, saveDraft, steer, transition, lock) apply at the end of her turn and the card shows Applied + Undo.
  - Playback, room and song-mark kinds always ask.
  - Lucy's settings list says so.

### 6. Flags (each must reflow when off)
- **`lucy.actions`** (default on, requires `lucy.cloud_plans`). Off: no `ask` operations, no cards, today's pane and Save exactly as now.
- **`cloud.live_merge`** (default on). Off: today's player behaviour and banner.
- The auto-apply setting is a setting, not a flag.

### 7. Edge cases covered
- **The mix moved on.** The mix changed after the proposal → stale card with Redo. Songs left the library → refused in words. The playing song was cut → it keeps playing and what slid in comes next. A change touches songs before the playing one → the index is remapped. The transition into the old next song is already sounding → it finishes, then the merge.
- **Where the music plays.** Nothing playing → applies, no merge. Another device is the speaker → it merges via `mix.current`. Two pages open → one accept wins and the other card updates. The speaker goes offline mid-apply → the mix is still saved and merges when it returns.
- **Clicking and timing.** A double click or a lost reply → idempotent replay. Two of her proposals pending → the older one is marked Replaced.
- **People, flags and settings.** A member without edit rights → card is read-only. The proposals or commit setting is off → no action cards, and she says so. Account mixes off → the recipe path stays as it is today.
- **Undo.** Undo after another change → disabled, with the reason.
- **What she affects.** Guest requests already in the mix → she names any her change would drop. Locked songs → never cut without saying.
- **Limits and plan.** Rooms on a plan without them → the page's own refusal words. Lucy's allowance spent → the built-in answerer offers no actions.

## Files (main ones)
- **WeftAI Python** (`packages/weftai/src/weftai/`):
  - `operation.py`, `weftai/executor/types.py`, `weftai/executor/runtime.py`, `weftai/plan/rerun.py`, `weftai/plan/validate.py`, `errors.py`, `weftai/format/step.py`, `weftai/format/formatter.py`, `trace.py`, `__init__.py`;
  - the `weftai-mcp`, `weftai-cli` and `weftai-testing` packages;
  - in the weftai-python repo: `weftai/docs/adr/0016-*`, `weftai/docs/plan-format.md`, `weftai/docs/writing-operations.md`, `weftai/tools/surface.json`, `weftai/tools/parity.md`.
- **WeftAI TypeScript** (`agentweft/packages/core/src/`): the same modules (`operation.ts`, `executor/*.ts`, `plan/*.ts`, `format/*.ts`, `index.ts`), `docs/`, and a changeset.
- **Selecta server:**
  - `src/selecta/lucy/`: `policy.py`, `lucy/core/bundle.py`, `cloud_ops.py` and a new `cloud_actions.py` (ops + executors).
  - `src/selecta/lucy/`: `cloud_port.py`, `cloud_tools.py`, `cloud_proposals.py`, `cloud_routes.py`, `cloud_seeds.py`, `cloud_prompt.py`, `cloud_cards.py`, `cloud_settings.py`, `cloud_schema.py`.
  - A new Alembic migration.
  - `engine_store/mix_import.py`, `cloud_brain/mix_current.py`, and the `flags/*.json` files.
- **Web:**
  - Player: `cloud/deviceMusicPlayer.ts`, `engine/scheduler.ts`, `cloud/useAccountMix.tsx`, `devices/usePlaybackDevice.ts`, `cloud/CloudShell.tsx`.
  - Lucy UI: `views/LucyCards.tsx` (+ a new `LucyActionCard.tsx`), `views/LucyTranscript.tsx`, `views/Lucy*.tsx`, `lucy/reducer.ts`, `lucy/client.ts`, `lucy/types.ts`.
- **Docs:** an ADR for gated actions, the flag catalogue, and `docs/todo` for anything left.

## Delivery
1. **WeftAI first (Part A), myself, no subagents.**
   - Python and TypeScript worktrees from `origin/main`, with one PR in each repo.
   - Each PR gets the ADR, code, docs, parity entries, changelog, and the 0.8.0 version bump.
   - Their checks run in their own CI. The owner merges.
   - I ask before the tag push and the npm version-PR merge that publish.
2. **Selecta (Part B)** goes on the one open Selecta PR (fold into #217 if it is still open, else a new branch from main and a new PR). Commit and push after each step.
   - The build lanes can start against the 0.8.0 API before it is published, and the pin flips once PyPI has it.
   - Lanes:
     - server actions on WeftAI approvals;
     - Lucy on the account mix;
     - live merge in the player;
     - chat card + setting.
   - These may use subagents (Selecta allows them; Fable for the hard lanes).
3. All code is written before any tests run (owner's order). Every command has a time limit.

## Verification
- **WeftAI**, both repos:
  - Python `just verify` (100% coverage) and the TypeScript vitest/biome/tsc gates, plus the parity checks.
  - New tests for waiting, held and skipped dependents; resume with approve, decline and no decision; changed args; expiry; never repeating a write; the formatter text; `onStepWaiting`; a cross-process resume with host stores.
  - The same sentences in both languages.
- **Selecta, targeted pytest:**
  - action lifecycle, idempotency, stale, replaced, permissions, RLS isolation;
  - each executor and its undo;
  - Lucy reading the account mix;
  - prompt and settings wording, flag-off reflow.
- **Vitest:**
  - `mergeProgramme` cases: cut after, cut before, playing removed, mid-crossfade, end of mix, remote speaker;
  - card states.
- **ruff and tsc.**
- **Staging in Helium, after the deploy:**
  - play a mix, ask Lucy "cut the old songs after this one", click Apply, and check the playing song carries on and the next song is the new next one;
  - Undo;
  - try play after this song, play next, skip to, open a room;
  - check the phone as speaker.
- CI runs the full suites.
