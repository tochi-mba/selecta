"""Repo smell scan: duplicate code, unused code, swallowed errors, unused deps (6 Dec 2026), and
the families that need more than hashing (7 Dec 2026): short copies, same-name helpers, complexity
held by a few functions, quiet defaults, imports inside functions, task ids in comments, hand-rolled
stores, copied test scaffolding and fixed waits.

Run from the repo root: `python tools/smell_scan.py <out_dir>`. It reads the repo and writes
its reports to out_dir; nothing is installed or fetched. What it found and what was done about
it: docs/engineering/code-smell-audit-2026-12.md.
"""

import ast
import collections
import hashlib
import io
import json
import math
import re
import sys
import tokenize
import tomllib
from pathlib import Path

ROOT = Path.cwd()
OUT = Path(sys.argv[1])
OUT.mkdir(parents=True, exist_ok=True)

PY_DIRS = ["src/selecta"]
TS_DIRS = ["web/src"]
SKIP_PARTS = {"node_modules", "vendor", "__pycache__", "golden", "migrations"}


def files(dirs, exts, tests=False):
    for d in dirs:
        for p in (ROOT / d).rglob("*"):
            if p.suffix not in exts or not p.is_file():
                continue
            if SKIP_PARTS & set(p.parts):
                continue
            is_test = ".test." in p.name or p.name.startswith("test_") or "/test/" in p.as_posix()
            if is_test != tests:
                continue
            yield p


def rel(p):
    return p.relative_to(ROOT).as_posix()


# ---------------------------------------------------------------- Python functions, by AST ----
class Norm(ast.NodeTransformer):
    """Names and argument names become placeholders, so renamed copies hash the same."""

    def visit_Name(self, node):
        return ast.copy_location(ast.Name(id="_", ctx=node.ctx), node)

    def visit_arg(self, node):
        node.arg = "_"
        node.annotation = None
        return node

    def visit_Constant(self, node):
        if isinstance(node.value, str):
            return ast.copy_location(ast.Constant(value="s"), node)
        return node


def body_without_doc(fn):
    body = fn.body
    if (
        body
        and isinstance(body[0], ast.Expr)
        and isinstance(getattr(body[0], "value", None), ast.Constant)
        and isinstance(body[0].value.value, str)
    ):
        body = body[1:]
    return body


py_exact = collections.defaultdict(list)
py_norm = collections.defaultdict(list)
py_names = collections.defaultdict(list)
py_swallow = []
py_defs = {}
py_text = {}
for p in files(PY_DIRS, {".py"}):
    text = p.read_text(encoding="utf-8", errors="replace")
    py_text[rel(p)] = text
    try:
        tree = ast.parse(text)
    except SyntaxError:
        continue
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler):
            only = node.body
            if (
                len(only) == 1
                and isinstance(only[0], (ast.Pass,))
                or (
                    len(only) == 1
                    and isinstance(only[0], ast.Expr)
                    and isinstance(only[0].value, ast.Constant)
                    and only[0].value.value is Ellipsis
                )
            ):
                kind = ast.unparse(node.type) if node.type else "bare"
                py_swallow.append((rel(p), node.lineno, kind))
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        body = body_without_doc(node)
        if not body:
            continue
        lines = (body[-1].end_lineno or node.lineno) - body[0].lineno + 1
        src = "\n".join(ast.unparse(b) for b in body)
        if lines >= 4:
            py_exact[hashlib.sha1(src.encode()).hexdigest()].append(
                (rel(p), node.lineno, node.name, lines)
            )
        if lines >= 6:
            normed = "\n".join(ast.unparse(Norm().visit(ast.parse(ast.unparse(b)))) for b in body)
            py_norm[hashlib.sha1(normed.encode()).hexdigest()].append(
                (rel(p), node.lineno, node.name, lines)
            )
        if node.col_offset == 0:
            py_names[node.name].append(
                (rel(p), node.lineno, lines, hashlib.sha1(src.encode()).hexdigest()[:8])
            )
            py_defs[(rel(p), node.name)] = bool(node.decorator_list)


