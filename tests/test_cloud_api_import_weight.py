"""The Cloud API must not load the analysis libraries when it starts.

The API only reads songs; workers analyse them. On 2026-11-30 the staging API (512 MB) loaded
torch and librosa through `analysis.song`, sat at 354 MB before its first request, and ran out
of memory whenever several uploads were checked at once. Members saw "You're offline".
"""

from __future__ import annotations

import os
import subprocess
import sys

HEAVY = ("torch", "librosa", "numba", "sklearn", "demucs")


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
