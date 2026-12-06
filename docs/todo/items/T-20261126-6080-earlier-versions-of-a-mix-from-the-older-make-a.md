---
id: T-20261126-6080
title: Earlier versions of a mix from the older Make a Mix page have no place in the one shell
area: shell
status: done
priority: normal
who: claude
created: 2026-11-26
source: two-places plan phase 8 (cloud.one_shell), the older pages compared in docs/engineering/cloud-library-walkthrough.md section 15
commit: 89b08ba9
---

The older Make a Mix page (web/src/cloud/MakeCloudMix.tsx, /cloud-mixes) keeps every saved version of a mix and offers Restore version. With cloud.one_shell, a cloud-only account reaches its mixes through My Mixes, where cloud.account_mixes brings each /cloud-mixes mix in once as a draft, latest version only (engine_store.mix_import.import_cloud_mixes); the earlier versions stay on the server and nothing in the one shell lists or restores them. Good looks like: a draft that came from a Cloud mix offers its earlier versions in the editor or My Mixes (read from /cloud-mixes/{id} versions, restored as a new revision of the draft), or the import brings each version in as a draft revision, so nothing on the older page is lost when it is removed (T-20261126-fefe).

2026-11-29: still open after `cloud.one_shell` went on by default. Only an account with `cloud.local_first` switched off ever had the older Make a Mix page (every other account was already in the Cloud shell, which never listed versions), and it keeps that page with `cloud.one_shell` off. This must be done before T-20261126-fefe removes the page.

2026-12-06: Triage 2026-12-06: the older page this item says must outlive the removal was already deleted (c1c56d7b, 2026-11-29: web/src/cloud/MakeCloudMix.tsx is gone), so Restore version exists nowhere in the app. The earlier versions still sit on the server under /cloud-mixes/{id}. Good now means importing them as draft revisions or offering them in My Mixes.

2026-12-06: lane ui. Chose the import: engine_store/mix_import.py now brings each /cloud-mixes mix's earlier versions in as its draft's earlier revisions (drafts.history, oldest first), so the editor's Undo in My Mixes steps back through them, labelled the changes after version N; a draft imported before this gets them under the member's own changes once (mix_imports source cloud_versions), and a deleted draft stays deleted. The editor keeps mix.UNDO_DEPTH (20) revisions, so a mix saved more than 21 times brings in its latest 20 earlier versions; older ones stay on the server, unchanged. Behind cloud.account_mixes, as the import is. Tests: tests/test_cloud_brain_mixes.py (two new). docs/engineering/engine-store-mixes.md says so.
