---
id: T-20261129-bb39
title: Redeploy the staging Modal workers and set SELECTA_MODAL_ENVIRONMENT so workers start on their own
area: infra
status: open
priority: now
who: owner
created: 2026-11-29
source: autoscaler fix, 2026-11-29 (staging: 0 of 36 analysed)
commit:
---

The Modal app selecta-workers-staging was deployed by hand on 2026-11-25 and is older than the worker code. Nothing in CI deploys it: deploy.yml runs infra/deploy/release.sh (step 3 is the Modal deploy) only when the repository variable SELECTA_CREDENTIAL_BROKER_URL is set, and it is not. Until the app is redeployed the new worker behaviour does not exist on staging: the old functions never end when idle (each call would bill for its full hour), may be refused by the gateway for an older engine build, and still carry the max_containers=1 override the old autoscaler set.

What changed (2026-11-29): the autoscaler no longer sets min_containers (a warm Modal container runs no worker loop). It starts one function call per wanted worker, and each worker ends by itself after five idle minutes. See docs/engineering/cloud-library-walkthrough.md section 5, "How workers start and stop".

Owner steps, in this order:
1. Render, selecta-maintain-staging, Environment: add SELECTA_MODAL_ENVIRONMENT = staging (the Blueprint declares it; add it by hand if the Blueprint is not synced). Check SELECTA_MODAL_APP = selecta-workers-staging and that SELECTA_MODAL_TOKEN_ID and SELECTA_MODAL_TOKEN_SECRET are set.
2. Deploy the API, the gateway and the maintenance service on staging from the commit that has this change (feat/after-193 or main after merge), and wait for all three to be live.
3. Modal, environment staging, secret selecta-staging-workers: check SELECTA_WORKER_GATEWAY_URL (https, the gateway's public host, which must be in the gateway's SELECTA_GATEWAY_ALLOWED_HOSTS) and SELECTA_WORKER_BOOTSTRAP_TOKEN (exactly the gateway's value on Render).
4. From a checkout of the same commit: set SELECTA_ENVIRONMENT=staging, then run: modal deploy infra/modal/selecta_workers.py --env staging. (release.sh pins modal==0.73.133 for this; use the version that worked on 2026-11-25 if that pin is refused, and tell Claude so the pin can be updated.)
5. Upload one song from an account with the cloud library grant. Within about a minute Modal should show one call of cpu_heavy running, the console's Workers page one cpu-heavy worker, and the song analysed. About five minutes after the queue empties the call should end by itself and Modal should show no containers.
6. Read the maintenance service log once. A line "Couldn't scale the ... pool: ..." carries Modal's reason (wrong environment, unknown function, a worker that stopped at once and why). It is logged once per reason, not every 30 seconds. No line may mention the gpu pool except one "The gpu pool is not scaled in this build" at start.
7. Later, to make this automatic: set up the credential broker (SELECTA_CREDENTIAL_BROKER_URL) so deploy.yml runs release.sh on every push to main.

Good looks like: uploads on staging are analysed without anyone starting a worker, and Modal shows no running containers when nothing is queued.
