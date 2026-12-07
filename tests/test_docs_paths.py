"""Every repo path a page in docs/engineering names in backticks exists.

A backticked token counts as a repo path when it contains a slash and either
ends in a known file extension or starts with a top-level folder of this repo.
Paths are tried from the repo root and from the source roots the docs write
paths relative to (web/src, src/selecta and the like). Skipped:
- a path in an outside library or another repository: its first part is in
  OUTSIDE (write WeftAI's files as `weftai/...` or `agentweft/...`);
- build output that only exists after a build (GENERATED);
- anything that is a pattern rather than a path (globs, placeholders, URLs,
  home folders).
A file a doc mentions only for history (deleted, or kept in a scratchpad) is
written without backticks.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs" / "engineering"

EXTENSIONS = set(
    "py ts tsx js mjs cjs json md css html sql yml yaml toml sh cmd ps1 txt ini cfg".split()
)
TOP_FOLDERS = {"src", "web", "docs", "tests", "tools", "scripts", "infra", "services"}
# Roots the docs write shorter paths against, tried in order after the repo root.
BASES = [""] + (
    "web/src web src/selecta src docs tests web/e2e web/src/dsp web/e2e-cloud"
    " tools scripts infra services"
).split()
# Paths inside libraries this repo uses but does not hold.
OUTSIDE = {"weftai", "agentweft", "modal", "node_modules", "site-packages"}
# Folders a build makes; they are not in git.
GENERATED = ("web/dist",)

TOKEN = re.compile(r"`([^`\n]+)`")
PATTERN_CHARS = set("*<>{}$ ?[]|=,()")


def candidate(token: str) -> str | None:
    """The path a backticked token names, or None when it is not a repo path."""
    text = token.strip()
    if "://" in text or text.startswith(("~", "/", "-", ".", "@")) or "..." in text:
        return None
    if any(ch in PATTERN_CHARS for ch in text):
        return None
    text = text.split("::", 1)[0]
    text = re.sub(r"(:\d+(-\d+)?)+$", "", text).split("#", 1)[0].rstrip("/")
    if "/" not in text or "\\" in text:
        return None
    first = text.split("/", 1)[0]
    if first in OUTSIDE or text.startswith(GENERATED):
        return None
    last = text.rsplit("/", 1)[-1]
    ext = last.rsplit(".", 1)[-1] if "." in last else ""
    if ext in EXTENSIONS or first in TOP_FOLDERS:
        return text
    return None


def exists(path: str) -> bool:
    return any((ROOT / base / path).exists() for base in BASES)


def missing_paths() -> list[str]:
    out = []
    for doc in sorted(DOCS.glob("*.md")):
        for n, line in enumerate(doc.read_text(encoding="utf-8").splitlines(), 1):
            for token in TOKEN.findall(line):
                path = candidate(token)
                if path and not exists(path):
                    out.append(f"{doc.name}:{n}: {path}")
    return out


def test_every_backticked_repo_path_in_docs_engineering_exists():
    missing = missing_paths()
    assert not missing, "stale paths in docs/engineering:\n" + "\n".join(missing)


def test_the_rule_skips_patterns_and_outside_libraries():
    assert candidate("weftai/agent.py") is None
    assert candidate("web/src/*.css") is None
    assert candidate("https://example.com/a.md") is None
    assert candidate("src/selecta/api.py:12") == "src/selecta/api.py"
    assert candidate("docs/flags.md#top") == "docs/flags.md"
    assert candidate("tests/test_x.py::test_y") == "tests/test_x.py"
    assert candidate("web/dist-cloud-e2e") is None
    assert candidate("plain words") is None
