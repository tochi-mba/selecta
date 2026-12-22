# Trying Selecta by hand

This folder holds Selecta's try-out cards (`tryout/*.md`): one card for each thing that only a
person can judge, because it needs ears, a real phone, a real room or an account on staging.
`scripts/tryout.py` plans the sessions and records the verdicts.

## The rule: a card never hides a feature

Nothing is hidden, turned off or gated because its card says `untested`. Feature flags
(`docs/flags.md`) decide what ships. A card exists so the owner can see what changed, what gear
and time a check needs, how to try it, edge cases included, and where to write down pass,
needs-fix or skip.

## Where a card sits among the other checks

1. **Automated tests** (`.github/workflows/test.yml`, `docs/ci.md`): pytest, vitest, the
   Playwright suites and the feature-flag sweep. No hardware and no person.
2. **Listening** (`docs/listening-procedure.md`): how to judge audio by ear, and the blind
   listening study in the Workshop. Cards that are about sound point at it.
3. **Try-out cards** (this folder): everything else a script cannot judge.

A machine-checkable question belongs in a test, not on a card. When a card finds a bug, the fix
comes with a test where one is possible.

## Sessions

Cards are grouped by what has to be set up, so each thing is set up once.

| Session | What it needs |
| --- | --- |
| `laptop-5min` | The laptop only: a quick pass before anything else |
| `desktop-listening` | The desktop app, headphones or speakers, and time to listen |
| `cloud-staging` | A browser signed in to staging, with workers started |
| `phones-and-devices` | Real phones, and a second signed-in device for Play on |
| `special-hardware` | A touch laptop, Bluetooth headphones and the like |
| `rooms-party` | A real room: a host, guests' phones on one network, a TV for `/display` |
| `business-venue` | A business organisation with people in several roles, and a kiosk |

Gear a card can name: `laptop-only`, `headphones`, `speakers`, `bluetooth-headphones`,
`touch-laptop`, `phone`, `iphone`, `second-device`, `tv-display`, `guests`, `staging-account`.

## Day to day

```text
python scripts/tryout.py plan                         # every session, what it needs, its cards
python scripts/tryout.py plan --gear laptop-only      # only what the gear on hand allows
python scripts/tryout.py next --session laptop-5min   # the next card to try, in full
python scripts/tryout.py list --status needs-fix
python scripts/tryout.py show <id>
python scripts/tryout.py pass <id> --note "what was seen"
python scripts/tryout.py fail <id> --note "what went wrong" --make-todo
python scripts/tryout.py skip <id> --note "why not today"
python scripts/tryout.py reset <id>                   # back to untested, after a fix
python scripts/tryout.py add <id> --title "..." --area devices --gear phone --session phones-and-devices
python scripts/tryout.py export-html tryouts.html     # one page to carry round on a phone
python scripts/tryout.py check                        # what the test runs
```

`fail --make-todo` opens an item in `docs/todo/items/` (`scripts/todo.py`), names this card as
its source and writes the item's id into the card's `todos`. Running it again while that item
is still open does not open a second one.

## A card

```markdown
---
id: play-on-across-two-devices
title: Play on moves the music between a laptop and a phone
status: untested
priority: 1
area: devices
gear: [laptop-only, phone, second-device, staging-account]
session: phones-and-devices
todos: [T-20261130-fb1f]
added: 2026-12-22
last_tested: ""
---

## Setup
## Steps to try
## What good looks like
## Edge cases to poke
```

- `id`: lower-case words joined by `-`, the same as the file's name.
- `status`: `untested`, `passed`, `needs-fix` or `skipped`. `pass`, `fail` and `skip` set it,
  stamp `last_tested` and add a dated line under `## Test log`.
- `priority`: 1 (try first), 2 or 3.
- `area`: one of the to-do list's areas, so a failed card can open an item there.
- `todos`: the to-do items this card answers or opened. `check` refuses an id that is not on
  the list.
- All four sections are required and none may be empty. ASCII only.

## When to add a card

Add one in the change that makes it necessary: a feature whose feel, sound or behaviour on real
hardware a test cannot settle, or a fix that was verified only by tests when the thing it
touches is heard or held. If a to-do item says "check on a real phone" or "listen to", it wants
a card, with that item in `todos`.
