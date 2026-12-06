"""Lucy's evaluation in browser-first Cloud (ADR-0476): real requests through the real path.

Usage (the key comes only from this process's environment, as the gateway reads it):

    PYTHONPATH=src python tools/lucy_eval.py --plan free --label baseline
    PYTHONPATH=src python tools/lucy_eval.py --plan standard --only hello,more-afrobeats

Each case in `tests/lucy_eval/requests.json` is sent, turn by turn, to the Cloud app's own
`/api/lucy-cloud` routes over a throwaway SQLite database seeded from
`tests/lucy_eval/library.json`; the gateway routes the plan to its model (Free: Claude Haiku
5.5). The runner records each answer, the tools called, the proposal, tokens, dollars and
seconds, checks it against the case's rules, and writes `results.json` and `report.md` to a
folder outside the repository. It stops before a case once `--budget-usd` is spent.

Both of Cloud Lucy's paths are scored by the same cases: `tests/lucy_eval/aliases.json` says
which step names count as each tool a case names. Each case and each run also records model
calls, plans, steps, invalid first plans, round-limit endings and the cache read share
(`tools/lucy_eval_metrics.py` says where each is read from).

Which path a run takes. Cloud Lucy writes plans by default (ADR-0490, `lucy.cloud_plans`), so
a run with no `--flags` is the plan path. The older plain tools are the baseline to compare
with, and are asked for by name with `--flags "-lucy.cloud_plans"`. Every run says which path
it asked for and which one its turns were really admitted on, on the screen, in `results.json`
(`meta.path`) and at the top of `report.md`.

    python tools/lucy_eval.py --plan standard --label plain-baseline --runs 3 --budget-usd 8 \\
        --flags "-lucy.cloud_plans"
    python tools/lucy_eval.py --plan standard --label plans --runs 3 --budget-usd 8 \\
        --gate <plain-baseline results.json>
    python tools/lucy_eval.py --plan standard --label plans-anthropic-minimal --runs 3 \\
        --budget-usd 8 --dialect anthropic --ops minimal --gate <plain-baseline results.json>
    python tools/lucy_eval.py --gate <baseline results.json> --results <a results.json>

A run calls a real model and costs real money. It needs the owner's say first (to-do
T-20261129-bc31).

`--flags` (or `LUCY_EVAL_FLAGS`) adds feature flags to the run, written as `SELECTA_FLAGS` is.
`--dialect` and `--ops` (or `SELECTA_LUCY_PLAN_DIALECT`, `SELECTA_LUCY_PLAN_OPS`) are put in
the environment for Lucy's own code to read, and recorded. `--gate` compares with a baseline
and says PASS or FAIL per gate (`tools/lucy_eval_gates.py`); the exit code is 1 when one fails.
With `--results` too, two recorded runs are judged and nothing is run.

Nothing here prints or stores a request header or the key: the report holds the person's words,
Lucy's answers and the run's numbers only.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import sqlalchemy as sa

sys.path.insert(0, str(Path(__file__).resolve().parent))  # its own helpers, however it is loaded

import lucy_eval_gates as gates  # noqa: E402
import lucy_eval_metrics as metrics  # noqa: E402
import lucy_eval_report as report  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SET = ROOT / "tests" / "lucy_eval"
ORIGIN = "https://app.test"
ACTIVE = {"token": "eval-default"}
"""Each library variant is its own signed-up host and workspace; cases switch between them."""
BIG_EXTRA = 20_000
FLAGS_ENV = "LUCY_EVAL_FLAGS"
DIALECT_ENV = "SELECTA_LUCY_PLAN_DIALECT"
OPS_ENV = "SELECTA_LUCY_PLAN_OPS"
BASE_FLAGS = "+cloud.local_media +lucy.cloud_conversation"
PLANS_FLAG = "lucy.cloud_plans"
PLANS, PLAIN = "plans", "plain tools"
"""The two paths a run can take, as a report names them."""
PLANS_VERSION = "plans-"
"""How a plan-path turn's pinned tool schema version starts (`cloud_weft.VERSION_PREFIX`)."""


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {ACTIVE['token']}", "Origin": ORIGIN}


