# Security

## Reporting a vulnerability

Please report it privately, not in a public issue or pull request:
open the repository's **Security** tab and choose **Report a vulnerability**. Say what you
found, how to reproduce it, and what it lets someone do.

Please don't test against other people's accounts or data, and give us a reasonable time to fix
the problem before you publish it.

## What is covered

- SelectaDJ Cloud: the API, the worker gateway and the web app.
- The desktop app in this repository.

Reports about a dependency belong with that project; tell us too if it affects Selecta.

## How the code is kept safe

- Secrets are never committed. `tests/test_no_committed_secrets.py` scans the tree, and
  `.gitignore` covers keys, environment files and infrastructure state.
- Every third-party action is pinned to a commit, and workflows hold no permission they don't use.
- Dependencies are locked (`uv.lock`, `web/pnpm-lock.yaml`), audited nightly, and each one's
  licence is checked (`src/selecta/audit/licence_register.py`, `web/scripts/check-licences.mjs`).
- Code that an assistant wrote is held to the same bar as any other: it is read and tested, and
  the `verify` check is the gate for merging to `main`.
