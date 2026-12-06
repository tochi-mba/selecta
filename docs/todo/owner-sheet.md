# Owner sheet

What needs the owner, grouped by where the owner acts. Written by the to-do sweep (PR #236) on 2026-12-06 from `python scripts/todo.py list --who owner` and the `either` items the owner must act on, and refreshed after each round of the sweep. The items in `docs/todo/items/` are the source of truth; this page is a reading aid. Claude does the code, docs, tests and staging dashboard parts of each.
## Stripe

- T-20261124-2568 (either): run `selecta billing-portal-setup` with the Stripe key (test, then live), then set SELECTA_STRIPE_PORTAL_CONFIGURATION on the API to the id it prints. The key is yours to type.
- T-20261124-8c73: open Stripe tax settings (or the four plan prices) and check tax is included in the price. If it is not, VAT lands on top of 6.99 and 12.99 at checkout.
- T-20261124-9a78: in Stripe, turn off Stripe's own failed-payment and cancelled-subscription emails, so customers get one email per event, not two.
- T-20261126-f825: renewal reminders are already on in live mode. Left: do the same in test mode, and choose whether to offer pausing from Stripe's customer portal.
- T-20261130-1036: create the Plus (7.99 a month, 69 a year) and Pro (14.99, 129) prices, tax inclusive, add them to SELECTA_STRIPE_PRICES with "version": 3, then switch billing.plans_v3 on.
- T-20261130-9e59: create the storage add-on prices (100 GB 4.99 / 49, 250 GB 9.99 / 99, 500 GB 17.99 / 179) and the Party Night Pass (4.99 one-off), set SELECTA_STRIPE_OFFER_PRICES, then switch billing.storage_addons and billing.party_pass on.
- T-20261130-fff2: create the Lucy Boost (3.99) and Marathon (9.99) one-off prices and set SELECTA_STRIPE_PACK_PRICES and SELECTA_PACK_CONSENT_VERSION.
- T-20261129-4db8: in Stripe, Developers, Webhooks, subscribe the SelectaDJ endpoint to price.created, price.updated and price.deleted.
- T-20261124-315d (either): the Stripe parts of the branded-surfaces checklist (custom domain is optional and paid; the terms box waits for the legal pages).

## WorkOS

- T-20261125-2534: in the WorkOS dashboard, Branding: set the SelectaDJ mark, warm black background and lime button on the hosted sign-in page.
- T-20261124-4442: on production, run the first-Owner bootstrap and make a WorkOS staff organization that requires two-factor.
- T-20261124-315d (either): the WorkOS custom domain costs 99 dollars a month in production; say if you want it.

## Render, Modal, Cloudflare, R2 and GitHub

- T-20261124-3f0b: run the staging backup restore drill by docs/operations/backup-and-restore.md and record the recovery time. Needs backups to exist first (next line).
- T-20261129-8279: staging has never had a backup. In the separate backup Cloudflare account make write-only keys for the dump and originals-backup buckets, then create the two staging cron jobs from infra/backup/render-cron.yaml in Render, and check SELECTA_BACKUP_S3_ENDPOINT on selecta-maintain-staging.
- T-20261204-c7a2: no production R2 buckets exist while production runs and bills about 275 dollars a month. Either make the five buckets (EU, with app-origin CORS) or suspend production until launch.
- T-20261204-c14a: replace the two R2 User API tokens with Account API tokens limited to the buckets they need.
- T-20261124-18b2: add Cloudflare rate rules and make the API accept only Cloudflare.
- T-20261126-483a: choose the operator alert address and set SELECTA_ALERT_EMAIL (plus the SELECTA_EMAIL_* settings) on the staging and production maintenance services.
- T-20261130-dac9 (either): set SELECTA_MEMORY_LIMIT_MB on the production API (512 on Starter). Claude can do staging.
- T-20261129-bb39 (either): production Modal settings (SELECTA_MODAL_TOKEN_ID, SELECTA_MODAL_TOKEN_SECRET, SELECTA_MODAL_APP on selecta-maintain-production) before launch.
- T-20261201-51a1: publish the browser stem model release: from the main checkout run the one `gh release create model-spleeter-4stems-16k-1 ...` command in the item.
- T-20261126-3c47: read the derived-files collector's dry run on staging; if it looks right, set SELECTA_FLAGS=+cloud.derived_gc on the maintenance service.
- T-20261124-4f81: optional keys for the console integrations: Anthropic Admin, Render API, Cloudflare token, email provider, GitHub.
- T-20261124-7d84 (either): after a quiet week of reports, say go and Claude moves the Content-Security-Policy to enforced.
- T-20261124-57d2 (either, later): set up Render OIDC for Anthropic instead of a long-lived key (read Render's docs first).

## Legal and lawyer

- T-20261124-608c: the open launch checklist: Sentry and Grafana, email provider, status page, backups, DMCA agent, alerts, licences, lawyer, GDPR.
- T-20261124-a18c: make support@selectadj.app a real mailbox someone reads.
- T-20261124-c389: publish Terms, Privacy, refund policy and cookie wording at real addresses (checkout links to terms nobody can read).
- T-20261129-d57e: publish the business terms at /legal/business/terms (the console's Read the terms opens page not found).
- T-20261130-5ccd: approve the VAT and point-of-sale wording for v3, add-ons, the pass and packs.
- T-20261125-7306: ask the lawyer about takedowns (see Decisions).
- T-20261125-f0d1: ask the lawyer to cover the five room social features in the open Rooms reviews.
- T-20261129-7a91: ask the lawyer whether a keyed email hash may be kept after erasure (see Decisions).
- T-20261125-2d6b: sign up with MetaBrainz at the right tier and tell Claude which, so the licence register records it.
- T-20261129-ef04 (either): two privacy-text retention periods (Lucy 24 months, originals 12 months after lapse) have no job. Decide to build the jobs or change the text; Claude builds either.
- T-20261126-2cbe: LRCLIB's written answer and legal advice on lyric timing and display, before lyrics come to Cloud.

## Decisions (yes or no; Recommended is Claude's suggestion from the item text)

- T-20261126-9223 daily caps: keep Free 20 min, Standard 60 min, Premium 3 h of transitions a day? Recommended: yes, keep them; the worst case is 0.08, 0.24 and 0.72 dollars a day, and doing nothing keeps them.
- T-20261124-a169 does deleting a paid account owe a prorated refund? Recommended: no automatic refund; follow the refund policy once it is published, and say so on the delete screen, since nothing promises one.
- T-20261130-4e41 Lucy allowance v2 sizes (Plus 12.5x, Pro 24x the base week): confirm? Recommended: yes, about 40 percent of the v3 price after VAT and fees, but only when you approve the paid evaluation budget it needs.
- T-20261125-4771 Lucy's real session and weekly sizes: Recommended: wait; it is blocked until four weeks of shadow measurement exist.
- T-20261130-b2d3 does a storage add-on raise Cloud exports past 3 a month? Recommended: no, keep 3 for everyone; add-ons buy storage only (no code change).
- T-20261129-3453 should the landing page and sign-up mention Cloud storage? Recommended: no while it is a staff grant; the three sentences stay true.
- T-20261129-c0b6 keep the first Play asking for the strongest hand-off while Shape first does not? Recommended: yes, keep it and amend ADR-0097's S4-0097-02 wording.
- T-20261125-9d62 lyrics for hosted processing: Recommended: no for now; keep lyrics off until LRCLIB answers and a lawyer clears it; the seven lyric idea cards stay hidden.
- T-20261125-f8dd may a file hash be matched across accounts for anything but sharing measurements? Recommended: no; add one plain sentence to the privacy notice saying the hash is stored.
- T-20261126-07b5 refresh drum patterns on songs analysed before they existed? Recommended: yes, in the maintenance spare-time budget; until then those songs have no rhythm opinion.
- T-20261129-efe8 one name for adding music with no device music? Recommended: "Upload music" everywhere, with the Library's empty heading "Upload your first songs".
- T-20261126-3e7f when to apply selecta calibrate's suggestions (planner.calibrated_gates)? Recommended: not yet; keep it off until you have heard a reel with them on.
- T-20261129-bc31 order a fresh paid evaluation of Cloud Lucy's plans? Recommended: no; plans stay on, and the staff console flag is the way back if a problem shows.
- T-20261125-1b96 venue TV: (1) covers off by default for business with a venue setting, (2) slow QR drift and dim idle, (3) safe margin around the QR? Recommended: yes to all three.
- T-20261125-6260 recap name for daytime rooms? Recommended: "The party in numbers".
- T-20261129-7a91 keep a keyed email hash after erasure to stop a second free room? Recommended: no; leave rooms.first_free_memory off unless the lawyer clears it.
- T-20261129-fc5c an open room whose host drops to Free: keep its Rooms features? Recommended: yes, let it stay as it is until the room ends.
- T-20261125-4891 may a room's pick join from a hidden tab that is making the sound? Recommended: yes, only for the tab that is the speaker.
- T-20261124-2ab8 stop the WorkOS staff organization auto-adding anyone with an @selectadj.app email? Recommended: yes, invite staff by hand.
- T-20261129-971d plan card sentence after "50 GB of Cloud storage."? Recommended: "More room in your cloud library."
- T-20261125-7306 takedowns: erase derived copies at once and tombstone exports that name the song? Recommended: yes (the item's own advice), confirmed with the lawyer.
- T-20261125-3907 may the paid product serve Cover Art Archive images? library.art_lookup is already on since 2026-12-01 and its text says you cleared the terms. Recommended: yes, confirm so Claude records it.
- T-20261130-280d drop staging maintenance to one instance? Recommended: yes, saves about 7 dollars a month and staging sleeps nights anyway.
- T-20261129-6b29 add an optional "SelectaDJ may email me about my answers" tick to the survey? Recommended: yes, off by default, with one privacy clause; it is the only way to invite by name.
- T-20261125-0eb4 / T-20261125-cf1e (either): Lucy English-only patterns and the "never cut off" words; no owner step, Claude can fix the words.

## Phone session (real iPhone and Android)

- T-20261130-83ed: start a mix on the phone, lock it, and check music keeps playing across two transitions, lock-screen controls and artwork work, laptop remote reaches it, no false "offline".
- T-20261125-0cce (either): play a 12-song hosted mix on an iPhone (Safari) and an Android phone (Chrome); joins clean, page responsive.
- T-20261130-fb1f (either): laptop plus phone on staging: move music to the phone and back, carry on from another tab and a closed tab.
- T-20261130-9992 (either): upload reload checks on Chrome or Edge, Safari, Firefox and phones.
- T-20261124-3f3a: try the new mix editor on a real phone (haptics, iOS toolbar, keyboard, Back gesture).
- T-20261124-ed55: open Lucy on your phone and type; the keyboard must not cover the message box.
- T-20261125-5ffa: feel system checks: touch laptop, Bluetooth headphones, fast music, right-to-left.
- T-20261126-fae3 (either): a sound card that opens at a rate other than 44.1 kHz (some Bluetooth outputs).

## Listening

- T-20261126-4031: listen to a few mixes and set the made-ahead clip's three safety thresholds; count how often each refuses.
- T-20261125-9aab: the final listening session on a copy of the library with seams cleared, one flag changed per reel.
- T-20261126-acdf: listen to loop room and tempo bridge (both flags are already on, so this checks what ships).
- T-20261125-5ea2: listen to a hosted mix and its export on staging, computer and phone.

## Real world

- T-20261125-b2a0: one real party: a host, at least four phones on one Wi-Fi, once with a TV at /display and once without.
- T-20261125-90cf (later): pilot the venue room features in a real venue with a kiosk.
- T-20261125-a068: put songs in a OneDrive "free up space" folder, run Desktop with core.engine_store on, and check they stay cloud-only.
- T-20261124-782e: fingerprint reuse on staging: two accounts pick the same folder in turn (log on with localStorage selecta.debug.fingerprint = 1), as the item says.
- T-20261129-e68a: read the must-have survey tally and hold willingness-to-pay talks with beta members; decide when the survey starts (account.must_have_survey is on).
- T-20261130-34ea (either): confirm a Service health alert actually reaches your inbox.
- T-20261124-31e4 (either): a look at Lucy on staging with the 2,919-song library (Claude can do it if signed in).
