---
id: T-20261204-49de
title: in_context, studio.py and intertwine.py still limit whole clips
area: library
status: open
priority: normal
who: claude
created: 2026-12-04
source: PR #231 (DJ craft) agent findings
commit:
---

Only render() limits the overlap span (C12). Good: every path limits the same span so clip edges equal the songs.
