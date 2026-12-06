---
id: T-20261125-4d6e
title: Action keeps a non-text busy label in the DOM while idle
area: shell
status: done
priority: later
who: claude
created: 2026-11-25
source: hosted polish, walkthrough 8.1
commit: a470c5f3
---

ui/controls Action now draws the label that is not true from data-label with empty alternative text, so no name carries busy words. That works only for string labels; a working label that is a React node (an icon and words) is still rendered hidden in the DOM while idle. Find any such use and make it a string, or reserve its room another way.

2026-12-06: 2026-12-06, lane ui: the only busy label that was a node was Lucy's remove-rule ellipsis (views/LucyProposal.tsx, <span aria-hidden>…</span>); it is now the words it drew, which is the same to a screen reader because that button is named by its aria-label. Action and ConfirmDialog now type the busy label as a string, so a node cannot be passed again; polish-components.test.tsx checks the idle page text carries no busy words and the room is held from data-label. An idle label may still hold an icon; it stays in the page, hidden, while busy, to keep the width.
