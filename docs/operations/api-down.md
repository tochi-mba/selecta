# API down

Alert: `SelectaApiDown` (`infra/observability/`). Status: written before beta; refine after the first game day.

## What it means

No API instance answers its scrape or health check for two minutes. Customers with the app open see its own notice ("SelectaDJ Cloud is having trouble", with Try again), and a new visit gets the branded Cloudflare error page where that is set up ([branded surfaces](../engineering/branded-surfaces.md)). There is no public status page until the owner creates one ([launch operator checklist](../saas/launch-operator-checklist.md) section 9, T-20261124-608c), so do not tell a customer to check one.

## First checks

1. Render dashboard: are instances running, deploying or crash-looping? Read the last deploy's logs.
2. Cloudflare: DNS for the API hostname, WAF rules blocking everything, origin errors (52x).
3. Is the database reachable? `/api/ready` answers `database_unavailable` when it isn't.

## Safe actions

- Roll back to the previous image tag.
- Once the status page exists, post on it (separate infrastructure) within 10 minutes. Until then, answer through the support mailbox.
- When it is back, check [maintenance](maintenance-service-down.md) and that event streams reconnect.
