---
id: T-20261209-731c
title: Add SSO-backed secret sync for zero-touch dev onboarding
area: infra
status: open
priority: normal
who: either
created: 2026-12-09
source: owner request (PR #240)
commit:
---

Support one-command authorized dev onboarding (e.g. setup_cloud.py --login or Doppler/Infisical/1Password CLI or OIDC credential broker). Enforce staging-only auto-sync on dev laptops (production requires MFA + explicit approval and is never auto-synced). Keep secrets in OS keychain / Windows DPAPI or memory-only injection (no plaintext .env files on disk), with instant SSO offboarding and audit logging. Also add RENDER_API_KEY to the staging GitHub Environment secrets so staging-window.yml works without any Render key on dev laptops.
