"""The Cloud API must not load the analysis libraries when it starts.

The API only reads songs; workers analyse them. On 2026-11-30 the staging API (512 MB) loaded
torch and librosa through `analysis.song`, sat at 354 MB before its first request, and ran out
of memory whenever several uploads were checked at once. Members saw "You're offline".
"""

from __future__ import annotations

import os
import subprocess
import sys

HEAVY = ("torch", "librosa", "numba", "sklearn", "demucs", "scipy")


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


READING = (
    "selecta.engine_store.songs", "selecta.cloud_brain.planning", "selecta.cloud_brain.idea_songs",
    "selecta.cloud_brain.planning_routes", "selecta.storage.api", "selecta.storage.uploads",
    "selecta.hosted_render", "selecta.routes.hosted_render", "selecta.workers.analysis_file",
    "selecta.planner.beam", "selecta.hosted_facts", "selecta.hosted_brain", "selecta.hosted_pairs",
)
"""What the API imports on a request rather than at start: reading songs, planning, uploads."""


def test_the_modules_a_request_loads_bring_no_analysis_library_either():
    """The start was light, but the first planning request imported `engine_store.songs`, which
    imported the analysis pipeline for one small reader, and the process went from 128 MB to
    359 MB. Uploads then ran it out of memory all the same."""
    code = (
        "import sys, importlib, selecta.api_cloud\n"
        f"[importlib.import_module(name) for name in {READING!r}]\n"
        f"print(','.join(sorted(name for name in {HEAVY!r} if name in sys.modules)))\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=180,
        env={**os.environ, "SELECTA_MODE": "cloud"}, check=False,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    assert done.stdout.strip() == ""


CHILD_HEAVY = ("sqlalchemy", "pydantic", "fastapi", "httpx", "selecta.persistence")


def test_the_upload_check_child_reads_tags_without_the_database_layer():
    """Every upload is checked in a fresh child (`storage.sandbox`), and up to three run beside
    the API. Reading the ISRC tag imported `business.isrc`, which brought SQLAlchemy and the
    business tables: 26 MB more in each child (21 MB to 47 MB) and 1.7 s of a check that
    otherwise takes under a second (measured on Windows, 2026-11-30)."""
    code = (
        "import sys, selecta.storage.audio_check as check\n"
        "check._isrc_tag('none.flac'); check._explicit_tag('none.flac')\n"
        "check._song_tags('none.flac', 'flac')\n"
        f"print(','.join(sorted(name for name in {CHILD_HEAVY!r} if name in sys.modules)))\n"
    )
    done = subprocess.run(
        [sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=180,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    assert done.stdout.strip() == ""


WORKER_ONLY = (
    # (module, function): reached only where a worker or the desktop engine analyses or renders
    ("selecta.analysis.song", "load_features"),
    ("selecta.analysis.key", "__init__"),  # KeyDetector, which only the pipeline makes
    ("selecta.analysis.key", "detect"),
    ("selecta.lyrics.align", "__init__"),  # Aligner: the desktop seam worker and the CLI
    ("selecta.planner.wordreel", "analyse_links"),  # the CLI's word reel
    ("selecta.audit.checks", "_chroma_frames"),
    ("selecta.render.dsp", "zero_phase_lowpass"),
    ("selecta.render.dsp", "reverb_tail"),
    ("selecta.render.dsp", "limit"),
    ("selecta.render.dsp", "correct_drift"),
)
"""The functions in API-loaded modules that may import an analysis library when they run."""

LAZY_SCAN = r'''
import ast, importlib, sys
import selecta.api_cloud

HEAVY = set(sys.argv[1].split(","))
ALLOWED = {tuple(item.split(":")) for item in sys.argv[2].split(",")}
scanned, found = set(), []


def lazy_imports(name, module):
    tree = ast.parse(open(module.__file__, encoding="utf-8").read())
    package = name if module.__file__.endswith("__init__.py") else name.rpartition(".")[0]
    for function in ast.walk(tree):
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for node in ast.walk(function):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    yield alias.name, function.name
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    parts = package.split(".")
                    base = ".".join(parts[: len(parts) - node.level + 1] + ([base] if base else []))
                yield base, function.name
                for alias in node.names:
                    yield f"{base}.{alias.name}", function.name


while True:
    fresh = {
        name: module for name, module in list(sys.modules.items())
        if name.startswith("selecta") and name not in scanned
        and (getattr(module, "__file__", None) or "").endswith(".py")
    }
    if not fresh:
        break
    for name, module in fresh.items():
        scanned.add(name)
        for target, function in lazy_imports(name, module):
            if (name, function) in ALLOWED:
                continue
            if target.split(".")[0] in HEAVY:
                found.append(f"{name}.{function} imports {target}")
                continue
            if not target.startswith("selecta") or target in sys.modules:
                continue
            before = HEAVY & set(sys.modules)
            try:
                importlib.import_module(target)
            except Exception:
                continue
            brought = (HEAVY & set(sys.modules)) - before
            if brought:
                found.append(f"{name}.{function} imports {target}, which loads {sorted(brought)}")
print("\n".join(sorted(set(found))))
'''


def test_no_function_the_api_can_reach_imports_an_analysis_library_when_it_runs():
    """An import inside a function costs nothing at start and everything on the first request
    that runs it. `hosted_render.plan_mix` imported `workers.engine_handlers` for one small
    reader, so planning a hosted mix took the API process from 121 MB to about 350 MB (Windows,
    2026-11-30). This follows every function-level import in every module the API loads, and
    in the modules those load, and refuses any that brings an analysis library, except the
    functions named in `WORKER_ONLY`."""
    allowed = ",".join(f"{module}:{function}" for module, function in WORKER_ONLY)
    done = subprocess.run(
        [sys.executable, "-c", LAZY_SCAN, ",".join(HEAVY), allowed],
        capture_output=True, text=True, timeout=240,
        env={**os.environ, "SELECTA_MODE": "cloud"}, check=False,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    assert done.stdout.strip() == ""