def groups(table, min_files=2):
    out = []
    for hits in table.values():
        where = {h[0] for h in hits}
        if len(where) >= min_files:
            out.append(sorted(hits))
    return sorted(out, key=lambda g: -max(h[3] for h in g) * len(g))


# ------------------------------------------------------------ token windows (both languages) ---
TOKEN = re.compile(
    r"[A-Za-z_$][A-Za-z0-9_$]*|\d+(?:\.\d+)?|\"(?:[^\"\\\n]|\\.)*\"|'(?:[^'\\\n]|\\.)*'|`[^`]*`|[^\sA-Za-z0-9_$]"
)
TS_KEYWORDS = set(
    """const let var function return if else for while do switch case break continue new
this class extends import export from default await async try catch finally throw
typeof instanceof in of null undefined true false void type interface as readonly public
private protected static yield""".split()
)
PY_KEYWORDS = set(
    """def return if elif else for while in not and or is None True False class import from
as with try except finally raise lambda yield await async pass break continue global
nonlocal assert del""".split()
)


def strip_comments(text, lang):
    if lang == "py":
        text = re.sub(r'(?s)"""(.*?)"""', '""', text)
        text = re.sub(r"(?m)#.*$", "", text)
    else:
        text = re.sub(r"(?s)/\*.*?\*/", "", text)
        text = re.sub(r"(?m)(^|[^:'\"])//.*$", r"\1", text)
    return text


def tokens(text, lang):
    keep = PY_KEYWORDS if lang == "py" else TS_KEYWORDS
    out = []
    for m in TOKEN.finditer(strip_comments(text, lang)):
        tok = m.group(0)
        if tok[0].isalpha() or tok[0] in "_$":
            tok = tok if tok in keep else "I"
        elif tok[0] in "\"'`":
            tok = "S"
        elif tok[0].isdigit():
            tok = "N"
        out.append(tok)
    return out


WINDOW = 80


def clone_regions(paths, lang):
    seen = collections.defaultdict(list)
    toks_by = {}
    for p in paths:
        text = p.read_text(encoding="utf-8", errors="replace")
        toks = tokens(text, lang)
        toks_by[rel(p)] = toks
        for i in range(0, max(0, len(toks) - WINDOW), 8):
            h = hash(tuple(toks[i : i + WINDOW]))
            seen[h].append((rel(p), i))
    pairs = collections.Counter()
    for hits in seen.values():
        fs = sorted({h[0] for h in hits})
        if 2 <= len(fs) <= 6:
            for a in range(len(fs)):
                for b in range(a + 1, len(fs)):
                    pairs[(fs[a], fs[b])] += 1
    return pairs.most_common(80)


# ------------------------------------------------------------------- TS unused exports ---
ts_src = list(files(TS_DIRS, {".ts", ".tsx"}))
ts_tests = list(files(TS_DIRS, {".ts", ".tsx"}, tests=True))
e2e = [p for d in ["web/e2e", "web/e2e-cloud"] for p in (ROOT / d).rglob("*.ts")]
ts_text = {rel(p): p.read_text(encoding="utf-8", errors="replace") for p in ts_src}
test_text = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in ts_tests + e2e)
EXPORT = re.compile(
    r"^export\s+(?:default\s+)?(?:async\s+)?(?:const|let|function\*?|class|type|interface|enum)\s+([A-Za-z_$][\w$]*)",
    re.M,
)
word_count = collections.Counter()
for t in ts_text.values():
    word_count.update(re.findall(r"[A-Za-z_$][\w$]*", t))
test_words = collections.Counter(re.findall(r"[A-Za-z_$][\w$]*", test_text))
ts_unused, ts_test_only = [], []
for f, t in ts_text.items():
    for name in EXPORT.findall(t):
        own = len(re.findall(r"\b" + re.escape(name) + r"\b", t))
        elsewhere = word_count[name] - own
        if elsewhere <= 0:
            (ts_test_only if test_words[name] else ts_unused).append((f, name))

