"""The house rule, checked once: no em dash in anything the server writes.

Every sentence a person or the model reads is built from strings in src/selecta, so one look at
the source stands in for the per-test checks each copy module used to carry. web/src and docs/ are
read by web/src/overhaulBans.test.ts.
"""

from __future__ import annotations

from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "selecta"
DASH = chr(0x2014)
ESCAPES = ("\\u2014", "chr(0x2014)", "chr(8212)")
# Reads titles people typed, which may hold an em dash; it never writes one.
PARSES_INPUT = {"local_media/versions.py", "storage/catalogue_link.py"}
TEXT = {".py", ".json", ".md", ".txt", ".html", ".j2", ".toml", ".yaml", ".yml"}


def test_no_em_dash_in_server_source() -> None:
    files = [
        path for path in SRC.rglob("*") if path.suffix in TEXT and "__pycache__" not in path.parts
    ]
    assert len(files) > 500
    found = []
    for path in files:
        name = path.relative_to(SRC).as_posix()
        text = path.read_text(encoding="utf-8")
        if DASH in text or (name not in PARSES_INPUT and any(escape in text for escape in ESCAPES)):
            found.append(name)
    assert found == []