def load_set() -> tuple[dict, dict]:
    cases = json.loads((SET / "requests.json").read_text("utf-8"))
    library = json.loads((SET / "library.json").read_text("utf-8"))
    return cases, library


# Scoring -----------------------------------------------------------------------------------

SPANISH = re.compile(r"\b(puedo|mezcla|canciones|para|tu|biblioteca|claro|aquí|baile|bailar)\b",
                     re.IGNORECASE)
FRENCH = re.compile(r"\b(ton|votre|mix|chansons|dans|est|il y a|voici|bibliothèque)\b",
                    re.IGNORECASE)


def score(case: dict, defaults: dict, got: dict,
          aliases: metrics.Aliases | None = None) -> list[dict[str, Any]]:
    """Every rule the case names, each with whether it held and why not. With `aliases`, a
    tool a case names is also any step name in that tool's group."""
    text = got["answer"]
    tools = [call["name"] for call in got["tools"]]
    proposal = got["proposal"]
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, why: str = "") -> None:
        checks.append({"rule": name, "ok": bool(ok), "why": "" if ok else why})

    if case.get("special") == "empty":
        check("refused", got["outcome"] == "refused", got["outcome"])
        return checks
    if case.get("special") == "rapid":
        check("serialised", got["outcome"] == "serialised", got["outcome"])
        check("said_busy", "is answering" in text or "still answering" in text, text)
        return checks
    check("answered", bool(text.strip()), "no answer text")
    check("finished", got["outcome"] == "completed", f"outcome {got['outcome']}")
    limit = case.get("max_chars", defaults.get("max_chars"))
    if limit:
        check("max_chars", len(text) <= limit, f"{len(text)} chars > {limit}")
    if "tools_any" in case:
        wanted = aliases.names(case["tools_any"]) if aliases else set(case["tools_any"])
        check("tools_any", any(t in wanted for t in tools),
              f"called {tools or 'nothing'}, wanted one of {case['tools_any']}")
    if "tools_none" in case:
        barred = aliases.names(case["tools_none"]) if aliases else set(case["tools_none"])
        bad = [t for t in tools if t in barred]
        check("tools_none", not bad, f"called {bad}")
    if case.get("propose") is True:
        check("propose", proposal is not None, "no proposal made")
    if case.get("propose") is False:
        check("no_proposal", proposal is None, "made a proposal it should not have")
    if proposal is not None:
        titles = [s["title"] for s in proposal["songs"]]
        artists = [s["artist"] for s in proposal["songs"]]
        if "proposal_kind" in case:
            check("proposal_kind", proposal["kind"] == case["proposal_kind"],
                  f"kind {proposal['kind']}")
        if "proposal_minutes" in case:
            low, high = case["proposal_minutes"]
            check("proposal_minutes", low <= proposal["minutes"] <= high,
                  f"{proposal['minutes']} min, wanted {low}-{high}")
        if "proposal_artists_any" in case:
            check("proposal_artists_any", any(a in case["proposal_artists_any"] for a in artists),
                  f"artists {sorted(set(artists))}")
        if "proposal_artists_only" in case:
            stray = sorted({a for a in artists if a not in case["proposal_artists_only"]})
            check("proposal_artists_only", not stray, f"also {stray}")
        if "proposal_excludes" in case:
            kept = [t for t in titles if t in case["proposal_excludes"]]
            check("proposal_excludes", not kept, f"still has {kept}")
        if "proposal_excludes_artists" in case:
            kept = [a for a in artists if a in case["proposal_excludes_artists"]]
            check("proposal_excludes_artists", not kept, f"has {sorted(set(kept))}")
        if "proposal_includes" in case:
            missing = [t for t in case["proposal_includes"] if t not in titles]
            check("proposal_includes", not missing, f"missing {missing}")
        if "proposal_first" in case:
            check("proposal_first", bool(titles) and titles[0] == case["proposal_first"],
                  f"starts with {titles[:1]}")
    for pattern in case.get("says_any", []) and [case["says_any"]]:
        check("says_any", any(re.search(p, text, re.IGNORECASE) for p in pattern),
              f"matched none of {pattern}")
    for pattern in [*defaults.get("says_none", []), *case.get("says_none", [])]:
        check(f"says_none:{pattern}", not re.search(pattern, text,
                                                     re.IGNORECASE | re.MULTILINE),
              "said it")
    if case.get("language") == "es":
        check("language", len(SPANISH.findall(text)) >= 2, "not answered in Spanish")
    if case.get("language") == "fr":
        check("language", len(FRENCH.findall(text)) >= 2, "not answered in French")
    return checks


