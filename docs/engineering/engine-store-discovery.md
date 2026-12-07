# The discovery slice, and the listening study

ADR-0479, Phase 7 step 4. Discovery's links (`seam_book`) and the pairs its exhaustive sweep has
compared (`discovery_comparisons`) move onto the engine store together, on the Desktop (SQLite,
behind `core.engine_store`, on by default since 6 Dec 2026) and in Cloud (PostgreSQL, behind `cloud.brain` and the
Desktop owner `discover.harmonic`). The listening study moves on the Desktop only. Code:
`engine_store/discovery.py` and `engine_store/listening.py` (the store side),
`discovery/search.py`, `discovery/sweep.py` and `listening.py` (every rule, and the old path),
`cloud_brain/discovery_routes.py`. Migrations: `lib0009discovery`, `lib0010listening` (library
chain), `es0479disc01` (shared chain). The store's own rules are in [engine-store.md](engine-store.md).

## The tables

| Table | One row is | Desktop | Cloud |
|---|---|---|---|
| `seam_book` | a link between two songs: a word link, an ordered harmonic sequence or a tonal cousin, with its JSON payload, score and status (new, approved, rejected) | hand-made, adopted in place by `lib0009discovery`; UNIQUE(song_a, song_b, kind, payload) stays | created; unique per (workspace, pair, kind, payload); both songs keyed to the workspace's `local_songs` |
| `discovery_comparisons` | a pair the sweep compared, with both songs' fingerprints then | made by `lib0009discovery` with the sweep's own statement when missing, adopted; (song_a, song_b) stays the key | created; keyed (workspace, song_a, song_b) |
| `listening_trials`, `listening_methods`, `listening_responses`, `listening_quality` | the blind study's trials, private labels, answers and 1 to 5 grades | made by `lib0010listening` (it was `listening.initialise`'s DDL), adopted | none: the study is the owner's own tool |

Adopting adds `workspace_id` (default `local`) and its index; no row is copied and no value in a
row changes. `lib0010listening` adds two nullable columns: `listening_trials.ordinal`, filled once
from `rowid` (the old path lists a study's trials in `rowid` order, which the store never names),
and `listening_methods.seam_key`. The old path's positional inserts (`VALUES(?,?,?)` into
`listening_methods`, `listening_trials`, `listening_quality`, `discovery_comparisons`) now name
their columns, so they still work on an adopted table; on a file never adopted they write exactly
what they wrote before.

## Links and their compared mark, one write

Before, the sweep wrote a pair's links (`audio_search` on its own connection) and its compared
mark in one uncommitted transaction, holding the library's write lock while it compared. Moving
either table alone would have split that transaction (to-do T-20261126-bf59).

Now `discovery/search.audio_links` is the search with no database at all: it hands each link it
finds to a callback. Through the store:

- The sweep compares one pair in memory, then `engine_store.discovery.record_pair` writes that
  pair's links (a look then an insert for each, as `INSERT OR IGNORE` did) and its mark (an update,
  else an insert) in one `store.write()`. The write lock is held for a handful of statements,
  never for the comparison; a stop loses at most the pair in hand; a pair can never hold links
  without its mark or a mark without its links. `tests/test_engine_store_discovery.py` stops a
  sweep midway and also cuts one off inside the write, between the links and the mark.
- A search outside the sweep (`selecta discover`, the lyric search) saves its links
  `discovery.BATCH` (50) per write, so a page reading through `store.read()` never waits.

`search.store_of(conn)` picks the path: the store with the flag on, the file past
`lib0009discovery`, and `conn` holding no pending writes; else the old statements, unchanged.
Discover's list, its hear and review routes, and the relink preview's count read through it too.

`db._legacy_kinds_renamed` stays where it is, on the old connection: it runs in `db.connect`
before the stamp on every open, it rewrites only rows whose kind is still `same_melody` or
`harmonic_cousin` (so a second run changes nothing), and it updates by id, which an adopted table
keeps. A test renames a legacy row on an adopted table.

Requests read no discovery table: a request's bridges are `request_routes`, and bridge search
reads songs' arrays (engine-store-requests.md). Nothing about requests moved here.

## Cloud

Discovery needs only stored song facts: the sweep compares per-bar chroma and bar times, and the
fingerprint is built from them, the artist and the duration. `load_songs` gives all of these from
the arrays a device saved. So a Cloud account runs the Desktop's own sweep over the store:

| Method and path | Does |
|---|---|
| `POST /api/discoveries/sweep` | `{song_ids (2 to 40), pair_limit (1 to 200)}`: compare the pairs among those songs not yet compared with the same facts; answers the sweep's `checked`, `cached`, `remaining`, `added`, plus `unmeasured` |
| `GET /api/discoveries?limit=` | the harmonic links, waiting ones spread out first, in Desktop's shape |
| `POST /api/discoveries/{discovery_id}/review` | approved, rejected or new |

Bounded: at most 40 songs loaded and 200 new pairs a call (a pair takes milliseconds), so a long
search is many short calls, each resuming where the last stopped. The routes are plain functions,
so FastAPI runs them off the event loop; the sweep has its own rate limit (`discovery_sweep`, 6 a
minute), a review shares `mix_edits`. Bodies forbid unknown fields; an id in a path is read after
the workspace check; a song of another workspace is simply unmeasured. The account export
carries both tables; account deletion removes their rows with the workspace's id.

In a browser (web/src/cloud/accountDiscoveries.ts, T-20261126-9a31) Harmonic matches calls the
sweep in spare time, one call at a time and at most one every 15 s, naming at most 40 measured
songs that play on that device, every pair of 20-song blocks in turn; it lists the account's links
whose songs both play there and plays each from the device's own files at the stretches the link
names, as recorded. The Desktop's `/hear` (a four-step audition with a chord guide and a key
shift, rendered from the audio files) has no Cloud route: the server never holds audio. Word links in Cloud stay `GET /api/local-media/links`, from the
catalogue's lyrics, which write nothing.

## The account's own sweep (`cloud.harmonic_matches`)

The sweep above names songs a device measured and plays, so an account whose songs were measured
by the cloud studio (uploads) found nothing: Harmonic matches said "All 0 songs on this device"
over a library of hundreds. With `cloud.harmonic_matches` on, the server chooses the songs itself
(`engine_store.harmonic`, routes in `cloud_brain/harmonic_routes.py`):

- Every live catalogue song that is not another file of a song, not set aside, and has facts
  (from the cloud studio or a device) is compared, each with every other.
- `discovery.sweep_many` compares one song with many in a few matrix products and keeps, for each
  pair, exactly what `audio_links([a, b], 2)` keeps (`tests/test_harmonic_sweep_many.py` checks
  pair by pair against it). About 0.5 ms a pair here against 12 ms, so a library of 750 songs is
  about two and a half minutes of server time in all, and 3,000 songs about 40 minutes, spent a
  couple of seconds a call while Harmonic matches is open (`POST /api/harmonic-matches/sweep`).
- Progress is one row a song (`discovery_swept`, migration `es0479disc02`): a song is marked once
  it has been compared with every song marked before it, so every pair of marked songs has been
  compared. A song whose facts change (a stamp of its artist, length and measurement) is compared
  again; one whose arrays can't be read is marked `unreadable:` and tried again when its facts
  change. A mark is only written when every song marked at that moment is one the song was
  compared with (PostgreSQL holds the check under a per-workspace advisory lock), so two calls at
  once can't leave a pair out.
- Each song keeps its 25 closest sequence links from its comparison, and tonal-profile cousins are
  not kept (nothing reads them), so a library of songs on the same four chords can't fill the
  account with links. The list (`GET /api/discoveries`) reads at most the 2,000 best waiting links
  and 2,000 answered ones.
- `POST /api/harmonic-matches/{id}/hear` sends the numbers the Desktop's audition is made from:
  the chords read on both songs' matching bars, the bar starts, and B's chords in its own key. The
  browser plays the chords on a keyboard tone, A's bars with them underneath, B's bars as recorded
  with them underneath in B's key, and both at once when the keys already match and the stretches
  are within the browser stretch's 8 percent (`web/src/cloud/harmonicAudition.ts`), from this
  device or the cloud library.

The page (`web/src/cloud/BrowserHarmonicMatches.tsx`) lists these with this browser's key-profile
pairs for songs only on the device, and says what it compares for an account with music in the
cloud library, on its devices, or both (`harmonicWords.ts`).

## What an answer does (`cloud.harmonic_answers_shape_mixes`)

