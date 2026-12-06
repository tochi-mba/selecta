"""Song edits (`planner.song_edits`): the planner's rules, the join on samples, the route, and the
exports that play an edit as it was heard.

The planner reads bar likeness from each bar's timbre and harmony, so the songs here are built
with one exact sound per part (every verse bar alike, every chorus bar alike, and so on): a cut
from one part's end lands where the same parts meet again. The join's numbers are the ones
`web/src/engine/playMap.test.ts` holds `editedChannels` to, on the same integer-built signal.
"""

from __future__ import annotations

import hashlib
import math
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

from selecta import flags
from selecta.analysis.song import SongInfo
from selecta.cloud_brain import edits_routes
from selecta.planner_core import song_edits
from selecta.planner_core.song_edits import MATCH, PlayMap, Recent, plan_edits
from selecta.render import edited_native
from selecta.workers import export_join
from selecta.workers.context import InputInvalid

ON = {song_edits.FLAG: True}
RATE = 44_100

# --- Synthetic songs ----------------------------------------------------------------------------

HIPHOP = [  # (start bar, end bar, label, group)
    (0, 4, "intro", 0), (4, 20, "verse", 1), (20, 28, "chorus", 2), (28, 44, "verse", 1),
    (44, 52, "chorus", 2), (52, 68, "verse", 1), (68, 76, "chorus", 2), (76, 84, "outro", 3),
]


def _song(parts=HIPHOP, *, bpm: float = 90.0, family: str = "hiphop", genre: str | None = None,
          song_id: int = 1) -> SongInfo:
    """A song whose bars sound exactly like the other bars of their part and nothing else."""
    bars = parts[-1][1]
    period = 60.0 / bpm
    beats = 0.1 + period * np.arange(bars * 4 + 4)
    chroma = np.zeros((bars, 12))
    mfcc = np.zeros((bars, 20))
    sections = []
    for start, end, label, group in parts:
        chroma[start:end, group] = 1.0
        mfcc[start:end, 1 + group] = 10.0
        sections.append({"start_bar": start, "end_bar": end, "label": label, "group": group})
    return SongInfo(
        id=song_id, path=f"synthetic/{song_id}.wav", artist="Synthetic", title=f"song {song_id}",
        genre=genre, family=family, duration=float(beats[-1] + period), bpm=bpm, beats=beats,
        bar_starts=np.arange(0, bars * 4, 4), beats_per_bar=4, constant_tempo=True,
        grid_confidence=1.0, sections=sections, camelot="8A", key_confidence=0.5, lufs=-14.0,
        peak_db=-3.0, energy=0.5, energy_bars=np.full(bars, 0.5),
        low_share_bars=np.full(bars, 0.3), lines=[], vocals_known=False,
        chroma_bars=chroma, mfcc_bars=mfcc,
    )


def _bar(song: SongInfo, second: float) -> int:
    return int(np.argmin(np.abs(song.bar_times - second)))


# --- The planner --------------------------------------------------------------------------------


def test_with_the_flag_off_every_song_plays_straight():
    song = _song()
    with flags.bound({song_edits.FLAG: False}):
        assert plan_edits(song, 0.0, song.bar_times[76]) is None


def test_a_long_hiphop_song_is_cut_toward_its_length_on_matching_downbeats():
    song = _song()
    entered, leave = 0.0, float(song.bar_times[76])
    with flags.bound(ON):
        found = plan_edits(song, entered, leave)
    assert found is not None
    spans = found.spans
    # the first span starts where the seam in handed over, the last ends where the seam out begins
    assert spans[0][0] == entered and spans[-1][1] == pytest.approx(leave)
    assert 1 <= len(found.joins) <= song_edits.MAX_JOINS
    # shorter, and nearer the family's 45 to 80 seconds than playing it straight
    assert song_edits.MIN_PLAYED_S <= found.heard < leave - entered
    assert abs(found.heard - 80.0) < abs((leave - entered) - 80.0)
    bar_seconds = 4 * song.period
    for join, (_, cut_at), (land_at, _) in zip(found.joins, spans, spans[1:], strict=False):
        assert join.kind == "skip"
        assert join.match >= MATCH
        # each join is on a downbeat of the 4-bar grid, in the same place of its phrase
        assert song.bar_times[join.from_bar] == pytest.approx(cut_at)
        assert song.bar_times[join.to_bar] == pytest.approx(land_at)
        assert join.from_bar % 4 == 0 and join.to_bar % 4 == 0
        # never lands in the part it just played
        played, landed = song.section_at(join.from_bar - 1), song.section_at(join.to_bar)
        assert played["label"] != landed["label"] and played["group"] != landed["group"]
    for start, end in spans:
        assert end - start >= song_edits.MIN_SPAN_BARS * bar_seconds - 1e-6
    # the last chorus before the exit (bars 68 to 76) is heard whole
    last = spans[-1]
    assert last[0] <= song.bar_times[68] + 1e-6 and last[1] >= song.bar_times[76] - 1e-6