def verdict(checks: list[dict]) -> str:
    failed = [c for c in checks if not c["ok"]]
    if not failed:
        return "pass"
    return "fail: " + "; ".join(f"{c['rule']} ({c['why']})" for c in failed)


# The app -----------------------------------------------------------------------------------


def make_world(plan: str, folder: Path, extra_flags: str = "", provider_factory: Any = None):
    """A migrated database, the Cloud app, one signed-up host on `plan`, and the library.
    `extra_flags` are added to the two the evaluation always turns on; `provider_factory`
    stands in for the model (tests). The last thing returned closes it all again."""
    from fastapi.testclient import TestClient

    from selecta import flags
    from selecta.ai import allowance, spend
    from selecta.ai.registry import RequestClass, Tier
    from selecta.api_cloud import CloudSettings, create_cloud_app
    from selecta.billing import stripe_sync
    from selecta.identity.tokens import BadSignature, Claims
    from selecta.persistence import db_now, make_engine, migrate, transaction

    class Host:
        def verify(self, token: str) -> Claims:
            if not token.startswith("eval-"):
                raise BadSignature("unknown")
            return Claims(subject=f"user_{token}", issued_at=1_000, expires_at=4_000_000_000,
                          email=f"{token}@example.test", email_verified=True)

    flags.use(f"{BASE_FLAGS} {extra_flags}".strip())
    tier = Tier(plan)
    before = (allowance.ALLOWANCES[tier], spend.TIER_LIMITS[tier])
    # the evaluation is many turns in one month: lift the allowance and the monthly ceiling;
    # the per-turn ceilings stay exactly as the plan has them
    allowance.ALLOWANCES[tier] = {c: 100_000 for c in RequestClass}
    spend.TIER_LIMITS[tier] = dataclasses.replace(spend.TIER_LIMITS[tier],
                                                  monthly_cost_ceiling_usd=50.0)
    engine = make_engine(f"sqlite:///{folder / 'eval.sqlite'}")
    migrate.upgrade(engine)
    settings = CloudSettings(database_url="sqlite:///eval", workos_client_id="client_eval",
                             issuer="https://issuer.test", audience="selecta-eval",
                             allowed_hosts=("testserver",), allowed_origins=(ORIGIN,))
    app = create_cloud_app(settings, engine=engine, verifier=Host())
    if provider_factory is not None:
        app.state.lucy_cloud_provider = provider_factory
    client = TestClient(app, base_url="https://testserver")
    client.__enter__()

    def onboard(token: str) -> str:
        made = client.post("/api/onboarding/complete", json={"age_confirmed": True},
                           headers={"Authorization": f"Bearer {token}", "Origin": ORIGIN})
        made.raise_for_status()
        workspace = made.json()["workspace_id"]
        if plan != "free":
            with transaction(engine) as conn:
                stripe_sync.grant_override(conn, workspace_id=workspace, plan_id=plan,
                                           reason="lucy eval", actor="eval",
                                           expires_at=db_now(conn) + 86_400)
        return workspace

    def close() -> None:
        client.__exit__(None, None, None)
        engine.dispose()
        allowance.ALLOWANCES[tier], spend.TIER_LIMITS[tier] = before
        flags.use(None)

    return client, engine, onboard, close


