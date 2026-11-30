"""The Cloud API must not load the analysis libraries when it starts.

The API only reads songs; workers analyse them. On 2026-11-30 the staging API (512 MB) loaded
torch and librosa through `analysis.song`, sat at 354 MB before its first request, and ran out
of memory whenever several uploads were checked at once. Members saw "You're offline".
"""

from __future__ import annotations

import os
import subprocess
import sys

HEAVY = ("torch", "librosa", "numba", "sklearn", "demucs", "scipy")


def test_starting_the_cloud_api_loads_no_analysis_library():
    code = (
        "import sys, selecta.api_cloud\n"
        f"print(','.join(sorted(name for name in {HEAVY!r} if name in sys.modules)))\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=180,
        env={**os.environ, "SELECTA_MODE": "cloud"}, check=False,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    assert done.stdout.strip() == ""


READING = (
    "selecta.engine_store.songs", "selecta.cloud_brain.planning", "selecta.cloud_brain.idea_songs",
    "selecta.cloud_brain.planning_routes", "selecta.storage.api", "selecta.storage.uploads",
)
"""What the API imports on a request rather than at start: reading songs, planning, uploads."""


def test_the_modules_a_request_loads_bring_no_analysis_library_either():
    """The start was light, but the first planning request imported `engine_store.songs`, which
    imported the analysis pipeline for one small reader, and the process went from 128 MB to
    359 MB. Uploads then ran it out of memory all the same."""
    code = (
        "import sys, importlib, selecta.api_cloud\n"
        f"[importlib.import_module(name) for name in {READING!r}]\n"
        f"print(','.join(sorted(name for name in {HEAVY!r} if name in sys.modules)))\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=180,
        env={**os.environ, "SELECTA_MODE": "cloud"}, check=False,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    assert done.stdout.strip() == ""


CHILD_HEAVY = ("sqlalchemy", "pydantic", "fastapi", "httpx", "selecta.persistence")


def test_the_upload_check_child_reads_tags_without_the_database_layer():
    """Every upload is checked in a fresh child (`storage.sandbox`), and up to three run beside
    the API. Reading the ISRC tag imported `business.isrc`, which brought SQLAlchemy and the
    business tables: 26 MB more in each child (21 MB to 47 MB) and 1.7 s of a check that
    otherwise takes under a second (measured on Windows, 2026-11-30)."""
    code = (
        "import sys, selecta.storage.audio_check as check\n"
        "check._isrc_tag('none.flac'); check._explicit_tag('none.flac')\n"
        "check._song_tags('none.flac', 'flac')\n"
        f"print(','.join(sorted(name for name in {CHILD_HEAVY!r} if name in sys.modules)))\n"
    )
    done = subprocess.run(
        [sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=180,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    assert done.stdout.strip() == ""
