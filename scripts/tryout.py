#!/usr/bin/env python3
"""Selecta's manual try-out tracker: one card per thing only a person can judge (`tryout/*.md`).

A card never gates or hides a feature. It tells the owner what changed, what gear and how long
the check needs, how to try it (edge cases included) and where to record pass, needs-fix or
skip. A failed card can open a to-do in `docs/todo/items/` (`scripts/todo.py`).

Run `python scripts/tryout.py --help`. Standard library only. See `tryout/STRATEGY.md`.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

STATUSES = ("untested", "passed", "needs-fix", "skipped")
PRIORITIES = (1, 2, 3)
GEAR_CHOICES = (
    "laptop-only",
    "headphones",
    "speakers",
    "bluetooth-headphones",
    "touch-laptop",
    "phone",
    "iphone",
    "second-device",
    "tv-display",
    "guests",
    "staging-account",
)
SESSION_CHOICES = (
    "laptop-5min",
    "desktop-listening",
    "cloud-staging",
    "phones-and-devices",
    "special-hardware",
    "rooms-party",
    "business-venue",
)
SESSION_TITLES = {
    "laptop-5min": "5-minute laptop-only smoke",
    "desktop-listening": "Desktop app, by ear",
    "cloud-staging": "Cloud on staging, in a browser",
    "phones-and-devices": "Real phones and Play on",
    "special-hardware": "Touch screens, Bluetooth and other hardware",
    "rooms-party": "A real room with guests",
    "business-venue": "Business venue and kiosk",
}
# The areas of the to-do list (scripts/todo.py AREAS), so a failed card can open a to-do.
AREAS = (
    "admin",
    "billing",
    "branding",
    "ci",
    "devices",
    "docs",
    "editor",
    "infra",
    "legal",
    "library",
    "local-app",
    "lucy",
    "rooms",
    "security",
    "shell",
    "storage",
)
TODO_ID = re.compile(r"^T-\d{8}-[0-9a-f]{4}$")
TODO_FIELDS = ("id", "title", "area", "status", "priority", "who", "created", "source", "commit")
TODO_PRIORITY = {1: "high", 2: "normal", 3: "later"}
FIELDS = (
    "id",
    "title",
    "status",
    "priority",
    "area",
    "gear",
    "session",
    "todos",
    "added",
    "last_tested",
)
REQUIRED = ("id", "title", "status", "priority", "area", "gear", "session", "added")
LISTS = ("gear", "todos")
REQUIRED_SECTIONS = ("Setup", "Steps to try", "What good looks like", "Edge cases to poke")
ID_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
MAX_LINES = 1000
IGNORED_DOCS = {"STRATEGY.md", "README.md"}


@dataclass
class Card:
    id: str
    title: str
    status: str
    priority: int
    area: str
    gear: list[str]
    session: str
    todos: list[str] = field(default_factory=list)
    added: str = ""
    last_tested: str = ""
    body: str = ""


class TryoutError(Exception):
    """A problem to report to the user with exit code 1."""


def find_root(start: Path) -> Path:
    resolved = start.resolve()
    if (resolved / "tryout").is_dir():
        return resolved
    done = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=resolved,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return Path(done.stdout.strip()) if done.returncode == 0 and done.stdout.strip() else resolved


def card_files(root: Path) -> list[Path]:
    folder = root / "tryout"
    if not folder.is_dir():
        return []
    return [p for p in sorted(folder.glob("*.md")) if p.name not in IGNORED_DOCS]


def strip_quotes(val: str) -> str:
    return val[1:-1] if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'") else val


def parse_sections(body: str) -> dict[str, str]:
    sections: dict[str, str] = {}
    current: str | None = None
    buf: list[str] = []
    for line in body.replace("\r\n", "\n").split("\n"):
        if line.startswith("## "):
            if current is not None:
                sections[current] = "\n".join(buf).strip()
            current, buf = line[3:].strip(), []
        elif current is not None:
            buf.append(line)
    if current is not None:
        sections[current] = "\n".join(buf).strip()
    return sections


def parse_card(text: str, name: str) -> Card:
    norm = text.replace("\r\n", "\n")
    lines = norm.split("\n")
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        raise TryoutError(f"{name}: must start with --- and close frontmatter with ---")
    end = lines.index("---", 1)
    meta: dict[str, object] = {}
    for n, line in enumerate(lines[1:end], start=2):
        key, sep, value = line.partition(":")
        key, value = key.strip(), value.strip()
        if not sep or key not in FIELDS:
            raise TryoutError(f"{name}:{n}: expected one of {', '.join(FIELDS)}")
        if key in meta:
            raise TryoutError(f"{name}:{n}: duplicate field {key}")
        if key in LISTS:
            if not (value.startswith("[") and value.endswith("]")):
                raise TryoutError(f"{name}:{n}: {key} must be a bracket list [a, b]")
            meta[key] = [strip_quotes(v.strip()) for v in value[1:-1].split(",") if v.strip()]
        else:
            meta[key] = strip_quotes(value)
    missing = [k for k in REQUIRED if not meta.get(k)]
    if missing:
        raise TryoutError(f"{name}: missing {', '.join(missing)}")
    if "todos" not in meta or "last_tested" not in meta:
        raise TryoutError(f"{name}: frontmatter must include todos and last_tested keys")
    try:
        priority = int(str(meta["priority"]))
    except ValueError:
        raise TryoutError(f"{name}: priority must be 1, 2, or 3") from None
    card = Card(
        id=str(meta["id"]),
        title=str(meta["title"]),
        status=str(meta["status"]),
        priority=priority,
        area=str(meta["area"]),
        gear=list(meta.get("gear", [])),
        session=str(meta["session"]),  # type: ignore[arg-type]
        todos=list(meta.get("todos", [])),
        added=str(meta["added"]),  # type: ignore[arg-type]
        last_tested=str(meta.get("last_tested", "")),
        body="\n".join(lines[end + 1 :]).strip(),
    )
    problems = problems_of(card, name, raw_text=norm)
    if problems:
        raise TryoutError("; ".join(problems))
    return card


def problems_of(card: Card, name: str, raw_text: str | None = None) -> list[str]:
    out: list[str] = []
    stem = Path(name).stem
    if not ID_RE.match(card.id):
        out.append(f"{name}: id must be kebab-case")
    elif card.id != stem:
        out.append(f"{name}: id {card.id} does not match filename {stem}")
    if card.status not in STATUSES:
        out.append(f"{name}: status must be one of {', '.join(STATUSES)}")
    if card.priority not in PRIORITIES:
        out.append(f"{name}: priority must be 1, 2, or 3")
    if card.area not in AREAS:
        out.append(f"{name}: area must be one of {', '.join(AREAS)}")
    for todo_id in card.todos:
        if not TODO_ID.match(todo_id):
            out.append(f"{name}: todos holds to-do ids like T-20261124-a1b2, not {todo_id!r}")
    if not card.gear:
        out.append(f"{name}: gear must contain at least one entry")
    for g in card.gear:
        if g not in GEAR_CHOICES:
            out.append(f"{name}: unknown gear {g!r}")
    if card.session not in SESSION_CHOICES:
        out.append(f"{name}: unknown session {card.session!r}")
    for label, val in (("added", card.added), ("last_tested", card.last_tested)):
        if val:
            try:
                dt.date.fromisoformat(val)
            except ValueError:
                out.append(f"{name}: {label} must be YYYY-MM-DD")
    text = raw_text if raw_text is not None else render_card(card)
    if not text.isascii():
        out.append(f"{name}: must contain ASCII characters only (use -/-- and \"/')")
    if len(text.splitlines()) > MAX_LINES:
        out.append(f"{name}: exceeds {MAX_LINES} lines")
    sections = parse_sections(card.body)
    for sec in REQUIRED_SECTIONS:
        if not sections.get(sec):
            out.append(f"{name}: missing or empty section '## {sec}'")
    return out


def render_card(card: Card) -> str:
    last_val = card.last_tested or '""'
    head = [
        "---",
        f"id: {card.id}",
        f"title: {card.title}",
        f"status: {card.status}",
        f"priority: {card.priority}",
        f"area: {card.area}",
        f"gear: [{', '.join(card.gear)}]",
        f"session: {card.session}",
        f"todos: [{', '.join(card.todos)}]",
        f"added: {card.added}",
        f"last_tested: {last_val}",
        "---",
        "",
    ]
    return "\n".join(head) + card.body.strip() + "\n"


def load_cards(root: Path) -> dict[str, Card]:
    return {
        c.id: c
        for p in card_files(root)
        for c in [parse_card(p.read_text(encoding="utf-8"), f"tryout/{p.name}")]
    }


def split_items(values: list[str] | None) -> list[str]:
    out: list[str] = []
    for raw in values or []:
        for part in raw.split(","):
            item = part.strip()
            if item and item not in out:
                out.append(item)
    return out


def matches_filters(
    card: Card,
    *,
    status: str | None = None,
    area: str | None = None,
    gear: str | None = None,
    session: str | None = None,
) -> bool:
    if status and card.status != status:
        return False
    if area and card.area != area:
        return False
    if session and card.session != session:
        return False
    if gear:
        wanted = split_items([gear])
        for g in wanted:
            if g not in GEAR_CHOICES:
                raise TryoutError(f"unknown gear {g!r}; choose from {', '.join(GEAR_CHOICES)}")
        if not any(g in card.gear for g in wanted):
            return False
    return True


def ordered_cards(cards: list[Card]) -> list[Card]:
    sess_idx = {s: i for i, s in enumerate(SESSION_CHOICES)}
    rank = {"needs-fix": 0, "untested": 1, "skipped": 2, "passed": 3}
    return sorted(cards, key=lambda c: (c.priority, rank[c.status], sess_idx[c.session], c.id))


def write_card(root: Path, card: Card) -> Path:
    path = root / "tryout" / f"{card.id}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    rendered = render_card(card)
    problems = problems_of(card, f"tryout/{card.id}.md", raw_text=rendered)
    if problems:
        raise TryoutError("; ".join(problems))
    path.write_text(rendered, encoding="utf-8", newline="\n")
    return path


def append_test_log(card: Card, verdict: str, note: str | None, now: dt.datetime) -> None:
    stamp = now.strftime("%Y-%m-%d %H:%MZ")
    entry = f"- {stamp}: {verdict}" + (f" - {note.strip()}" if note and note.strip() else "")
    body = card.body.rstrip()
    card.body = f"{body}\n{entry}" if "## Test log" in body else f"{body}\n\n## Test log\n\n{entry}"


def get_card(root: Path, card_id: str) -> Card:
    cards = load_cards(root)
    if card_id not in cards:
        raise TryoutError(f"no try-out card '{card_id}'")
    return cards[card_id]


def cmd_list(root: Path, args: argparse.Namespace, now: dt.datetime) -> int:
    cards = [
        c
        for c in ordered_cards(list(load_cards(root).values()))
        if matches_filters(
            c, status=args.status, area=args.area, gear=args.gear, session=args.session
        )
    ]
    if args.json:
        print(json.dumps([c.__dict__ for c in cards], indent=2))
        return 0
    if not cards:
        print("no matching try-out cards")
        return 0
    for c in cards:
        print(
            f"P{c.priority}  {c.id:<42} [{c.status}] ({c.session}) [{c.area}] [{', '.join(c.gear)}]"
        )
        print(f"    {c.title}")
    counts = {s: sum(1 for c in cards if c.status == s) for s in STATUSES}
    print(f"{len(cards)} cards: " + ", ".join(f"{counts[s]} {s}" for s in STATUSES if counts[s]))
    return 0


def cmd_next(root: Path, args: argparse.Namespace, now: dt.datetime) -> int:
    for c in ordered_cards(list(load_cards(root).values())):
        if c.status in ("needs-fix", "untested") and matches_filters(
            c, gear=args.gear, session=args.session
        ):
            print(render_card(c), end="")
            return 0
    print("nothing left to test for these filters")
    return 1


def cmd_show(root: Path, args: argparse.Namespace, now: dt.datetime) -> int:
    print(render_card(get_card(root, args.id)), end="")
    return 0


def cmd_plan(root: Path, args: argparse.Namespace, now: dt.datetime) -> int:
    cards = [c for c in load_cards(root).values() if matches_filters(c, gear=args.gear)]
    if not cards:
        print("no matching try-out cards")
        return 0
    by_session: dict[str, list[Card]] = {s: [] for s in SESSION_CHOICES}
    for c in ordered_cards(cards):
        by_session[c.session].append(c)
    for sess in SESSION_CHOICES:
        group = by_session[sess]
        if not group:
            continue
        gear_needed = [g for g in GEAR_CHOICES if any(g in c.gear for c in group)]
        counts = ", ".join(
            f"{sum(1 for c in group if c.status == s)} {s}"
            for s in STATUSES
            if any(c.status == s for c in group)
        )
        print(f"== {SESSION_TITLES[sess]} ({sess}) ==")
        print(f"   Gear: {', '.join(gear_needed)} | Cards: {len(group)} ({counts})")
        for c in group:
            print(f"   - P{c.priority} [{c.status:<9}] {c.id}: {c.title}")
        print()
    return 0


def cmd_add(root: Path, args: argparse.Namespace, now: dt.datetime) -> int:
    if not ID_RE.match(args.id):
        raise TryoutError("id must be kebab-case, e.g. play-on-two-devices")
    if (root / "tryout" / f"{args.id}.md").exists():
        raise TryoutError(f"tryout/{args.id}.md already exists")
    body = (
        "## Setup\n\n- Say which build or site, which account, and what to have ready.\n\n"
        "## Steps to try\n\n1. Walk through the target workflow end to end.\n\n"
        "## What good looks like\n\n- Say what a person should see and hear when it is right.\n\n"
        "## Edge cases to poke\n\n- Quick repeats, going offline and back, the longest case."
    )
    card = Card(
        id=args.id,
        title=args.title,
        status="untested",
        priority=args.priority,
        area=args.area,
        gear=split_items(args.gear),
        session=args.session,
        todos=split_items(args.todos),
        added=now.date().isoformat(),
        last_tested="",
        body=body,
    )
    write_card(root, card)
    print(f"wrote tryout/{args.id}.md")
    return 0


def cmd_pass(root: Path, args: argparse.Namespace, now: dt.datetime) -> int:
    card = get_card(root, args.id)
    card.status, card.last_tested = "passed", now.date().isoformat()
    append_test_log(card, "PASSED", args.note, now)
    write_card(root, card)
    print(f"tryout/{card.id}.md: marked passed ({card.last_tested})")
    return 0


def todo_items(root: Path) -> Path:
    return root / "docs" / "todo" / "items"


def open_fix_todo(root: Path, card: Card) -> str | None:
    """The id of a to-do this card already opened that is still open, if there is one."""
    for todo_id in card.todos:
        for path in todo_items(root).glob(f"{todo_id}-*.md"):
            text = path.read_text(encoding="utf-8")
            if f"source: tryout/{card.id}.md" in text and re.search(
                r"^status: (open|doing|blocked)$", text, re.M
            ):
                return todo_id
    return None


def write_fix_todo(root: Path, card: Card, note: str, now: dt.datetime) -> tuple[str, bool]:
    """Open a to-do for a failed card in the list's own format, once: (its id, whether new)."""
    existing = open_fix_todo(root, card)
    if existing:
        return existing, False
    title = f"Fix: {card.title}"
    # the id's last four characters come from the card and the minute, so a rerun is stable
    seed = f"{card.id}{now:%Y%m%d%H%M}".encode()
    todo_id = f"T-{now:%Y%m%d}-{hashlib.sha256(seed).hexdigest()[:4]}"
    fields = {
        "id": todo_id,
        "title": title,
        "area": card.area,
        "status": "open",
        "priority": TODO_PRIORITY[card.priority],
        "who": "either",
        "created": now.date().isoformat(),
        "source": f"tryout/{card.id}.md",
        "commit": "",
    }
    header = "\n".join(f"{key}: {fields[key]}".rstrip() for key in TODO_FIELDS)
    body = f"Found while trying `tryout/{card.id}.md` by hand:\n\n{note.strip()}"
    words = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:48].rstrip("-")
    folder = todo_items(root)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{todo_id}-{words}.md").write_text(
        f"---\n{header}\n---\n\n{body}\n", encoding="utf-8", newline="\n"
    )
    return todo_id, True


