# Cloud power: staging sleeps outside working hours, production until launch

Staging is awake on weekdays from 09:00 to 18:00 UK time and asleep the rest of the time,
database included (owner decision 2026-12-04, ADR-0409 "Staging sleeps outside working hours").
A sleeping Render service or database is not billed for compute, so staging costs roughly a
quarter of what it did (about $45 a month saved, from the December 2026 bill).

**Production sleeps until launch** (owner decision 2026-12-04). It has no awake hours, so it is
asleep unless woken by hand, which saves about $280 a month while nothing uses it. Wake it with
the same button, choosing `production`. A production wake only resumes it: production is
deployed by hand, never by this workflow. At launch, give production awake hours (or remove it
from `schedule.json`) so it stays up.

| Piece | What it does |
|---|---|
| `infra/power/schedule.json` | the awake hours, the wake lead time, the wake length, the off switch |
| `scripts/cloud_power.py` | talks to Render: status, sleep, wake, apply the schedule, dry run |
| `.github/workflows/cloud-power.yml` | applies the schedule when the timer starts it; Run workflow is the button |
| `infra/power/worker` | the timer: a Cloudflare Worker that starts the workflow every 15 minutes |
| `scripts/cloud.ps1` | the same button from this PC, through the GitHub CLI |

## Wake staging by hand

- **Phone:** GitHub app, `tochi-mba/selecta`, Actions, **cloud power**, Run workflow. Pick
  `wake`, the environment (staging by default) and how many hours (1, 3, 6 or 12; 3 by default).
- **Web:** <https://github.com/tochi-mba/selecta/actions/workflows/cloud-power.yml>, Run workflow.
- **This PC:** `.\scripts\cloud.ps1 wake` (or `.\scripts\cloud.ps1 wake 6`; for production `.\scripts\cloud.ps1 wake 3 production`).

A wake takes 10 to 20 minutes. The database comes up first, then the maintenance service, the API
and the gateway. Render pulls the image fresh each time (T-20261201-dc25). If staging is behind
main because merges landed while it slept, the wake also deploys the newest image and the Modal
workers, as a normal staging deploy would. The run is finished when its "API and gateway ready"
step is green.

A wake lasts its hours, or until 18:00 if it is a weekday and that is later. Then the next check
puts staging back to sleep. Wake again to extend it.

## Put staging to sleep early, or check on it

- `sleep`: the services, then the database, are suspended. It stays asleep until the next
  weekday 08:30, even inside the awake hours.
- `status`: each resource awake or asleep, and the build deployed, in the run's summary.

## The timer

GitHub's own cron on this repo runs hours late or not at all (the first week: one scheduled run
in 16 hours; the nightly job has started anywhere from 02:03 to 20:54 UTC). So a Cloudflare
Worker, `selecta-cloud-power-timer` (code in `infra/power/worker`), starts the workflow with
action `apply` at 7, 22, 37 and 52 minutes past every hour. GitHub starts a run it is asked for
within seconds. The workflow's own `schedule` trigger stays as a backup.

The Worker holds one secret, `GITHUB_TOKEN`: a fine-grained GitHub token named
`cloud-power-timer`, limited to this repository with Actions read and write and nothing else. It
cannot read code or secrets. To replace it, make a new one with the same scope, set it with
`npx wrangler secret put GITHUB_TOKEN --config infra/power/worker/wrangler.toml` (or in the
Cloudflare dashboard: Workers, `selecta-cloud-power-timer`, Settings, Variables and secrets), then
delete the old token.

If the timer stops (a run list with no `apply staging for 1h` runs for an hour), check the
Worker's logs in Cloudflare; an expired or deleted token shows there as `GitHub answered 401`.

## How the schedule decides

Every 15 minutes `apply` works out what staging should be and changes it only if it differs:

- **Inside an awake window** (from `lead_minutes` before `from` until `to`): awake, unless someone
  ran `sleep` after the window opened.
- **Outside**: asleep, unless someone ran `wake` less than its hours ago.

Manual runs are read back from the workflow's own run titles (`wake staging for 3h`), so there is
no stored state. The timer's `apply` runs are not manual and never count. A run that failed or was cancelled does not count. The schedule never puts
staging to sleep while a `deploy` run is in progress; it tries again 15 minutes later.

To try a time without touching anything (no key needed; on Windows use the repo's venv, which has
the time zone data):

```powershell
.venv\Scripts\python.exe scripts\cloud_power.py decide --environment staging --at 2026-12-07T08:35
```

## Change the hours, or turn the schedule off

Edit `infra/power/schedule.json` and merge to main. Scheduled workflows only run from main.

- `awake`: a list of windows, each with `days` (`mon` to `sun`), `from` and `to` (24-hour UK time;
  a `to` earlier than `from` runs past midnight).
- `lead_minutes`: how early a scheduled wake starts, so staging is ready at `from`.
- `wake_hours`: documentation of the button's default; the button itself offers 1, 3, 6 or 12.
- `databases`: `false` keeps the database awake (faster wakes, always billed).
- `enabled: false`: the schedule stops acting. The button still works.

## What sleeping does to the rest

- **Deploys:** a merge to main while staging sleeps builds the image as usual. The `staging_hooks`
  job sees staging asleep, skips its deploy and says so in its summary. The next wake deploys it.
- **Modal workers:** only the staging maintenance service starts them, so none start while it
  sleeps. A running worker finishes its job and exits after 5 idle minutes. Queued jobs wait for
  the wake.
- **Backups:** staging's backup cron jobs (`infra/backup/render-cron.yaml`) run on weekdays at
  12:15 and 13:15 UTC, inside the awake hours.
- **The Render dashboard:** resuming a service there outside the awake hours is undone at the
  next check, because the schedule can't tell it was deliberate. Use the button instead.
- **The site:** `app.staging.selectadj.app` is on Cloudflare Pages and stays up. While the API
  sleeps it shows its "not answering" banner.

## The key

`RENDER_API_KEY` (Render key `github-cloud-power-staging`, scoped to services and Postgres
instances read and write and deploy information read; no environment variables, credentials or
backups) is a secret of the protected `staging` GitHub environment, which only main can use. It
reaches the whole workspace, so the same job sleeps and wakes production too; production's own
GitHub environment waits for an approval, which a 15-minute schedule can't. The script refuses
any environment missing from `schedule.json`, and any resource whose name does not end in
`-<environment>`. Only `cloud-power.yml` and the `Staging awake` step of `deploy.yml` read the
key.

To replace it: create a new key in Render (Account settings, API keys), then run
`gh secret set RENDER_API_KEY --env staging --repo tochi-mba/selecta` and paste it. Revoke the
old key afterwards.

## When it goes wrong

- **A run fails with "Render has 0 service resources named ...":** a service was renamed. Fix
  the names in `schedule.json`.
- **"selecta-db-staging was still ... after 15 minutes":** the database is slow to resume. Run
  `wake` again; the script only resumes what is still asleep.
- **Staging stays awake overnight:** check the cloud power runs. A missing `RENDER_API_KEY` fails
  every run with an error that names it.