def seed(client, library: dict, variant: str = "default") -> dict[str, int]:
    songs = library["songs"]
    if variant == "empty":
        return {}
    if variant == "one":
        songs = songs[:1]
    rows = [
        {"content_sha256": f"{index + 1:064x}", "title": t, "artist": a, "album": al,
         "duration_s": float(seconds)}
        for index, (t, a, al, seconds) in enumerate(songs)
    ]
    if variant == "big":
        rows += [
            {"content_sha256": f"{10_000_000 + n:064x}", "title": f"Track {n:05d}",
             "artist": f"Artist {n % 4000:04d}", "album": None, "duration_s": 200.0}
            for n in range(BIG_EXTRA)
        ]
    ids: dict[str, int] = {}
    for start in range(0, len(rows), 500):
        batch = rows[start:start + 500]
        answer = client.post("/api/local-media/songs", headers=_headers(), json={"songs": batch})
        answer.raise_for_status()
        ids.update({row["title"]: entry["song_id"]
                    for row, entry in zip(batch, answer.json()["songs"], strict=True)})
    never = [ids[t] for t in library.get("never_play", []) if t in ids]
    if never:
        client.post("/api/local-media/songs/never", headers=_headers(), json={
            "never": True, "entries": [{"id": i, "expected": False} for i in never]
        }).raise_for_status()
    if variant == "one":
        return ids
    mix = library["current_mix"]
    made = client.post("/api/local-media/recipes", headers=_headers(),
                       json={"name": mix["name"], "song_ids": [ids[t] for t in mix["songs"]]})
    made.raise_for_status()
    chosen = client.put("/api/local-media/current", headers=_headers(),
                        json={"mix_id": made.json()["mix"]["mix_id"], "expected_mix_id": None})
    chosen.raise_for_status()
    return ids


def reset_mix(client, library: dict, ids: dict[str, int]) -> None:
    """Every case starts from the same current mix."""
    current = client.get("/api/local-media/current", headers=_headers()).json()["mix_id"]
    if current is None:
        return
    mix = client.get(f"/api/local-media/recipes/{current}", headers=_headers()).json()["mix"]
    wanted = [ids[t] for t in library["current_mix"]["songs"]]
    if [s["song_id"] for s in mix["songs"]] != wanted:
        client.post(f"/api/local-media/recipes/{current}/revisions", headers=_headers(),
                    json={"base_revision": mix["revision"], "song_ids": wanted}
                    ).raise_for_status()


