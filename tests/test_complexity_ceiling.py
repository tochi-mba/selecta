"""No Python file in src/selecta gets more tangled than it is.

Each file's excess is the complexity of its functions above 10, summed (tools/complexity.py). The
ceilings in tests/complexity_ceiling.json may only come down: a file whose excess rises fails, a
new file may have none, and a file that got simpler fails until its ceiling is lowered to match,
so the gain is kept. After splitting a function, write the new ceilings with
`python tests/test_complexity_ceiling.py --write`.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
SRC = ROOT / "src" / "selecta"
CEILINGS = Path(__file__).parent / "complexity_ceiling.json"

_spec = importlib.util.spec_from_file_location("complexity", ROOT / "tools" / "complexity.py")
complexity = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(complexity)


def measured(src: Path = SRC) -> dict[str, int]:
    """Every file with any excess, by its path from the repo root."""
    found = {}
    for path in sorted(src.rglob("*.py")):
        over = complexity.excess(path.read_text("utf-8"))
        if over:
            found[path.relative_to(src.parent.parent).as_posix()] = over
    return found


def compare(now: dict[str, int], ceilings: dict[str, int]) -> tuple[dict, dict]:
    """(files over their ceiling, files under it), each as {file: (now, ceiling)}."""
    over = {f: (n, ceilings.get(f, 0)) for f, n in now.items() if n > ceilings.get(f, 0)}
    under = {f: (now.get(f, 0), c) for f, c in ceilings.items() if now.get(f, 0) < c}
    return over, under


def test_no_file_gets_more_tangled():
    over, _ = compare(measured(), json.loads(CEILINGS.read_text("utf-8")))
    assert not over, (
        "These files have more complexity above 10 than before, as (now, ceiling). Split the "
        f"functions you made more tangled, by what they do: {over}"
    )


def test_a_file_that_got_simpler_lowers_its_ceiling():
    _, under = compare(measured(), json.loads(CEILINGS.read_text("utf-8")))
    assert not under, (
        "These files got simpler, as (now, ceiling). Keep the gain: run "
        f"`python tests/test_complexity_ceiling.py --write` and commit the JSON: {under}"
    )


def test_the_rule_counts_only_what_is_above_ten(tmp_path):
    branches = "\n".join(f"    if x == {i}:\n        return {i}" for i in range(12))
    pkg = tmp_path / "src" / "selecta"
    pkg.mkdir(parents=True)
    (pkg / "tangled.py").write_text(f"def f(x):\n{branches}\n", "utf-8")
    (pkg / "plain.py").write_text("def g(x):\n    return x\n", "utf-8")
    assert measured(pkg) == {"src/selecta/tangled.py": 3}
    assert compare({"a.py": 4}, {"a.py": 3}) == ({"a.py": (4, 3)}, {})
    assert compare({}, {"a.py": 3}) == ({}, {"a.py": (0, 3)})
    assert compare({"new.py": 1}, {}) == ({"new.py": (1, 0)}, {})


if __name__ == "__main__" and sys.argv[1:] == ["--write"]:
    CEILINGS.write_bytes((json.dumps(measured(), indent=1, sort_keys=True) + "\n").encode())
