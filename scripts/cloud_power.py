#!/usr/bin/env python3
"""Put a Render environment to sleep outside its awake hours, and wake it by hand.

Owner decisions 2026-12-04 (ADR-0409, "Staging sleeps outside working hours"): staging is awake
on weekdays from 09:00 to 18:00 UK time, its database included; production sleeps until launch;
a button wakes either for a few hours. The schedule lives in infra/power/schedule.json;
.github/workflows/cloud-power.yml runs `apply` every 15 minutes and is the button.
Runbook: docs/operations/cloud-power.md.

    cloud_power.py status --environment staging   each resource awake or asleep, and the build
    cloud_power.py decide --environment staging [--at 2026-12-07T08:35]
                                                  what the schedule wants and why (no Render call)
    cloud_power.py sleep  --environment staging   suspend the services, then the database
    cloud_power.py wake   --environment staging   resume the database, then the services
    cloud_power.py apply  --environment staging   do whatever the schedule wants now

Standard library only, so the workflow needs no install. RENDER_API_KEY is a workspace key that
could reach production too, so this refuses any environment not in schedule.json and any
resource whose name does not end in -<environment>. Manual wakes and sleeps are read back from
the workflow's own run titles (`wake staging for 3h`), so no state is stored anywhere. Inside
GitHub Actions, GITHUB_OUTPUT and GITHUB_STEP_SUMMARY receive the results.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from datetime import time as clock_time
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
SCHEDULE = ROOT / "infra" / "power" / "schedule.json"
RENDER_API = "https://api.render.com/v1"
GITHUB_API = "https://api.github.com"
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
# The workflow's run-name for a manual run: "<action> <environment> for <hours>h".
TITLE = re.compile(r"^(wake|sleep|status) (\S+) for (\d+)h$")
# Runs that ended this way changed nothing, so they never count as a manual switch.
DEAD = {"failure", "cancelled", "timed_out", "startup_failure", "skipped", "action_required"}
BUSY = {"queued", "in_progress", "waiting", "requested", "pending"}
IMAGE_JOB = "Build service image"  # deploy.yml, job `image`
WORKERS_STEP = "Modal workers from the same commit"  # a step in deploy.yml and cloud-power.yml
SHA = re.compile(r"^[0-9a-f]{40}$")
DB_WAIT_S = 15 * 60
POLL_S = 15
RETRY_S = (2, 5, 10)

Say = Callable[[str], None]


class PowerError(RuntimeError):
    """Something this script refuses or cannot do; the message says what."""


@dataclass(frozen=True)
class Manual:
    """A wake or sleep someone ran by hand."""

    at: datetime  # aware, UTC
    action: str  # "wake" or "sleep"
    hours: int


@dataclass(frozen=True)
class Want:
    awake: bool
    reason: str


# --- the schedule ---------------------------------------------------------------------------

def load(environment: str, path: Path = SCHEDULE) -> tuple[dict, ZoneInfo]:
    data = json.loads(path.read_text("utf-8"))
    environments = data["environments"]
    if environment not in environments:
        raise PowerError(
            f"{environment} is not in {path.name}; only {', '.join(sorted(environments))} "
            "can be put to sleep")
    cfg = environments[environment]
    names = [*cfg["services"], cfg["database"], cfg["api_service"]]
    for name in names:
        if not name.endswith(f"-{environment}"):
            raise PowerError(f"{name} does not end in -{environment}; refusing to touch it")
    if cfg["api_service"] not in cfg["services"]:
        raise PowerError(f"api_service {cfg['api_service']} is not one of the services")
    return cfg, ZoneInfo(data["timezone"])


def _clock(text: str) -> clock_time:
    hours, minutes = text.split(":")
    return clock_time(int(hours), int(minutes))


def windows(cfg: dict, tz: ZoneInfo, now: datetime) -> list[tuple[datetime, datetime]]:
    """The awake windows around `now`, lead time included, as UTC (start, end) pairs."""
    local = now.astimezone(tz)
    lead = timedelta(minutes=int(cfg.get("lead_minutes", 0)))
    found = []
    for offset in range(-8, 9):
        day = (local + timedelta(days=offset)).date()
        for window in cfg["awake"]:
            if DAYS[day.weekday()] not in window["days"]:
                continue
            opens = datetime.combine(day, _clock(window["from"]), tz)
            closes = datetime.combine(day, _clock(window["to"]), tz)
            if closes <= opens:  # past midnight
                closes = datetime.combine(day + timedelta(days=1), _clock(window["to"]), tz)
            found.append((opens.astimezone(UTC) - lead, closes.astimezone(UTC)))
    return sorted(found)


def _local(moment: datetime, tz: ZoneInfo) -> str:
    return moment.astimezone(tz).strftime("%a %d %b %H:%M %Z")


def wanted(cfg: dict, tz: ZoneInfo, now: datetime, manual: list[Manual]) -> Want:
    """Awake inside a window unless switched off by hand since it opened; asleep outside one
    unless woken by hand less than that wake's hours ago."""
    now = now.astimezone(UTC)
    switches = [run for run in manual if run.action in ("wake", "sleep") and run.at <= now]
    latest = max(switches, key=lambda run: run.at, default=None)
    spans = windows(cfg, tz, now)
    current = next(((start, end) for start, end in spans if start <= now < end), None)
    if current:
        start, end = current
        if latest and latest.action == "sleep" and latest.at >= start:
            return Want(False, f"put to sleep by hand at {_local(latest.at, tz)}; "
                               "it wakes at the next window")
        return Want(True, f"inside the awake window until {_local(end, tz)}")
    if latest and latest.action == "wake":
        until = latest.at + timedelta(hours=latest.hours)
        if now < until:
            return Want(True, f"woken by hand until {_local(until, tz)}")
    upcoming = next((start for start, _ in spans if start > now), None)
    later = f"; next wake {_local(upcoming, tz)}" if upcoming else ""
    return Want(False, f"outside the awake windows{later}")


