"""One lock per name (a song's cache folder, a workspace), forgotten once nobody holds it.

`KeyedLocks.of(name)` hands out the same `NamedLock` to every caller that asks while another
still holds a reference to it, so they take turns; when the last reference goes, the name is
dropped and the table never grows with names nobody uses. A caller keeps the lock it was given
for as long as it uses it: `with locks.of(name):`, or a local variable around acquire/release.

Until 6 Dec 2026 `song_audio` and `local_media.links` each kept a copy of this that returned the
inner `threading.Lock` and dropped the only strong reference to its holder, so the weak table
forgot the name at once and every caller got a lock of its own (tests/test_keyed_locks.py).
"""

from __future__ import annotations

import threading
import weakref


class NamedLock:
    """A `threading.Lock` that lives while a caller holds this object."""

    __slots__ = ("_lock", "__weakref__")

    def __init__(self) -> None:
        self._lock = threading.Lock()

    def acquire(self, blocking: bool = True, timeout: float = -1) -> bool:
        return self._lock.acquire(blocking, timeout)

    def release(self) -> None:
        self._lock.release()

    def locked(self) -> bool:
        return self._lock.locked()

    def __enter__(self) -> bool:
        return self._lock.acquire()

    def __exit__(self, *_exc: object) -> None:
        self._lock.release()


class KeyedLocks:
    def __init__(self) -> None:
        self._locks: weakref.WeakValueDictionary[str, NamedLock] = weakref.WeakValueDictionary()
        self._guard = threading.Lock()

    def of(self, name: str) -> NamedLock:
        with self._guard:
            held = self._locks.get(name)
            if held is None:
                held = NamedLock()
                self._locks[name] = held
            return held

    def __len__(self) -> int:
        return len(self._locks)