def cmd_fail(root: Path, args: argparse.Namespace, now: dt.datetime) -> int:
    if not args.note.strip():
        raise TryoutError("--note cannot be empty when recording a failure")
    card = get_card(root, args.id)
    card.status, card.last_tested = "needs-fix", now.date().isoformat()
    append_test_log(card, "NEEDS-FIX", args.note, now)
    write_card(root, card)
    print(f"tryout/{card.id}.md: marked needs-fix ({card.last_tested})")
    if args.make_todo:
        todo_id, created = write_fix_todo(root, card, args.note, now)
        if todo_id not in card.todos:
            card.todos.append(todo_id)
            write_card(root, card)
        print(f"{'opened' if created else 'already open'}: to-do {todo_id}")
    return 0


def cmd_skip(root: Path, args: argparse.Namespace, now: dt.datetime) -> int:
    card = get_card(root, args.id)
    card.status, card.last_tested = "skipped", now.date().isoformat()
    append_test_log(card, "SKIPPED", args.note, now)
    write_card(root, card)
    print(f"tryout/{card.id}.md: marked skipped ({card.last_tested})")
    return 0


def cmd_reset(root: Path, args: argparse.Namespace, now: dt.datetime) -> int:
    card = get_card(root, args.id)
    card.status, card.last_tested = "untested", ""
    write_card(root, card)
    print(f"tryout/{card.id}.md: reset to untested")
    return 0