def test_a_family_with_no_length_plays_straight_unless_it_runs_very_long():
    song = _song(family="pop")
    with flags.bound(ON):
        assert plan_edits(song, 0.0, float(song.bar_times[76])) is None


def test_a_stretch_under_thirty_seconds_or_without_parts_plays_straight():
    song = _song()
    with flags.bound(ON):
        assert plan_edits(song, 10.0, 39.0) is None
        bare = _song()
        bare.sections = []
        assert plan_edits(bare, 0.0, float(bare.bar_times[76])) is None


def test_the_length_aimed_for_moves_away_from_the_last_songs():
    song = _song()
    leave = float(song.bar_times[76])
    with flags.bound(ON):
        after_short = plan_edits(song, 0.0, leave, recent=[50.0])
        after_long = plan_edits(song, 0.0, leave, recent=[78.0])
    assert after_short is not None and after_long is not None
    assert after_short.heard >= after_long.heard


def test_a_play_map_goes_to_json_and_back():
    found = PlayMap(((0.0, 10.0), (20.0, 40.0)), (song_edits.Join("skip", 4, 8, 0.91),))
    data = found.to_json()
    assert data["spans"] == [[0.0, 10.0], [20.0, 40.0]] and data["heard"] == 30.0
    assert PlayMap.from_json(data) == found


def test_recent_lengths_are_kept_as_the_browser_keeps_them():
    song = _song()
    leave = float(song.bar_times[76])
    recent = Recent()
    recent.note("a", 70.0)
    recent.note("b", 120.0)
    recent.note("b", 110.0)  # the same song again replaces its own last length
    assert recent.before("c") == [70.0, 110.0]
    assert recent.before("a") == [110.0]
    for index in range(30):
        recent.note(f"s{index}", float(index))
    assert len(recent.before("x")) == song_edits.RECENT_MOST
    with flags.bound(ON):
        asked = Recent()
        assert asked.ask(song, "1", 0.0, 20.0) is None and asked.before("2") == []
        found = asked.ask(song, "1", 0.0, leave)
    assert found is not None
    assert asked.before("2") == [pytest.approx(found.heard)]


# --- The join on samples ------------------------------------------------------------------------


def _signal(frames: int) -> np.ndarray:
    """Exact in float32 in both languages (playMap.test.ts builds the same)."""
    k = np.arange(frames)
    return np.stack([((k * 7919 + c * 104729) % 2001 - 1000) / 1000 for c in (0, 1)],
                    axis=1).astype(np.float32)


PARITY_SPANS = [(0.5, 1.0), (2.0, 2.5), (1.5, 3.0)]
PARITY = {  # heard sample: (left, right), as editedChannels gives them
    0: (0.3440000116825104, -0.9800000190734863),
    32854: (-0.8510000109672546, -0.17399999499320984),
    32855: (-0.9352184534072876, -0.2605774998664856),
    33074: (0.20734596252441406, -0.25518903136253357),
    33075: (0.08555993437767029, -0.37193816900253296),
    33295: (-0.944563090801239, -0.2663584351539612),
    33296: (0.972000002861023, -0.35199999809265137),
    54905: (-0.876442015171051, -0.19823744893074036),
    55125: (-0.3577960431575775, -0.8152941465377808),
    55225: (0.48795047402381897, -0.43422219157218933),
    110249: (-0.1379999965429306, 0.5389999747276306),
}


def test_an_edit_on_samples_is_the_browsers_sample_for_sample():
    made = edited_native.edited(_signal(3 * RATE), RATE, PARITY_SPANS, 0.25, 2.75)
    # exactly the spans laid end to end: 0.25 to 1.0, 2.0 to 2.5, 1.5 to 2.75
    assert made.shape == (33075 + 22050 + 55125, 2)
    for index, (left, right) in PARITY.items():
        assert (float(made[index, 0]), float(made[index, 1])) == (left, right), index
    assert float(np.sum(made.astype(np.float64))) == pytest.approx(5.44324847694952, abs=1e-6)


