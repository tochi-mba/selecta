"""81bd: a console that can't show a file name's characters must not crash the CLI's output."""

from __future__ import annotations

import io
import sys

import pytest

from selecta import cli


def test_a_cp1252_console_prints_any_file_name(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = io.BytesIO()
    stream = io.TextIOWrapper(raw, encoding="cp1252", errors="strict", newline="")
    monkeypatch.setattr(sys, "stdout", stream)
    with pytest.raises(UnicodeEncodeError):
        stream.write("\u65e5\u672c \u2713")
    cli._printable_streams()
    stream.write("Beyonc\u00e9 \u65e5\u672c \u2713\n")
    stream.flush()
    assert raw.getvalue() == "Beyonc\u00e9 ?? ?\n".encode("cp1252")