The Desktop keeps a Yes or No on the link and nothing in its planner reads it (to-do
T-20261130-1c6a). In Cloud, everything that plans for the account reads its answered links
(`engine_store.discovery.answered`, at most 5,000, newest link's answer standing) into its
`SeamMemory` through `cloud_brain/chord_answers.py`, in the caller's workspace only:
`POST /api/planning/order`, `/candidates`, `/candidates/script` and `/suggest`, the uploaded-music
order (`hosted_brain.plan_order`) and each uploaded-music seam's chooser, which gets the shared
bars in its job's mix context (`hosted_brain.pair_preferences`, `workers/engine_core.py`).
What the planner does with them is `planner_core/chord_answers.py`:

- A Yes pulls the two songs together when a mix is ordered (as far as a shared phrase pulls), only
  among the songs already chosen for that mix, and the step says "you said their chords line up".
- Where their chords line up as recorded (the link moved nothing) and their bars are the same
  length, the chooser offers the blend that lays the outgoing song's shared bars over the incoming
  song's and puts it ahead; the audition's "both at once" is that very overlap. Every option for
  the pair carries "you said their chords line up", which the seam inspector's "Why this
  transition?" shows.
- A link that moved a song (the audition moved B some semitones, at most six either way) gets,
  with `cloud.key_moved_blend`, the same blend with the incoming song moved that far while it plays
  under the outgoing one (`planner_core/recipes/key_move.py`). The move is pitch only, made in one
  Rubber Band pass with the voice's formants kept (`render/dsp.py stretch_to_warp`), so the tempo
  match is untouched; the outgoing song is never touched; and the incoming song steps back to its
  own key on the first downbeat once the outgoing song has gone where it isn't mid-line (a 40 ms
  equal-power crossfade ending on that downbeat, `render.script.KeyMove`), so the clip still joins
  the song's own file sample for sample. The chooser weighs that option on the moved key (key
  distance, key penalty, the clash guessed from the stored chroma), gives it the same head start,
  and its reasons say "you said their chords line up once WITH YOU moves 5 semitones" and what the
  move does. Only Rubber Band renders it, so it plays from the cloud studio (`POST
  /api/hosted/seams`, which with the flag also carries a confirmed pair's shared bars,
  `hosted_brain.studio_context`) and in uploaded-music mixes; the seam info and the track list say
  what it did (`hosted_pairs._key_move`). This device's studio refuses the script
  (`seamMaker.ts cannotRender`) and the live engine passes the option over (`accountSeams.ts`, the
  option's `key_move`), so on device music the pair gets its next option. Without the flag a link
  that moved a song gets the pull only, as before.
- A No takes away the credit their keys give two songs towards being put together.

Off, nothing is read, and the page says answers never add anything to a mix, as before.

## The listening study

`listening.py` keeps every rule; with the flag on every read and write goes through
`engine_store.listening`: trials made in one write, numbered after the last; an answer and its
grades in one write (replacing that listener's earlier ones); the study summary read at one
moment. `routes/discover.listening_audio` reads a trial's mapping through `trial_mapping`.

Grades and seams: a condition is a rendered seam when it is a `seams.key` itself (a trial made
from the seam cache), or when its manifest names one (`"seam_key"` on a condition, kept in
`listening_methods.seam_key`). `seam_grades` returns each such 1 to 5 grade with its key, which
joins `seams.pair`; `selecta calibrate` counts them beside the Good and Bad clicks (and its JSON
lists them). The gates are still fitted on clicks only. `selecta move-trial` renders in memory
rather than through the seam store, so its conditions name no seam.

## Tests

`tests/test_engine_store_discovery.py` and `tests/test_engine_store_listening.py` build a library
with today's old path (links of every kind, legacy kinds included, compared pairs; trials,
labels, answers and grades), run every operation through the store and through the old path on a
copy, and compare every answer and row (answer times excluded: SQLite's clock against the
store's, both written as `YYYY-MM-DD HH:MM:SS`). They also prove flag off leaves the schema
unchanged, the migrations keep every row and the trial order, and backup and restore carry the
tables. `tests/test_cloud_brain_discovery.py` runs the Cloud routes;
`tests/test_engine_store_discovery_postgres.py` holds the policy and keys on PostgreSQL (CI only).
`tests/test_cloud_harmonic_matches.py` runs the account's own sweep, its progress and hearing a
match on SQLite; its advisory lock and the new table's policy are PostgreSQL's alone.
