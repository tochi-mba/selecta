"""Repo smell scan (6 Dec 2026): duplicate code, unused code, swallowed errors, unused deps.

Run from the repo root: `python tools/smell_scan.py <out_dir>`. It reads the repo and writes
its reports to out_dir; nothing is installed or fetched. What it found and what was done about
it: docs/engineering/code-smell-audit-2026-12.md.
"""

import ast
import collections
import hashlib
import json
import re
import sys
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
}
print(json.dumps(report, indent=1))
