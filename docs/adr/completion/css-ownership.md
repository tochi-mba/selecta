# CSS ownership, cascade and breakpoints

The one page for who owns which rules in the app's stylesheets: the order the shared sheets load in,
every other sheet and what loads it, the rules for a new rule, the `!important` exceptions, the
repeated selectors, the breakpoints and the review rules for a CSS change. Owners: ADR-0278
(MP-0278-01, -02, -06, -08) and ADR-0368 (UF-0368-01, -02, -07). The design system's entry page is
[design-system.md](../../engineering/design-system.md).

Tests read the sections below by their headings, so the page cannot drift from the source:

- `web/src/styles/css-ownership.test.ts` (ADR-0278): every stylesheet in `web/src` has a row in
  [Load order](#load-order) or [Sheets loaded by their components](#sheets-loaded-by-their-components),
  and its loader really loads it; every sheet that styles one of the seven shared class names is in
  [Repeated selectors](#repeated-selectors-mp-0278-01); every width and height breakpoint is in
  [Breakpoints](#breakpoints-mp-0278-06); and the review rules match the pull request template.
- `web/src/styles/uf-cascade.test.ts` (ADR-0368): `web/src/main.tsx` loads the shared sheets in the
  [Load order](#load-order) table's order, every `!important` is in
  [the exceptions table](#important-exceptions) with its exact count, raw colours appear only in
  `tokens.css`, and no other sheet defines a semantic token.
- `web/src/styles/sfCascadeRatchet.test.ts`: the [Consolidation plan](#consolidation-plan-sf-0236-04)
  ceilings.
- `web/src/styles/scope-collisions.test.ts` and `web/src/styles/layoutRules.test.ts`:
  [Scope collisions](#scope-collisions) and [Layout rules](#layout-rules).

A new stylesheet, breakpoint, overlap on one of the seven shared class names, or `!important` fails
these tests until it is given a row here.

## Load order

The sheets `web/src/main.tsx` imports, in its order. Later sheets win ties of equal specificity. A
sheet only refines what an earlier sheet set; it never redefines a token. New work goes into the
sheet that owns the feature; `style.css` only shrinks.

| Order | Sheet | Owns |
| --- | --- | --- |
| 1 | `styles/tokens.css` | Every value: palette, semantic roles (text, surface, focus, selection, status, border, edge), spacing, type, motion, layers, shell geometry, density and theme overrides. The only place a raw colour may appear. |
| 2 | `styles/boot.css` | What shows before an app has a frame: the runtime and sign-in messages (`.cloud-runtime-message`, drawn by `RuntimeApp.tsx`, `CloudRoot`, `CloudApp` and `CloudStates`) and the brand mark (`.brand-mark-badge` from `ui/BrandMark.tsx`, and `.cloud-mark` on the older screens). Loaded right after the tokens, so these screens are styled on Desktop and in the Cloud before any page sheet arrives (moved out of `cloud.css` in `1d41a445`). |
| 3 | `style.css` | Element defaults and the legacy page layouts that came before the split sheets: base controls, Listen strip, lyrics and hand-off, timeline rows, Library rows, Links cards, Workspace metrics. |
| 4 | `styles/shell.css` | The frame around every page: rail, phone tab bar, context bar, mini-player, toasts, overlays, menus, tooltips, notifications, skeletons and the inspector resize. |
| 5 | `styles/polish.css` | Shared finish over legacy layouts: hit targets, focus that never moves, card disclosure, reveal and pop-in motion, the exit protocol's `[data-closing]` animations and their reduced-motion fade, reduced-motion overrides. |
| 6 | `styles/foundation.css` | Small building blocks every page uses: primary action, popovers, word highlight, Activity, command palette parts, and the shared primitives Meter, ConfirmDialog, Truncate and DataTable. |
| 7 | `styles/cloud-ui.css` | The Cloud look for the shared primitives, scoped to `:root[data-cloud='on']` so Desktop is untouched: buttons, fields, page headers, cards, card grids, badges, empty states and the page arriving. |
| 8 | `styles/cloud-shell.css` | The Cloud shell, scoped to `.shell[data-mode='cloud']`: the rail and its account foot, the top bar and room pill, the phone tab bar and the mini player. It refines `styles/shell.css` and never restates one of its Cloud-scoped rules. |
| 9 | `styles/listening.css` | Onboarding, Explore (Make a Mix), Listen (layout, Stage, seek ghost, energy arc inputs), My Mixes and Requests, and forced-colour fallbacks for music graphics. |
| 10 | `styles/creation.css` | The editor (scope bar, Story view, energy overview), the transition inspector and the Studio. |
| 11 | `styles/operations.css` | Discovery, Library columns, Workspace panels, export jobs and listening studies. |
| 12 | `styles/music-objects.css` | Cross-scene musical objects: motifs, seam and route diagrams, verified transition, energy horizon, request path, Library selection and cards. |
| 13 | `styles/glossary.css` | The glossary dialog and inline term hints. |
| 14 | `styles/palette.css` | Search and command palette result groups. |
| 15 | `styles/icons.css` | Icon slots, icon-to-label gaps, badge baselines and icon-only control geometry (ADR-0277). |
| 16 | `styles/depth.css` | Surface depth, borders, separators, shadows, forced-colour state edges and accent hierarchy beyond a token (ADR-0276). |
| 17 | `styles/feel.css` | The feel system's core (ADR-0477), scoped to `<html data-feel>`: press and release, hover lift and light, moving skins for cards and rows, pointer light and arrivals. Off, nothing in it matches. |
| 18 | `styles/feel-scene.css` | Page and shared-element transitions (`::view-transition-*`), and the frame that stays still while a page moves (ADR-0477). |
| 19 | `styles/feel-music.css` | The beat ring, live bars, the playing row and the ambient layer the beat bus acts on; forced colours hide them (ADR-0477). |
| 20 | `styles/feel-parts.css` | The small engines' looks: the sliding indicator, number roll, the tick on a finished Action, the celebration and the first-paint splash (ADR-0477). |
| 21 | `styles/feel-components.css` | The feel applied to the shared components: fields, checks, switches, menus, tooltips, tabs, dialogs, sheets, toasts, skeletons, meters, lists and empty states (ADR-0477). |
| 22 | `styles/feel-shell.css` | The feel applied to the Shell: rail, phone tab bar, context bar, mini player, command palette and banners (ADR-0477). |
| 23 | `styles/feel-entry.css` | The feel applied to boot, Welcome, the sign-in screens and onboarding (ADR-0477). |
| 24 | `styles/typography.css` | Type roles applied where an earlier rule left a gap, wrapping and tabular numbers; loaded last so it owns type (ADR-0275). |

## Sheets loaded by their components

Every other sheet loads with the component or entry that uses it and styles nothing else.

| File | Owns | Loaded by |
|---|---|---|
| `styles/feel-listen.css` | the feel applied to Make a Mix and Listen: the build moment, hero, transport, strip, live blend, queue and Stage (ADR-0477) | `styles/pageFeel.ts` |
| `styles/feel-library.css` | the feel applied to My Mixes, Library, import, song details, the editor and the Studio (ADR-0477) | `styles/pageFeel.ts` |
| `styles/feel-rooms.css` | the feel applied to hosting a room, requests, the devices list and the remote (ADR-0477) | `styles/pageFeel.ts` |
| `styles/feel-account.css` | the feel applied to Workspace, Account, Plan and billing, Discover and the hosted pages (ADR-0477) | `styles/pageFeel.ts` |
| `styles/feel-local.css` | the feel applied to the local app only: first scan, export, Workspace jobs, errors and the not-found page (ADR-0477) | `styles/pageFeel.ts` |
| `styles/lucy.css` | the Lucy page: conversation, proposals, approval and history, on meanings from `tokens.css` only | `views/Lucy.tsx`, `views/LucyCloudSettings.tsx` |
| `styles/lucy-surfaces.css` | Lucy away from her page: the header pill and its running note, the background chip, Spotlight, the side drawer, the page hooks and the Booth (lucy.everywhere); loaded after `styles/lucy.css`, with no `!important` | `views/LucyHeaderPill.tsx`, `views/LucyDrawer.tsx`, `views/LucySpotlight.tsx`, `views/LucyBooth.tsx`, `views/LucyHookButton.tsx`, `views/Lucy.tsx` |
| `styles/lucy-actions.css` | Lucy's one-click action cards in her chat, the drawer and the Booth: the waiting edge, the change in one line, the option buttons and the settled, quiet and out-of-date states (lucy.actions); no `!important` and no breakpoint of its own | `views/LucyActionCard.tsx` |
| `styles/match-deck.css` | the Match Deck card on Harmonic matches (local and Cloud): covers, titles, keys and tempos, the shared chord bars, Hear blend and the Yes, Skip and No bar; no `!important` | `views/MatchDeck.tsx` |
| `admin/admin.css` | the staff console's layout and tables, on token meanings only (`3c9cfa00`); one `!important`: `.admin-check` keeps its flex row against the generic label rule | `admin/AdminArea.tsx` |
| `cloud/cloud.css` | the legacy Cloud rail (`.cloud-shell`, kept for `cloud.hosted_shell` off), the words and actions every Cloud page shares (in either shell), the home hero and cards, account, billing, plan cards and meters, uploads, the cloud library, the onboarding spine for music on the device, the cutover notice and the reconciliation report (meaning, type and radius roles since `99d7acc8`) | `cloud/CloudApp.tsx` |
| `business/business.css` | SelectaDJ for Business shared surfaces, notices, statuses and controls; its reduced-motion and Still resets use `!important` (meaning roles since `9872fbb7`) | `cloud/CloudApp.tsx` |
| `devices/devices.css` | the devices list, the "playing on" bar (radius, surface and line roles since `cdefdf1d`) and the remote on Listen (`.remote-*`, its own block at the end of the sheet) | `devices/DevicesPanel.tsx`, `devices/PlayingBar.tsx`, `devices/RemoteListen.tsx` |
| `cloud/statusLine.css` | notices that never move the page (cloud.status_line): work chips and the waiting-notes count in the top bar, the one floating notice line | `cloud/StatusNotes.tsx` |
| `devices/speakerSwitch.css` | where the music plays (devices.speaker_picker): the control on Listen and in the mini player, and the Play on list | `devices/SpeakerChip.tsx`, `devices/PlayOnSheet.tsx` |
| `display/display.css` | the big-screen Room display, with a token block copied from `tokens.css`; sizes are em of a body size fitted to the screen, as the Stage's are; its reduced-motion reset uses `!important` | `display/main.ts` |
| `kiosk/kiosk.css` | dedicated kiosk screens and staff panel, shared tokens, fitted room-scale type | `kiosk/main.ts` |
| `guest/guest.css` | the Rooms guest request page; it loads without `tokens.css` for its bundle budget, so it keeps a token block whose every value is copied from the `tokens.css` token of the same name (`22f6881a`); its reduced-motion reset uses `!important` | `guest/main.ts` |
| `rooms/rooms.css` | Rooms hosting: the room panel, its share code and QR, settings, guests and presence (radius, surface and type roles since `0f8c0ba7`) | `rooms/RoomPanel.tsx` |
| `business/console/console.css` | the HQ console: venue management, venue health, status grids and dashboards | `business/console/HqConsole.tsx` |
| `business/forms/forms.css` | labelled business onboarding and management forms: venue, opening hours, dayparts, zones and pairing | `business/forms/LicenceAttestationForm.tsx` |
| `business/shell/shell.css` | business shell navigation, page layouts and headers | `business/shell/BusinessShell.tsx` |
| `business/staff/staff.css` | the staff control deck, PIN keypad, zone selection and approvals; reduced-motion and Still resets use `!important` | `business/staff/StaffControlDeck.tsx` |
| `business/switcher/switcher.css` | the workspace switcher menu and context display band | `business/switcher/WorkspaceSwitcher.tsx` |
| `cloud/account.css` | the settings area: the section list, titled cards, plan and usage rows | `cloud/AccountLayout.tsx` |
| `cloud/dataSaver.css` | the Data saver card's three choices in Settings (cloud.data_saver) | `cloud/DataSaverSetting.tsx` |
| `cloud/cloudMusic.css` | the Cloud shell's music pages: Make a Mix, Listen, My Mixes and their guided empty pages | `cloud/DeviceMusicEmpty.tsx`, `cloud/QuickMix.tsx`, `cloud/SavedBrowserMixes.tsx`, `cloud/SoundCheck.tsx` |
| `cloud/libraryWorkspace.css` | the Cloud Library for music on the device (toolbar, rows, selection bar, the banner for a browser without the music, connect music, the import card and progress) and Workspace (tiles, attention list, sources, storage card, grouped diagnostics) | `cloud/CloudLibrary.tsx`, `cloud/CloudWorkspace.tsx`, `cloud/ConnectMusic.tsx`, `cloud/ImportChip.tsx`, `cloud/MusicFolders.tsx`, `cloud/StorageCard.tsx` |
| `cloud/uploadToCloud.css` | The "Upload to your cloud library" sheet: what a batch would do, the rights statement (also on Add music) and the choice once uploaded (cloud.move_to_cloud) | `cloud/UploadToCloudSheet.tsx`, `cloud/RightsStatement.tsx` |
| `cloud/uploadPage/uploadPage.css` | Upload music: the way to add songs, the list of chosen songs with one bar for the batch, Cloud storage beside it, and the line above every page while a run goes on (cloud.upload_page) | `cloud/uploadPage/UploadPage.tsx`, `cloud/uploadPage/PageUploadChip.tsx` |
| `cloud/taste.css` | the member's taste: the favourite heart on Listen and Library rows, the Favourites chip, "You often skip this", and the listening and Lucy memory cards in Settings | `cloud/FavouriteHeart.tsx`, `cloud/TasteSettings.tsx` |
| `lucy/face/lucyFace.css` | Lucy's face: its sizes from the header entry to the Booth stage, the beat halo, and the still drawing at rest (lucy.character) | `lucy/face/LucyFace.tsx` |
| `cloud/connection.css` | the connection banner and the buttons that wait for the server while offline | `cloud/ConnectionBanner.tsx`, `rooms/RoomPanel.tsx` |
| `views/mixIntent.css` | the two mix intents, setting scopes and what plays next on Make a Mix (surface, edge and type roles since `33e85a48`) | `views/MixIntent.tsx` |
| `views/phoneEditor.css` | the editor for every screen: its header, the mix strip, the list of songs and transitions, the side pane and its sheets | `views/PhoneEditor.tsx` |
| `listening-room/listeningRoom.css` | the Listening Room (tools.listening_room): its start screen, the A and B buttons with their progress, the verdicts and the reveal | `listening-room/ListeningRoom.tsx` |
| `ui/dotMatrix.css` | the dot matrix primitive: the canvas box and the three tones (`--dot-rest`, `--dot-warm`, `--dot-lit`) its script reads when it draws, and the forced-colours text colour | `ui/DotMatrix.tsx` |
| `cloud/welcome/landing.css` | the landing page's newer parts: the dot matrix behind the hero and the words under the drawing (cloud.welcome_stage), Meet Lucy (cloud.welcome_lucy) and the dual-track plans (cloud.welcome_plans_dual); its own widths are 769px and 901px, the canonical tablet and narrow lines | `cloud/welcome/DotMatrixStage.tsx`, `cloud/welcome/LucySandbox.tsx`, `cloud/welcome/sections.tsx` |
| `views/mixRecap.css` | the recap after a set or a room (listen.mix_recap): the still band of dots, the title and the facts | `views/MixRecapCard.tsx` |

The feel system's page sheets are not loaded by `main.tsx` (T-20261130-0241): they style pages a
visitor who is not signed in never opens, so `styles/pageFeel.ts` imports them in the order above and
`ui/pageFeelLoad.ts` loads it ahead of each root that draws pages (`App.tsx` from `RuntimeApp.tsx`,
`cloud/CloudSignedIn.tsx` and `cloud/CloudShell.tsx` from `cloud/CloudApp.tsx`): a build adds a lazy
chunk's stylesheet links the moment its import starts, so the sheets' link goes in first. They still
come before every component sheet those pages bring, and after `styles/typography.css` and the Cloud
root's own sheets (`cloud/connection.css`, `cloud/cloud.css`, `business/business.css`), whose
selectors none of them restates (`web/src/styles/page-feel-load.test.ts`).

What checks these sheets' values today:

- `cloud/cloud.css`, `rooms/rooms.css` and `devices/devices.css` come under the tokens (ADR-0462,
  BF-0462-07): `uf-cascade.test.ts` checks them for raw colours, role definitions and `!important`;
  `spacing-tokens.test.ts` and `motion-tokens.test.ts` check their spacing and durations. The QR
  code's white quiet zone is the one colour they needed that had no meaning yet; it is
  `--surface-scan` (palette `--scan-white`), white in both themes on purpose.
- The type, radius, surface and icon guards (`typography.test.ts`, `surface-depth.test.ts`,
  `optical-alignment.test.ts`, `icon-geometry.test.ts`) still scan only `style.css` and
  `styles/*.css`; widening them is ADR-0468 BF-0468-08.
- The rest take their values from `tokens.css` except `guest/guest.css` and `display/display.css`,
  which keep a copied token block for their bundle budget. Raw colours in all of them are checked by
  `web/src/styles/s4-colour-consumers.test.ts`; a drift guard that compares the copied blocks with
  `tokens.css` is ADR-0468 BF-0468-02.

## Rules for a new rule

- **Values come from tokens.** A colour, space, radius, shadow, duration or font size is a `var(--...)` from `tokens.css`. A new meaning gets a new token there first (spacing roles: `spacing-token-map.md`).
- **Shared selectors live in the sheet that owns the part.** A rule for a part every page uses goes in `shell.css` or `foundation.css`; a page-local rule goes in that page's sheet above and is scoped by the page class (`.page.library`, `.now`, `.page.mix`).
- **No new specificity fights.** Win by order or by a scoped class, not by `#id` or `!important`.
- **Exceptions are listed.** A `!important` is allowed only where the cascade cannot express the intent (a user or OS preference that must beat every component, or the HTML `hidden` attribute). Each one is in the table below with its reason; the test fails on any that is not.

## Layout rules

Nothing may push a page sideways on a phone. These hold for every sheet:

- **Children of flex and grid containers get `min-width: 0`** when they hold text, so a long word shrinks the child instead of widening the row.
- **Phone grids use `minmax(0, 1fr)`**, never a bare `1fr`: a bare `1fr` track will not shrink below its content.
- **No fixed width of 200px or more outside a min-width query.** Use `min(Npx, 100%)`, or put the width in a `@media (min-width: ...)` block.
- **Member strings wrap or truncate.** Titles, file names, device names and emails get `overflow-wrap: anywhere` or the `Truncate` component.
- **Wide content scrolls inside its own box** (`.studio-grid` in `styles/polish.css` is the model). Never clip or hide overflow on the page itself.

`web/src/styles/layoutRules.test.ts` holds the second and third rules as a ratchet: the rules that broke them when it was written are in `layoutRules.allow.json`, a new one fails, and a fixed one must leave that list. Three are left (2026-11-26, down from 30): the schedule board and the Studio's lanes, which are wide on purpose and scroll inside their own boxes.

The layout sweeps draw every route and Cloud surface at 320, 390, 768, 1280 and 1920px, a phone on its side (844x390) and a laptop with its text at 200% (the root font size doubled), and name whatever pokes past the window:

- `web/e2e/layout-sweep.e2e.ts` and `web/e2e-cloud/layout-sweep.cloud.ts`: every route and Cloud surface as it opens.
- `web/e2e/layout-sweep-states.e2e.ts` and `web/e2e-cloud/layout-sweep-states.cloud.ts`: what a route alone does not reach, such as the bars' drawers, sheets and menus, a song's details, the strip's lens, a hand-off, the Seam Inspector and the Studio, a long Lucy conversation, many notices, and empty, loading, failing and offline pages.
- `web/e2e-cloud/layout-sweep-sites.cloud.ts`: the staff console, SelectaDJ for Business, a joined guest and a paired display; `web/e2e-cloud/layout-sweep.kiosk.ts` (kiosk config, not in CI): the kiosk.

`web/e2e/layoutSweep.ts` holds what they share (`sweep`, `sweepStates`, `barStates`). `web/src/shell/layoutSweepCoverage.test.ts` fails when a route or surface has no sweep entry or written reason.

## `!important` exceptions

| Sheet | Count | Why |
| --- | --- | --- |
| `styles/tokens.css` | 6 | Still motion and OS reduced motion stop every animation, transition and smooth scroll, whatever a component asked for. |
| `styles/polish.css` | 5 | Reduced motion: smooth scrolling and any remaining animation or transition are cut to nothing, except leaving, which is swapped for a short fade that must outrank those resets. |
| `styles/creation.css` | 2 | Inspector scope and state lines keep their 4px top margin against the generic heading-to-content rhythm. |
| `styles/shell.css` | 1 | The desktop More menu is removed on phones, where the tab bar has its own. |
| `styles/music-objects.css` | 1 | Forced colours: motifs use the system text colour so they stay visible. |
| `styles/feel-music.css` | 1 | Forced colours: the beat ring, live bars and ambient layer are decoration that a forced palette would turn into solid blocks, so they are removed whatever a component set. |
| `styles/lucy.css` | 1 | The `hidden` attribute always hides, even on a Lucy element that sets its own `display`. |

## Repeated selectors (MP-0278-01)

The seven class names that more than one sheet styles. "Base rule" is the sheet with the bare rule;
the others refine it for one feature or one state. Counted from the selectors themselves (comments
and `@media` preludes ignored).

| Token | Base rule | Also refined in | Verdict |
|---|---|---|---|
| `.card` | `style.css` | `styles/depth.css`, `styles/polish.css` | intentional: `style.css` owns the card; polish adds name wrapping and the phone padding; depth drops the seam diagram's own fill inside a card |
| `.panel` | `style.css` | `styles/depth.css`, `styles/polish.css` | intentional: polish owns only the phone padding (24 to 16 px at 760 px), shared with `.card`; depth drops the seam diagram's own fill inside a panel |
| `.row` | `style.css` | `styles/feel-local.css`, `styles/listening.css`, `styles/lucy.css`, `styles/operations.css`, `styles/polish.css` | intentional: `.row` is the layout helper; every refinement is scoped under its feature's container (`.hero .row`, `.lucy-approve .row`, `.link-card > .row`, `.start .row`); feel-local only positions a row that holds a local moment, behind `data-feel` |
| `.display` | `style.css` | `styles/cloud-ui.css`, `styles/listening.css`, `styles/lucy.css`, `styles/music-objects.css`, `styles/operations.css`, `styles/polish.css`, `styles/shell.css` | intentional: `style.css` owns the metrics (MP-0275-02); the others place it within a feature, shell sets its text direction, and cloud-ui only clears its margin inside a Cloud page header |
| `.count` | `style.css` (`.song .count`) | `styles/cloud-shell.css`, `styles/feel-shell.css`, `styles/icons.css`, `styles/polish.css`, `styles/shell.css` | was accidental (the badge inherited `grid-area: count`); now the grid rule is `.song .count`, badges are `.nav .count`, `.mini .count`, `.context-bar .count`, polish only makes every count tabular, cloud-shell restyles the same badges inside the Cloud shell only, and feel-shell only pops a context bar count that went up (and drops its shadow in forced colours), with the feel on |
| `.song` | `style.css` | `styles/creation.css`, `styles/depth.css`, `styles/feel-library.css`, `styles/polish.css`, `styles/shell.css` | intentional: timeline rows (creation scopes to `.timeline .song`); depth adds forced-colour state edges; Requests draws ghost rows that look like timeline rows on purpose; feel-library lifts a timeline row being dragged, behind `data-feel` |
| `.seam` | `style.css` | `styles/creation.css`, `styles/feel-library.css`, `styles/shell.css` | intentional: the seam between two timeline rows, its timeline refinements (creation), its phone indent (shell) and the seam diagram growing in on hover or focus (feel-library, behind `data-feel`) |

Other tokens used by more than one feature (`className` strings parsed across `web/src`):

| Token | Users | Verdict |
|---|---|---|
| `.facts` in Library | Library rows define a `facts` grid area | intentional |
| `.pair` | Good/Bad pairs in Edit and the rating group in Discovery | intentional, same meaning |
| `.thumbs`, `.next-up` | Listen and inspector/Discovery | intentional, same meaning |
| `.handoff` | Listen countdown only (Links uses `link-handoff`) | no collision |
| `var(--bg, #111)` literal | `.chord-strip span.now` | removed |

Library and Requests classes that appear in no other view are proved not to match anything on other
pages by `web/e2e/mp-0278-css-ownership.e2e.ts` (MP-0278-05).

## Breakpoints (MP-0278-06)

One shell breakpoint (760 px, with 761 px for the rail above it) owned by `tokens.css` and
`shell.css`. Page-local breakpoints belong to the sheet of the feature that changes shape. A sheet
uses only the widths in this table; a new width needs a row and a reason. When two sheets answer the
same width for the same element, the later sheet (load order above) or the more specific selector
wins, and the row says which.

| Query | File | Owns |
|---|---|---|
| `max-width: 1040px` | `styles/listening.css` | vibe cards go to two columns; Listen side column stops sticking |
| `max-width: 1040px` | `styles/polish.css` | vibe skeleton follows the two-column vibe cards |
| `max-width: 1024px` | `styles/operations.css` | Library columns fold into name/facts/readiness with actions beside; column head hidden (wins over `style.css` `.song-row` by specificity) |
| `max-width: 1024px` | `styles/polish.css` | Library row skeleton folds with the loaded rows (P0033): facts drop under the name, actions stay beside; must stay the same number as `styles/operations.css` |
| `max-width: 1024px` | `style.css` | timeline rows put their actions on a line under the song, so the title keeps its width beside the rail (2026-11-12 tablet review) |
| `max-width: 1024px` | `styles/creation.css` | timeline grip column follows the stacked timeline row in `style.css` |
| `max-width: 850px` | `styles/polish.css` | Make a Mix paths stack |
| `min-width: 641px` | `styles/listening.css` | render queue names and move buttons use consistent columns once the list has room: above the canonical 640 phone width (moved from a stray 768 in the BF overhaul; the grid already fitted the narrower 768px-with-rail column, so the 641 to 767 band gains it rather than an upright tablet losing it) |
| `min-width: 761px` | `styles/listening.css` | Stage visualizer and lyrics fit shorter desktop windows without hiding controls |
| `min-width: 761px` | `styles/shell.css` | the side rail |
| `min-width: 761px` | `styles/cloud-shell.css` | the Cloud rail: its account foot, the collapse toggle and the collapsed rail (same number as `styles/shell.css`, scoped to `.shell[data-mode='cloud']`) |
| `min-width: 761px` | `styles/cloud-ui.css` | Cloud card grids go to two columns |
| `min-width: 761px` | `styles/feel-shell.css` | the feel system's rail: the sliding indicator carries the rail's marker, and the rail's width springs on collapse and expand (same number as `styles/shell.css`) |
| `min-width: 1101px` | `styles/cloud-ui.css` | Cloud card grids asked for three columns get them |
| `max-width: 1100px` | `styles/cloud-shell.css` | between the rail breakpoint and here the top bar's search button gives up its minimum width |
| `min-width: 769px` | `styles/boot.css` | the welcome page: benefits and steps sit three across |
| `min-width: 769px` | `styles/feel-entry.css` | the welcome steps' connecting line draws across instead of down once they sit three across (same number as `styles/boot.css`) |
| `max-width: 768px` | `styles/feel-entry.css` | the welcome page's docked Start bar appears on a phone or upright tablet once the hero's buttons scroll away |
| `max-width: 900px` | `styles/feel-entry.css` | the Cloud onboarding spine becomes short bars whose fill springs across as each step is reached |
| `max-width: 900px` | `styles/feel-account.css` | the account section list becomes a row of pills, which keeps its own pill for the current section instead of the sliding block |
| `min-width: 901px` | `styles/boot.css` | the welcome page: the words and the blend drawing sit side by side |
| `max-width: 760px` | `styles/tokens.css` | shell geometry: no rail offset, bottom bar and smaller header |
| `max-width: 760px` | `styles/cloud-shell.css` | the Cloud top bar, tab bar and mini player on a phone (same number as `styles/shell.css`; scoped to the Cloud shell, so it wins there by specificity) |
| `max-width: 760px` | `styles/cloud-ui.css` | Cloud page headers stack and their actions take the full width |
| `max-width: 760px` | `styles/shell.css` | bottom bar, More drawer, context actions, overlays become sheets, keyboard yield |
| `max-width: 760px` | `styles/creation.css` | editor actions grid, scope status |
| `max-width: 760px` | `styles/listening.css` | Listen stacks transport before display options |
| `max-width: 760px` | `styles/lucy.css` | Lucy messages full width |
| `max-width: 760px` | `styles/lucy-surfaces.css` | the Lucy sheet on a phone: a definite height so its chat box is what scrolls and the composer stays on screen, with tighter gaps (same number as `styles/shell.css`) |
| `max-width: 760px` | `styles/polish.css` | page top, card and panel padding on phones |
| `max-width: 760px` | `styles/feel-shell.css` | the phone's Cloud tab bar marks the current tab with a short line along its top (same number as `styles/shell.css`) |
| `max-width: 760px` | `styles/feel-local.css` | the local app's Listen header keeps a smaller cover beside the song on a phone, with the feel on (same number as `styles/shell.css`) |
| `max-width: 640px` | `styles/lucy-surfaces.css` | the Lucy entry in the header tightens and its running note shortens on a phone |
| `max-width: 620px` | `style.css` | timeline rows and the legacy `.song-row` stack (Library's own rule in operations.css wins) |
| `max-width: 620px` | `styles/creation.css` | timeline grip column, Story rows |
| `max-width: 620px` | `styles/listening.css` | vibe cards one column |
| `max-width: 620px` | `styles/match-deck.css` | the Match Deck card stacks its two songs with the shared bars between them, and its answer bar puts the question above Yes, Skip and No |
| `max-width: 620px` | `styles/operations.css` | Library rows stack actions under readiness |
| `max-width: 620px` | `styles/polish.css` | vibe skeleton one column |
| `min-width: 621px` | `styles/polish.css` | vibe skeleton in the two-column band (621 to 1040px): a placeholder card under 300px wide stands as tall as a real card that narrow, whose words wrap more, read from the placeholder's own width because the side bar changes it (P0032); pairs with the 620px rule above |
| `min-width: 1041px` | `styles/polish.css` | vibe skeleton in the three-column band: the same narrow-card height, and two-line Play and Shape first under 250px, read from the placeholder's own width (P0032); pairs with the 1040px rule above |
| `max-width: 560px` | `style.css` | Listen handoff countdown stacks |
| `max-width: 560px` | `styles/polish.css` | skeleton rows stack their name and details at phone widths |
| `max-width: 560px` | `styles/shell.css` | job list one column, phone seam indent |
| `max-width: 560px` | `styles/feel-local.css` | a Workspace job's meter moves under the job with the one-column job list (same number as `styles/shell.css`) |
| `max-width: 560px` | `styles/feel-listen.css` | Cloud Make a Mix quick steps: the connecting line follows the stacked step on a phone |
| `max-width: 560px` | `styles/listening.css` | Listen hero's visualizer and favourite tools tuck closer to the card corner on a phone |
| `max-width: 480px` | `styles/boot.css` | runtime, welcome and onboarding actions stack full width on a phone |
| `max-width: 480px` | `styles/lucy.css` | a compact Lucy song list puts the actions under the title on a small phone |
| `max-width: 520px` | `style.css` | steering, destination and energy-arc stops one column; request rows |
| `max-width: 520px` | `styles/foundation.css` | setup steps: a finished step shows only its tick, so the steps take one line (MP-0282-07) |
| `max-width: 520px` | `styles/listening.css` | energy-arc stop labels |
| `max-width: 520px` | `styles/shell.css` | page tabs stay on one row that scrolls sideways on a phone |
| `max-width: 420px` | `styles/listening.css` | Listen view inner padding |
| `max-width: 420px` | `styles/lucy.css` | Lucy song actions wrap |
| `max-width: 420px` | `styles/polish.css` | Make a Mix path padding |
| `max-width: 420px` | `styles/shell.css` | mini-player Request button tightens |
| `max-width: 360px` | `styles/shell.css` | context-bar breadcrumb text shrinks at 320px so single-word page names remain intact (SF-0207-05) |
| `max-height: 760px` | `styles/listening.css` | short Stage windows: visualiser and countdown give up height so the current lyric stays above the fold (MP-0285-01) |
| `max-height: 450px` | `styles/cloud-shell.css` | very short windows: the Cloud rail's list fades above its account foot |
| `max-height: 450px` | `styles/shell.css` | very short windows: context bar enters normal flow and phone navigation stops covering content |
| `max-height: 520px` | `styles/shell.css` | short landscape: dialogs scroll inside, title and actions stay |
| `max-height: 500px` | `styles/lucy.css` | a phone on its side: Lucy's heading gives its room to the conversation |
| `max-height: 420px` | `styles/typography.css` | 400% zoom: the editor scope bar stops sticking |

The Studio never changes structure by width; it scrolls with sticky lane labels, so Library rules
cannot affect it. `views/Mix.tsx` switches the inspector to a sheet with `matchMedia`. See
[route-state-register.md](route-state-register.md#breakpoints).

## Spacing exceptions

Values outside the `--space-*` scale that remain on purpose: 1-3 px hairline gaps in bar charts
(energy overview, seam bars), 6 px pills, and the 24 px add-gap targets in the timeline (WCAG 2.5.8
minimum, with spacing). Everything else uses tokens, enforced by `web/src/styles/spacing-tokens.test.ts`.

## Scope collisions

Audit for Selecta 2.0 T0023 and T0026, re-run 2026-11-11. `web/src/styles/scope-collisions.test.ts` keeps it true:

- **`.handoff`.** The Listen hand-off card (`.handoff`, `.handoff-next`, `.handoff-progress`, `.handoff-pair`, `.handoff-phrase` and friends) is rendered only by `views/Now.tsx`. Its rules live in `style.css` (base card), `styles/listening.css` (Listen and stage placement, all scoped by `.now` or `.stage`) and `styles/music-objects.css` (the shared pair and phrase text). Discovery's `.link-handoff` is a different class, and Export's "handoff" is only words in a sentence.
- **Page sheets.** No bare class is styled by two of `listening.css`, `creation.css`, `operations.css` and `lucy.css`, apart from two shared on purpose: `.page`, always compounded with the page's own class (`.page.mix`, `.page.lucy`), and `.draft-list`, My Mixes' list, where `creation.css` adds only the `.long` modifier for long lists.
- **Elements.** No page sheet restyles a bare element (`button`, `input`, `p`, `section` and so on) for the whole app; element defaults belong to `style.css`.
- **What remains global on purpose.** `style.css` still holds element defaults and legacy layouts, and the shared parts in `shell.css` and `foundation.css` are global by design. The app keeps plain stylesheets scoped by page class rather than CSS modules.

## Consolidation plan (SF-0236-04)

Measured 2026-11-11 on `feat/finish-checklists`. A selector written the same way in more than one sheet
is a place where one sheet overrides another by load order. Some are layers by design (`depth.css` and
`typography.css` own their role across every page, and `tokens.css` owns motion). The rest are the
brittle part: a later sheet patching an earlier rule instead of the rule being right where it lives.
`web/src/styles/sfCascadeRatchet.test.ts` recounts them from the real sheets and fails if the total
rises above the ceiling below, so consolidation can only move one way. Lower the ceiling when a step lands.

| Measure | Baseline 2026-11-11 | Ceiling |
| --- | --- | --- |
| Selectors styled in more than one sheet | 163 | 165 |
| `!important` declarations outside motion, `hidden` and forced colours | 3 | 3 |

Recounted 2026-11-25 (ADR-0477): a selector list is now split only at its top-level commas, so
`:is(button, a.button)` is one selector and not two fragments that falsely match other sheets. The old
count of 170 (180 just before the feel sheets) fell to 163 on the same sheets, and the twelve feel sheets
add no real restatement; the ceiling moved down with it. `!important` rules inside
`@media (forced-colors: active)` count as forced colours.

Sheets taking part in those overlaps at the first baseline: `style.css` 95, `polish.css` 85, `shell.css` 68,
`listening.css` 30, `creation.css` 23, `typography.css` 14, `depth.css` 12, `operations.css` 11, the rest under 7.

Steps, each small enough to land on its own with the visual and cascade tests green:

1. **`polish.css` over `style.css`.** Where `polish.css` restates an element default or a legacy layout
   rule (`button`, `input`, `.hint`, `.panel`, `.card`, `.studio-cell` and the rest), fold the finished value
   into the owning rule and delete the patch. Biggest single source of overlap.
2. **Legacy page layouts out of `style.css`.** When a page is next touched, move its rules (`.timeline`,
   `.song`, `.seam`, `.studio`, `.lyrics`, `.request-*`, `.discovery`) into that page's sheet, scoped by the
   page class, and delete the `style.css` copy, so the page sheet stops overriding it.
3. **Shell parts in one place.** `.overlay-*`, `.toast*`, `.tabs`, `.mini-song` and `.nav a` are restated
   in `polish.css`; their final values move into `shell.css`.
4. **Brittle `!important`.** The two inspector margins in `creation.css` go once the heading rhythm rule
   they beat is scoped away from the inspector; `.nav-more-desktop` goes once the phone tab bar owns the
   More entry through its own selector. Motion, `hidden` and forced-colour exceptions stay (listed above).
5. **Values through tokens.** Any value a step moves keeps using `tokens.css` (`spacing-token-map.md`),
   and no step changes how a page looks: `web/e2e/paired-theme.e2e.ts` and `web/e2e/visual.e2e.ts`
   candidates are compared before and after.

## Review rules for CSS changes (MP-0278-08)

Every pull request that changes a stylesheet fills in the "CSS changes" section of
`.github/pull_request_template.md`:

1. **Owning selector:** the file and selector that owns the rule, from the tables above. A rule that
   belongs to no listed owner adds a row here first.
2. **Numeric delta:** the measured before and after values (px, ratio or count), at the widths and
   themes that change.
3. **Visual evidence:** the geometry test, screenshot or measurement file that shows it, named by path.

A new breakpoint, a new stylesheet or a new overlap on one of the seven tokens above also updates this
page, which `css-ownership.test.ts` enforces.