# --- HTTP -----------------------------------------------------------------------------------

def _parse_time(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(UTC)


class Http:
    """JSON over HTTPS with a bearer token, a 30 s timeout and three retries."""

    def __init__(self, base: str, token: str, headers: dict[str, str] | None = None,
                 opener=urllib.request.urlopen, pause: Callable[[float], None] = time.sleep):
        self.base, self.token = base, token
        self.headers = headers or {}
        self.opener, self.pause = opener, pause

    def call(self, method: str, path: str, query: dict[str, str] | None = None):
        url = self.base + path + ("?" + urllib.parse.urlencode(query) if query else "")
        headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/json",
                   "User-Agent": "selecta-cloud-power", **self.headers}
        for attempt in range(len(RETRY_S) + 1):
            request = urllib.request.Request(url, method=method, headers=headers)
            try:
                with self.opener(request, timeout=30) as response:
                    body = response.read()
                return json.loads(body) if body.strip() else None
            except urllib.error.HTTPError as err:
                if err.code in (429, 500, 502, 503, 504) and attempt < len(RETRY_S):
                    self.pause(RETRY_S[attempt])
                    continue
                detail = err.read()[:300].decode("utf-8", "replace")
                raise PowerError(f"{method} {path} answered {err.code}: {detail}") from None
            except (urllib.error.URLError, TimeoutError) as err:
                if attempt < len(RETRY_S):
                    self.pause(RETRY_S[attempt])
                    continue
                raise PowerError(f"{method} {path} failed: {err}") from None
        raise PowerError(f"{method} {path} kept failing")


