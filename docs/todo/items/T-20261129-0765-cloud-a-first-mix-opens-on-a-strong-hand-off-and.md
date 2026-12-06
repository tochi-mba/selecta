---
id: T-20261129-0765
title: Cloud: a first mix opens on a strong hand-off, and its first blend arrives within about a minute
area: shell
status: done
priority: normal
who: claude
created: 2026-11-29
source: T-20261126-aa2d build, PR #172
commit: 75c58aab
---

Built for the app on a computer (flag mixes.first_peak): a member's first mix opens on the song, from the planner's own opening shortlist, whose hand-off the planner rates highest (planner_core/first_listen.py), and the build answer carries each hand-off's score for the first-listen recap.

Two parts are left, both because they could not be done honestly yet:

1. Cloud. POST /api/planning/order refuses unknown fields (OrderRequest, extra=forbid), so the site cannot ask for a first build until the API accepts a first field; a site deployed ahead of the API would fail the member's first mix. Add first to OrderRequest and planning.order (call strong_opening when no start is chosen), then send it from accountOrder.orderBody when Make a Mix asks first=true. Note that a brand-new account's first browser mix is usually ordered before six songs are measured, so the planner often does not run for it at all.

2. Time to the first blend. Research 4.2 wants the first blend within about a minute of landing. Starting a first mix late in its opening song is only honest when that transition is already made (on a computer it is rendered after the build; in a browser the next song must be decoded first). Good looks like: once the first transition is ready, Listen offers Jump to your first blend for a member who has heard none, using the existing Jump to the transition control, and never jumps by itself.

2026-12-06: 1. Cloud: OrderRequest and planning.order take first; with no start chosen the account's order opens on strong_opening's song (same shortlist, ending left out). Make a Mix sends it via accountOrder.orderBody only when the account's flags name mixes.first_peak as on (flagListed), which only an API that accepts first does; the flag now runs in Cloud. 2. Listen: for someone who has heard no blend yet, Jump to the transition reads Jump to your first blend once that transition is ready (seamAt), in both modes, and jumps only when pressed. Tests: test_cloud_brain_routes.py::test_a_members_first_mix_opens_on_its_strongest_hand_off, accountOrder.test.ts, firstMix.test.tsx. A brand-new account whose songs are not measured yet is still ordered on the device, as the item noted.
