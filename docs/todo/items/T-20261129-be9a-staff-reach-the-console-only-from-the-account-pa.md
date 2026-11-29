---
id: T-20261129-be9a
title: Staff reach the console only from the Account page in the one Cloud shell
area: admin
status: open
priority: normal
who: claude
created: 2026-11-29
source: CI green lane, 2026-11-29 (fix/ci-green)
commit:
---

The older Cloud rail had a Staff console button, and Shell.tsx still draws one in the side bar's account menu when it is given onStaffConsole, but CloudShell.tsx never passes it. Since the older pages were retired, staff with admin.console open Account first and press Staff console there (AccountStrip). Good: CloudApp passes showsAdmin(account) ? openAdmin : undefined through CloudShell to the shell's account menu, with a unit test, and web/e2e-cloud/cloud.ts enterConsole goes back to one press.