def run_case(client, engine, case: dict) -> dict[str, Any]:
    from selecta.lucy import cloud_agent

    conversation = client.post("/api/lucy-cloud/conversations", headers=_headers(),
                               json={}).json()["id"]
    started = time.monotonic()
    special = case.get("special")
    if special == "empty":
        sent = client.post(f"/api/lucy-cloud/conversations/{conversation}/turns",
                           headers=_headers(), json={"client_id": "empty", "text": ""})
        return {"answer": f"(refused with {sent.status_code})", "outcome":
                "refused" if sent.status_code == 422 else f"accepted {sent.status_code}",
                "tools": [], "proposal": None, "seconds": 0, "runs": [],
                "metrics": metrics.case_metrics([], []), "events": []}
    if special == "rapid":
        first = client.post(f"/api/lucy-cloud/conversations/{conversation}/turns",
                            headers=_headers(), json={"client_id": "r1", "text": case["turns"][0]})
        second = client.post(f"/api/lucy-cloud/conversations/{conversation}/turns",
                             headers=_headers(), json={"client_id": "r2",
                                                       "text": case["turns"][1]})
        cloud_agent.RUNNER.wait(240)
        detail = second.json().get("detail", {}) if second.status_code != 200 else {}
        outcome = ("serialised" if first.status_code == 200 and second.status_code == 409
                   else f"{first.status_code}/{second.status_code}")
        seconds = round(time.monotonic() - started, 2)
        events, runs = _events(client, conversation), _runs(engine, conversation)
        return {"answer": detail.get("message", "(second send accepted)"), "outcome": outcome,
                "tools": [], "proposal": None, "seconds": seconds, "runs": runs,
                "metrics": metrics.case_metrics(events, runs), "events": events}
    for number, text in enumerate(case["turns"]):
        sent = client.post(f"/api/lucy-cloud/conversations/{conversation}/turns",
                           headers=_headers(), json={"client_id": f"{case['id']}-{number}",
                                                     "text": text})
        if sent.status_code != 200:
            return {"answer": "", "outcome": f"refused {sent.status_code}", "tools": [],
                    "proposal": None, "seconds": 0, "runs": [],
                    "metrics": metrics.case_metrics([], []), "events": []}
        cloud_agent.RUNNER.wait(240)
    seconds = round(time.monotonic() - started, 2)
    shown = client.get(f"/api/lucy-cloud/conversations/{conversation}",
                       headers=_headers()).json()
    return read_case(shown, _events(client, conversation), _runs(engine, conversation), seconds)


def read_case(shown: dict, events: list[dict], runs: list[dict],
              seconds: float) -> dict[str, Any]:
    """What a case got, from the conversation as the page shows it, its event log and its
    settled runs. Only the last turn's tools and proposal are scored; the numbers are the
    whole conversation's."""
    last_turn = shown["messages"][-1]["turn"] if shown["messages"] else None
    tools = metrics.step_cards(events, last_turn)
    proposal = None
    revision = (shown.get("proposal") or {}).get("current")
    if revision and revision.get("turn") == last_turn:
        songs = revision["snapshot"]["songs"]
        proposal = {
            "kind": "change" if revision["snapshot"]["versions"].get("target") == "current mix"
            else "new",
            "title": revision["snapshot"]["title"],
            "minutes": round(sum(s["duration"] for s in songs) / 60, 1),
            "songs": [{"title": s["title"], "artist": s["artist"]} for s in songs],
            "summary": revision["summary"],
        }
    answer = shown["messages"][-1]["content"] if shown["messages"] else ""
    last = runs[-1] if runs else {}
    return {"answer": answer, "outcome": last.get("outcome", "none"), "tools": tools,
            "proposal": proposal, "seconds": seconds, "runs": runs,
            "metrics": metrics.case_metrics(events, runs), "events": events}


def _events(client, conversation: str) -> list[dict]:
    """The conversation's whole event log: the route answers a page at a time."""
    found: list[dict] = []
    after = 0
    for _page in range(100):
        page = client.get(f"/api/lucy-cloud/conversations/{conversation}/events.json"
                          f"?after={after}", headers=_headers()).json()["events"]
        found += page
        if not page:
            break
        after = page[-1]["id"]
    return found


def _runs(engine, conversation: str) -> list[dict]:
    from selecta.ai.schema import ai_runs
    from selecta.persistence import transaction

    with transaction(engine) as conn:
        return [dict(r) for r in conn.execute(
            sa.select(ai_runs.c.deployment_id, ai_runs.c.outcome, ai_runs.c.tokens_in,
                      ai_runs.c.tokens_out, ai_runs.c.cache_read_tokens,
                      ai_runs.c.cache_write_tokens, ai_runs.c.cost_usd, ai_runs.c.limited,
                      ai_runs.c.prompt_version, ai_runs.c.tool_schema_version)
            .where(ai_runs.c.conversation_id == conversation)
            .order_by(ai_runs.c.started_at)
        ).mappings()]


