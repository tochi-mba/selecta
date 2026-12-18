"""Staging sleeps outside weekday working hours (scripts/cloud_power.py, ADR-0409).

The decision rule, the guardrails that keep production out of reach, the order of suspends and
resumes, the deploy a wake owes, and the workflow and backup times that depend on them.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("cloud_power", ROOT / "scripts" / "cloud_power.py")
power = importlib.util.module_from_spec(SPEC)
sys.modules["cloud_power"] = power  # dataclasses look their module up while the file loads
SPEC.loader.exec_module(power)

CFG, TZ = power.load("staging")
UK = ZoneInfo("Europe/London")
SHA_A, SHA_B = "a" * 40, "b" * 40


def uk(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UK)


def want(text: str, manual=()) -> bool:
    return power.wanted(CFG, TZ, uk(text), list(manual)).awake


def by_hand(text: str, action: str, hours: int = 3):
    return power.Manual(uk(text).astimezone(UTC), action, hours)


# --- the rule -------------------------------------------------------------------------------

@pytest.mark.parametrize(("moment", "awake"), [
    ("2026-12-07T08:25", False),  # Monday, before the 30-minute lead
    ("2026-12-07T08:35", True),   # Monday, waking so it is ready at 09:00
    ("2026-12-07T17:59", True),
    ("2026-12-04T18:05", False),  # Friday evening
    ("2026-12-05T12:00", False),  # Saturday
    ("2026-12-06T23:00", False),  # Sunday night
    ("2027-03-29T08:25", False),  # the Monday after the clocks go forward (BST)
    ("2027-03-29T08:35", True),
    ("2027-11-01T08:35", True),   # back on GMT
])
def test_weekdays_nine_to_six_with_a_half_hour_lead(moment, awake):
    assert want(moment) is awake


def test_a_wake_lasts_its_hours_outside_the_window():
    woke = [by_hand("2026-12-05T12:00", "wake", 3)]
    assert want("2026-12-05T14:59", woke)
    assert not want("2026-12-05T15:01", woke)


def test_a_late_wake_outlives_the_window():
    woke = [by_hand("2026-12-04T17:00", "wake", 3)]
    assert want("2026-12-04T19:30", woke)
    assert not want("2026-12-04T20:05", woke)


def test_a_sleep_inside_the_window_holds_until_the_next_window():
    slept = [by_hand("2026-12-07T10:00", "sleep")]
    assert not want("2026-12-07T11:00", slept)
    assert not want("2026-12-07T23:00", slept)
    assert want("2026-12-08T08:45", slept)


def test_a_sleep_from_before_the_window_does_not_block_it():
    assert want("2026-12-07T09:30", [by_hand("2026-12-06T22:00", "sleep")])


def test_the_newest_switch_wins():
    runs = [by_hand("2026-12-07T10:00", "sleep"), by_hand("2026-12-07T11:00", "wake", 1)]
    assert want("2026-12-07T12:30", runs)  # still inside the window, so the sleep no longer holds
    assert not want("2026-12-05T13:30", [by_hand("2026-12-05T12:00", "wake", 6),
                                         by_hand("2026-12-05T13:00", "sleep")])


def test_a_run_from_the_future_is_ignored():
    assert not want("2026-12-05T12:00", [by_hand("2026-12-05T12:30", "wake")])


# --- guardrails -----------------------------------------------------------------------------

def test_an_environment_missing_from_the_schedule_is_refused():
    with pytest.raises(power.PowerError, match="preview is not in"):
        power.load("preview")


def test_production_sleeps_until_woken_by_hand():
    prod, tz = power.load("production")
    monday = uk("2026-12-07T10:00")
    assert not power.wanted(prod, tz, monday, []).awake
    woke = [by_hand("2026-12-07T09:30", "wake", 3)]
    assert power.wanted(prod, tz, monday, woke).awake
    assert not power.wanted(prod, tz, uk("2026-12-07T12:31"), woke).awake


def test_a_production_wake_resumes_but_never_deploys():
    prod, _ = power.load("production")
    render = FakeRender(asleep=True, names=prod["services"], database=prod["database"])
    out = power.wake(render, FakeGitHub(newest=SHA_B), prod, quiet,
                     pause=lambda _s: None, clock=lambda: 0.0)
    assert out == {"woke": "true"}
    assert render.calls[0] == "resume dpg-1" and len(render.calls) == 4


def test_a_resource_not_named_for_its_environment_is_refused(tmp_path):
    data = json.loads(power.SCHEDULE.read_text("utf-8"))
    data["environments"]["staging"]["services"].append("selecta-api-production")
    path = tmp_path / "schedule.json"
    path.write_text(json.dumps(data), "utf-8")
    with pytest.raises(power.PowerError, match="selecta-api-production does not end in -staging"):
        power.load("staging", path)


@pytest.mark.parametrize("name", ["staging", "production"])
def test_the_schedule_names_every_service_and_the_database(name):
    blueprint = yaml.safe_load((ROOT / "infra" / "render" / "render.yaml").read_text("utf-8"))
    found = next(environment for project in blueprint["projects"]
                 for environment in project["environments"] if environment["name"] == name)
    cfg, _ = power.load(name)
    assert set(cfg["services"]) == {service["name"] for service in found["services"]}
    assert {cfg["database"]} == {db["name"] for db in found["databases"]}
    assert cfg["enabled"] is True and cfg["databases"] is True
    # only staging has deploy hooks; production is deployed by hand
    assert cfg["deploys_on_wake"] is (name == "staging")


# --- the Render side ------------------------------------------------------------------------

class FakeRender:
    def __init__(self, asleep: bool, tag: str | None = SHA_A, db_polls: int = 1,
                 names=None, database=None):
        self.calls: list[str] = []
        self.services = {name: {"id": f"srv-{name}", "name": name,
                                "suspended": "suspended" if asleep else "not_suspended"}
                         for name in names or CFG["services"]}
        self.database = database or CFG["database"]
        self.db = {"id": "dpg-1", "name": self.database,
                   "status": "suspended" if asleep else "available"}
        self.tag, self.db_polls = tag, db_polls

    def service(self, name):
        return self.services[name]

    def postgres(self, name):
        assert name == self.database
        return self.db

    def postgres_by_id(self, postgres_id):
        self.db_polls -= 1
        return {"status": "available" if self.db_polls <= 0 else "resuming"}

    def suspend_service(self, service_id):
        self.calls.append(f"suspend {service_id}")

    def resume_service(self, service_id):
        self.calls.append(f"resume {service_id}")

    def suspend_postgres(self, postgres_id):
        self.calls.append(f"suspend {postgres_id}")

    def resume_postgres(self, postgres_id):
        self.calls.append(f"resume {postgres_id}")

    def last_image_tag(self, service_id):
        return self.tag


class FakeGitHub:
    def __init__(self, newest=SHA_A, busy=False, manual=(), workers=True):
        self.newest, self.busy, self.manual = newest, busy, list(manual)
        self.workers = workers

    def workers_deployed(self, sha):
        return self.workers

    def newest_image(self):
        return self.newest

    def deploy_busy(self):
        return self.busy

    def manual_runs(self, environment):
        return self.manual


def quiet(_line):
    pass


def test_sleep_suspends_the_services_then_the_database():
    render = FakeRender(asleep=False)
    power.sleep(render, CFG, quiet)
    assert render.calls == [*[f"suspend srv-{n}" for n in CFG["services"]], "suspend dpg-1"]


def test_wake_resumes_the_database_first_and_waits_for_it():
    render = FakeRender(asleep=True, db_polls=3)
    pauses = []
    out = power.wake(render, FakeGitHub(), CFG, quiet, pause=pauses.append, clock=lambda: 0.0)
    assert render.calls == ["resume dpg-1", *[f"resume srv-{n}" for n in CFG["services"]]]
    assert len(pauses) == 2
    assert out == {"woke": "true", "current_tag": SHA_A, "deploy_tag": "", "wait_tag": SHA_A,
                   "workers_tag": ""}


def test_a_database_that_never_comes_back_fails_the_wake():
    render = FakeRender(asleep=True, db_polls=10**6)
    ticks = iter(range(0, 10**6, 60))
    with pytest.raises(power.PowerError, match="still resuming after 15 minutes"):
        power.wake(render, FakeGitHub(), CFG, quiet, pause=lambda _s: None,
                   clock=lambda: float(next(ticks)))


def test_a_wake_behind_main_deploys_the_newest_image():
    out = power.wake(FakeRender(asleep=True), FakeGitHub(newest=SHA_B), CFG, quiet,
                     pause=lambda _s: None, clock=lambda: 0.0)
    assert out["deploy_tag"] == SHA_B and out["wait_tag"] == SHA_B
    assert out["workers_tag"] == SHA_B  # the workers follow the API from the same commit


def test_a_wake_deploys_workers_left_behind_by_a_failed_modal_deploy():
    """Render runs the newest image but the Modal deploy after it failed: the wake deploys
    the workers on their own (T-20261206-b02e)."""
    out = power.wake(FakeRender(asleep=True), FakeGitHub(workers=False), CFG, quiet,
                     pause=lambda _s: None, clock=lambda: 0.0)
    assert out["deploy_tag"] == "" and out["workers_tag"] == SHA_A and out["wait_tag"] == SHA_A


def test_a_wake_on_an_unknown_build_without_github_waits_for_nothing():
    out = power.wake(FakeRender(asleep=True, tag="main"), None, CFG, quiet,
                     pause=lambda _s: None, clock=lambda: 0.0)
    assert out["deploy_tag"] == "" and out["wait_tag"] == ""


def test_apply_sleeps_outside_hours_but_never_during_a_deploy():
    saturday = uk("2026-12-05T12:00")
    render = FakeRender(asleep=False)
    power.apply(render, FakeGitHub(busy=True), CFG, TZ, "staging", saturday, quiet)
    assert render.calls == []
    power.apply(render, FakeGitHub(), CFG, TZ, "staging", saturday, quiet)
    assert render.calls[-1] == "suspend dpg-1"


def test_apply_leaves_staging_alone_when_it_already_matches_or_the_schedule_is_off():
    render = FakeRender(asleep=True)
    assert power.apply(render, FakeGitHub(), CFG, TZ, "staging", uk("2026-12-05T12:00"),
                       quiet) == {}
    off = {**CFG, "enabled": False}
    awake = FakeRender(asleep=False)
    assert power.apply(awake, FakeGitHub(), off, TZ, "staging", uk("2026-12-05T12:00"),
                       quiet) == {}
    assert render.calls == [] and awake.calls == []


def test_apply_wakes_for_a_manual_wake():
    render = FakeRender(asleep=True)
    github = FakeGitHub(manual=[by_hand("2026-12-05T11:50", "wake", 1)])
    out = power.apply(render, github, CFG, TZ, "staging", uk("2026-12-05T12:00"), quiet,
                      pause=lambda _s: None, clock=lambda: 0.0)
    assert out["woke"] == "true" and render.calls[0] == "resume dpg-1"


def test_status_reports_awake_only_when_no_service_sleeps():
    render = FakeRender(asleep=False)
    assert power.status(render, CFG, quiet)["awake"] == "true"
    render.services[CFG["services"][0]]["suspended"] = "suspended"
    assert power.status(render, CFG, quiet)["awake"] == "false"


def test_status_without_a_key_counts_as_awake(monkeypatch, tmp_path):
    out = tmp_path / "out"
    monkeypatch.delenv("RENDER_API_KEY", raising=False)
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    assert power.main(["status", "--environment", "staging"]) == 0
    assert out.read_text("utf-8").strip() == "awake=true"


# --- reading GitHub and Render answers ------------------------------------------------------

class FakeHttp:
    def __init__(self, answers):
        self.answers = answers

    def call(self, method, path, query=None):
        return self.answers[path]


def test_manual_runs_come_from_the_run_titles():
    runs = [
        {"display_title": "wake staging for 6h", "created_at": "2026-12-05T12:00:00Z",
         "conclusion": None},
        {"display_title": "sleep staging for 3h", "created_at": "2026-12-05T11:00:00Z",
         "conclusion": "success"},
        {"display_title": "wake staging for 3h", "created_at": "2026-12-05T10:00:00Z",
         "conclusion": "failure"},
        {"display_title": "status staging for 3h", "created_at": "2026-12-05T09:00:00Z",
         "conclusion": "success"},
        {"display_title": "schedule", "created_at": "2026-12-05T08:00:00Z",
         "conclusion": "success"},
    ]
    path = "/repos/o/r/actions/workflows/cloud-power.yml/runs"
    github = power.GitHub(FakeHttp({path: {"workflow_runs": runs}}), "o/r")
    found = github.manual_runs("staging")
    assert [(run.action, run.hours) for run in found] == [("wake", 6), ("sleep", 3)]
    assert found[0].at == datetime(2026, 12, 5, 12, tzinfo=UTC)


def test_the_newest_built_image_skips_runs_whose_build_failed():
    runs = "/repos/o/r/actions/workflows/deploy.yml/runs"
    github = power.GitHub(FakeHttp({
        runs: {"workflow_runs": [{"id": 2, "head_sha": SHA_B}, {"id": 1, "head_sha": SHA_A}]},
        "/repos/o/r/actions/runs/2/jobs": {"jobs": [{"name": power.IMAGE_JOB,
                                                     "conclusion": "failure"}]},
        "/repos/o/r/actions/runs/1/jobs": {"jobs": [{"name": power.IMAGE_JOB,
                                                     "conclusion": "success"}]},
    }), "o/r")
    assert github.newest_image() == SHA_A


def _workers_runs(deploy_step: str, wake_step: str) -> FakeHttp:
    step = power.WORKERS_STEP
    return FakeHttp({
        "/repos/o/r/actions/workflows/deploy.yml/runs": {"workflow_runs": [
            {"id": 1, "head_sha": SHA_A, "created_at": "2026-12-05T10:00:00Z"}]},
        "/repos/o/r/actions/runs/1/jobs": {"jobs": [
            {"name": "Image", "steps": [{"name": "Build", "conclusion": "success"}]},
            {"name": "Staging", "steps": [{"name": step, "conclusion": deploy_step}]}]},
        "/repos/o/r/actions/workflows/cloud-power.yml/runs": {"workflow_runs": [
            {"id": 2, "head_sha": SHA_B, "created_at": "2026-12-05T12:00:00Z"}]},
        "/repos/o/r/actions/runs/2/jobs": {"jobs": [
            {"name": "Sleep or wake", "steps": [{"name": step, "conclusion": wake_step}]}]},
    })


@pytest.mark.parametrize(("deploy_step", "wake_step", "deployed"), [
    ("success", "skipped", True),
    ("failure", "success", True),
    ("failure", "skipped", False),
    ("failure", "failure", False),
])
def test_the_workers_count_as_deployed_after_a_passing_modal_step(deploy_step, wake_step,
                                                                  deployed):
    github = power.GitHub(_workers_runs(deploy_step, wake_step), "o/r")
    assert github.workers_deployed(SHA_A) is deployed


def test_the_deployed_tag_is_read_from_the_newest_deploy_that_did_not_fail():
    render = power.Render(FakeHttp({"/services/srv-1/deploys": [
        {"deploy": {"status": "build_failed",
                    "image": {"ref": f"ghcr.io/tochi-mba/selecta-service:{SHA_B}"}}},
        {"deploy": {"status": "live",
                    "image": {"ref": f"ghcr.io/tochi-mba/selecta-service:{SHA_A}"}}},
    ]}))
    assert render.last_image_tag("srv-1") == SHA_A


# --- what depends on the schedule -----------------------------------------------------------

def test_the_workflow_titles_manual_runs_the_way_the_script_reads_them():
    text = (ROOT / ".github" / "workflows" / "cloud-power.yml").read_text("utf-8")
    flow = yaml.safe_load(text)
    assert ("format('{0} {1} for {2}h', inputs.action, inputs.environment, inputs.hours)"
            in flow["run-name"])
    assert power.TITLE.match("wake staging for 3h")
    assert power.TITLE.match("sleep production for 3h")
    inputs = flow[True]["workflow_dispatch"]["inputs"]
    assert inputs["action"]["options"] == ["wake", "sleep", "status", "apply"]
    assert not power.TITLE.match("apply staging for 1h")  # the timer's runs are not manual
    assert inputs["environment"]["options"] == ["staging", "production"]
    assert all(re.fullmatch(r"\d+", hours) for hours in inputs["hours"]["options"])
    job = flow["jobs"]["power"]
    assert job["environment"]["name"] == "staging"
    assert job["permissions"] == {"actions": "read", "contents": "read"}
    run = job["steps"][1]["run"]
    # the schedule applies production first so staging's outputs drive the deploy steps
    assert run.index("apply --environment production") < run.index("apply --environment staging")
    # the workers deploy whenever they are behind, from the image's own commit (b02e)
    (modal,) = [step for step in job["steps"] if step.get("name") == power.WORKERS_STEP]
    assert modal["if"] == "steps.power.outputs.workers_tag != ''"
    assert modal["working-directory"] == "workers-build"
    (checkout,) = [step for step in job["steps"]
                   if step.get("with", {}).get("path") == "workers-build"]
    assert checkout["with"]["ref"] == "${{ steps.power.outputs.workers_tag }}"
    deploy = yaml.safe_load((ROOT / ".github" / "workflows" / "deploy.yml").read_text("utf-8"))
    assert any(step.get("name") == power.WORKERS_STEP
               for each in deploy["jobs"].values() for step in each.get("steps", []))


def test_only_the_power_workflow_and_the_awake_check_read_the_render_key():
    readers = {path.name for path in (ROOT / ".github" / "workflows").glob("*.yml")
               if "secrets.RENDER_API_KEY" in path.read_text("utf-8")}
    assert readers == {"cloud-power.yml", "deploy.yml", "staging-window.yml"}


def test_staging_backups_run_while_its_database_is_awake():
    crons = yaml.safe_load((ROOT / "infra" / "backup" / "render-cron.yaml").read_text("utf-8"))
    for job in crons["staging"]:
        minute, hour, _, _, weekdays = job["schedule"].split()
        assert weekdays == "1-5", job["name"]
        for month in (1, 7):  # GMT and BST
            moment = datetime(2027, month, 4, int(hour), int(minute), tzinfo=UTC)
            while moment.weekday() > 4:
                moment += timedelta(days=1)
            assert power.wanted(CFG, TZ, moment, []).awake, (job["name"], month)


def test_the_timer_starts_apply_on_main_every_15_minutes():
    worker = ROOT / "infra" / "power" / "worker"
    code = (worker / "index.js").read_text("utf-8")
    assert "/repos/tochi-mba/selecta/actions/workflows/cloud-power.yml/dispatches" in code
    assert 'ref: "main"' in code and 'action: "apply"' in code
    config = (worker / "wrangler.toml").read_text("utf-8")
    assert 'crons = ["7,22,37,52 * * * *"]' in config
    flow = yaml.safe_load((ROOT / ".github" / "workflows" / "cloud-power.yml").read_text("utf-8"))
    # a timer run and the backup schedule never displace a pending manual wake or sleep
    assert "'apply'" in flow["concurrency"]["group"] and "'manual'" in flow["concurrency"]["group"]
