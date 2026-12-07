---
id: T-20261129-50ea
title: The kiosk player's pairing address /pair was never built: give it a page that takes the code
area: devices
status: done
priority: high
who: claude
created: 2026-11-29
source: stale-truth audit 2026-11-29
commit: 7afb5a79
---

ADR-0453 says an unpaired kiosk player shows 'Pair this player at app.selectadj.app/pair' and a QR for the manager's phone. web/src/kiosk/copy.ts said 'Open /pair in your SelectaDJ app to pair this player' and web/src/kiosk/screens.ts drew a QR for /pair?code=XXXXXX, but no route answers /pair (web/src/cloud/cloudRoutes.ts, web/src/router.ts, the business routes), so the phone opened 'page not found'. The audit made the screen true for today: it says 'In SelectaDJ, open this venue, choose Players, then Pair a player' and the QR opens SelectaDJ itself. Good looks like: /pair?code= opens for a signed-in owner, admin or venue manager, asks which venue and zone when there is more than one, pairs with the code already filled in, and says plainly when the code has run out; then the kiosk screen goes back to naming /pair and the QR carries the code again (PAIR_PATH in web/src/kiosk/copy.ts).

2026-12-06: PairStart.tsx at /pair?code= behind business.pair_page (off by default like the other business flags; off, /pair opens SelectaDJ itself): one venue opens its Players with the code filled in, several are named to choose, none is said plainly. PairingCodeEntry takes the code and says when it ran out (no_such_pairing). Kiosk QR carries /pair?code=; its words name both ways. PairStart.test.tsx and kiosk tests pass.
