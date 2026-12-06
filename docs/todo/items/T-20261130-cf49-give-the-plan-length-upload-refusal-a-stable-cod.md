---
id: T-20261130-cf49
title: Give the plan-length upload refusal a stable code so Upload music can group it
area: storage
status: done
priority: normal
who: claude
created: 2026-11-30
source: cloud.upload_pipeline build (feat/upload-pipeline)
commit: af01b2b1
---

An upload refused at acceptance for being longer than the plan allows (storage/uploads.py: 'This song is N minutes long, over your plan's M limit') is finished with no refusal code, so Upload music's pipeline (cloud.upload_pipeline) can only group it under 'N songs were not added' with each song's own sentence. Good: give that refusal a stable code (for example plan_duration), pass it through _outcome_json and upload.checked, and let uploadStages.problemOf put those songs in their own card ('N songs are longer than your plan allows', with See plans).

2026-12-06: accept refuses a song over the plan's length with code plan_duration; Upload music groups them in a plan_length card with See plans (uploadStages.ts problemsOf). tests/test_cloud_upload_plan_batch.py (API code) and web uploadStages.test.ts passed.
