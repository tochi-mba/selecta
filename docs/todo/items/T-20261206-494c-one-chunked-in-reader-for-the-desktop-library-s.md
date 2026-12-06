---
id: T-20261206-494c
title: One chunked IN reader for the Desktop library's SQLite queries
area: library
status: open
priority: later
who: claude
created: 2026-12-06
source: to-do clear, lane smells-py, 2026-12-06
commit:
---

The end-of-lane smell scan found a new renamed copy: library/moved.py _holders and library/scan.py _music_choices both read a list in chunks of 500 with a text-built IN (?,?,...) and fold the rows into a dict; mix_backend.songs_by_id, eta.py and library/moved.py _gone_rows do the same by hand. Good: one helper (say library_rows.in_chunks(conn, sql_with_marks, values)) that builds the placeholders and binds the values, the five callers using it, no noqa S608 left on them, and their tests passing.