class Render:
    def __init__(self, http: Http):
        self.http = http

    def _named(self, kind: str, path: str, name: str) -> dict:
        items = self.http.call("GET", path, {"name": name, "limit": "20"}) or []
        found = [item[kind] for item in items if item.get(kind, {}).get("name") == name]
        if len(found) != 1:
            raise PowerError(f"Render has {len(found)} {kind} resources named {name}")
        return found[0]

    def service(self, name: str) -> dict:
        return self._named("service", "/services", name)

    def postgres(self, name: str) -> dict:
        return self._named("postgres", "/postgres", name)

    def postgres_by_id(self, postgres_id: str) -> dict:
        return self.http.call("GET", f"/postgres/{postgres_id}") or {}

    def suspend_service(self, service_id: str) -> None:
        self.http.call("POST", f"/services/{service_id}/suspend")

    def resume_service(self, service_id: str) -> None:
        self.http.call("POST", f"/services/{service_id}/resume")

    def suspend_postgres(self, postgres_id: str) -> None:
        self.http.call("POST", f"/postgres/{postgres_id}/suspend")

    def resume_postgres(self, postgres_id: str) -> None:
        self.http.call("POST", f"/postgres/{postgres_id}/resume")

    def last_image_tag(self, service_id: str) -> str | None:
        """The image tag of the service's newest deploy that did not fail."""
        items = self.http.call("GET", f"/services/{service_id}/deploys", {"limit": "10"}) or []
        for item in items:
            deploy = item.get("deploy", item)
            status = str(deploy.get("status", ""))
            if status.endswith("failed") or status == "canceled":
                continue
            ref = str((deploy.get("image") or {}).get("ref", ""))
            tail = ref.rsplit("/", 1)[-1]
            return tail.rsplit(":", 1)[1] if ":" in tail else None
        return None


class GitHub:
    def __init__(self, http: Http, repository: str):
        self.http, self.repository = http, repository

    def _runs(self, workflow: str, query: dict[str, str]) -> list[dict]:
        path = f"/repos/{self.repository}/actions/workflows/{workflow}/runs"
        return (self.http.call("GET", path, query) or {}).get("workflow_runs", [])

    def manual_runs(self, environment: str) -> list[Manual]:
        # The timer starts an `apply` run every 15 minutes; 100 runs reach back about 25 hours,
        # past the longest wake (12 h) and a whole awake window.
        runs = self._runs("cloud-power.yml", {"event": "workflow_dispatch", "per_page": "100"})
        found = []
        for run in runs:
            match = TITLE.match(run.get("display_title") or "")
            if (not match or match[2] != environment or match[1] == "status"
                    or run.get("conclusion") in DEAD):
                continue
            found.append(Manual(_parse_time(run["created_at"]), match[1], int(match[3])))
        return found

    def deploy_busy(self) -> bool:
        runs = self._runs("deploy.yml", {"branch": "main", "per_page": "5"})
        return any(run.get("status") in BUSY for run in runs)

    def _workers_step_passed(self, run: dict) -> bool:
        path = f"/repos/{self.repository}/actions/runs/{run['id']}/jobs"
        return any(
            step.get("name") == WORKERS_STEP and step.get("conclusion") == "success"
            for job in (self.http.call("GET", path) or {}).get("jobs", [])
            for step in job.get("steps") or ()
        )

    def workers_deployed(self, sha: str) -> bool:
        """Whether the Modal workers from `sha` deployed: the Modal step of main's own deploy of
        that commit (deploy.yml) passed, or a wake's did since that deploy began (a wake deploys
        the newest image's commit, which was `sha` from then on). Only the newest 30 wakes are
        read: an older success reads as not deployed, which costs one more deploy, never a
        missed one."""
        runs = [run for run in self._runs("deploy.yml", {"branch": "main", "head_sha": sha,
                                                          "per_page": "5"})
                if run.get("head_sha") == sha]
        if any(self._workers_step_passed(run) for run in runs):
            return True
        if not runs:
            return False
        since = min(run["created_at"] for run in runs)
        wakes = self._runs("cloud-power.yml", {"created": f">={since}", "per_page": "30"})
        return any(self._workers_step_passed(run) for run in wakes)

    def newest_image(self) -> str | None:
        """The commit of the newest main run whose service image was built and pushed."""
        for run in self._runs("deploy.yml", {"branch": "main", "per_page": "10"}):
            path = f"/repos/{self.repository}/actions/runs/{run['id']}/jobs"
            jobs = (self.http.call("GET", path) or {}).get("jobs", [])
            if any(job.get("name") == IMAGE_JOB and job.get("conclusion") == "success"
                   for job in jobs):
                return run["head_sha"]
        return None


