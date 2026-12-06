---
id: T-20261129-3eee
title: Music terms (the glossary) says computer-app things in Cloud: give each entry Cloud words or leave it out there
area: shell
status: done
priority: high
who: claude
created: 2026-11-29
source: stale-truth audit 2026-11-29
commit: abfe3f75
---

The glossary (web/src/ui/glossaryTerms.ts) opens in Cloud from Keyboard shortcuts > Music terms and from the command palette (web/src/cloud/serverFreeControls.tsx). Only seven entries read their words from copy.ts for where the music lives (rendered, render, stems, suggestion, analysis, and the privacy entry, which the audit renamed from Local-only to Privacy in Cloud). The rest are the computer app's sentences, and several are untrue for a Cloud account whose music is on its devices, where by default (cloud.device_render and cloud.device_analysis off) each transition is worked out in the browser as the mix plays and nothing is prepared ahead. Entries to check and reword or gate, with what looks wrong: transition ('makes each one into a finished piece of audio before it plays', 'you can't move around in the song'); move and cue ('it is rendered again'); requested and planned ('Not rendered yet', 'In line'); heard and fallback ('if a transition isn't ready in time'); render's effect line ('can be cleared to save space'); request ('only adds it once its transitions are ready', where the browser says a request is asked for, added next or dismissed); song ('One audio file', 'recording ID', where Cloud shows several files of one recording as one song); set-aside (the browser hides Is it music?); priority ('their stems are kept when SelectaDJ clears space'); bpm and key ('you can correct it in a song's details', only true when the account keeps measurements); undo ('Activity lists recent changes in this window'). Good looks like: every entry a Cloud member can open is true for their account, by a Cloud sentence in copy.ts (as rendered and render already do) or by leaving the entry out where the feature is not there, with copy.test.ts covering each home (device, cloud library, both).

2026-12-06: lane ui. Cloud reads its own words for song, transition (no seek line), move, cue, requested, planned, heard, fallback, render's effect, request, set-aside, priority, bpm, key and undo (IN_CLOUD in ui/glossaryTerms.ts, beside the entries, like TERM_WITHOUT; the seven home-dependent entries still read copy.ts words(), and copy.ts and its Desktop snapshot are unchanged). Cloud leaves Priority out for a cloud library or without cloud.browser_harmonic, and Set aside without library.corrections. copy.test.ts checks every home (device, cloud library, both) against the computer-app claims and that the Desktop entries are word for word. Filed T-20261206-0dbe for the song sheet's Prioritize title.
