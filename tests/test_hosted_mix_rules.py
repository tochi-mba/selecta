"""Two rules of the hosted mix found on staging on 2026-11-25.

- One copy of a song per mix: the customer uploaded "Call on Me" twice and the plan used it at
  positions 1 and 4 (to-do T-20261125-ed08). `hosted_render.one_per_recording` keeps the first
  upload of each recording, by the local catalogue's duplicate rule (ADR-0469 amendment 2).
- An honest time left: the card said "Under a minute left" for several minutes while blends
  took 1.5 to 2 minutes each (to-do T-20261125-3985). `hosted_estimate.mix_estimate`, which also
  counts the other accounts sharing the pool (T-20261125-7aac).
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from test_cloud_jobs_support import make_store

from selecta import hosted_estimate, hosted_render
from selecta.persistence import transaction
from selecta.scheduling.policy import Lane
from selecta.work.enqueue import JobSpec


def _song(n: int, sha: str, name: str | None, duration: float | None = 200.0) -> dict:
    return {"id": f"asset-{n}", "sha256": sha * 64, "display_name": name, "duration_s": duration}


def _kept(songs: list[dict]) -> list[str]:
    return [song["id"] for song, _key in hosted_render.one_per_recording(
        [(song, f"key-{song['id']}") for song in songs])]


def test_two_copies_of_one_file_are_planned_once():
    songs = [_song(1, "a", "Eric Prydz - Call on Me.mp3"), _song(2, "b", "Other - Song.mp3"),
             _song(3, "a", "Eric Prydz - Call on Me (1).mp3")]
    assert _kept(songs) == ["asset-1", "asset-2"]


def test_another_file_of_the_same_recording_is_planned_once():
    """Same title and artist (case, spacing and track number aside), length within 3 s."""
    songs = [_song(1, "a", "001. Eric Prydz - Call on Me.mp3", 171.0),
             _song(2, "b", "eric prydz -  call on me.flac", 172.5),
             _song(3, "c", "016. Eric Prydz - Call on Me.mp3", None)]
    assert _kept(songs) == ["asset-1"]


def test_a_remix_or_extended_mix_of_another_length_is_its_own_song():
    songs = [_song(1, "a", "Eric Prydz - Call on Me.mp3", 171.0),
             _song(2, "b", "Eric Prydz - Call on Me.mp3", 330.0)]
    assert _kept(songs) == ["asset-1", "asset-2"]


def test_files_without_an_artist_in_their_name_are_never_grouped_by_name():
    songs = [_song(1, "a", "Untitled.mp3"), _song(2, "b", "Untitled.mp3"), _song(3, "c", None),
             _song(4, "d", None)]
    assert _kept(songs) == ["asset-1", "asset-2", "asset-3", "asset-4"]


def test_every_upload_names_the_first_upload_of_its_recording():
    """`songs_status` turns this into `same_recording_as`, so the Library can say so."""
    songs = [_song(1, "a", "A - One.mp3", 180.0), _song(2, "b", "A - One.flac", 181.0),
             _song(3, "a", "copy.mp3"), _song(4, "c", "A - One (Extended).mp3", 300.0)]
    assert hosted_render.recording_of(songs) == {
        "asset-1": "asset-1", "asset-2": "asset-1", "asset-3": "asset-1", "asset-4": "asset-4"}


def test_title_and_artist_are_read_from_the_file_name_as_an_import_reads_them():
    assert hosted_render.title_artist("001. Morgan Wallen - Last Night.mp3") == (
        "Last Night", "Morgan Wallen")
    assert hosted_render.title_artist("Last Night.mp3") == ("Last Night", "")


# --- the estimate ---------------------------------------------------------------------------


def _durations(by_type=None, by_style=None) -> hosted_estimate.Durations:
    found = object.__new__(hosted_estimate.Durations)
    found.first_guess = {"analyse.song": 20.0}
    found.by_type = by_type or {}
    found.by_style = by_style or {}
    return found


def _job(kind: str, state: str, *, style=None, created=0.0, started=None):
    return SimpleNamespace(type=kind, state=state, input_ref={"style": style}, created_at=created,
                           started_at=started)


@pytest.fixture
def live(monkeypatch):
    found: list = []
    monkeypatch.setattr(hosted_estimate, "live_jobs", lambda *_args: found)
    return found


def _estimate(durations, *, slots=1, now=1_000.0, later=(), others=(), in_turn=()):
    return hosted_estimate.mix_estimate(None, "ws", durations, slots=slots, now=now,
                                        later_seams=later, others=others, in_turn=in_turn)


def test_transition_times_are_measured_per_planned_move(live):
    durations = _durations(by_type={"seam.render": [40.0, 40.0, 150.0, 160.0]},
                           by_style={"cut_on_one": [40.0, 40.0], "blend": [150.0, 160.0, 170.0]})
    assert durations.expected("seam.render", "blend") == 160.0
    assert durations.expected("seam.render", "cut_on_one") == 40.0
    # a move not seen here yet: this workspace's transitions in general
    assert durations.expected("seam.render", "echo_out") == 150.0
    # nothing measured yet: a first guess by kind, a cut far quicker than a blend
    fresh = _durations()
    assert fresh.expected("seam.render", "cut_on_one") < fresh.expected("seam.render", "blend")
    assert fresh.expected("analyse.song") == 20.0


def test_running_and_queued_jobs_are_laid_onto_the_workers_slots(live):
    durations = _durations(by_style={"blend": [120.0], "cut_on_one": [40.0]})
    live.extend([
        _job("seam.render", "running", style="blend", created=0.0, started=940.0),  # 60 s left
        _job("seam.render", "queued", style="blend", created=1.0),
        _job("seam.render", "queued", style="cut_on_one", created=2.0),
    ])
    one = _estimate(durations, slots=1)
    assert one == {"estimate_s": 60 + 120 + 40, "estimate_why": None,
                   "work": {"queued": 2, "running": 1, "slots": 1}}
    # two workers: the blend starts now, the cut when the running one ends
    assert _estimate(durations, slots=2)["estimate_s"] == 120
    # hand-offs still waiting for their analysis count as transitions to come
    assert _estimate(durations, slots=1, later=["cut_on_one"])["estimate_s"] == 260


def test_hand_offs_waiting_their_turn_are_made_one_after_another(live):
    """T-20261204-5237: with planner.mix_variety each hand-off is asked for once the one before
    it has its answer, so a mix's transitions run back to back however many workers there are,
    and the estimate says so."""
    durations = _durations(by_style={"blend": [120.0], "cut_on_one": [40.0]})
    live.append(_job("seam.render", "running", style="blend", created=0.0, started=940.0))
    # the running one has 60 s left; then each waiting one in turn, never side by side
    found = _estimate(durations, slots=4, in_turn=["blend", "cut_on_one", None])
    assert found["estimate_s"] == 60 + 120 + 40 + 150
    assert found["work"] == {"queued": 3, "running": 1, "slots": 4}
    # without variety the same three, waiting for analysis, share the four slots
    assert _estimate(durations, slots=4, later=["blend", "cut_on_one", None])["estimate_s"] == 150
    # nothing running or queued yet: the chain alone, still back to back
    live.clear()
    assert _estimate(durations, slots=2, in_turn=["cut_on_one", "cut_on_one"])["estimate_s"] == 80


def test_no_estimate_once_a_running_job_has_outrun_its_measured_time(live):
    """The staging case: a blend measured (or guessed) at 25 s still running minutes later."""
    live.append(_job("seam.render", "running", style="blend", started=1_000.0 - 200.0))
    found = _estimate(_durations(by_style={"blend": [120.0]}))
    assert (found["estimate_s"], found["estimate_why"]) == (None, "overrunning")


def test_no_estimate_without_a_worker_or_while_the_workers_are_on_other_work(live):
    live.append(_job("seam.render", "queued", style="cut_on_one", created=0.0))
    durations = _durations(by_style={"cut_on_one": [40.0]})
    assert _estimate(durations, slots=0)["estimate_why"] == "no_worker"
    # queued for 1,000 s with nothing of ours running: the 40 s guess is already wrong
    assert _estimate(durations, slots=1)["estimate_why"] == "busy"
    assert _estimate(durations, slots=1, now=60.0)["estimate_s"] == 40


def test_nothing_left_is_zero(live):
    assert _estimate(_durations())["estimate_s"] == 0


def test_each_account_with_work_gets_an_equal_part_of_the_pool():
    share = hosted_estimate.share_of
    assert share(4, []) == 4.0
    assert share(4, [10]) == 2.0  # two accounts with plenty to do: half each
    assert share(4, [10, 10, 10]) == 1.0
    assert share(4, [1]) == 3.0  # one wanting a single slot takes just that
    assert share(4, [1, 10]) == 1.5  # 3 left for the two still wanting more
    assert share(1, [5]) == 0.5


def test_other_accounts_on_the_pool_slow_the_estimate(live):
    """T-20261125-7aac: only this workspace's jobs were laid onto the pool, so with other
    accounts' work on it the estimate said too little, or `busy` instead of a time."""
    durations = _durations(by_style={"cut_on_one": [40.0]})
    live.extend([_job("seam.render", "queued", style="cut_on_one", created=990.0),
                 _job("seam.render", "queued", style="cut_on_one", created=991.0)])
    assert _estimate(durations, slots=2)["estimate_s"] == 40
    # another account with plenty queued: a slot each
    assert _estimate(durations, slots=2, others=[8])["estimate_s"] == 80
    # half of one slot: each cut takes twice as long
    assert _estimate(durations, slots=1, others=[8])["estimate_s"] == 160
    # an account with one job takes only its slot
    assert _estimate(durations, slots=3, others=[1])["estimate_s"] == 40


def test_waiting_behind_other_accounts_is_a_time_not_busy(live):
    live.append(_job("seam.render", "queued", style="cut_on_one", created=880.0))  # 120 s ago
    durations = _durations(by_style={"cut_on_one": [40.0]})
    assert _estimate(durations, slots=1)["estimate_why"] == "busy"  # 120 s > 2 x 40 s
    found = _estimate(durations, slots=1, others=[3])  # half the slot: 120 s < 2 x 80 s
    assert (found["estimate_s"], found["estimate_why"]) == (80, None)


def test_other_accounts_are_counted_by_a_system_read_as_numbers_alone(sqlite_engine):
    store = make_store(sqlite_engine)
    for workspace, count in (("ws", 2), ("ws-b", 3), ("ws-c", 1)):
        for n in range(count):
            store.enqueue(JobSpec(workspace, "seam.render", input_ref={"n": n}))
    store.enqueue(JobSpec("ws-d", "seam.render", lane=Lane.SPECULATIVE))  # spare time
    store.enqueue(JobSpec("ws-e", "song.tags"))  # another pool
    with transaction(sqlite_engine) as system:
        assert sorted(hosted_estimate.others_on_pool(system, "cpu-heavy", "ws")) == [1, 3]
