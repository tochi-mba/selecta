"""Guards so the smells the 6 Dec 2026 scan found (docs/engineering/code-smell-audit-2026-12.md)
do not come back: a module writing its own "flag on, unknown means off" instead of calling
`flags.on_if_known`, its own CHECK `IN (...)` builder instead of `persistence.one_of`, or a
function with the same body as one in another module; and from the 7 Dec pass, a catch-all
`except` that returns a default without a log call or a reason. One parse of src/selecta,
shared by every check, so the file stays fast."""

from __future__ import annotations

import ast
import re
from collections import defaultdict
from functools import cache
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "selecta"


@cache
def _sources() -> dict[str, str]:
    """Every module under src/selecta except migrations, which keep frozen copies on purpose."""
    return {
        path.relative_to(SRC).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(SRC.rglob("*.py"))
        if "migrations" not in path.parts
    }


@cache
def _trees() -> dict[str, ast.Module]:
    return {name: ast.parse(text, filename=name) for name, text in _sources().items()}


def _walk(trees: dict[str, ast.Module]) -> list[tuple[str, ast.AST]]:
    """Every node of every tree, with the name of its module."""
    return [(name, node) for name, tree in trees.items() for node in ast.walk(tree)]


@cache
def _nodes() -> list[tuple[str, ast.AST]]:
    """Every node under src/selecta, walked once for all the checks below."""
    return _walk(_trees())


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


def flag_copies(nodes: list[tuple[str, ast.AST]]) -> list[str]:
    return [
        f"{name}:{node.lineno}"
        for name, node in nodes
        if _unknown_means_off(node)
    ]


def test_no_module_writes_its_own_unknown_means_off_flag_check():
    found = flag_copies(_nodes())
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
    assert [hit.split(":")[0] for hit in flag_copies(_walk(trees))] == ["a.py", "b.py", "c.py"]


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


def check_copies(nodes: list[tuple[str, ast.AST]]) -> list[str]:
    return [
        f"{name}:{node.lineno}"
        for name, node in nodes
        if name != "persistence/__init__.py"
        and (_builds_in_check(node) or getattr(node, "name", None) == "_one_of")
    ]


def test_no_schema_module_writes_its_own_check_builder():
    found = check_copies(_nodes())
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
    assert [hit.split(":")[0] for hit in check_copies(_walk(trees))] == ["a.py", "b.py"]


# Functions in two modules with the same body, kept on purpose: add a set of `module:function`
# only with a comment saying why the two must stay apart (an import one side may not make, say).
SAME_BODY_KEPT: list[set[str]] = [
    # Each reads its own module's FLAG through `flags.on_if_known`, the one shared reader; the
    # name is the module's own question ("is mail on?"), called from many places or passed on.
    {"admin/account_limits.py:enabled", "admin/platform_settings.py:enabled",
     "admin/workos_staff.py:enabled", "billing/live_prices.py:_flag_on",
     "engine_store/harmonic_background.py:on", "hosted_caps.py:enabled",
     "notify/billing_mail.py:on",
     "notify/device_mail.py:on", "notify/operator_alerts.py:_enabled",
     "observability/service_health.py:enabled", "storage/upload_checks.py:on",
     "work/autoscale_leader.py:_flag_on"},
    {"business/entitlement_gates.py:enabled", "cloud_brain/chord_answers.py:on",
     "notify/mail.py:enabled", "observability/errors.py:enabled",
     "observability/metrics.py:enabled",
     "observability/tracing.py:enabled"},
    {"hosted_brain.py:on", "hosted_lite.py:on", "planner_core/song_edits.py:on",
     "seam_mirror.py:on"},
    {"lucy/local_seeds.py:_on", "visitor_address.py:_checking"},
    # The same, for a flag the caller names: each module imports `flags` only when it asks, and
    # keeps that lazy import in one place instead of at every call.
    {"admin/staff_console.py:_flag_on", "business/rooms/service.py:default_flag_on",
     "maintain.py:_flag_on", "maintain_hosted.py:_flag_on"},
    # Each passes its own module's KIND, settings name and parser, lock and cache, migrations
    # folder or tool bundle: the words match, the things they name do not.
    {"billing/lucy_packs.py:session_refs", "billing/party_pass.py:session_refs"},
    {"billing/stripe_sync.py:load_price_map", "business/billing_catalogue.py:load_price_map"},
    {"business/content/library.py:clear_cache", "business/content/service.py:clear_cache",
     "lucy/readiness.py:forget_cache"},
    {"engine_store/library.py:_config", "persistence/migrate.py:_config"},
    {"lucy/cloud_ops.py:bundle", "lucy/tools.py:bundle", "lucy/venue_bundle.py:bundle"},
    # Each store reads its own module's `db_now`, which the room and playback tests replace to
    # set the clock.
    {"playback/store.py:resolve_now", "rooms/store.py:resolve_now"},
    # devstack is the stand-in identity server for local runs and imports no product code.
    {"business/permits.py:_b64", "devstack/identity.py:b64url"},
]
# Nested functions and methods: shorter bodies (a return, a guard and a return) repeat by nature,
# often over names only their own closure or class has.
SAME_BODY_LEAST_LINES = 4
# Module-level functions: any body that does work, since a one-line copy is still a copy.
MODULE_BODY_LEAST_LINES = 1


