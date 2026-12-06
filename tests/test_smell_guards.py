"""Guards so the smells the 6 Dec 2026 scan found (docs/engineering/code-smell-audit-2026-12.md)
do not come back: a module writing its own "flag on, unknown means off" instead of calling
`flags.on_if_known`, or its own CHECK `IN (...)` builder instead of `persistence.one_of`.
One parse of src/selecta, shared by every check, so the file stays fast."""

from __future__ import annotations

import ast
from functools import cache
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "selecta"

# Files whose copies are moved to the shared helper last, after the lanes working in them land.
# Empty once that pass is done.
FLAG_COPIES_WAITING = {
    "admin/account_limits.py",
    "admin/platform_settings.py",
    "admin/staff_console.py",
    "admin/workos_staff.py",
    "billing/branding.py",
    "billing/live_prices.py",
    "billing/plans.py",
    "billing/standing.py",
    "ratelimit.py",
    "storage/personal_rights.py",
    "storage/upload_checks.py",
}


@cache
def _trees() -> dict[str, ast.Module]:
    """Every module under src/selecta except migrations, which keep frozen copies on purpose."""
    found = {}
    for path in sorted(SRC.rglob("*.py")):
        if "migrations" in path.parts:
            continue
        name = path.relative_to(SRC).as_posix()
        found[name] = ast.parse(path.read_text(encoding="utf-8"), filename=name)
    return found


def _is_flag_read(node: ast.expr) -> bool:
    """`flags.on(x)`, `bool(flags.on(x))`, `flags.effective()[x].on`, or an `or` of them."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "bool":
        return len(node.args) == 1 and _is_flag_read(node.args[0])
    if isinstance(node, ast.BoolOp):
        return all(_is_flag_read(value) for value in node.values)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        owner = node.func.value
        return node.func.attr == "on" and isinstance(owner, ast.Name) and owner.id == "flags"
    if (
        isinstance(node, ast.Attribute)
        and node.attr == "on"
        and isinstance(node.value, ast.Subscript)
    ):
        call = node.value.value
        return (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                and call.func.attr == "effective")
    return False


def _unknown_means_off(node: ast.AST) -> bool:
    """A `try` that reads one flag and answers off (or returns early) when it is unknown."""
    if not isinstance(node, ast.Try) or len(node.handlers) != 1 or len(node.body) != 1:
        return False
    handler = node.handlers[0]
    if not (isinstance(handler.type, ast.Name) and handler.type.id == "KeyError"
            and len(handler.body) == 1 and isinstance(handler.body[0], ast.Return)):
        return False
    only, answer = node.body[0], handler.body[0]
    if isinstance(only, ast.Return) and only.value is not None:
        off = isinstance(answer.value, ast.Constant) and answer.value.value is False
        return off and _is_flag_read(only.value)
    if isinstance(only, ast.If) and isinstance(only.test, ast.UnaryOp) and not only.orelse:
        same = len(only.body) == 1 and ast.dump(only.body[0]) == ast.dump(answer)
        return same and isinstance(only.test.op, ast.Not) and _is_flag_read(only.test.operand)
    return False


def flag_copies(trees: dict[str, ast.Module]) -> list[str]:
    return [
        f"{name}:{node.lineno}"
        for name, tree in trees.items()
        for node in ast.walk(tree)
        if _unknown_means_off(node)
    ]


def test_no_module_writes_its_own_unknown_means_off_flag_check():
    found = [hit for hit in flag_copies(_trees()) if hit.split(":")[0] not in FLAG_COPIES_WAITING]
    assert not found, (
        f"Call flags.on_if_known(flag_id) instead of catching KeyError from flags.on: {found}"
    )


def test_the_flag_guard_catches_each_spelling():
    copies = {
        "a.py": "def on():\n    try:\n        return flags.on(FLAG)\n    except KeyError:\n"
                "        return False\n",
        "b.py": "def on():\n    try:\n        return bool(flags.effective()[FLAG].on)\n"
                "    except KeyError:\n        return False\n",
        "c.py": "def go():\n    try:\n        if not flags.on('x'):\n            return []\n"
                "    except KeyError:\n        return []\n    return [1]\n",
        "fine.py": "def on():\n    return flags.on_if_known(FLAG)\n",
        "on.py": "def on():\n    try:\n        return flags.on(FLAG)\n    except KeyError:\n"
                 "        return True\n",
    }
    trees = {name: ast.parse(text) for name, text in copies.items()}
    assert [hit.split(":")[0] for hit in flag_copies(trees)] == ["a.py", "b.py", "c.py"]


# Schema modules whose CHECK builder moves to `persistence.one_of` last, after the lanes working
# in them land. Empty once that pass is done.
CHECK_COPIES_WAITING = {"admin/schema.py", "storage/schema.py"}


def _builds_in_check(node: ast.AST) -> bool:
    """A function returning `f"{column} IN (...)"` for one of its own arguments."""
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return False
    arguments = {argument.arg for argument in node.args.args}
    for statement in node.body:
        value = statement.value if isinstance(statement, ast.Return) else None
        if isinstance(value, ast.Call) and len(value.args) == 1:
            value = value.args[0]  # sa.text(f"...")
        if not (isinstance(value, ast.JoinedStr) and len(value.values) >= 2):
            continue
        first, then = value.values[0], value.values[1]
        if (isinstance(first, ast.FormattedValue) and isinstance(first.value, ast.Name)
                and first.value.id in arguments and isinstance(then, ast.Constant)
                and str(then.value).startswith(" IN (")):
            return True
    return False


def check_copies(trees: dict[str, ast.Module]) -> list[str]:
    return [
        f"{name}:{node.lineno}"
        for name, tree in trees.items()
        if name != "persistence/__init__.py"
        for node in ast.walk(tree)
        if _builds_in_check(node) or getattr(node, "name", None) == "_one_of"
    ]


def test_no_schema_module_writes_its_own_check_builder():
    found = [hit for hit in check_copies(_trees()) if hit.split(":")[0] not in CHECK_COPIES_WAITING]
    assert not found, f"Use selecta.persistence.one_of(column, values) for a CHECK: {found}"


def test_the_check_guard_catches_both_spellings():
    copies = {
        "a.py": "def _one_of(column, values):\n"
                "    return f\"{column} IN ({', '.join(repr(v) for v in values)})\"\n",
        "b.py": "def allowed(c, vs):\n    quoted = ', '.join(vs)\n"
                "    return sa.text(f\"{c} IN ({quoted})\")\n",
        "fine.py": "def find(conn, ids):\n    marks = ','.join('?' * len(ids))\n"
                   "    return conn.execute(f\"SELECT 1 FROM t WHERE id IN ({marks})\", ids)\n",
    }
    trees = {name: ast.parse(text) for name, text in copies.items()}
    assert [hit.split(":")[0] for hit in check_copies(trees)] == ["a.py", "b.py"]