# ----------------------------------------------------------- Python unused module functions ---
all_py = "\n".join(
    p.read_text(encoding="utf-8", errors="replace")
    for d in ["src", "tests", "tools", "scripts", "infra"]
    for p in (ROOT / d).rglob("*.py")
)
py_word = collections.Counter(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", all_py))
other_text = "\n".join(
    p.read_text(encoding="utf-8", errors="replace")
    for p in list((ROOT / "src/selecta").rglob("*.json"))
    + list((ROOT / "src/selecta").rglob("*.toml"))
    + [ROOT / "pyproject.toml"]
    + list((ROOT / "infra").rglob("*.y*ml"))
)
py_unused = []
for (f, name), decorated in py_defs.items():
    if decorated or name.startswith("__"):
        continue
    if py_word[name] <= 1 and name not in other_text:
        py_unused.append((f, name))

# ------------------------------------------------------------------ swallowed errors, TS ---
ts_swallow = []
EMPTY_CATCH = re.compile(
    r"catch\s*(?:\([^)]*\))?\s*\{\s*\}"
    r"|\.catch\(\s*\(\s*\w*\s*\)\s*=>\s*(?:\{\s*\}|undefined|null|void 0)\s*\)"
)
for f, t in ts_text.items():
    for m in EMPTY_CATCH.finditer(t):
        ts_swallow.append((f, t.count("\n", 0, m.start()) + 1, m.group(0)[:40]))

# -------------------------------------------------------------------- unused dependencies ---
pkg = json.loads((ROOT / "web/package.json").read_text(encoding="utf-8"))
web_all = (
    "\n".join(ts_text.values())
    + test_text
    + "\n".join(
        p.read_text(encoding="utf-8", errors="replace")
        for p in (ROOT / "web").glob("*.*")
        if p.suffix in {".ts", ".js", ".mjs", ".cjs", ".json"} and p.name != "package.json"
    )
)
unused_web = [d for d in pkg.get("dependencies", {}) if d not in web_all]
unused_web_dev = [
    d for d in pkg.get("devDependencies", {}) if d not in web_all and not d.startswith("@types/")
]
pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
deps = list(pyproject.get("project", {}).get("dependencies", []))
for extra in pyproject.get("project", {}).get("optional-dependencies", {}).values():
    deps += extra
IMPORT_NAMES = {
    "pillow": "PIL",
    "pyyaml": "yaml",
    "python-multipart": "multipart",
    "scikit-learn": "sklearn",
    "psycopg": "psycopg",
    "uvicorn": "uvicorn",
    "beautifulsoup4": "bs4",
    "pyjwt": "jwt",
    "python-dotenv": "dotenv",
    "soundfile": "soundfile",
    "spleeter": "spleeter",
}
unused_py = []
for spec in deps:
    name = re.split(r"[<>=!~\[; ]", spec, maxsplit=1)[0].strip().lower()
    mod = IMPORT_NAMES.get(name, name.replace("-", "_"))
    if (
        not re.search(r"(?m)^\s*(?:import|from)\s+" + re.escape(mod) + r"\b", all_py)
        and mod not in all_py
    ):
        unused_py.append(spec)


# ------------------------------------------------- second pass (7 Dec 2026): Python by AST ---
BRANCHES = (ast.If, ast.For, ast.AsyncFor, ast.While, ast.ExceptHandler, ast.IfExp, ast.Assert,
            ast.comprehension, ast.match_case)
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
DEFAULTS = (ast.List, ast.Dict, ast.Tuple, ast.Set)


def own_nodes(fn):
    """The nodes of a function that are not inside a function nested in it."""
    stack = list(ast.iter_child_nodes(fn))
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, FUNCTIONS):
            stack.extend(ast.iter_child_nodes(node))


def own_complexity(fn):
    """McCabe complexity of the function's own code, and its own lines (nested functions excluded),
    and how many functions are nested in it."""
    score, lines, nested = 1, (fn.end_lineno or fn.lineno) - fn.lineno + 1, 0
    for node in own_nodes(fn):
        if isinstance(node, BRANCHES):
            score += 1
        elif isinstance(node, ast.BoolOp):
            score += len(node.values) - 1
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            nested += 1
            lines -= (node.end_lineno or node.lineno) - node.lineno + 1
    return score, max(lines, 1), nested