# --- the actions ----------------------------------------------------------------------------

def _service_asleep(service: dict) -> bool:
    return service.get("suspended") == "suspended"


def _db_asleep(db: dict) -> bool:
    return db.get("suspended") == "suspended" or db.get("status") == "suspended"


def _resources(render: Render, cfg: dict) -> tuple[dict[str, dict], dict | None]:
    services = {name: render.service(name) for name in cfg["services"]}
    db = render.postgres(cfg["database"]) if cfg.get("databases") else None
    return services, db


def status(render: Render, cfg: dict, say: Say) -> dict[str, str]:
    services, db = _resources(render, cfg)
    for name, service in services.items():
        say(f"{name}: {'asleep' if _service_asleep(service) else 'awake'}")
    if db is not None:
        say(f"{cfg['database']}: {'asleep' if _db_asleep(db) else db.get('status', 'awake')}")
    tag = render.last_image_tag(services[cfg["api_service"]]["id"])
    say(f"Build deployed: {tag or 'unknown'}")
    # Services decide whether a deploy can land; a database still waking is the wake's job.
    awake = not any(_service_asleep(service) for service in services.values())
    return {"awake": "true" if awake else "false", "current_tag": tag or ""}


def sleep(render: Render, cfg: dict, say: Say) -> dict[str, str]:
    services, db = _resources(render, cfg)
    for name, service in services.items():
        if _service_asleep(service):
            say(f"{name} was already asleep")
        else:
            render.suspend_service(service["id"])
            say(f"Suspended {name}")
    if db is not None:
        if _db_asleep(db):
            say(f"{cfg['database']} was already asleep")
        else:
            render.suspend_postgres(db["id"])
            say(f"Suspended {cfg['database']}")
    return {"slept": "true"}


def _wait_for_db(render: Render, postgres_id: str, name: str, say: Say,
                 pause: Callable[[float], None], clock: Callable[[], float]) -> None:
    deadline = clock() + DB_WAIT_S
    while True:
        current = render.postgres_by_id(postgres_id).get("status")
        if current == "available":
            say(f"{name} is available")
            return
        if clock() >= deadline:
            raise PowerError(f"{name} was still {current} after {DB_WAIT_S // 60} minutes")
        pause(POLL_S)


def wake(render: Render, github: GitHub | None, cfg: dict, say: Say,
         pause: Callable[[float], None] = time.sleep,
         clock: Callable[[], float] = time.monotonic) -> dict[str, str]:
    services, db = _resources(render, cfg)
    if db is not None:
        if _db_asleep(db):
            render.resume_postgres(db["id"])
            say(f"Resumed {cfg['database']}")
        _wait_for_db(render, db["id"], cfg["database"], say, pause, clock)
    for name, service in services.items():
        if _service_asleep(service):
            render.resume_service(service["id"])
            say(f"Resumed {name}")
        else:
            say(f"{name} was already awake")
    if not cfg.get("deploys_on_wake"):
        # deployed by hand (production): nothing here to deploy or wait for
        return {"woke": "true"}
    current = render.last_image_tag(services[cfg["api_service"]]["id"])
    newest = github.newest_image() if github else None
    deploy = newest if newest and newest != current else ""
    if deploy:
        say(f"Staging runs {current or 'an unknown build'}; deploying {deploy}")
    # The workers deploy after the API, so a failed Modal deploy leaves Render current and the
    # workers behind; deploy them on their own then (T-20261206-b02e).
    workers = deploy
    if not deploy and newest and github is not None and not github.workers_deployed(newest):
        workers = newest
        say(f"The API runs {newest} but its workers never deployed; deploying the workers")
    wait = deploy or (current if current and SHA.match(current) else "")
    return {"woke": "true", "current_tag": current or "", "deploy_tag": deploy,
            "wait_tag": wait, "workers_tag": workers}


