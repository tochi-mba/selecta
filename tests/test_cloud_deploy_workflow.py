"""The deploy workflow's safety rules (SC-0409-03, ADR-0409).

Main deploys to staging; production needs the protected environment's approval; the broker jobs'
credentials come only from OIDC, and until the broker exists staging alone deploys through deploy
hooks kept as staging-environment secrets; pull requests can't run it; every job has
least-privilege permissions.
actionlint checks the syntax in CI (test.yml, Workflows / actionlint).
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "deploy.yml"
TEXT = WORKFLOW.read_text("utf-8")
FLOW = yaml.safe_load(TEXT)
TRIGGERS = FLOW[True]  # PyYAML reads the bare key `on` as True
JOBS = FLOW["jobs"]


def test_only_a_push_to_main_or_a_manual_run_triggers_it():
    assert set(TRIGGERS) == {"push", "workflow_dispatch"}
    assert TRIGGERS["push"] == {"branches": ["main"]}
    assert "pull_request" not in TEXT.replace("!= 'pull_request'", "")
    assert "pull_request_target" not in TEXT and "workflow_run" not in TEXT
    assert "refs/heads/main" in JOBS["image"]["if"]


def test_permissions_default_to_none_and_each_job_asks_for_the_least():
    assert FLOW["permissions"] == {}
    assert JOBS["image"]["permissions"] == {"contents": "read", "packages": "write"}
    for name in ("staging", "production"):
        assert JOBS[name]["permissions"] == {
            "contents": "read",
            "id-token": "write",
            "packages": "read",
        }


def test_staging_follows_the_image_and_production_waits_for_staging_and_approval():
    assert JOBS["staging"]["needs"] == "image"
    assert "SELECTA_CREDENTIAL_BROKER_URL" in JOBS["staging"]["if"]
    assert set(JOBS["production"]["needs"]) == {"image", "staging"}
    assert JOBS["staging"]["environment"]["name"] == "staging"
    assert JOBS["production"]["environment"]["name"] == "production"
    assert FLOW["concurrency"]["cancel-in-progress"] is False


def test_the_service_image_publishes_the_blueprints_bootstrap_tag():
    build = next(step["run"] for step in JOBS["image"]["steps"]
                 if step.get("name") == "Build and push")
    assert 'docker push "${IMAGE}:${GITHUB_SHA}"' in build
    assert 'docker tag "${IMAGE}:${GITHUB_SHA}" "${IMAGE}:main"' in build
    assert 'docker push "${IMAGE}:main"' in build
    blueprint = yaml.safe_load((ROOT / "infra" / "render" / "render.yaml").read_text("utf-8"))
    image_urls = {
        service["image"]["url"]
        for project in blueprint["projects"]
        for environment in project["environments"]
        for service in environment["services"]
    }
    assert image_urls == {"ghcr.io/tochi-mba/selecta-service:main"}


def test_the_service_image_builds_on_the_last_releases_layers():
    """Built fresh, two releases shared 45 MB of a 478 MB image: the 404 MB dependency layer was a
    new blob every time though uv.lock hadn't changed, and a fresh Render machine took 7 to 10
    minutes to start (2026-12-01, T-20261201-dc25). The inline cache in :main keeps it the same."""
    build = next(step["run"] for step in JOBS["image"]["steps"]
                 if step.get("name") == "Build and push")
    service = build[build.index("docker build -f infra/docker/service.Dockerfile"):]
    service = service[: service.index(" .\n") + 2]
    assert '--cache-from "${IMAGE}:main"' in service
    assert "--build-arg BUILDKIT_INLINE_CACHE=1" in service


HOOK_SECRETS = {
    "RENDER_DEPLOY_HOOK_API",
    "RENDER_DEPLOY_HOOK_GATEWAY",
    "RENDER_DEPLOY_HOOK_MAINTAIN",
    "MODAL_TOKEN_ID",
    "MODAL_TOKEN_SECRET",
    # read only by the "Staging awake" step: a deploy waits while staging sleeps (cloud-power.yml)
    "RENDER_API_KEY",
}


def _secrets_named(job: dict) -> set[str]:
    named = set()
    for step in job["steps"]:
        for value in (step.get("env") or {}).values():
            named.update(re.findall(r"secrets\.([A-Z0-9_]+)", str(value)))
        assert "secrets." not in step.get("run", "")
    assert "secrets." not in str(job.get("if", ""))
    assert "secrets." not in str(job.get("environment"))
    return named


def test_stored_secrets_are_only_stagings_deploy_hooks_and_modal_token():
    # The broker jobs use OIDC and the job token only. Until the broker exists, staging alone
    # deploys through deploy hooks and a Modal token, secrets of the protected `staging`
    # environment (ADR-0409); production never reads a stored secret.
    for name, job in JOBS.items():
        named = _secrets_named(job)
        if name == "staging_hooks":
            assert named == HOOK_SECRETS
        else:
            assert named == set(), name
    in_env = sum(
        str(value).count("secrets.")
        for step in JOBS["staging_hooks"]["steps"]
        for value in (step.get("env") or {}).values()
    )
    assert TEXT.count("secrets.") == in_env


def test_deploy_hooks_stand_in_for_staging_only_until_the_broker_exists():
    hooks = JOBS["staging_hooks"]
    assert hooks["needs"] == "image"
    assert hooks["if"] == "vars.SELECTA_CREDENTIAL_BROKER_URL == ''"
    assert JOBS["staging"]["if"] == "vars.SELECTA_CREDENTIAL_BROKER_URL != ''"
    assert hooks["environment"]["name"] == "staging"
    assert hooks["permissions"] == {"contents": "read"}
    assert "staging_hooks" not in str(JOBS["production"]["needs"])
    runs = [step.get("run", "") for step in hooks["steps"]]
    order = [
        next(i for i, run in enumerate(runs) if "staging_hooks.sh check" in run),
        next(i for i, run in enumerate(runs) if "staging_hooks.sh render" in run),
        next(i for i, run in enumerate(runs) if "staging_hooks.sh wait" in run),
        next(i for i, run in enumerate(runs) if "modal deploy" in run),
        next(i for i, run in enumerate(runs) if "smoke.py" in run),
    ]
    # API and gateway first, the workers once both run the new build (selecta.work.engine_build)
    assert order == sorted(order)
    awake = next(i for i, step in enumerate(hooks["steps"]) if step.get("id") == "awake")
    assert order[0] < awake < order[1]
    assert hooks["steps"][awake]["if"] == "steps.hooks.outputs.ready == 'true'"
    assert "cloud_power.py status --environment staging" in hooks["steps"][awake]["run"]
    assert set(_secrets_named({"steps": [hooks["steps"][awake]]})) == {"RENDER_API_KEY"}
    # while staging sleeps nothing is deployed; the next wake deploys the newest image
    for step in hooks["steps"][awake + 1:]:
        assert step["if"] == (
            "steps.hooks.outputs.ready == 'true' && steps.awake.outputs.awake == 'true'"
        ), step.get("name")
    script = (ROOT / "infra" / "deploy" / "staging_hooks.sh").read_text("utf-8")
    assert "set -euo pipefail" in script
    assert "imgURL=" in script and ".build == $tag" in script
    build = next(step["run"] for step in JOBS["image"]["steps"]
                 if step.get("name") == "Build and push")
    assert '--build-arg "SELECTA_BUILD=${GITHUB_SHA}"' in build


def test_no_stored_secret_is_used_only_oidc_and_the_ephemeral_job_token():
    for name in ("staging", "production"):
        runs = " ".join(step.get("run", "") for step in JOBS[name]["steps"])
        assert f"oidc_credentials.sh {name}" in runs
        ordered = [step.get("run", "") for step in JOBS[name]["steps"]]
        oidc = next(i for i, run in enumerate(ordered) if "oidc_credentials" in run)
        deploy = next(i for i, run in enumerate(ordered) if "release.sh" in run)
        assert oidc < deploy


def test_checkouts_keep_no_credentials_and_actions_are_pinned_by_sha():
    for job in JOBS.values():
        for step in job["steps"]:
            uses = step.get("uses")
            if uses:
                assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", uses), uses
            if uses and uses.startswith("actions/checkout"):
                assert step["with"]["persist-credentials"] is False


def test_untrusted_values_never_reach_a_shell_through_an_expression():
    for job in JOBS.values():
        for step in job["steps"]:
            assert "${{" not in step.get("run", ""), step.get("name")


def test_every_job_has_a_timeout_and_a_smoke_test_follows_each_deploy():
    for name, job in JOBS.items():
        assert job["timeout-minutes"] <= 30, name
    for name in ("staging", "staging_hooks", "production"):
        assert "smoke.py" in JOBS[name]["steps"][-1]["run"]


def test_the_oidc_script_masks_values_and_refuses_long_lived_credentials():
    script = (ROOT / "infra" / "deploy" / "oidc_credentials.sh").read_text("utf-8")
    assert script.count("::add-mask::") >= 2
    assert '-gt 3600' in script
    assert "set -euo pipefail" in script
    release = (ROOT / "infra" / "deploy" / "release.sh").read_text("utf-8")
    assert "selecta db upgrade" in release and release.index("db upgrade") < release.index(
        "Render services")
