# Notes for AI agents working on SelectaDJ

Read this before changing anything. It is the one entry point for any AI working here (Claude Code reads it through `CLAUDE.md`; Codex, Cursor and others read it directly). Most of this repo was written by AI agents under one owner, so these rules exist because each one was learned the hard way.

## What this is

- **SelectaDJ**, a REX Technologies product: an auto DJ that plans and renders transitions between a person's own songs. Users always see "SelectaDJ"; code, packages and identifiers keep `selecta`.
- **Desktop** (`SELECTA_MODE=local`): the app on the owner's own computer, SQLite, the owner's music folder.
- **Cloud**: the signed-in site. Songs live on the member's devices or in their cloud library ([three places](docs/saas/README.md#three-places)). **On-device mode never sends audio off the device**: every audio feature needs a full browser half (`web/src/dsp/render/engine.ts`, `web/src/engine/scheduler.ts`) beside the Python one (`src/selecta/render/engine.py`), with golden tests in both.

## Where things are

| Path | What |
|---|---|
| `src/selecta/` | Python: FastAPI app (`api.py` Desktop, `api_cloud.py` Cloud), planner (`planner_core/`), render engine (`render/`), analysis, Lucy (`lucy/`), rooms, billing, storage, workers |
| `src/selecta/flags/*.json` | the feature flag registry, one file per area |
| `web/src/` | React and TypeScript site (Vite); `web/e2e/` Playwright on Edge, `web/e2e-cloud/` Cloud Playwright |
| `tests/` | pytest; `tests/e2e_server.py` serves a made-up library for browser tests |
| `docs/adr/` | decisions (ADRs) and registers that CI checks |
| `docs/engineering/` | how the code works: start with `conventions.md`, `how-to.md`, `testing.md`, `architecture.md`, `glossary.md` |
| `docs/todo/items/` | every open piece of work, one file each; `docs/todo/owner-sheet.md` lists what only the owner can do |
| `docs/flags.md` | the flag catalogue, generated |
| `tools/`, `scripts/` | dev tools; `scripts/todo.py` manages to-dos, `tools/smell_scan.py` scans for duplicate and dead code |
| `tryout/` | cards for what only a person can judge (ears, real phones, a real room); `scripts/tryout.py` plans and records them, see `tryout/STRATEGY.md` |

## The rules

**Work and tracking**
- Every piece of work and every finding is a to-do: `python scripts/todo.py add "Title" --area <area> --priority <now|high|normal|later> --who <claude|owner|either> --source "..." --body "what is wrong, where, what good looks like"`. Close with `todo.py done <id> --commit <sha> --note "what changed; which test passed"`; drop with `set --status dropped --note "why"`. Never delete an item file. Run `todo.py check` after editing items.
- A change whose feel, sound or behaviour on real hardware no test can settle gets a try-out card in the same change: `python scripts/tryout.py add <id> --title "..." --area <area> --gear <gear> --session <session>`, then fill in its four sections. A card never gates a feature. Record a hand check with `tryout.py pass|fail|skip <id> --note "..."`; `fail --make-todo` opens the to-do. Run `tryout.py check` after editing cards.
- Plan from the items and the code, not from another branch's CI failures.
- `--who owner` is only for money, keys, accounts, legal text, real phones or venues, and listening by ear. Everything else is the agent's.
- Nothing ships as "not yet": no placeholder copy, stub routes or "coming soon" rows. Finish it or file it.

**Feature flags** (ADR-0390, `docs/engineering/conventions.md#feature-flags`)
- Every feature, route, CLI command and job type has a flag in `src/selecta/flags/<area>.json` (a new area file is listed in `AREAS` in `src/selecta/flags/__init__.py` and in `web/src/flags.ts`). `tests/test_flags.py` fails on an unowned route or command.
- Pages reflow when a flag is off; the layout sweeps check it.
- Flags default on. A flag ships off only when its feature is not ready, with the reason in its `about`. New transition moves ship off until the owner has heard them; a flag waiting on listening may go on with test or measurement evidence written into its `about`.
- Never decide money (prices, plans, packs), legal wording, or anything that deletes data by switching a flag: those stay off for the owner.
- A test of the old behaviour names its flag off itself (`flags.use("-x")` or `flags.bound({...})`), so turning a default on never breaks it. `flags.use` replaces earlier binds.
- A flag that changes what a transition sounds like is listed in `planner_core/seam_baseline.py` as it stood when the cached seams were made; leave that record alone, and when such a default goes on, add it to the measured list in `tests/test_dj_craft_foundation.py`.
- After adding or changing a flag, regenerate the catalogue with a temporary home: `SELECTA_HOME=$(mktemp -d) python -m selecta.cli flags --markdown docs/flags.md`.

