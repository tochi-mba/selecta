---
id: T-20261129-3453
title: Decide whether the landing page and sign-up say anything about Cloud storage
area: branding
status: done
priority: normal
who: owner
created: 2026-11-29
source: Cloud storage wording audit, 2026-11-29 (feat/cloud-storage-ux)
commit:
---

What was found: the signed-out landing page (cloud/Welcome.tsx) and the workspace set-up screen (cloud/Gate.tsx WorkspaceCheck) describe only music kept on a device: "Mixes are made from the songs on your devices. Your files stay where they are.", "Choose the folder your songs live in. They are read on your device and stay there.", "Your music stays on your own devices." That is true for every new account today, because Cloud storage is switched on per account by staff (flag cloud.hosted_media), so these were left as they are.

One sentence was false for an account with Cloud storage on and is fixed: "SelectaDJ keeps each song's details ... never the audio" now says it of music you connect from a device (cloud/welcome/sections.tsx YOURS_KEEPS).

What to decide: whether Cloud storage is something a visitor is told about. If it becomes part of a plan or an open choice, the three sentences above need a second half (songs you upload are kept in your cloud library and play on all your devices), and the plan cards need a line for it. If it stays a staff grant, nothing more is needed.

2026-12-06: lane ui. Decided under the owner's 6 Dec delegation: no change. While Cloud storage is a staff grant (flag cloud.hosted_media, switched on per account), the landing page (cloud/Welcome.tsx) and the workspace set-up (cloud/Gate.tsx WorkspaceCheck) say nothing about it, because every new account keeps its music on its devices and those sentences are true for it. The one sentence that was false for a granted account was already fixed in the 2026-11-29 audit (cloud/welcome/sections.tsx YOURS_KEEPS). If Cloud storage becomes part of a plan or an open choice, those three sentences need the second half this item names, and the plan cards a line for it; that would be a new item then.
