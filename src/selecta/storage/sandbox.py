"""Validate an uploaded file in a sandboxed child process before it can become a song (ADR-0398).

`probe_in_sandbox(path)` is `ingest.validate` for Cloud uploads. The API process only hashes the
file (a plain read); everything that parses it runs in a fresh Python child
(`selecta.storage.audio_check`) with:

- a wall-clock timeout, after which the child (and on POSIX its whole process group) is killed;
- on POSIX, caps on address space, CPU seconds, file writes and open files, set by the child
  on itself before it opens the file, inherited by the ffmpeg it may start;
- a cap on how much it may answer: more than `max_output_bytes` and it is killed;
- an isolated interpreter (`-I`), a scrubbed environment, single-threaded maths libraries, and
  its working directory in the upload's own temporary folder.

One API process runs only `checks_at_once()` children at a time (`storage.upload_check_queue`,
three unless `SELECTA_UPLOAD_CHECKS_AT_ONCE` says otherwise); further checks wait their turn.
A child and the ffmpeg it may start hold 43 to 50 MB while they decode (measured on Windows,
2026-11-30), every request thread could start one, and a burst of uploads took a 512 MB
instance down. Waiting changes no answer, only when it comes. A check that has waited
`SELECTA_UPLOAD_CHECK_WAIT_S` (45 seconds) without a turn raises `Busy`, which is not a verdict
on the file: the route answers 429 `upload_check_busy`, the upload stays completed and
unchecked, and the uploader asks again. Nothing is ever kept without its check. How many checks
wait and run, how long each waited and how many were `Busy` are counted in memory for the staff
console's Service health page (`observability.service_health`).

A crash, a kill, a garbled answer or a timeout all reject the file, so the worst a hostile file
can do is be refused. Every refusal is `audio_check.Rejected` with a stable `code`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

from selecta.storage.audio_check import (
    EMPTY,
    FAILED,
    MESSAGES,
    TIMEOUT,
    TOO_LARGE,
    Limits,
    Rejected,
)
from selecta.storage.r2 import file_sha256
from selecta.storage.uploads import Probe

DEFAULT_LIMITS = Limits()
QUEUE_FLAG = "storage.upload_check_queue"
CHECKS_AT_ONCE_ENV = "SELECTA_UPLOAD_CHECKS_AT_ONCE"
DEFAULT_CHECKS_AT_ONCE = 3
CHECK_WAIT_ENV = "SELECTA_UPLOAD_CHECK_WAIT_S"
DEFAULT_CHECK_WAIT_S = 45.0
BUSY_CODE = "upload_check_busy"
BUSY_RETRY_AFTER_S = 5


class Busy(Exception):
    """Every check slot stayed taken for the whole wait. Says nothing about the file."""

    code = BUSY_CODE
    retry_after_s = BUSY_RETRY_AFTER_S

    def __init__(self) -> None:
        super().__init__("Lots of songs are being checked right now. Trying again shortly.")


def _setting(name: str, default: float) -> float:
    """A number from the environment that is zero or more; anything else is the default."""
    raw = os.environ.get(name, "").strip()
    try:
        value = float(raw) if raw else default
    except ValueError:
        return default
    return value if value >= 0 and value == value else default


def checks_at_once() -> int:
    """How many check children one API process runs at a time; 0 means no bound, and so does
    the flag being off. Three keeps the children under about 150 MB together beside an API
    process of about 190 MB, and is more than one browser's uploader asks for (two files at
    once), so a member uploading alone never waits."""
    from selecta import flags

    if not flags.on(QUEUE_FLAG):
        return 0
    return int(_setting(CHECKS_AT_ONCE_ENV, DEFAULT_CHECKS_AT_ONCE))


def check_wait_s() -> float:
    """How long one check waits for its turn before it is `Busy`."""
    return _setting(CHECK_WAIT_ENV, DEFAULT_CHECK_WAIT_S)


_slots_lock = threading.Lock()
_slots: tuple[int, threading.BoundedSemaphore] | None = None


def _slots_for(count: int) -> threading.BoundedSemaphore:
    """The process's one set of slots. A different count (a test, or the flag switched) starts a
    fresh set; checks already running finish against the set they took their slot from."""
    global _slots
    with _slots_lock:
        if _slots is None or _slots[0] != count:
            _slots = (count, threading.BoundedSemaphore(count))
        return _slots[1]


@contextmanager
def check_slot() -> Iterator[None]:
    """Hold one of the process's check slots. Waits while they are all taken; `Busy` when the
    wait runs out."""
    from selecta.observability.service_health import RECORDER  # the Service health page

    count = checks_at_once()
    began = RECORDER.check_waiting()
    if count <= 0:
        RECORDER.check_waited(began, True)
        try:
            yield
        finally:
            RECORDER.check_done()
        return
    slots = _slots_for(count)
    got_turn = slots.acquire(timeout=check_wait_s())
    RECORDER.check_waited(began, got_turn)
    if not got_turn:
        raise Busy
    try:
        yield
    finally:
        slots.release()
        RECORDER.check_done()


CHILD = ("-I", "-m", "selecta.storage.audio_check")
# What the child may see of our environment: enough to start Python and find ffmpeg.
PASSED_ENV = ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "LANG", "LC_ALL")
SINGLE_THREADED = {
    "OPENBLAS_NUM_THREADS": "1",
    "OMP_NUM_THREADS": "1",
    "MKL_NUM_THREADS": "1",
    "PYTHONDONTWRITEBYTECODE": "1",
}


def _environment() -> dict[str, str]:
    env = {name: os.environ[name] for name in PASSED_ENV if name in os.environ}
    env.update(SINGLE_THREADED)
    return env


def _start(command: Sequence[str], cwd: Path) -> subprocess.Popen[bytes]:
    options: dict = {}
    if os.name == "posix":
        options["start_new_session"] = True  # its own process group, so a kill takes ffmpeg too
    else:
        options["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(
            subprocess, "CREATE_NO_WINDOW", 0
        )
    return subprocess.Popen(
        list(command),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        cwd=str(cwd),
        env=_environment(),
        **options,
    )


def _kill(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    if os.name == "posix":
        import signal

        try:
            os.killpg(process.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            process.kill()
    else:
        process.kill()


def run_child(path: Path, limits: Limits, command: Sequence[str] | None = None, *,
              tags_only: bool = False) -> dict:
    """Run one check in a child and return its answer; `Rejected` if it misbehaved. With
    `tags_only` the child reads only the file's own names (`audio_check.read_tags`)."""
    command = list(command) if command else [sys.executable, *CHILD]
    asked: dict[str, object] = {"path": str(path), "limits": limits.to_json()}
    if tags_only:
        asked["tags_only"] = True
    request = json.dumps(asked).encode()
    process = _start(command, path.parent)
    assert process.stdin is not None and process.stdout is not None
    captured: list[bytes] = []
    reader = threading.Thread(
        target=lambda: captured.append(process.stdout.read(limits.max_output_bytes + 1)),
        daemon=True,
    )
    reader.start()
    started = time.monotonic()
    try:
        try:
            process.stdin.write(request)
            process.stdin.close()
        except OSError:
            pass  # it died before reading; its answer (or lack of one) says why
        reader.join(limits.timeout_s)
        if reader.is_alive():
            raise Rejected(TIMEOUT)
        output = captured[0] if captured else b""
        if len(output) > limits.max_output_bytes:
            raise Rejected(FAILED)
        remaining = max(0.1, limits.timeout_s - (time.monotonic() - started))
        try:
            process.wait(remaining)
        except subprocess.TimeoutExpired as error:
            raise Rejected(TIMEOUT) from error
    finally:
        _kill(process)
        process.wait()
        reader.join(5)
        process.stdout.close()
    try:
        answer = json.loads(output.decode("utf-8").strip().splitlines()[-1])
    except (UnicodeDecodeError, ValueError, IndexError) as error:
        raise Rejected(FAILED) from error  # killed by a limit, or crashed before answering
    if not isinstance(answer, dict):
        raise Rejected(FAILED)
    return answer


