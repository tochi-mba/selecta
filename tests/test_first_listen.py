"""T-20261126-aa2d and T-20261126-7a23: a first mix opens on a strong hand-off, by the planner's
own score, and the server says what it just analysed, newest first."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from helpers import song_from_track
from mix_helpers import _song_row, client  # noqa: F401
from synth import make_track

from selecta import db, flags
from selecta.api import create_app
from selecta.config import Settings
from selecta.planner.arc import target_energy
from selecta.planner.beam import _Riders, handoff_quality
from selecta.planner.vibes import BY_KEY, traits_of
from selecta.planner_core import first_listen
from selecta.planner_core.first_listen import OPENERS, seam_strengths, strong_opening


@pytest.fixture(scope="module")
def library(tmp_path_factory):
    """Eight analysed songs by eight artists, made once: enough to choose an opening among."""
    folder = tmp_path_factory.mktemp("first-listen")
    track = make_track(bpm=120, bars=64, seed=1)
    songs = []
    for i in range(8):
        song = song_from_track(folder, f"f{i}", track, genre="Pop")
        song.id = i + 1
        song.artist = f"Artist {i}"
        song.bpm = 118.0 + i
        song.energy = 0.3 + i * 0.05
        songs.append(song)
    return songs, traits_of(songs, {song.id: "2021" for song in songs})


def _pick(library):
    songs, traits = library
    return BY_KEY["pick"], songs, traits


def _shortlist(vibe, fits, traits):
    start = target_energy(0.0, vibe.arc, None)
    usable = [song for song in fits if song.exit_cues()] or fits
    return sorted(usable, key=lambda song: abs(traits[song.id].energy - start))[:OPENERS]


def test_the_opening_song_comes_from_the_planners_own_shortlist(library):
    vibe, fits, traits = _pick(library)
    chosen = strong_opening(fits, traits, vibe.arc)
    assert chosen in {song.id for song in _shortlist(vibe, fits, traits)}


def test_the_opening_song_is_the_one_with_the_strongest_hand_off_out_of_it(library, monkeypatch):
    vibe, fits, traits = _pick(library)
    shortlist = _shortlist(vibe, fits, traits)
    favourite = shortlist[-1]

    # only the score decides: the last of the shortlist wins once its hand-off rates highest
    def rated(a, _b, _riders):
        return 0.9 if a.id == favourite.id else 0.2

    monkeypatch.setattr(first_listen, "handoff_quality", rated)
    assert strong_opening(fits, traits, vibe.arc) == favourite.id
    # with every hand-off rated the same, the song nearest the start of the energy shape opens
    monkeypatch.setattr(first_listen, "handoff_quality", lambda *_: 0.5)
    assert strong_opening(fits, traits, vibe.arc) == shortlist[0].id


def test_nothing_is_chosen_when_there_is_nothing_to_choose_between(library):
    vibe, fits, traits = _pick(library)
    assert strong_opening(fits[:1], traits, vibe.arc) is None
    assert strong_opening([], traits, vibe.arc) is None


def test_seam_strengths_are_the_planners_own_hand_off_scores(library):
    _vibe, fits, _traits = _pick(library)
    order = fits[:4]
    strengths = seam_strengths(order)
    pairs = list(zip(order, order[1:], strict=False))
    assert [(one["from"], one["to"]) for one in strengths] == [(a.id, b.id) for a, b in pairs]
    riders = _Riders()
    for one, (a, b) in zip(strengths, pairs, strict=True):
        assert one["score"] == round(float(handoff_quality(a, b, riders)), 3)
    assert seam_strengths(order[:1]) == []


class _Planned:
    def __init__(self, song):
        self.song = song


def _fake_planner(monkeypatch, library, asked):
    """A planner that records the start it was given and plans the library's two songs."""
    songs, _traits = library
    monkeypatch.setattr("selecta.planner.vibes.eligible", lambda _v, _s, _t: songs[:8])

    def build(_vibe, _songs, _traits, _phrases, _count, start, **_more):
        asked.append(start)
        # ids 2 then 1: the two songs the test library holds
        return [_Planned(songs[1]), _Planned(songs[0])], {}

    monkeypatch.setattr("selecta.planner.vibes.build_vibe", build)
    monkeypatch.setattr(first_listen, "strong_opening", lambda *_args, **_more: songs[1].id)
    return songs


def test_a_first_build_opens_on_the_strong_song_and_says_each_hand_offs_score(
    client, monkeypatch, library  # noqa: F811
):
    asked: list = []
    songs = _fake_planner(monkeypatch, library, asked)
    answer = client.post("/api/vibes/pick/build?first=true")
    assert answer.status_code == 200, answer.text
    assert asked == [songs[1].id]
    body = answer.json()
    assert [item["song_id"] for item in body["mix"]] == [2, 1]
    riders = _Riders()
    assert body["first_listen"] == {
        "seams": [
            {
                "from": 2,
                "to": 1,
                "score": round(float(handoff_quality(songs[1], songs[0], riders)), 3),
            }
        ]
    }


def test_every_other_build_is_asked_for_and_answered_as_before(
    client, monkeypatch, library  # noqa: F811
):
    asked: list = []
    _fake_planner(monkeypatch, library, asked)
    plain = client.post("/api/vibes/pick/build")
    assert plain.status_code == 200, plain.text
    assert "first_listen" not in plain.json()
    # a start the member chose is never replaced
    client.post("/api/mix/clear")
    chosen = client.post("/api/vibes/pick/build?first=true&start=1")
    assert chosen.status_code == 200, chosen.text
    # a draft is not a first listen
    client.post("/api/vibes/pick/build?first=true&as_draft=true")
    assert asked == [None, 1, None]


def test_with_the_flag_off_a_first_build_is_an_ordinary_build(
    client, monkeypatch, library  # noqa: F811
):
    asked: list = []
    _fake_planner(monkeypatch, library, asked)
    with flags.bound({"mixes.first_peak": False}):
        answer = client.post("/api/vibes/pick/build?first=true")
    assert answer.status_code == 200, answer.text
    assert asked == [None]
    assert "first_listen" not in answer.json()


def test_songs_can_be_listed_most_recently_analysed_first(tmp_path):
    settings = Settings(tmp_path)
    conn = db.connect(settings.db_path)
    stamps = ((1, "2026-11-01 10:00:00"), (2, "2026-11-03 10:00:00"), (3, "2026-11-02 10:00:00"))
    for song_id, when in stamps:
        _song_row(conn, song_id, f"Artist {song_id}", f"Song {song_id}")
        conn.execute("UPDATE analysis SET analysed_at=? WHERE song_id=?", (when, song_id))
    conn.commit()
    conn.close()
    app = TestClient(create_app(settings, tmp_path / "no-web"))
    newest = app.get("/api/songs?state=ready&order=analysed&limit=2").json()
    assert [row["id"] for row in newest] == [2, 3]
    assert newest[0]["bpm"] == 120.0 and newest[0]["camelot"] == "8A"
    # any other order is by name, as before
    assert [row["id"] for row in app.get("/api/songs?state=ready").json()] == [1, 2, 3]
