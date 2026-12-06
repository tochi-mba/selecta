---
id: T-20261201-b66a
title: Three Lucy page browser tests fail: a feeling's words, the history pane split, and the new-messages count
area: lucy
status: doing
priority: normal
who: claude
created: 2026-12-01
source: PR #210 browser pass 2026-12-01
commit:
---

web/e2e/lx-lucy.e2e.ts on PR #210 (fresh build, SELECTA_E2E_DIST=dist-final): LX-0353-04 (typing after End lands mid-text: the caret is not on the last line of the prefilled words), LX-0355-01 (.lucy-history-col count at some widths), LX-0356-05 (no 'New messages (N)' button when reading back up). They fail the same with SELECTA_FLAGS=-lucy.character,-lucy.everywhere, so they are probably not from Lucy's face or the every-page entry. Good: run the three on a build of main to see whether they predate PR #210; then fix the page or the stale test. The other 11 tests in the file and all of mp-0292-discovery pass.
