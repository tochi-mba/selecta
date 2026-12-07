"""Helpers that test_business_zone_sessions.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import pytest

from selecta.persistence import transaction
from selecta.playback import devices
from selecta.playback.schema import devices as device_table
from selecta.playback.zones import StaticZones, ZoneInfo
from support.cloud_playback_fakes import USER, WORKSPACE, follow_clock

BAR, TERRACE, ELSEWHERE = "zone-bar", "zone-terrace", "zone-elsewhere"


@pytest.fixture(name="engine")
def fixture_engine(cloud_engine, clock, monkeypatch):
    follow_clock(monkeypatch, clock)
    return cloud_engine


def _kiosk(engine, clock, device_id: str, zone_id: str) -> str:
    with transaction(engine, WORKSPACE) as conn:
        conn.execute(device_table.insert().values(
            id=device_id, workspace_id=WORKSPACE, user_id=None, principal="kiosk",
            zone_id=zone_id, name=f"Player {device_id}", kind="desktop", capabilities={},
            created_at=clock.now, last_seen_at=clock.now))
    return device_id


@pytest.fixture(name="zones")
def fixture_zones(engine, clock):
    found = StaticZones(caps={BAR: 60})
    found.add(ZoneInfo(BAR, WORKSPACE, "venue-camden", "Bar", venue_name="Camden",
                       home_device_id="kiosk-home", standby_device_id="kiosk-standby"))
    found.add(ZoneInfo(TERRACE, WORKSPACE, "venue-camden", "Terrace", venue_name="Camden"))
    found.add(ZoneInfo(ELSEWHERE, WORKSPACE, "venue-soho", "Lounge", venue_name="Soho"))
    _kiosk(engine, clock, "kiosk-home", BAR)
    _kiosk(engine, clock, "kiosk-standby", BAR)
    return found


@pytest.fixture(name="phone")
def fixture_phone(engine):
    return devices.register(engine, WORKSPACE, USER, name="Phone", kind="phone").device


@pytest.fixture(name="tablet")
def fixture_tablet(engine):
    return devices.register(engine, WORKSPACE, USER, name="Tablet", kind="tablet").device