def test_a_join_is_ten_ms_of_equal_power_centred_on_the_downbeat():
    n = edited_native.ramp_samples(RATE)
    assert (n, edited_native.ramp_samples(48_000)) == (441, 480)
    out, into = edited_native.equal_power(n)
    # equal power at every sample: the two gains' squares add to one
    assert np.allclose(out.astype(np.float64) ** 2 + into.astype(np.float64) ** 2, 1.0, atol=1e-6)
    assert out[0] > 0.99 and into[-1] > 0.99 and out[n // 2] == pytest.approx(math.sqrt(0.5),
                                                                              abs=0.01)
    ones = np.ones((RATE, 2), np.float32)
    joined = edited_native.edited(ones, RATE, [(0.0, 0.5), (0.25, 1.0)], 0.0, 1.0)
    assert joined.shape[0] == RATE // 2 + 3 * RATE // 4
    # a steady sound through an equal-power join rises by at most 3 dB at its middle
    assert float(joined.max()) <= math.sqrt(2) + 1e-6 and float(joined.min()) >= 1.0 - 1e-6


def test_seam_joins_overlap_the_clip_and_keep_every_part_its_length():
    n = edited_native.seam_samples(RATE)
    assert n == 1323
    a, clip, b = (np.full((RATE, 2), value, np.float32) for value in (1.0, 0.5, 0.25))
    joined = edited_native.overlap_join([a, clip, b], [(n, edited_native.LINEAR)] * 2)
    assert joined.shape[0] == 3 * RATE - 2 * n
    down, up = edited_native.linear(n)
    assert (down[0], down[-1], up[0], up[-1]) == (1.0, 0.0, 0.0, 1.0)
    assert float(joined[RATE - n, 0]) == 1.0 and float(joined[RATE - 1, 0]) == 0.5


# --- The hosted export --------------------------------------------------------------------------


class World:
    def __init__(self, tmp_path: Path):
        self.tmp = tmp_path
        self.files: dict[str, Path] = {}
        self.published: dict = {}
        scratch = tmp_path / "scratch"
        scratch.mkdir()
        self.ctx = SimpleNamespace(scratch=scratch, store=object(), check_in=lambda: None,
                                   progress=lambda d, t=None: None,
                                   open_input=self.open_input, publish=self.publish)

    def add(self, key: str, steps: np.ndarray, rate: int = RATE) -> dict:
        path = self.tmp / f"{key}.flac"
        sf.write(str(path), steps.astype(np.int32) << 8, rate, subtype="PCM_24", format="FLAC")
        self.files[key] = path
        return {"key": key, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}

    def open_input(self, key):
        import contextlib

        @contextlib.contextmanager
        def opened():
            yield self.files[key]

        return opened()

    def publish(self, kind, input_hash, source, name, provenance=None):
        self.published = {"path": Path(source), "input_hash": input_hash}
        return SimpleNamespace(keys=[f"w/ws/{kind}/{input_hash}/a/{name}"], checksum="c" * 64,
                               size_bytes=Path(source).stat().st_size)

    def export(self, timeline):
        result = export_join.render_export(SimpleNamespace(input_ref={"timeline": timeline}),
                                           self.ctx)
        audio, _ = sf.read(str(self.published["path"]), dtype="int32", always_2d=True)
        return result, (audio >> 8).astype(np.float64) / (1 << 23)


def _steps(frames: int, seed: int) -> np.ndarray:
    return np.random.default_rng(seed).integers(-(1 << 21), 1 << 21, (frames, 2))


