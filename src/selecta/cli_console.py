"""Console output that survives any file name."""

from __future__ import annotations

import sys


def printable_streams() -> None:
    """A Windows console in cp1252 can't show every file name; replace what it can't show
    rather than crash after the work is done (the scan summary did, with 2,499 songs stored)."""
    for stream in (sys.stdout, sys.stderr):
        if getattr(stream, "errors", None) == "strict" and hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
