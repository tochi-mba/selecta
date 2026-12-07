---
id: T-20261207-5cb0
title: Test helpers out of app source and test-mode branches out of App.tsx
area: shell
status: done
priority: normal
who: claude
created: 2026-12-07
source: smell audit second pass, lead, 2026-12-07 (docs/engineering/code-smell-audit-2026-12.md)
commit: 3649e47be
---

8 test helper files sit in web/src app folders (fakeIndexedDb, testUploadServer, ...) and App.tsx branches on `import.meta.env.MODE === 'test'` at lines 123, 126 and 286. Good: helpers in web/src/test/, the branches replaced by what the tests set up.

2026-12-07: nine test-only helpers moved to web/src/test (imports updated; nothing in e2e, tests or docs named them); the three MODE === 'test' branches left App.tsx: the low-power watch and server cover address are bound by new LocalRoot.tsx, which RuntimeApp lazily starts, and the idle sound device warm-up now runs under tests, with s3-0069-strict.test.tsx holding it back itself. tsc -b clean; 86 touched vitest files run, and s3-0069, App, Shell, RuntimeApp, player-prepare, kioskBundle pass alone (App.test badges fail on HEAD too under load)
