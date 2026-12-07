---
id: T-20261204-81bd
title: selecta scan crashes printing its summary when a file name has characters the Windows console cannot show
area: library
status: done
priority: normal
who: claude
created: 2026-12-04
source: DJ craft reel prep 2026-12-04: UnicodeEncodeError cp1252 in the scan's summary table; the scan itself stored 2499 songs
commit: 92f3cab2
---

2026-12-06: cli_console.printable_streams sets errors=replace on strict stdout/stderr in the app callback. tests/test_cli_console_encoding.py passes.