def returns_a_default(handler):
    """An except whose whole body is `continue`, or a return of None, a constant or an empty
    container."""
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
    return isinstance(value, DEFAULTS) and not getattr(value, "elts", getattr(value, "keys", []))


TRIVIAL_BODY = re.compile(r"^(return [\w.'\"]*|pass|\.\.\.|raise \w+(\(\))?)$")
TASK_ID = re.compile(
    r"\b(?:T-20\d{6}-[0-9a-f]{4}|BZ-\d{3,4}|BF-?\d{2,4}|SF-?\d{3,4}|PR #\d+|[Pp]hase \d+)\b"
)
DOCUMENTED = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)


def imports_selecta(node):
    if isinstance(node, ast.ImportFrom):
        return bool(node.level) or (node.module or "").startswith("selecta")
    return node.names[0].name.startswith("selecta")

short_bodies = collections.defaultdict(list)
complexity, installers, quiet_defaults, inner_imports = [], [], [], collections.Counter()
py_task_ids = 0
for name, text in py_text.items():
    try:
        tree = ast.parse(text)
    except SyntaxError:
        continue
    module_level = {id(node) for node in tree.body}
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler) and returns_a_default(node):
            kind = ast.unparse(node.type) if node.type else "bare"
            quiet_defaults.append((name, node.lineno, kind))
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        score, lines, nested = own_complexity(node)
        complexity.append((score, lines, name, node.lineno, node.name))
        if nested >= 5:
            installers.append((nested, lines, name, node.lineno, node.name))
        for inner in own_nodes(node):
            if isinstance(inner, (ast.Import, ast.ImportFrom)):
                inner_imports["selecta" if imports_selecta(inner) else "other"] += 1
        body = body_without_doc(node)
        if id(node) in module_level and body and "migrations" not in name:
            src = "\n".join(ast.unparse(b) for b in body)
            if src.count("\n") < 3 and not TRIVIAL_BODY.match(src):
                short_bodies[src].append((name, node.lineno, node.name))
    try:
        comments = [tok.string for tok in tokenize.generate_tokens(io.StringIO(text).readline)
                    if tok.type == tokenize.COMMENT]
    except (tokenize.TokenError, SyntaxError):
        comments = []  # a file tokenize cannot read is already reported by ast.parse above
    docstrings = [ast.get_docstring(n) or "" for n in ast.walk(tree) if isinstance(n, DOCUMENTED)]
    py_task_ids += sum(len(TASK_ID.findall(c)) for c in comments + docstrings)

short_copies = sorted(
    (sorted(hits) for hits in short_bodies.values() if len({h[0] for h in hits}) >= 2),
    key=lambda group: -len(group),
)
mass = sum(c[0] * math.sqrt(c[1]) for c in complexity) or 1
over_ten = [c for c in complexity if c[0] > 10]
complexity_summary = {
    "functions": len(complexity),
    "over_10": len(over_ten),
    "over_30": sum(c[0] > 30 for c in complexity),
    "share_of_mass_over_10": round(sum(c[0] * math.sqrt(c[1]) for c in over_ten) / mass, 3),
}

# ------------------------------------------------------- second pass (7 Dec 2026): web text ---
TS_DEF = re.compile(
    r"^(?:export\s+)?(?:async\s+)?function\s+([A-Za-z_$][\w$]*)"
    r"|^(?:export\s+)?const\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*(?::[^=]+)?=>",
    re.M,
)
ts_defs = collections.defaultdict(set)
for f, t in ts_text.items():
    for m in TS_DEF.finditer(t):
        ts_defs[m.group(1) or m.group(2)].add(f)
ts_same_name = sorted(
    ((len(v), k, sorted(v)) for k, v in ts_defs.items() if len(v) >= 3), reverse=True
)

