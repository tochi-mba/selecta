---
id: T-20261129-5d34
title: An account switched to On this device with songs still uploaded is half treated as device only
area: storage
status: doing
priority: normal
who: claude
created: 2026-11-29
source: Cloud storage wording audit, 2026-11-29 (feat/cloud-storage-ux)
commit:
---

What is wrong: after a switch to On this device the server answers experience.hosted false, while the songs already uploaded stay in the cloud library, keep playing and still count toward Cloud storage. Pages ask two different questions with one flag. "Can this account upload?" is isHostedAccount (experience.hosted). "Does this account keep songs in its cloud library?" is holdsHostedStorage. Several places ask the first when they mean the second:

- cloud/CloudApp.tsx: the copy home is "device" (musicHomeOf(..., hosted)), so the glossary and help sentences say "Your audio stays on this device" to an account with uploads still kept
- cloud/Billing.tsx sellsLocalFirst: the plan cards drop Cloud storage though the meter beside them still shows it in use
- cloud/CloudShell.tsx: coexisting is false, so Listen's "Where each song plays from" list and the Library's cloudStorage line are off, and cloud.catalogue_play is off
- cloud/CloudApp.tsx: the "How your libraries line up" panel and the cutover note are hidden
- cloud/CloudShellPages.tsx: Workspace's "upload everything" is still offered by flag alone (cloud.move_to_cloud), though every upload is refused

Fixed in this audit: the footer, the offer to upload a song from its details, and the upload queue carrying on.

What good looks like: two named helpers used on purpose everywhere (keeps songs in the cloud library; can upload now), a test per page for this fourth kind of account, and the pages above saying both halves.