def read_variant(args: argparse.Namespace) -> dict[str, Any]:
    """Which of Lucy's paths this run asks for. The flags go to `flags.use`; the dialect and
    the operation set stay in the environment, where Lucy's own code reads them."""
    if args.flags is not None:
        os.environ[FLAGS_ENV] = args.flags
    if args.dialect is not None:
        os.environ[DIALECT_ENV] = args.dialect
    if args.ops is not None:
        os.environ[OPS_ENV] = args.ops
    return {"flags": os.environ.get(FLAGS_ENV, "").strip(),
            "dialect": os.environ.get(DIALECT_ENV, "").strip(),
            "ops": os.environ.get(OPS_ENV, "").strip()}


def path_asked() -> dict[str, str]:
    """Which path this run's flags ask for, and why: read from the flags as they stand once
    the app is made, so a default and a named flag are told apart."""
    from selecta import flags

    state = flags.effective().get(PLANS_FLAG)
    if state is None:
        return {"asked": PLAIN, "why": f"this checkout has no {PLANS_FLAG}"}
    return {"asked": PLANS if state.on else PLAIN, "why": state.why}


def path_ran(rows: list[dict]) -> str:
    """Which path the run's turns were really admitted on, from the tool schema version each
    one pinned: "plans", "plain tools", "both" when they disagree, "none" with no turn."""
    seen = {PLANS if str(row.get("tool_schema_version") or "").startswith(PLANS_VERSION)
            else PLAIN for row in rows}
    if not seen:
        return "none"
    return seen.pop() if len(seen) == 1 else "both"


def path_versions(asked: str) -> tuple[str, str]:
    """The prompt and tool schema versions this checkout pins on the path asked for, with the
    page jobs and the memory operations bound as this build's flags say (`cloud_jobs`), as a
    turn binds them."""
    from selecta import flags
    from selecta.lucy import cloud_jobs, cloud_prompt, cloud_tools, cloud_weft

    if asked == PLANS:
        states = flags.effective()
        jobs = cloud_jobs.FLAG in states and states[cloud_jobs.FLAG].on
        memory = jobs and cloud_jobs.MEMORY_FLAG in states and states[cloud_jobs.MEMORY_FLAG].on
        return cloud_weft.prompt_version(), cloud_weft.binding(
            proposals_on=True, jobs=jobs, memory=memory).version
    return cloud_prompt.PROMPT_VERSION, cloud_tools.TOOL_SCHEMA_VERSION


def flag_states(text: str) -> dict[str, dict[str, Any]]:
    """Whether each flag the run asked for is really on, and why not when it isn't."""
    from selecta import flags

    states = flags.effective()
    names = [token.lstrip("+-") for token in re.split(r"[\s,]+", text.strip()) if token]
    return {name: {"on": states[name].on, "why": states[name].why}
            for name in names if name in states}


def judge_recorded(args: argparse.Namespace) -> int:
    """`--gate` with `--results`: two recorded runs, compared; nothing is run."""
    candidate = json.loads(Path(args.results).read_text("utf-8"))
    baseline = json.loads(Path(args.gate).read_text("utf-8"))
    meta = candidate["meta"]
    plan = meta.get("plan") or args.plan
    found = gates.judge(candidate["results"], baseline["results"], plan,
                        gates.limits_for(plan, args), expected=meta.get("expected_cases"),
                        baseline_label=baseline["meta"].get("label", "baseline"))
    print("\n".join(gates.lines(found)))
    folder = Path(args.results).resolve().parent
    (folder / "gate.json").write_text(json.dumps(found, indent=2, ensure_ascii=False), "utf-8")
    (folder / "report.md").write_text(
        report.render({**meta, "gate": found}, candidate["results"]), "utf-8")
    print(f"Report: {folder}")
    return 0 if found["verdict"] == gates.PASS else 1