def _trivial(body: list[ast.stmt]) -> bool:
    """`return <name or constant>`, `pass`, `...` or a bare `raise`: nothing to share."""
    if len(body) != 1:
        return False
    only = body[0]
    if isinstance(only, ast.Pass) or (isinstance(only, ast.Raise) and only.exc is None):
        return True
    if isinstance(only, ast.Expr) and isinstance(only.value, ast.Constant):
        return only.value.value is Ellipsis
    return isinstance(only, ast.Return) and (
        only.value is None or isinstance(only.value, (ast.Name, ast.Constant)))


def _body_text(node: ast.FunctionDef | ast.AsyncFunctionDef, lines: list[str]) -> str | None:
    """The function's statements as written, without its docstring, comments, blank lines or
    indentation; None when that is shorter than its floor (`MODULE_BODY_LEAST_LINES` for a
    module-level function, else `SAME_BODY_LEAST_LINES`) or trivial."""
    body = node.body
    if (body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)):
        body = body[1:]
    if not body or _trivial(body):
        return None
    kept = [line.strip() for line in lines[body[0].lineno - 1 : body[-1].end_lineno]]
    kept = [line for line in kept if line and not line.startswith("#")]
    least = MODULE_BODY_LEAST_LINES if node.col_offset == 0 else SAME_BODY_LEAST_LINES
    return "\n".join(kept) if len(kept) >= least else None


def same_bodies(sources: dict[str, str], nodes: list[tuple[str, ast.AST]]) -> list[set[str]]:
    """Sets of `module:function` with one body, found in more than one module. Paths with
    "migrations" in them keep frozen copies on purpose and are skipped."""
    lines = {name: text.splitlines() for name, text in sources.items()}
    by_body: dict[str, set[str]] = defaultdict(set)
    for name, node in nodes:
        if "migrations" in name:
            continue
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            text = _body_text(node, lines[name])
            if text is not None:
                by_body[text].add(f"{name}:{node.name}")
    return [found for found in by_body.values() if len({one.split(":")[0] for one in found}) > 1]


@cache
def _same_bodies() -> list[set[str]]:
    return same_bodies(_sources(), _nodes())


def test_no_function_is_copied_into_another_module():
    copies = [found for found in _same_bodies() if found not in SAME_BODY_KEPT]
    assert not copies, (
        "Import the one function instead of copying it, or add the set to SAME_BODY_KEPT with "
        f"the reason they must stay apart: {copies}"
    )


def test_every_kept_copy_is_still_a_copy():
    found = _same_bodies()
    gone = [kept for kept in SAME_BODY_KEPT if kept not in found]
    assert not gone, f"These are no longer copies; take them out of SAME_BODY_KEPT: {gone}"


def test_the_copy_guard_ignores_comments_docstrings_and_short_bodies():
    body = "    total = 0\n    for n in ns:\n        total += n\n    return total\n"
    sources = {
        "a.py": "def add(ns):\n" + body,
        "b.py": 'def plus(ns):\n    """Sum."""\n    # the long way\n' + body,
        "c.py": "class C:\n    def short(self, ns):\n        return sum(ns)\n",
        "d.py": "def outer():\n    def short(ns):\n        return sum(ns)\n",
    }
    trees = {name: ast.parse(text) for name, text in sources.items()}
    assert same_bodies(sources, _walk(trees)) == [{"a.py:add", "b.py:plus"}]


