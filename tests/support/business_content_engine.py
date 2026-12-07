"""Helpers that test_business_content_engine.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from selecta.business.content.engine import (
    RELAX_ORDER,
    BlockEntry,
    Override,
    RuleRow,
    SongFacts,
    allowed,
    compile_snapshot,
)
from selecta.business.content.pool import (
    effective_pool,
    kiosk_snapshot_merge,
    validate_blocks,
)
from selecta.business.content.volume import QuietWindow, VolumeRules, cap_at, clamp, step

ORG, VENUE, ZONE = "org", "venue", "zone"


NOW = datetime(2026, 11, 16, 14, 0, tzinfo=UTC)  # a Monday


def song(song_id="s1", **values) -> SongFacts:
    base = dict(song_id=song_id, title=f"Title {song_id}", artist="Artist", bpm=120.0,
                energy=0.5, explicit="clean", crate_ids=frozenset({"c1"}))
    base.update(values)
    return SongFacts(**base)


def snap(rules=(), entries=(), overrides=(), version=1, **extra):
    return compile_snapshot(version=version, zone_id=ZONE, venue_id=VENUE, organisation_id=ORG,
                            rules=rules, entries=entries, overrides=overrides, zone_name="Bar",
                            **extra)


def entry(kind, value, level="organisation", level_id=ORG, created=0.0, ends=None):
    return BlockEntry(id=f"b-{kind}-{value}", kind=kind, value=value, label=value, level=level,
                      level_id=level_id, created_at=created, ends_at=ends)


def override(kind="artist", value="Artist", created=10.0, ends=None):
    start = NOW.timestamp() - 60
    return Override(id="o1", zone_id=ZONE, kind=kind, value=value, created_at=created,
                    starts_at=start, ends_at=ends or start + 3600, reason="private event")


# ---- checks the named ADR-0454 tests share with test_business_content_engine.py

def check_an_override_never_lifts_clean_only():
    rules = [RuleRow("zone", ZONE, filter_mode="clean_only")]
    decision = allowed(song(explicit="explicit"), snap(rules, overrides=[override()]), NOW)
    assert decision.rule == "explicit"


def check_relaxing_never_admits_explicit_blocked_or_out_of_crate_songs():
    songs = [song("x", explicit="explicit"), song("y", crate_ids=frozenset({"c9"})),
             song("z")]
    rules = snap([RuleRow("zone", ZONE, crate_ids=frozenset({"c1"}))], [entry("song", "z")])
    result = effective_pool(songs, rules, NOW, minimum=5)
    assert result.songs == ()
    assert set(result.relaxed) == set(RELAX_ORDER)


def check_a_save_that_empties_a_block_is_refused_and_a_short_one_warns():
    library = [song(f"s{i}") for i in range(10)]
    empty = snap([RuleRow("zone", ZONE, crate_ids=frozenset({"none"}))])
    assert validate_blocks(empty, library, [(None, "all day")], NOW).refusals == (
        "Bar all day would have no songs allowed",)
    short = validate_blocks(snap(), library, [(None, "all day")], NOW)
    assert short.ok and "under 2 hours" in short.warnings[0]
    long = validate_blocks(snap(), [song(f"s{i}") for i in range(60)], [(None, "all day")], NOW)
    assert long.ok and not long.warnings


def check_offline_kiosks_tighten_at_once_and_loosen_only_after_reconnect():
    loose = snap(version=1)
    tight = snap(entries=[entry("song", "s1")], version=2)
    held = kiosk_snapshot_merge(loose, tight, online=False)
    assert not allowed(song(), held, NOW).allowed
    loosened = kiosk_snapshot_merge(tight, snap(version=3), online=False)
    assert not allowed(song(), loosened, NOW).allowed  # the older, stricter one still holds
    assert allowed(song(), kiosk_snapshot_merge(tight, snap(version=3), online=True), NOW).allowed


def check_staff_volume_is_held_to_the_cap_and_quiet_hours_ramp_down_over_thirty_seconds():
    london = ZoneInfo("Europe/London")
    rules = VolumeRules(cap=0.8, quiet=(QuietWindow("23:00", "07:00", 0.3),),
                        time_zone="Europe/London")
    day = datetime(2026, 11, 16, 20, 0, tzinfo=london)
    assert clamp(1.0, rules, day) == 0.8
    start = datetime(2026, 11, 16, 23, 0, tzinfo=london)
    assert 0.3 < cap_at(rules, start + timedelta(seconds=15)) < 0.8
    assert cap_at(rules, start + timedelta(seconds=30)) == pytest.approx(0.3)
    assert cap_at(rules, start + timedelta(hours=8, minutes=30)) == 0.8  # next morning
    assert step(0.6, rules, start + timedelta(hours=8)) == 0.6  # leaving never raises
