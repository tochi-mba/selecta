---
id: T-20261201-dc25
title: Staging pre-deploy 'selecta db upgrade' took 7 min 43 s with nothing to migrate
area: infra
status: open
priority: normal
who: claude
created: 2026-12-01
source: staging deploy of f02252b3, 2026-12-01 18:12 to 18:20
commit:
---

The #221 merge's staging deploy ran its pre-deploy step from 18:12:34 to 18:20:17 and printed 'lc0498act01 -> lc0498act01' (no migration). The 16:55 deploy's same step took 48 s. The whole deploy waits on it, and while it runs the old instance serves alone. Not the database: during the next one (the 18:31 resize deploy, also minutes long) pg_stat_activity showed no active query and no lock wait. Not our code: `selecta db current` (the same CLI start, connection and migration read) took 5.4 s on the running instance. Not CPU: it was as slow with the 1 CPU size on the way. Six minutes into it, the database had no connection from the pre-deploy container at all (every connection opened in the last 12 minutes came from the live instance), so the time goes before our command connects: Render starting the container, most likely pulling the service image onto a fresh machine, or first imports with no bytecode. Likely cause: the service image installs torch and torchaudio (gigabytes), and deploy.yml builds it with plain `docker build` on a fresh runner, no layer cache, so every release has a new dependency layer that a fresh machine pulls in full (the 18:31 resize deploy, same image, also took 7 min in pre-deploy and minutes more to start the service on the new 1 CPU machine). Good: the dependency layer is reused between releases when uv.lock is unchanged (buildx with a registry or gha cache), and the API image carries torch only if the API needs it (the workers run on Modal). Good: the step finishes in under a minute when nothing changes, and a slow one says what it waits on (log before connecting, after connecting, and before upgrade).

Measured from GHCR: the image is 478 MB compressed, 404 MB of it one dependency layer, and two releases with the same uv.lock (8ee019f0, f02252b3) shared only 45 MB. Done on PR #222: the service image leaves out torch and the eight packages built on it (torch's Linux wheel is 210 MB), checked by tests that no service can import them and that the list matches the lock; and deploy.yml builds with the inline cache of :main, so the dependency layer stays one blob while uv.lock and the base image don't change. Left to check after the merge: the first release after it still builds that layer fresh (:main has no cache yet); the second should share it, and a deploy should then start in about a minute again. Check by comparing the two releases' layer digests in GHCR (anonymous pull token, then the amd64 manifest of each tag) and the pre-deploy time in Render's log, then close this.
