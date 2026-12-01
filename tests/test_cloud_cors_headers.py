"""The Cloud site and its API are on different origins, so the browser asks the API first (a CORS
preflight) before it sends any request that carries a header of the site's own. A header the API's
CORS rules leave out is refused there: the request never leaves the browser, and the page says
"SelectaDJ couldn't be reached" while the connection is fine.

That is how Add next on a room's request broke: the add goes in through `POST /api/mix/songs`
with `X-Mix-Order` (the mix as the page saw it, so a mix that changed meanwhile is not edited
blindly), and `X-Mix-Order` was not allowed.
"""

from __future__ import annotations

import re
from pathlib import Path

from cloud_world import signed_up

SITE = Path(__file__).resolve().parents[1] / "web" / "src"
# a header the site names in its code: `x-...`, and the two standard ones the API reads itself
HEADER = re.compile(r"""['"](x-[a-z0-9-]+|idempotency-key|last-event-id)['"]""", re.IGNORECASE)
# sent only to the Desktop app's own server, which serves the page itself (no preflight)
DESKTOP_ONLY = {"x-backup-token"}
ORIGIN = "https://app.test"


def preflight(client, path: str, method: str, headers: str):
    return client.options(
        path,
        headers={
            "Origin": ORIGIN,
            "Access-Control-Request-Method": method,
            "Access-Control-Request-Headers": headers,
        },
    )


def allowed(answer) -> set[str]:
    return {
        name.strip().lower()
        for name in answer.headers.get("access-control-allow-headers", "").split(",")
    }


def site_headers() -> set[str]:
    """Every header the site's own code names (its tests left out)."""
    found: set[str] = set()
    for path in [*SITE.rglob("*.ts"), *SITE.rglob("*.tsx")]:
        if ".test." in path.name:
            continue
        found |= {name.lower() for name in HEADER.findall(path.read_text(encoding="utf-8"))}
    return found - DESKTOP_ONLY


def test_add_next_on_a_room_request_reaches_the_mix(tmp_path, monkeypatch):
    """The exact preflight the browser made for Add next (POST /api/mix/songs) when it failed."""
    sent = "authorization,content-type,idempotency-key,x-mix-order,x-workspace-id"
    with signed_up(tmp_path, monkeypatch) as world:
        answer = preflight(world.client, "/api/mix/songs", "POST", sent)
        assert answer.status_code == 200, answer.text
        assert set(sent.split(",")) <= allowed(answer)


def test_every_header_the_site_sends_is_allowed_cross_origin(tmp_path, monkeypatch):
    """A header added to the site later must be added to the API's CORS rules with it."""
    wanted = site_headers()
    assert {"x-mix-order", "x-workspace-id", "idempotency-key"} <= wanted, wanted
    with signed_up(tmp_path, monkeypatch) as world:
        answer = preflight(world.client, "/api/mix/songs", "POST", ",".join(sorted(wanted)))
        assert answer.status_code == 200, answer.text
        assert sorted(wanted - allowed(answer)) == []