TS_QUIET = re.compile(
    r"catch\s*(?:\([^)]*\))?\s*\{\s*return\s+(?:null|undefined|\[\]|false|''|\"\"|0)\s*;?\s*\}"
)
TS_COMMENT = re.compile(r"//[^\n]*|/\*.*?\*/", re.S)
ts_counts = {
    "listener_stores": sum(t.count("new Set<() => void>()") for t in ts_text.values()),
    "error_message_casts": sum(t.count("as Error).message") for t in ts_text.values()),
    "catch_returns_default": sum(len(TS_QUIET.findall(t)) for t in ts_text.values()),
    "task_ids_in_comments": sum(len(TASK_ID.findall(c)) for t in ts_text.values()
                                for c in TS_COMMENT.findall(t)),
}

# ----------------------------------------------- second pass (7 Dec 2026): test copies, waits ---
def read_all(paths):
    return [p.read_text(encoding="utf-8", errors="replace") for p in paths]


def count(texts, pattern):
    return sum(len(re.findall(pattern, t)) for t in texts)


py_tests = read_all((ROOT / "tests").rglob("*.py"))
test_counts = {
    "pytest_home_fixtures": count(py_tests, r"(?m)^def _?home\("),
    "pytest_app_clients": count(py_tests, re.escape("TestClient(create_app(")),
    "pytest_clock_classes": count(py_tests, r"(?m)^class _?Clock\b"),
    "pytest_imports_from_tests": count(py_tests, r"(?m)^\s*from (?:tests\.)?test_\w+ import"),
    "pytest_sleeps": count(py_tests, re.escape("time.sleep(")),
    "vitest_node_preambles": sum("const node = (globalThis" in t for t in read_all(ts_tests)),
    "e2e_fixed_waits": count(read_all(e2e), re.escape("waitForTimeout(")),
}


# ---------------------------------------------------------------------------- write out ---
def dump(name, rows):
    (OUT / name).write_text("\n".join(map(str, rows)) + "\n", encoding="utf-8")
    return len(rows)


report = {
    "py_exact_dupe_groups": dump("py_exact.txt", groups(py_exact)),
    "py_renamed_dupe_groups": dump("py_norm.txt", groups(py_norm)),
    "py_same_name_helpers": dump(
        "py_names.txt",
        sorted(
            (
                (n, len(v), len({x[3] for x in v}), v)
                for n, v in py_names.items()
                if len({x[0] for x in v}) >= 3 and not n.startswith("test")
            ),
            key=lambda r: -r[1],
        ),
    ),
    "py_clone_file_pairs": dump("py_clones.txt", clone_regions(files(PY_DIRS, {".py"}), "py")),
    "ts_clone_file_pairs": dump("ts_clones.txt", clone_regions(ts_src, "ts")),
    "ts_unused_exports": dump("ts_unused.txt", ts_unused),
    "ts_test_only_exports": dump("ts_test_only.txt", ts_test_only),
    "py_unused_functions": dump("py_unused.txt", py_unused),
    "py_swallowed": dump("py_swallow.txt", py_swallow),
    "ts_swallowed": dump("ts_swallow.txt", ts_swallow),
    "web_deps_unused": dump("deps_web.txt", unused_web + ["(dev)"] + unused_web_dev),
    "py_deps_unused": dump("deps_py.txt", unused_py),
    "py_short_copy_groups": dump("py_short_copies.txt", short_copies),
    "py_short_copy_defs": sum(len(g) for g in short_copies),
    "py_complexity": complexity_summary,
    "py_top_complexity": dump("py_complexity.txt", sorted(complexity, reverse=True)[:200]),
    "py_installers_5_plus_nested": dump("py_installers.txt", sorted(installers, reverse=True)),
    "py_except_returns_default": dump("py_quiet_defaults.txt", quiet_defaults),
    "py_imports_inside_functions": dict(inner_imports),
    "py_task_ids_in_comments": py_task_ids,
    "ts_same_name_3_plus_files": dump("ts_same_name.txt", ts_same_name),
    "ts": ts_counts,
    "tests": test_counts,
}
print(json.dumps(report, indent=1))