def apply(render: Render, github: GitHub | None, cfg: dict, tz: ZoneInfo, environment: str,
          now: datetime, say: Say, **waits) -> dict[str, str]:
    if not cfg.get("enabled", True):
        say(f"The schedule for {environment} is off (enabled: false); nothing to do")
        return {}
    manual = github.manual_runs(environment) if github else []
    want = wanted(cfg, tz, now, manual)
    say(f"Wanted: {'awake' if want.awake else 'asleep'} ({want.reason})")
    services, db = _resources(render, cfg)
    all_awake = (not any(_service_asleep(s) for s in services.values())
                 and (db is None or not _db_asleep(db)))
    all_asleep = (all(_service_asleep(s) for s in services.values())
                  and (db is None or _db_asleep(db)))
    if want.awake:
        if all_awake:
            say("Already awake")
            return {}
        return wake(render, github, cfg, say, **waits)
    if all_asleep:
        say("Already asleep")
        return {}
    if github and github.deploy_busy():
        say("A deploy is running; the next check puts staging to sleep")
        return {}
    return sleep(render, cfg, say)


# --- command line ---------------------------------------------------------------------------

def _write(variable: str, lines: list[str]) -> None:
    target = os.environ.get(variable)
    if target and lines:
        with open(target, "a", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")


def _clients() -> tuple[Render | None, GitHub | None]:
    key = os.environ.get("RENDER_API_KEY", "")
    render = Render(Http(RENDER_API, key)) if key else None
    token, repository = os.environ.get("GITHUB_TOKEN", ""), os.environ.get("GITHUB_REPOSITORY")
    github = None
    if token and repository:
        github = GitHub(Http(GITHUB_API, token, {"X-GitHub-Api-Version": "2022-11-28"}),
                        repository)
    return render, github


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("action", choices=("status", "decide", "sleep", "wake", "apply"))
    parser.add_argument("--environment", required=True)
    parser.add_argument("--at", help="decide only: an ISO time (local to the schedule if bare)")
    args = parser.parse_args(argv)
    said: list[str] = []

    def say(line: str) -> None:
        print(line, flush=True)
        said.append(line)

    try:
        cfg, tz = load(args.environment)
        render, github = _clients()
        now = datetime.now(UTC)
        if args.action == "decide":
            if args.at:
                moment = datetime.fromisoformat(args.at)
                now = moment if moment.tzinfo else moment.replace(tzinfo=tz)
            manual = github.manual_runs(args.environment) if github else []
            want = wanted(cfg, tz, now, manual)
            say(f"{_local(now, tz)}: {'awake' if want.awake else 'asleep'} ({want.reason})")
            return 0
        if render is None:
            if args.action == "status":
                # Without the key, deploy.yml behaves as before the schedule existed.
                say("RENDER_API_KEY is not set; treating staging as awake")
                _write("GITHUB_OUTPUT", ["awake=true"])
                return 0
            raise PowerError("RENDER_API_KEY is not set")
        if args.action == "status":
            outputs = status(render, cfg, say)
        elif args.action == "sleep":
            outputs = sleep(render, cfg, say)
        elif args.action == "wake":
            outputs = wake(render, github, cfg, say)
        else:
            outputs = apply(render, github, cfg, tz, args.environment, now, say)
    except PowerError as err:
        print(f"::error title=Cloud power::{err}", file=sys.stderr)
        _write("GITHUB_STEP_SUMMARY", [f"**Cloud power failed:** {err}"])
        return 1
    _write("GITHUB_OUTPUT", [f"{name}={value}" for name, value in outputs.items()])
    _write("GITHUB_STEP_SUMMARY", [f"### Cloud power: {args.action} {args.environment}", "",
                                   *[f"- {line}" for line in said]])
    return 0


if __name__ == "__main__":
    sys.exit(main())
