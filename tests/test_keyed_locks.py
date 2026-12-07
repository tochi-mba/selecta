"""One lock per name, shared while anyone holds it (selecta/keyed_locks.py).

Until 6 Dec 2026 the song cache (`song_audio`) and the lyrics lookups (`local_media.links`) each
kept a copy that handed out a fresh lock on every call, so two encodes of one song, or two
lookups for one workspace, never took turns."""

from __future__ import annotations

import threading

from selecta import song_audio
from selecta.keyed_locks import KeyedLocks
from selecta.local_media import links


def test_callers_asking_for_one_name_while_it_is_held_get_one_lock():
    locks = KeyedLocks()
    first = locks.of("song")
    assert locks.of("song") is first
    assert locks.of("other") is not first
    with first:
        assert not locks.of("song").acquire(blocking=False)


def test_a_name_nobody_holds_is_forgotten():
    locks = KeyedLocks()
    held = locks.of("song")
    assert len(locks) == 1
    del held
    assert len(locks) == 0


def test_the_song_cache_and_the_lyrics_lookup_take_turns_per_name():
    for lock_of in (song_audio._lock, links._lookup_lock):
        held = lock_of("one")
        with held:
            assert not lock_of("one").acquire(blocking=False)
            other = lock_of("two")
            assert other.acquire(blocking=False)
            other.release()


def test_two_threads_with_one_name_never_overlap():
    locks = KeyedLocks()
    inside, most = [0], [0]
    guard = threading.Lock()

    def work() -> None:
        for _ in range(200):
            with locks.of("song"):
                with guard:
                    inside[0] += 1
                    most[0] = max(most[0], inside[0])
                with guard:
                    inside[0] -= 1

    threads = [threading.Thread(target=work) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert most[0] == 1
