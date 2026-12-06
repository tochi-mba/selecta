"""What a seam store remembers (`seams.SeamStore`): every transition it has made or failed, kept
in its history folder (`seam-history/<key>.json`, mirrored in the engine store's table with
`core.engine_store`), and the memory the planner learns from them (`SeamMemory`), with the
library's answers on Harmonic matches (`local_chord_answers`).

Reading the whole history walks every record on disk, which can take minutes on a big Windows
library, so the worker reads it again at most every `MEMORY_SECONDS` unless something was written
since, and the app's status counts it on one background thread (`remembered_count`). A record
written here is seen at once: `_remember` moves the revision on, so the next read scans again.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from pathlib import Path

from selecta import seam_mirror
from selecta.config import Settings
from selecta.engine_store.discovery import local_chord_answers
from selecta.planner.memory import SeamMemory

MEMORY_SECONDS = 300.0
STATUS_MEMORY_SECONDS = 300.0
"""Status polls never enumerate transition files; background refreshes are infrequent."""


class SeamRecall:
    """The history half of `seams.SeamStore`, which holds `settings` and `root` (its seams'
    folder) and calls `_start_recall` before anything is remembered."""

    settings: Settings
    root: Path

    def _start_recall(self) -> None:
        self._remembered: tuple[float, SeamMemory] | None = None
        self._memory_scan_lock = threading.Lock()
        self._memory_refresh_lock = threading.Lock()
        self._memory_refresh: threading.Thread | None = None
        self._memory_refresh_started = float("-inf")
        self._memory_revision = 0
        self._history_stamp: int | None = None
        self._records: dict[Path, tuple[tuple[int, int], dict]] = {}

    def _remember(self, state: dict) -> None:
        """Keep a seam's record in the history, where the memory reads it."""
        history = self.settings.home / "seam-history"
        history.mkdir(parents=True, exist_ok=True)
        target = history / f"{state['key']}.json"
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=history, suffix=".tmp", delete=False
        ) as stream:
            temporary = Path(stream.name)
            json.dump(state, stream)
        try:
            temporary.replace(target)
            seam_mirror.kept(self.settings, state, self.root / state["key"])  # core.engine_store
            # Internal writes must be reflected immediately, independent of the
            # longer cache TTL used to avoid expensive Windows disk walks.
            self._memory_revision += 1
            # Keep a usable last-known count while refreshing stale history.
            if self._remembered is not None:
                self._remembered = (0.0, self._remembered[1])
            self._memory_refresh_started = float("-inf")
        finally:
            temporary.unlink(missing_ok=True)

    def _current_history_stamp(self) -> int:
        """An O(1) hint for updates from the separately running render worker."""
        try:
            return (self.settings.home / "seam-history").stat().st_mtime_ns
        except OSError:
            return 0

    def remembered_count(self) -> tuple[int, bool]:
        """Non-blocking status count; refresh transition history on one background thread.

        The first request may return zero with pending=True, not a false claim
        that an empty library has no history. Subsequent requests use the latest
        snapshot while a slow refresh is in progress.
        """
        now = time.monotonic()
        snapshot = self._remembered
        pending = (
            snapshot is None
            or now - snapshot[0] >= STATUS_MEMORY_SECONDS
            or self._history_stamp != self._current_history_stamp()
        )
        if pending:
            with self._memory_refresh_lock:
                thread = self._memory_refresh
                if (
                    thread is None or not thread.is_alive()
                ) and now - self._memory_refresh_started >= STATUS_MEMORY_SECONDS:
                    self._memory_refresh_started = now
                    thread = threading.Thread(
                        target=self._refresh_memory, name="selecta-transition-memory", daemon=True
                    )
                    self._memory_refresh = thread
                    thread.start()
        return (len(snapshot[1].clean) if snapshot else 0, pending)

    def _refresh_memory(self) -> None:
        try:
            self.remembered(fresh=True)
        except Exception:
            # A background failure must not prevent the API responding; next
            # polling interval can retry and the regular memory path still raises.
            import logging

            logging.getLogger(__name__).exception("Refreshing transition memory failed")

    def remembered(self, fresh: bool = False) -> SeamMemory:
        """Load complete seam history only when needed; serialize expensive scans."""
        snapshot = self._remembered
        now = time.monotonic()
        if (
            not fresh
            and snapshot
            and now - snapshot[0] < MEMORY_SECONDS
            and self._history_stamp == self._current_history_stamp()
        ):
            return snapshot[1]
        with self._memory_scan_lock:
            snapshot = self._remembered
            now = time.monotonic()
            if (
                not fresh
                and snapshot
                and now - snapshot[0] < MEMORY_SECONDS
                and self._history_stamp == self._current_history_stamp()
            ):
                return snapshot[1]
            revision = self._memory_revision
            history_before = self._current_history_stamp()
            scan_started = time.monotonic()
            last_report = scan_started
            dev = os.environ.get("SELECTA_DEV_STARTUP") == "1"
            if dev:
                print("[MEMORY] Indexing saved transitions in the background...", flush=True)
            states: dict[str, dict] = {}
            records: dict[Path, tuple[tuple[int, int], dict]] = {}
            histories = (self.settings.home / "seam-history").glob("*.json")
            mirrored = seam_mirror.states(self.settings)  # the table, with core.engine_store on
            for meta in [*self.root.glob("*/seam.json"), *histories] if mirrored is None else []:
                try:
                    facts = meta.stat()
                    stamp = (facts.st_mtime_ns, facts.st_size)
                    known = self._records.get(meta)
                    state = (
                        known[1]
                        if known and known[0] == stamp
                        else json.loads(meta.read_text("utf-8"))
                    )
                except (OSError, ValueError):
                    continue
                if not isinstance(state, dict):
                    continue  # a file that isn't a record must not stop the whole scan
                records[meta] = (stamp, state)
                states.setdefault(state.get("key", str(meta)), state)
                if dev and time.monotonic() - last_report >= 10:
                    elapsed = time.monotonic() - scan_started
                    print(f"[MEMORY] Indexed {len(records)} files in {elapsed:.0f}s...", flush=True)
                    last_report = time.monotonic()
            memory = SeamMemory.from_states(states.values() if mirrored is None else mirrored)
            memory.learn_chord_answers(local_chord_answers(self.settings))
            self._records = records if mirrored is None else self._records
            # Writes that arrived during the scan force another refresh, rather
            # than treating a potentially stale snapshot as recently valid.
            history_after = self._current_history_stamp()
            stamp = (
                time.monotonic()
                if revision == self._memory_revision and history_before == history_after
                else 0.0
            )
            self._history_stamp = history_after
            self._remembered = (stamp, memory)
            if dev:
                elapsed = time.monotonic() - scan_started
                print(
                    f"[MEMORY] Indexed {len(records)} files; {len(memory.clean)} clean "
                    f"transitions in {elapsed:.1f}s.",
                    flush=True,
                )
            return memory


__all__ = ["MEMORY_SECONDS", "STATUS_MEMORY_SECONDS", "SeamRecall"]
