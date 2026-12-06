---
id: T-20261129-efe8
title: Decide the one name for adding music when an account has no music on its devices
area: library
status: done
priority: normal
who: owner
created: 2026-11-29
source: Cloud storage wording audit, 2026-11-29 (feat/cloud-storage-ux)
commit: d9d4f32b
---

What was found: for an account with no music on its devices (the cloud-only profile) the same place has two names. The Library's button and its empty heading say "Connect music" and "Connect music to your cloud library" (cloud/CloudOnlyLibrary.tsx, changed on 2026-11-29 in 63ede31e "unify Connect music entry point"). The More menu, the empty Make a Mix and Listen pages, the queue banner and the page it opens all say "Upload music". docs/glossary.md says this profile has "no Connect music" and that "adding music is Upload music".

It was left alone because the Library wording is a decision made that same day, and choosing between them is yours.

What to decide: one name. Recommended: "Upload music" everywhere for this profile, with the Library's empty heading "Upload your first songs", because "connect" is what a folder on a device does and nothing is connected here. If "Connect music" is to be the one name for every way of adding songs instead, the glossary and the other pages need changing to match. Either way it is a few strings and their tests.

2026-12-06: lane ui. Decided under the owner's 6 Dec delegation, as recommended: Upload music is the one name for adding music when an account has no music on its devices. The cloud-only Library's button now says Upload music and its empty heading says Upload your first songs (cloud/CloudOnlyLibrary.tsx), matching the More menu, the empty Make a Mix and Listen pages, the queue banner and docs/glossary.md. Accounts with music on their devices keep Connect music (or Add music with library.places). Test: oneShell.test.tsx.