def cmd_check(root: Path, args: argparse.Namespace, now: dt.datetime) -> int:
    files, problems, seen_ids = card_files(root), [], set()
    for path in files:
        try:
            card = parse_card(path.read_text(encoding="utf-8"), f"tryout/{path.name}")
            if card.id in seen_ids:
                problems.append(f"tryout/{path.name}: duplicate id {card.id}")
            seen_ids.add(card.id)
            for todo_id in card.todos:
                if not list(todo_items(root).glob(f"{todo_id}-*.md")):
                    problems.append(f"tryout/{path.name}: {todo_id} is not on the to-do list")
        except TryoutError as exc:
            problems.append(str(exc))
    for p in problems:
        print(p, file=sys.stderr)
    if problems:
        return 1
    print(f"==> tryout cards are well formed ({len(files)} cards)")
    return 0


# The page `export-html` fills in: one file, no network, text set with textContent only.
HTML_TEMPLATE = Path(__file__).with_name("tryout_page.html")


def cmd_export_html(root: Path, args: argparse.Namespace, now: dt.datetime) -> int:
    cards = ordered_cards(list(load_cards(root).values()))
    html = (
        HTML_TEMPLATE.read_text(encoding="utf-8")
        .replace("__DATA__", json.dumps([c.__dict__ for c in cards]).replace("</", "<\\/"))
        .replace("__SESSIONS__", json.dumps(list(SESSION_CHOICES)))
        .replace("__GEARS__", json.dumps(list(GEAR_CHOICES)))
        .replace("__STATUSES__", json.dumps(list(STATUSES)))
    )
    out_path = Path(args.output_path)
    if not out_path.is_absolute():
        out_path = root / out_path
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8", newline="\n")
    print(f"exported {len(cards)} try-out cards to {out_path}")
    return 0


