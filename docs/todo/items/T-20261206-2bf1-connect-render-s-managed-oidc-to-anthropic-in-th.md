---
id: T-20261206-2bf1
title: Connect Render's managed OIDC to Anthropic in the Claude Console and on Render, then remove ANTHROPIC_API_KEY
area: infra
status: open
priority: normal
who: owner
created: 2026-12-06
source: to-do clear, lane admin, 2026-12-06
commit:
---

The code half is on PR #237 (src/selecta/ai/federation.py, flag lucy.oidc, on): Lucy federates when ANTHROPIC_API_KEY is unset and the ids below are set. Needs a Pro Render workspace or higher (render.com/docs/oidc). Per environment (staging first):
1. Claude Console, Service accounts: create a service account with the Developer role, member of the Lucy workspace.
2. Claude Console, Workload identity federation, Issuers: Custom OIDC, issuer https://oidc.render.com/<Render workspace id, starts tea->, JWKS source OIDC Discovery.
3. Rules: subject workspace:<tea-id>:environment:<evm-id>:service:<srv-id> for the API service (and the gateway service if it calls Lucy), audience api.anthropic.com, token lifetime at least 30 minutes, scope workspace:developer.
4. Render, the service's Environment: set ANTHROPIC_FEDERATION_RULE_ID, ANTHROPIC_ORGANIZATION_ID, ANTHROPIC_SERVICE_ACCOUNT_ID, ANTHROPIC_WORKSPACE_ID. Never set ANTHROPIC_IDENTITY_TOKEN_FILE; Render writes it at deploy. Redeploy.
5. Check: the rule's Test connection tab, then the staff console System page (Lucy row set) and one Lucy turn, while the key is still set it keeps winning, so next:
6. Remove ANTHROPIC_API_KEY from the service, redeploy, run one Lucy turn, then delete the key in the Claude Console.
Good looks like: Lucy answers on staging with no ANTHROPIC_API_KEY on the service. Note: Render issues a token file that rotates; if exchanges fail with jti_reused, check the token refreshes faster than the rule's lifetime before turning off check_jti.