**Code quality** (see `docs/engineering/code-smell-audit-2026-12.md`)
- Search before you write a helper (`rg "def <name>|function <name>"`). Reuse the shared ones; never copy a function into your module. The 6 Dec 2026 audit found 28 copies of one flag helper and 18 of one SQL builder. The shared homes: `flags.on_if_known` ("an unknown flag counts as off"), `flags.carry` (run a thread with the caller's flags), `persistence.one_of` (a CHECK's `IN (...)`), `persistence.insert_ignore`. `tests/test_smell_guards.py` fails on a copy of these or of any function in another module.
- Every empty `catch` or `except: pass` says in one line why ignoring the error is right; otherwise handle or report it. `web/src/smellGuards.test.ts` fails on one with no reason, and on an export nothing uses.
- Delete code nothing uses; do not export for a future reader.
- Server code never calls `print`: use the module's logger (`log = logging.getLogger(__name__)`); the development console trace goes through `dev_server.say`.
- The Cloud API, gateway and maintenance service must not load torch, librosa, scipy and the other analysis libraries, even through an import inside a function (`tests/test_cloud_api_import_weight.py`). Keep analysis imports in worker-only modules.
- No file over 1,000 lines (`tests/test_file_length.py`): split first, then add. Keep functions short enough to read.
- Run `python tools/smell_scan.py <scratch dir>` after a large change and compare with the audit.

**Registers CI checks** (each has its test; update the register in the same commit)
- New localStorage or sessionStorage key, or a new mutating API route: `docs/adr/selecta-experience-side-effect-map.md`.
- New `@keyframes`: an owner row in `docs/adr/selecta-creative-interface-interaction-matrix.md` and a row in `docs/engineering/motion-inventory.md`; durations are `--motion-*` tokens or listed exceptions.
- New stylesheet: a row in `docs/adr/completion/css-ownership.md`.
- New place that starts sound (`new Audio(`, `<audio`, `new AudioContext(`): a row in `docs/adr/selecta-3-audio.md`.
- New colour token, or a change to the sheets `web/src/main.tsx` loads: `python -m selecta.audit.contrast_pairs --write` and `python -m selecta.audit.selector_collisions --write`.
- New `SELECTA_*` setting: the launch operator checklist's Section 11.
- New worker job type: `infra/workers/egress_model.json`. A dependency change: `python src/selecta/audit/licence_register.py --write`.
- Moving code to another file: `rg "<old path>" tests web/src` first, since some tests read source files by path.
- Database changes follow `docs/engineering/conventions.md#database`; there is one migration head (`tests/test_migration_heads.py`), so pull and revise from the current head right before adding one.

**Writing**
- No em dashes anywhere (code, comments, docs, commits, notes). Plain words over jargon; say what happens, not how clever it is.

## Testing

- **Never run a whole suite locally.** Run the tests that cover your change, by file, `-k` or line, one worker, every command under a time limit (10 minutes at most). CI on the pull request runs everything.
- Python: `python -m pytest -q tests/test_x.py`; lint with `python -m ruff check <files>`.
- Web: `pnpm -C web exec tsc -b` before pushing web changes; `pnpm -C web exec vitest run <one file>`. Web changes also run the guard tests that read the whole source tree: `src/singleOwner.test.ts` (one audio owner), `src/state/pollingPolicy.test.ts` (every timer listed in `state/pollingPolicy.ts`, polls through `useVisiblePoll`), `src/overhaulBans.test.ts`, `src/smellGuards.test.ts`, `src/styles/hover-guard.test.ts` (`:hover` only inside `@media (hover: hover) and (pointer: fine)`) and `src/styles/spacing-tokens.test.ts` (spacing is a `--space-*` token).
- Browser: `pnpm -C web exec playwright test e2e/<spec> --workers=1` (Cloud: `-c playwright.cloud.config.ts`). See `docs/engineering/testing.md`.
- Tests use temporary homes and `tests/e2e_server.py`'s made-up library. Never touch `~/.selecta` or the owner's music; if real measurements are needed, read a copy in a temporary folder.
- Code first, tests after: write the change, then run its tests.
- A push to a branch cancels its earlier CI run, so when many commits land in a row the Python shards may never report. Before calling a branch green, read one run that finished.

## Safety

- No secrets, tokens or signed URLs in code, tests, logs or commits. Never type keys or passwords anywhere.
- Tests never call paid services. `tools/lucy_eval.py` costs money: run it only with the owner's yes.
- Staging and production: no deploys, dashboard changes or data deletion without the owner's yes for that change.

## Git

- One pull request per piece of work. Commit and push after every finished step so work is never only local.
- Commit messages: `type(scope): what changed`, then a short why.
- Never force-push a shared branch or rebase a pull request branch; merge `main` in to resolve conflicts.

## Windows hazards (the owner's machine)

- In PowerShell `timeout` is a different program; use Git Bash for `timeout 120 <command>`.
- Python's `write_text` writes CRLF; write bytes or `newline="\n"`.
- Bash heredocs can collapse backslashes in regexes: put scripts with backslashes in a file.
- Use absolute paths; `cd` in one command changes later ones.