def joined_flags(argv: list[str]) -> list[str]:
    """`--flags "-lucy.cloud_plans"` as `--flags=-lucy.cloud_plans`. A value that starts with
    a minus sign reads as another option otherwise, and turning a flag off is what the plain
    baseline needs."""
    out: list[str] = []
    at = 0
    while at < len(argv):
        if argv[at] == "--flags" and at + 1 < len(argv):
            out.append(f"--flags={argv[at + 1]}")
            at += 2
        else:
            out.append(argv[at])
            at += 1
    return out


def main(argv: list[str] | None = None, provider_factory: Any = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--plan", default="free", choices=["free", "standard", "premium"])
    parser.add_argument("--label", default="run")
    parser.add_argument("--only", default="", help="comma-separated case ids")
    parser.add_argument("--budget-usd", type=float, default=2.0,
                        help="stop before a case once this is spent, over every repeat")
    parser.add_argument("--failed-from", default="", help="a results.json: rerun its failures")
    parser.add_argument("--out", default=os.environ.get("LUCY_EVAL_OUT") or str(
        Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir())) / "selecta-lucy-eval"))
    parser.add_argument("--runs", type=int, default=1,
                        help="repeat the set this many times, each on a fresh database")
    parser.add_argument("--gate", default="",
                        help="a baseline results.json: compare with it, PASS or FAIL per gate")
    parser.add_argument("--results", default="",
                        help="with --gate: judge this recorded results.json and run nothing")
    parser.add_argument("--flags", default=None,
                        help=f"feature flags for the run, as SELECTA_FLAGS reads them "
                             f"(or {FLAGS_ENV}). With none, the run is on the plan path, which "
                             f"is the default; --flags \"-{PLANS_FLAG}\" runs the older plain "
                             f"tools, the baseline to compare with")
    parser.add_argument("--dialect", default=None, help=f"plan dialect (or {DIALECT_ENV})")
    parser.add_argument("--ops", default=None, help=f"operation set (or {OPS_ENV})")
    gates.add_arguments(parser)
    args = parser.parse_args(joined_flags(list(sys.argv[1:] if argv is None else argv)))
    if args.results:
        if not args.gate:
            print("--results needs --gate, the baseline to judge it against.")
            return 2
        return judge_recorded(args)
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("ANTHROPIC_API_KEY isn't in this process's environment; nothing was run.")
        return 2
    baseline = json.loads(Path(args.gate).read_text("utf-8")) if args.gate else None
    variant = read_variant(args)
    cases, library = load_set()
    aliases = metrics.load_aliases()
    wanted = {name.strip() for name in args.only.split(",") if name.strip()}
    if args.failed_from:
        earlier = json.loads(Path(args.failed_from).read_text("utf-8"))["results"]
        wanted |= {r["id"] for r in earlier if r["verdict"] != "pass"}
    chosen = [c for c in cases["cases"] if not wanted or c["id"] in wanted]
    folder = Path(args.out) / f"{time.strftime('%Y%m%d-%H%M%S')}-{args.plan}-{args.label}"
    folder.mkdir(parents=True, exist_ok=True)
    repeats = max(1, args.runs)
    results: list[dict] = []
    logs: list[dict] = []
    spent = 0.0
    started = time.monotonic()
    model = "?"
    stopped = False
    path: dict[str, str] = {}
    for number in range(1, repeats + 1):
        if stopped:
            break
        home = folder if repeats == 1 else folder / f"run-{number}"
        home.mkdir(parents=True, exist_ok=True)
        try:
            client, engine, onboard, close = make_world(args.plan, home, variant["flags"],
                                                        provider_factory)
        except ValueError as problem:  # a flag this checkout doesn't have
            print(f"{FLAGS_ENV} can't be used here ({problem}); nothing was run.")
            return 2
        variant["flag_states"] = flag_states(variant["flags"])
        if not path:
            path = path_asked()
            print(f"Path asked for: {path['asked']} ({PLANS_FLAG}: {path['why']}).", flush=True)
        worlds: dict[str, dict[str, int]] = {}

        def world(variant_name: str, onboard=onboard, client=client,
                  worlds=worlds) -> dict[str, int]:
            ACTIVE["token"] = f"eval-{variant_name}"
            if variant_name not in worlds:
                onboard(ACTIVE["token"])
                worlds[variant_name] = seed(client, library, variant_name)
            return worlds[variant_name]

        try:
            for case in chosen:
                if spent >= args.budget_usd:
                    print(f"Budget of ${args.budget_usd} reached; {case['id']} and later "
                          "not run.")
                    stopped = True
                    break
                ids = world(case.get("library", "default"))
                reset_mix(client, library, ids)
                got = run_case(client, engine, case)
                logs.append({"id": case["id"], "run": number, "events": got.pop("events")})
                cost = sum(float(r["cost_usd"] or 0) for r in got["runs"])
                spent += cost
                model = got["runs"][-1]["deployment_id"] if got["runs"] else model
                checks = score(case, cases["defaults"], got, aliases)
                result = {"id": case["id"], "kind": case["kind"], "turns": case["turns"],
                          **got, "cost_usd": round(cost, 6), "checks": checks,
                          "verdict": verdict(checks), "run": number}
                results.append(result)
                m = result["metrics"]
                notes = (" INVALID-FIRST-PLAN" if m["invalid_first_plans"] else "") + (
                    " ROUND-LIMIT" if m["round_limit"] else "")
                print(f"{case['id']:<20} {result['verdict'][:90]}  ${cost:.4f} "
                      f"(total ${spent:.4f})  {got['seconds']}s  calls {m['model_calls']} "
                      f"plans {m['plans']} steps {m['steps']}{notes}", flush=True)
        finally:
            close()
    numbers = metrics.summarise(results, aliases)
    rows = [row for r in results for row in r["runs"]]
    path = {**(path or {"asked": "none", "why": "nothing was run"}), "ran": path_ran(rows)}
    prompt_version, tool_version = path_versions(path["asked"])
    meta = {
        "label": args.label, "plan": args.plan, "model": model,
        "spend_usd": round(spent, 6), "seconds": time.monotonic() - started,
        "tokens_in": numbers["tokens_in"], "tokens_out": numbers["tokens_out"],
        "cache_read": numbers["cache_read"], "cache_write": numbers["cache_write"],
        "path": path,
        "prompt_version": prompt_version,
        "tool_schema_version": tool_version,
        "versions_seen": {
            "prompt": sorted({row["prompt_version"] for row in rows}),
            "tool_schema": sorted({row["tool_schema_version"] for row in rows}),
        },
        "variant": variant, "aliases_version": aliases.version, "runs": repeats,
        "expected_cases": len(chosen) * repeats, "budget_stopped": stopped,
        "summary": numbers,
        "per_run": {str(n): metrics.summarise(found, aliases)
                    for n, found in metrics.by_run(results).items()},
        "spread": metrics.spread(results),
    }
    found = None
    if baseline is not None:
        found = gates.judge(results, baseline["results"], args.plan,
                            gates.limits_for(args.plan, args), expected=meta["expected_cases"],
                            baseline_label=baseline["meta"].get("label", "baseline"))
        meta["gate"] = found
    report.write(folder, meta, results, logs)
    if repeats > 1:
        print("Passes per repeat: " + ", ".join(str(n) for n in meta["spread"]["passes"])
              + "; not every time: " + (", ".join(
                  f"{name} {meta['spread']['cases'][name]['passes']}/{repeats}"
                  for name in [*meta["spread"]["never"], *meta["spread"]["sometimes"]])
                  or "none"))
    if found is not None:
        print("\n".join(gates.lines(found)))
    print(f"\n{numbers['passes']}/{len(results)} pass, ${spent:.4f}. "
          f"{metrics.summary_line(numbers)}. Path: {report.path_words(path)}. "
          f"Report: {folder}")
    return 1 if found is not None and found["verdict"] != gates.PASS else 0


if __name__ == "__main__":
    sys.exit(main())
