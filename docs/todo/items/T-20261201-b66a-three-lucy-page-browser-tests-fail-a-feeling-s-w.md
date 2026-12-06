---
id: T-20261201-b66a
title: Three Lucy page browser tests fail: a feeling's words, the history pane split, and the new-messages count
area: lucy
status: done
priority: normal
who: claude
created: 2026-12-01
source: PR #210 browser pass 2026-12-01
commit: fd577198
---

web/e2e/lx-lucy.e2e.ts on PR #210 (fresh build, SELECTA_E2E_DIST=dist-final): LX-0353-04 (typing after End lands mid-text: the caret is not on the last line of the prefilled words), LX-0355-01 (.lucy-history-col count at some widths), LX-0356-05 (no 'New messages (N)' button when reading back up). They fail the same with SELECTA_FLAGS=-lucy.character,-lucy.everywhere, so they are probably not from Lucy's face or the every-page entry. Good: run the three on a build of main to see whether they predate PR #210; then fix the page or the stale test. The other 11 tests in the file and all of mp-0292-discovery pass.

2026-12-06: lane lucy: all six tests of web/e2e/lx-lucy.e2e.ts pass on a fresh build. Two page bugs fixed: the New messages button jumped off the pointer while pressed (transform reset by polish.css; now translate), and a conversation that opened finished counted all its parts as new (counting waits for LucyView.loaded). Three stale spec checks updated: Control+End in the wrapped box (LX-0353-04), split widths 900 and 1160 since 0d77d4be measured inside the page padding (LX-0355-01), and the button shows the newest part above the composer since cdf3729f (LX-0356-05). chatScroll.test.tsx has two new tests (15 pass).
