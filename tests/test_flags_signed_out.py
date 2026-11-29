"""The landing page's features are decided before anyone signs in, by the build alone."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from selecta import flags
from selecta.flags import signed_out

ROOT = Path(__file__).parent.parent
PUBLIC_READS = {"billing.live_prices": ("GET /api/billing/prices",)}


@pytest.fixture(autouse=True)
def _build_flags():
    yield
    flags.use(None)


def test_every_signed_out_flag_is_a_cloud_release_flag_that_can_be_turned_off():
    registry = flags.registry()
    assert len(set(signed_out.SIGNED_OUT)) == len(signed_out.SIGNED_OUT)
    for flag_id in signed_out.SIGNED_OUT:
        flag = registry[flag_id]
        assert flag.modes == ("cloud",), flag_id
        assert flag.core is None, flag_id
        assert flag.kind == "release", flag_id
        # the parts of the page ask the service for nothing, so no route may hide behind one;
        # the one exception is the price list, a read that is open to everyone and holds no
        # account data (tests/test_cloud_live_prices.py)
        assert flag.routes == PUBLIC_READS.get(flag_id, ()), flag_id
        assert "flags/signed_out.py" in flag.about, flag_id


def test_the_answers_follow_the_build_and_name_nothing_else():
    flags.use("")
    assert signed_out.answers() == dict.fromkeys(signed_out.SIGNED_OUT, True)
    flags.use("-cloud.try_blend -cloud.welcome_prices")
    said = signed_out.answers()
    assert said["cloud.try_blend"] is False
    assert said["cloud.welcome_prices"] is False
    assert said["cloud.welcome_jobs"] is True
    assert set(said) == set(signed_out.SIGNED_OUT)
    flags.use("minimal")
    assert signed_out.answers() == dict.fromkeys(signed_out.SIGNED_OUT, False)


def test_the_landing_page_reads_the_same_flags_the_service_says():
    """`web/src/cloud/welcome/landingFlags.ts` lists them by hand; the two must not drift."""
    source = (ROOT / "web/src/cloud/welcome/landingFlags.ts").read_text("utf-8")
    listed = re.search(r"LANDING_FLAGS = \[(.*?)\]", source, re.S)
    assert listed, "landingFlags.ts no longer lists LANDING_FLAGS"
    assert tuple(re.findall(r"'([a-z_.]+)'", listed.group(1))) == signed_out.SIGNED_OUT


def test_no_promise_on_the_landing_page_outruns_the_flag_that_describes_it():
    """The promises flag names exactly the three the planner check found guaranteed."""
    shell = json.loads((ROOT / "src/selecta/flags/cloud_shell.json").read_text("utf-8"))
    about = shell["flags"]["cloud.welcome_promises"]["about"]
    for kept in ("same song twice", "Never play", "pitch"):
        assert kept in about
    for dropped in ("vocals", "first verse", "clashing", "ending", "30 seconds"):
        assert dropped not in about
