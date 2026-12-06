---
id: T-20261129-971d
title: Plan cards say the storage is for your working library, which for most accounts is on their devices
area: billing
status: done
priority: later
who: owner
created: 2026-11-29
source: Cloud storage wording audit, 2026-11-29 (feat/cloud-storage-ux)
commit: 090312b6
---

What was found: for an account with Cloud storage on, Standard's card reads "50 GB of Cloud storage. More room for your working library." (cloud/Billing.tsx planCards). The 50 GB holds only songs uploaded to the cloud library. An account that also keeps music on its devices has most of its working library there, where it takes none of the 50 GB, so the line can be read as the plan giving the whole library more room.

The name was fixed in this audit ("of storage" is now "of Cloud storage", and the plan in use says "for the songs you upload"). The sentence after it is plan marketing copy, so it was left for you.

Recommended: "More room in your cloud library."

2026-12-06: lane ui. Decided under the owner's 6 Dec delegation, as recommended: Standard's card now reads "50 GB of Cloud storage. More room in your cloud library." (cloud/Billing.tsx planCards), so it no longer reads as room for music kept on devices. The v3 cards (billing.plans_v3) were already worded by V3_STORAGE_ABOUT and are unchanged. Test: Billing.planCards.test.tsx.
