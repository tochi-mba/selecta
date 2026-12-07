---
id: T-20261207-5cb0
title: Test helpers out of app source and test-mode branches out of App.tsx
area: shell
status: open
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit:
---

8 test helper files sit in web/src app folders (fakeIndexedDb, testUploadServer, ...) and App.tsx branches on `import.meta.env.MODE === 'test'` at lines 123, 126 and 286. Good: helpers in web/src/test/, the branches replaced by what the tests set up.
