---
id: T-20261125-f8dd
title: A file hash sent to the account shows which recordings a member holds
area: legal
status: done
priority: normal
who: claude
created: 2026-11-25
source: One brain edge-case pass, 2026-11-25 (ADR-0479)
commit: 51dbd936
---

Device-only songs send no audio, but their SHA-256 and measurements are stored, and a hash of a commercial file is the same for everyone who has it. Shared derivations use that on purpose. The owner should confirm the privacy notice says so in plain words, and whether hashes may ever be matched across accounts for anything but sharing measurements.

2026-12-06: Decided under the owner's 6 Dec delegation, using the owner sheet's recommended answer; reply to undo. The privacy notice says the file hash is stored, that it is the same for everyone with the same file, and that it is used only to recognise the member's songs and, for uploaded files, to reuse measurements and transitions worked out from the same file, never to find out who else holds a recording (the code: device facts stay in the workspace, engine_store/facts_store.py; cross-account reuse needs a server-verified upload, storage/shared_derivations.py and render/seam_cache.py). Final commit 51dbd936.