def test_the_export_crossfades_seams_and_edits_as_the_player_does(tmp_path):
    world = World(tmp_path)
    song, clip, other = _steps(4 * RATE, 1), _steps(RATE, 2), _steps(3 * RATE, 3)
    a, s, b = world.add("a", song), world.add("clip", clip), world.add("b", other)
    timeline = [
        {"kind": "song", **a, "from_s": 0.0, "seconds": 1.0, "gain_db": 0.0},
        {"kind": "song", **a, "from_s": 2.0, "seconds": 1.0, "gain_db": 0.0, "join": "edit"},
        {"kind": "seam", **s, "from_s": 0.0, "seconds": 1.0, "join": "seam"},
        {"kind": "song", **b, "from_s": 1.0, "seconds": 1.5, "gain_db": 0.0, "join": "seam"},
    ]
    result, out = world.export(timeline)
    # every part keeps its length, and an edit's second span is the same song
    assert out.shape[0] == RATE + RATE + RATE + 3 * RATE // 2
    assert result["songs"] == 2 and result["parts"] == 4
    decoded = [x.astype(np.float64) / (1 << 23) for x in (song, clip, other)]
    # the edit: the song's own joined spans, as edited() joins them
    spans = edited_native.edited(decoded[0].astype(np.float32), RATE, [(0.0, 1.0), (2.0, 3.0)],
                                 0.0, 3.0, after=edited_native.seam_samples(RATE))
    n = edited_native.seam_samples(RATE)
    assert np.allclose(out[: 2 * RATE - n], spans[: 2 * RATE - n], atol=2e-7)
    assert np.allclose(out[: 2 * RATE], spans[: 2 * RATE], atol=2e-7)
    # the clip plays alone between its joins
    assert np.allclose(out[2 * RATE + n: 3 * RATE - n], decoded[1][n: RATE - n], atol=2e-7)
    # B carries on from its own cut after the clip's last join
    assert np.allclose(out[3 * RATE:], decoded[2][RATE: RATE + 3 * RATE // 2], atol=2e-7)
    # inside the seam's join: the song past its cut fading out, the clip fading in
    down, up = edited_native.linear(n)
    k = n // 2
    expected = decoded[0][3 * RATE + k] * down[k] + decoded[1][k] * up[k]
    assert np.allclose(out[2 * RATE + k], expected, atol=3e-7)


def test_a_timeline_without_joins_exports_as_before(tmp_path):
    world = World(tmp_path)
    a, b = _steps(RATE, 4), _steps(RATE, 5)
    timeline = [
        {"kind": "song", **world.add("a", a), "from_s": 0.0, "seconds": 1.0, "gain_db": 0.0},
        {"kind": "song", **world.add("b", b), "from_s": 0.0, "seconds": 1.0, "gain_db": 0.0},
    ]
    _, out = world.export(timeline)
    assert np.array_equal(out, np.concatenate([a, b]).astype(np.float64) / (1 << 23))


def test_a_part_at_another_rate_is_resampled_with_padding_and_keeps_its_length(tmp_path):
    world = World(tmp_path)
    tone = (np.sin(2 * np.pi * 440 * np.arange(3 * 48_000) / 48_000) * (1 << 21))
    steps = np.stack([tone, tone], axis=1).astype(np.int64)
    timeline = [
        {"kind": "song", **world.add("a", steps, 48_000), "from_s": 1.0, "seconds": 1.0,
         "gain_db": 0.0},
        {"kind": "song", **world.add("b", _steps(RATE, 6)), "from_s": 0.0, "seconds": 0.5,
         "gain_db": 0.0},
    ]
    _, out = world.export(timeline)
    assert out.shape[0] == RATE + RATE // 2
    first = out[:RATE, 0]
    expected = np.sin(2 * np.pi * 440 * (1.0 + np.arange(RATE) / RATE)) * (1 << 21) / (1 << 23)
    # warm at both cuts: no cold resampler's ramp at the first samples
    assert np.max(np.abs(first[:200] - expected[:200])) < 0.01
    assert np.max(np.abs(first[-200:] - expected[-200:])) < 0.01


@pytest.mark.parametrize("bad, words", [
    ([{"kind": "song", "join": "edit"}, {"kind": "song"}], "meets the one before"),
    ([{"kind": "song"}, {"kind": "song", "join": "seam"}], "transition's crossfade"),
    ([{"kind": "song"}, {"kind": "song", "sha256": "b" * 64, "join": "edit"}], "same song"),
    ([{"kind": "song"}, {"kind": "song", "join": "loop"}], "meets the one before"),
    ([{"kind": "song"}, {"kind": "seam", "join": "fade"}], "fade joins two songs"),
])
def test_a_join_that_cannot_be_is_refused_in_plain_words(bad, words):
    base = {"key": "k", "sha256": "a" * 64, "from_s": 0.0, "seconds": 1.0, "gain_db": 0.0}
    with pytest.raises(InputInvalid, match=words):
        export_join.check_timeline([{**base, **part} for part in bad])


def test_a_failed_hand_off_fades_as_the_player_does(tmp_path):
    """T-20261204-d395: the two songs around a hand-off that failed meet in the player's
    three-second equal-power fade, A's last seconds under B's first, never butt-joined."""
    world = World(tmp_path)
    a, b = _steps(8 * RATE, 7), _steps(8 * RATE, 8)
    timeline = [
        {"kind": "song", **world.add("a", a), "from_s": 0.0, "seconds": 6.5, "gain_db": 0.0},
        {"kind": "song", **world.add("b", b), "from_s": 1.5, "seconds": 6.5, "gain_db": 0.0,
         "join": "fade"},
    ]
    result, out = world.export(timeline)
    n = edited_native.fade_samples(RATE)
    assert n == 3 * RATE and out.shape[0] == 13 * RATE and result["songs"] == 2
    first, second = (x.astype(np.float64) / (1 << 23) for x in (a, b))
    down, up = edited_native.equal_power(n)
    # A alone until its last three seconds, then B from its first sample under them
    assert np.allclose(out[: 5 * RATE], first[: 5 * RATE], atol=2e-7)
    for k in (0, n // 3, n - 1):
        expected = first[5 * RATE + k] * down[k] + second[k] * up[k]
        assert np.allclose(out[5 * RATE + k], expected, atol=3e-7)
    assert np.allclose(out[8 * RATE:], second[3 * RATE:], atol=2e-7)


def test_the_export_timeline_asks_and_fades_as_playback_does(monkeypatch):
    """T-20261204-d395: in the export's timeline a failed hand-off is the player's fade, and each
    song's edit is asked as playback asks it: after a failed hand-off from the end of the fade in,
    before one up to where the fade out begins. The timeline the page reads is unchanged."""
    from selecta import hosted_render, hosted_timeline

    monkeypatch.setattr(hosted_render, "_cues", lambda row: row["cues"])
    monkeypatch.setattr(hosted_render, "_sign", lambda *_a: "https://objects.test/x")
    asked = []

    def ask(_self, _song, key, entered, leave):
        asked.append((key, entered, leave))
        return None

    monkeypatch.setattr(song_edits.Recent, "ask", ask)
    songs = [{"id": f"s{n}", "display_name": f"Song {n}", "duration_s": 200.0,
              "loudness": (-14.0, -3.0), "sha256": f"{n}" * 64} for n in range(4)]

    def seams():
        ready = {"state": "ready", "move": "blend",
                 "row": {"cues": (150.0, 30.0, 16.0), "keys": ["k"], "checksum": "c"}}
        return [ready, {"state": "failed", "move": "blend"}, {**ready}]

    exported = hosted_timeline.timeline("ws", songs, seams(), {}, None, None, files=True,
                                        facts=lambda song: _song())
    assert asked == [("s0", 0.0, 150.0), ("s1", 30.0, 197.0), ("s2", 3.0, 150.0)]
    cut = [(p["kind"], p["from_s"], p["seconds"], p.get("join")) for p in exported["parts"]]
    assert cut == [
        ("song", 0.0, 150.0, None), ("seam", 0.0, 16.0, "seam"),
        ("song", 30.0, 168.5, "seam"),  # to 1.5 s before its end: the fade reads on to it
        ("song", 1.5, 148.5, "fade"),  # from 1.5 s in: the fade reads its first seconds
        ("seam", 0.0, 16.0, "seam"), ("song", 30.0, 170.0, "seam"),
    ]
    played = hosted_timeline.timeline("ws", songs, seams(), {}, None, None)
    assert [(p["kind"], p["from_s"], p["seconds"], p.get("join")) for p in played["parts"]] == [
        ("song", 0.0, 150.0, None), ("seam", 0.0, 16.0, None), ("song", 30.0, 170.0, None),
        ("song", 0.0, 150.0, None), ("seam", 0.0, 16.0, None), ("song", 30.0, 170.0, None),
    ]


def test_the_export_hash_says_how_parts_join_and_the_version_moved():
    part = {"kind": "song", "key": "k", "sha256": "a" * 64, "from_s": 0.0, "seconds": 2.0,
            "gain_db": 0.0}
    plain = export_join.export_hash([part, {**part, "from_s": 4.0}])
    edited = export_join.export_hash([part, {**part, "from_s": 4.0, "join": "edit"}])
    assert plain != edited and export_join.EXPORT_VERSION == 3
    assert export_join.MAX_PARTS >= 4 * export_join.MAX_EXPORT_SONGS


# --- The route ----------------------------------------------------------------------------------


def test_the_edits_request_is_checked_and_answered_as_the_planner_says():
    with pytest.raises(ValueError, match="leaves after"):
        edits_routes.EditsRequest(song=1, entered=40.0, leave=30.0)
    with pytest.raises(ValueError):
        edits_routes.EditsRequest(song=1, entered=0.0, leave=90.0, recent=[1.0] * 11)
    assert edits_routes.answer(None) == {"edit": None}
    found = PlayMap(((0.0, 10.0), (20.0, 40.0)))
    assert edits_routes.answer(found)["edit"]["spans"] == [[0.0, 10.0], [20.0, 40.0]]


def test_the_route_belongs_to_the_flag():
    assert "POST /api/planning/edits" in flags.registry()[song_edits.FLAG].routes
    assert flags.problems() == []
