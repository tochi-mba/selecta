"""Work a request starts on a plain thread runs with the request's flag answers (T-20261125-f48f).

`flags.bound` holds an account's answers in a context variable. That follows `await` and
`asyncio.to_thread`, but a `threading.Thread` starts from an empty context and would read the
build's flags instead. So every thread in `src/selecta` either wraps its target in
`flags.carry` (it is started by a request, for that request) or is listed below as a thread
that belongs to the process, with why it must not carry one account's answers.
"""

from __future__ import annotations

import ast
import threading
from pathlib import Path

from selecta import flags

SRC = Path(__file__).resolve().parents[1] / "src" / "selecta"

# Threads that serve the whole process (or every account in turn), so they read the process
# flags or bind their own: carrying the first caller's answers into them would be wrong.
PROCESS_THREADS = {
    "api.py:watch_for_new_songs": "Desktop start-up watcher, not a request",
    "api.py:warm_up": "Desktop start-up warm-up, not a request",
    "api_common.py:self._work_through_asked": "one analysis queue shared by every ask",
    "billing/live_prices.py:self._refresh": "price cache shared by every account",
    "devstack/identity.py:deliver": "dev-only webhook delivery, no account flags",
    "catalog/server_lookups.py:run": "the maintenance service's lookups; the runner binds per job",
    "engine_store/harmonic_background.py:run": "scheduled sweep; the worker binds per job",
    "engine_store/seam_import.py:run": "start-up import of the library's seams",
    "engine_store/song_hashes.py:run": "start-up backfill of song hashes",
    "jobs.py:wait": "watches the parent process to exit with it",
    "lucy/cloud_routes.py:cloud_health.boot_check": "start-up model self-check",
    "observability/service_health_flush.py:self._run": "process health flusher",
    "persistence/listen.py:self._run": "the instance's LISTEN connection",
    "seam_recall.py:self._refresh_memory": "a cache shared by every request",
    "seam_worker.py:_tidy_once": "the seam worker's own upkeep",
    "seam_worker.py:_read_requests": "the seam worker's input reader",
    "storage/sandbox.py:<lambda>": "reads a child's output; runs no flagged code",
    "work/maintenance.py:self._run": "the maintenance loop",
    "workers/local_host.py:self._loop": "the local worker host's upkeep",
    "workers/local_host.py:watch": "watches the app process",
    "workers/runner.py:self._heartbeat": "lease heartbeat; runs no handler code",
    "workers/runner.py:self._loop": "the pool loop; each job binds its own answers",
}


def _threads() -> dict[str, str]:
    """Every `threading.Thread(target=...)` in the source: `file:target` to how it is wrapped."""
    found: dict[str, str] = {}
    for path in SRC.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = ast.unparse(node.func)
            if name not in {"threading.Thread", "Thread"}:
                continue
            target = next((kw.value for kw in node.keywords if kw.arg == "target"), None)
            if target is None:
                continue
            where = path.relative_to(SRC).as_posix()
            if (
                isinstance(target, ast.Call)
                and ast.unparse(target.func) == "flags.carry"
                and target.args
            ):
                found[f"{where}:{ast.unparse(target.args[0])}"] = "carried"
            else:
                text = "<lambda>" if isinstance(target, ast.Lambda) else ast.unparse(target)
                found[f"{where}:{text}"] = "plain"
    return found


def test_every_thread_carries_the_request_flags_or_is_a_process_thread():
    threads = _threads()
    plain = {key for key, how in threads.items() if how == "plain"}
    assert plain - set(PROCESS_THREADS) == set(), (
        "wrap these thread targets in flags.carry, or list them as process threads with why"
    )
    assert set(PROCESS_THREADS) - plain == set(), "stale PROCESS_THREADS entries"


def test_request_threads_are_carried():
    threads = _threads()
    for key in (
        "routes/exports.py:run",
        "routes/library.py:look_up_lyrics",
        "routes/library.py:settle_new_songs",
        "lucy/agent.py:self._thread",
        "lucy/cloud_agent.py:self._run",
    ):
        assert threads.get(key) == "carried", key


def test_a_carried_thread_reads_the_bound_answers_and_a_plain_one_does_not():
    flags.use("analysis.vocal_sense")
    seen: dict[str, bool] = {}

    with flags.bound({"analysis.vocal_sense": False}):
        carried = threading.Thread(
            target=flags.carry(
                lambda: seen.__setitem__("carried", flags.on("analysis.vocal_sense"))
            )
        )
        plain = threading.Thread(
            target=lambda: seen.__setitem__("plain", flags.on("analysis.vocal_sense"))
        )
        carried.start()
        plain.start()
        carried.join(5)
        plain.join(5)

    assert seen == {"carried": False, "plain": True}