EXPLICIT_TAGS = ("explicit", "clean", "unknown")


def _isrc(value: object) -> str | None:
    """Only a well-formed ISRC crosses back from the sandbox."""
    from selecta.business.isrc_tags import normalise

    return normalise(value) if isinstance(value, str) else None


TAG_LIMITS = {"title": 512, "artist": 512, "album": 512, "genre": 128, "year": 32}


def _tags(value: object) -> dict[str, str] | None:
    """Only short, printable words under the names we know cross back from the sandbox."""
    if not isinstance(value, dict):
        return None
    found = {}
    for name, limit in TAG_LIMITS.items():
        text = value.get(name)
        if not isinstance(text, str):
            continue
        text = " ".join("".join(ch for ch in text if ch.isprintable()).split())[:limit]
        if text:
            found[name] = text
    return found or None


def probe_in_sandbox(
    path: Path, limits: Limits = DEFAULT_LIMITS, *, command: Sequence[str] | None = None,
    known: tuple[int, str] | None = None,
) -> Probe:
    """The `Probe` for a staged upload, or `Rejected` with the reason. `known` is the file's
    size and SHA-256 when the caller hashed it as it wrote it (the API's download does), so the
    file isn't read a second time just to hash it."""
    path = Path(path)
    size, digest = known if known is not None else file_sha256(path)
    if size == 0:
        raise Rejected(EMPTY)
    if size > limits.max_file_bytes:
        raise Rejected(TOO_LARGE)
    with check_slot():
        answer = run_child(path, limits, command)
    if not answer.get("ok"):
        code = answer.get("code")
        raise Rejected(code if code in MESSAGES else FAILED)
    try:
        return Probe(
            str(answer["format"]),
            float(answer["duration_s"]),
            int(answer["sample_rate"]),
            int(answer["channels"]),
            digest,
            size,
            explicit_tag=tag if (tag := answer.get("explicit_tag")) in EXPLICIT_TAGS else None,
            isrc_tag=_isrc(answer.get("isrc_tag")),
            tags=_tags(answer.get("tags")),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise Rejected(FAILED) from error


def tags_in_sandbox(path: Path, limits: Limits = DEFAULT_LIMITS, *,
                    command: Sequence[str] | None = None) -> dict[str, str] | None:
    """A stored song's own names, read by the same sandboxed child and limits as an upload's
    check, without decoding it (`storage.name_from_tags`): None when it has none, `Rejected`
    when the child refused the file or misbehaved, `Busy` when no check slot came free."""
    with check_slot():
        answer = run_child(Path(path), limits, command, tags_only=True)
    if not answer.get("ok"):
        code = answer.get("code")
        raise Rejected(code if code in MESSAGES else FAILED)
    return _tags(answer.get("tags"))


__all__ = [
    "Busy",
    "DEFAULT_LIMITS",
    "Limits",
    "Rejected",
    "check_slot",
    "checks_at_once",
    "probe_in_sandbox",
    "run_child",
    "tags_in_sandbox",
]
