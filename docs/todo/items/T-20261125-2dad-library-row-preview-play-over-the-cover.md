---
id: T-20261125-2dad
title: Library row preview Play over the cover
area: library
status: done
priority: normal
who: claude
created: 2026-11-25
source: Feel build, 2026-11-25
commit: 96a2f949
---

Plan 3.6 asks for a preview Play over a Library row's cover that shows real bars while previewing. There is no song preview in the Library today: local mode has /songs/{id}/audio for the player only, and browser-first Cloud plays from device files. Needs a short preview source in both modes, a SELECTA_FLAGS flag (src/selecta/flags/library.json), the button over the cover (views/LibraryRow.tsx) and a beat-bus target on the preview element. The playing song's row already shows beat-driven bars over its cover (feel-row-bars).

2026-12-06: views/rowPreview.tsx (own Audio element via takeAudio/releaseAudio, media fragment, AnalyserNode bars), PreviewButton in both LibraryRow branches, RowPreviewProvider in Library.tsx, Cloud source from CloudLibrary (device file via makeResolver, blob URL), flag library.row_preview, audio audit row, feel-library.css. Hidden in card layout. Beat bus is left to the main player: the bars read the preview's own analyser instead. web/src/views/rowPreview.test.tsx, library row tests, css tests, tests/test_s3_docs_contracts.py pass. Real-browser listen is the lead's walk.
