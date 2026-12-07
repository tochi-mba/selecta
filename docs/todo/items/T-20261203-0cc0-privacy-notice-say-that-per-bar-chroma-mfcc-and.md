---
id: T-20261203-0cc0
title: Privacy notice: say that per-bar chroma, MFCC and drum-pattern facts and clip hashes leave the device, never audio
area: legal
status: done
priority: high
who: claude
created: 2026-12-03
source: docs/research/engine-audit-2026-12.md (DJ craft programme, 2026-12-03), finding D19
commit: 51dbd936
---

On this device mode no audio, waveform or fingerprint leaves the device. What does leave: per-bar arrays (chroma, MFCC, drum pattern, loudness, tempo, sections), seam reports that carry audit facts, and a clip SHA-256. web/src/cloud/privacyNoticeDraftText.ts does not name the chroma, MFCC and drum-pattern facts or the clip hashes. Good: the draft says exactly this, each sentence checked against what the code sends, and says plainly that audio never leaves the device. Related: T-20261129-8ee0 (done) fixed other lines of the same notice.

2026-12-06: web/src/cloud/privacyNoticeDraftText.ts now names what leaves the device for device music, each checked against the code: the bar-by-bar arrays the facts route takes (web/src/cloud/factsWire.ts: chroma, MFCC, drum pattern and swing, voice, keyness, brightness, sub-bass and tone), each transition's report (seamReports.ts: the two songs, the move, the audit facts, length and clip_sha256, never the clip), and the file's SHA-256; it still says the audio is never uploaded. PrivacyNoticeDraft.test.tsx passed. Final commit 51dbd936.