def test_the_copy_guard_catches_one_line_module_functions_but_not_trivial_ones():
    sources = {
        "a.py": "def total(ns):\n    return sum(ns)\n",
        "b.py": "def add_up(ns):\n    return sum(ns)\n",
        "c.py": "def name():\n    return NAME\n\ndef nothing():\n    pass\n",
        "d.py": "def name():\n    return NAME\n\ndef nothing():\n    pass\n",
        "migrations/e.py": "def total(ns):\n    return sum(ns)\n",
    }
    trees = {name: ast.parse(text) for name, text in sources.items()}
    assert same_bodies(sources, _walk(trees)) == [{"a.py:total", "b.py:add_up"}]


def _blind(handler: ast.ExceptHandler) -> bool:
    """A bare `except:`, or one that catches `Exception` or `BaseException`."""
    caught = handler.type
    if caught is None:
        return True
    names = caught.elts if isinstance(caught, ast.Tuple) else [caught]
    return any(isinstance(name, ast.Name) and name.id in {"Exception", "BaseException"}
               for name in names)


def _only_a_default(handler: ast.ExceptHandler) -> bool:
    """The handler's whole body is `continue`, or a return of nothing, a constant or an empty
    container: the failure turns into a default with nothing said about it."""
    if len(handler.body) != 1:
        return False
    only = handler.body[0]
    if isinstance(only, ast.Continue):
        return True
    if not isinstance(only, ast.Return):
        return False
    value = only.value
    if value is None or isinstance(value, ast.Constant):
        return True
    if isinstance(value, (ast.List, ast.Tuple, ast.Set)):
        return not value.elts
    return isinstance(value, ast.Dict) and not value.keys


def _says_why(lines: list[str]) -> bool:
    """A comment on these lines that gives a reason, not only a `noqa` code."""
    for line in lines:
        if "#" not in line:
            continue
        words = re.sub(r"noqa(:\s*[A-Z]+\d+(,\s*[A-Z]+\d+)*)?", "", line.split("#", 1)[1])
        if re.search(r"[A-Za-z]{2}", words):
            return True
    return False


def quiet_defaults(sources: dict[str, str], nodes: list[tuple[str, ast.AST]]) -> list[str]:
    """`module:line` of each blind except that only returns a default and says nothing: no log
    call and no comment saying why the default is right."""
    lines = {name: text.splitlines() for name, text in sources.items()}
    return [
        f"{name}:{node.lineno}"
        for name, node in nodes
        if isinstance(node, ast.ExceptHandler) and _blind(node) and _only_a_default(node)
        and not _says_why(lines[name][node.lineno - 1 : node.end_lineno])
    ]


def test_no_blind_except_turns_a_failure_into_a_default_unexplained():
    found = quiet_defaults(_sources(), _nodes())
    assert not found, (
        "A catch-all that returns a default hides real failures: log it with the module's "
        "logger, catch the exception you expect, or say on the except line why the default is "
        f"right: {found}"
    )


def test_the_quiet_default_guard_wants_a_reason_or_a_log():
    sources = {
        "a.py": "def f():\n    try:\n        return g()\n    except Exception:\n"
                "        return None\n",
        "b.py": "def f():\n    try:\n        return g()\n    except Exception:  # noqa: BLE001\n"
                "        return []\n",
        "c.py": "def f():\n    for x in xs:\n        try:\n            g(x)\n        except:\n"
                "            continue\n",
        "fine.py": "def f():\n    try:\n        return g()\n"
                   "    except Exception:  # noqa: BLE001 - a broken tag is no cover\n"
                   "        return None\n    try:\n        return g()\n    except Exception:\n"
                   "        log.warning('g failed', exc_info=True)\n        return None\n"
                   "    try:\n        return g()\n    except KeyError:\n        return None\n",
    }
    trees = {name: ast.parse(text) for name, text in sources.items()}
    found = quiet_defaults(sources, _walk(trees))
    assert [hit.split(":")[0] for hit in found] == ["a.py", "b.py", "c.py"]