COMMANDS = {
    "list": cmd_list,
    "next": cmd_next,
    "show": cmd_show,
    "plan": cmd_plan,
    "add": cmd_add,
    "pass": cmd_pass,
    "fail": cmd_fail,
    "skip": cmd_skip,
    "reset": cmd_reset,
    "check": cmd_check,
    "export-html": cmd_export_html,
}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="tryout.py", description=(__doc__ or "").splitlines()[0])
    p.add_argument("-C", dest="where", default=".", help="run as if in this folder")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("list", help="list try-out cards")
    s.add_argument("--status", choices=STATUSES)
    s.add_argument("--area")
    s.add_argument("--gear")
    s.add_argument("--session", choices=SESSION_CHOICES)
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("next", help="show highest-priority needs-fix or untested card")
    s.add_argument("--gear")
    s.add_argument("--session", choices=SESSION_CHOICES)
    sub.add_parser("show", help="show one try-out card in full").add_argument("id")
    sub.add_parser("plan", help="grouped session-by-session test plan").add_argument("--gear")
    s = sub.add_parser("add", help="create a new try-out card")
    s.add_argument("id")
    s.add_argument("--title", required=True)
    s.add_argument("--area", required=True)
    s.add_argument("--gear", nargs="+", required=True)
    s.add_argument("--session", choices=SESSION_CHOICES, required=True)
    s.add_argument("--priority", type=int, choices=PRIORITIES, default=2)
    s.add_argument("--todos", nargs="*", default=[])
    s = sub.add_parser("pass", help="mark a card passed and append a timestamped note")
    s.add_argument("id")
    s.add_argument("--note", default="")
    s = sub.add_parser("fail", help="mark a card needs-fix and optionally create a todo")
    s.add_argument("id")
    s.add_argument("--note", required=True)
    s.add_argument("--make-todo", action="store_true")
    s = sub.add_parser("skip", help="mark a card skipped and append a timestamped note")
    s.add_argument("id")
    s.add_argument("--note", default="")
    sub.add_parser("reset", help="reset a card to untested and clear last_tested").add_argument(
        "id"
    )
    sub.add_parser("check", help="validate all tryout/*.md cards")
    sub.add_parser(
        "export-html", help="export the cards as one standalone HTML checklist"
    ).add_argument("output_path")
    return p


def main(argv: list[str] | None = None, now: dt.datetime | None = None) -> int:
    args = build_parser().parse_args(argv)
    now = now or dt.datetime.now(dt.UTC)
    try:
        return COMMANDS[args.cmd](find_root(Path(args.where)), args, now)
    except TryoutError as exc:
        print(f"tryout: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
