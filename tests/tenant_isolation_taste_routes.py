"""The member's taste (`learning.*`, src/selecta/taste/routes.py) and room presets
(`rooms.presets`) for the tenant isolation matrix (tests/test_cloud_tenant_isolation.py), kept apart
so that file stays under the length limit.

Each reads or writes only the caller's own workspace, named first through the principal, so naming
another workspace is refused before anything happens. `tests/test_taste_routes.py` and
`tests/test_room_vibe_and_presets.py` prove a second account can't read, write or forget the
first one's favourites, listening, house rules or presets.
"""

from __future__ import annotations

TASTE_SCOPED: dict[tuple[str, str], dict | None] = {
    ("GET", "/api/taste/summary"): None,
    ("PUT", "/api/taste/favourites/{song_id}"): None,
    ("DELETE", "/api/taste/favourites/{song_id}"): None,
    ("POST", "/api/taste/listening-events"): {
        "events": [{"song_id": 1, "event": "skip", "heard_seconds": 4.0}],
    },
    ("GET", "/api/taste/settings"): None,
    ("PUT", "/api/taste/settings"): {"learn_from_listening": False},
    # What Lucy remembers (learning.lucy_memory) is on by default; `world` turns it on for this matrix either way
    ("GET", "/api/taste/memory"): None,
    ("POST", "/api/taste/memory"): {"value": "No explicit songs before 9pm"},
    ("DELETE", "/api/taste/memory/{memory_id}"): None,
    ("GET", "/api/room-presets"): None,
    ("POST", "/api/room-presets"): {"name": "Tenant", "settings": {}},
    ("DELETE", "/api/room-presets/{preset_id}"): None,
}
