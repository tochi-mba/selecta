"""Mashup and vocals out (`move.mashup`, `move.acapella_out`, lane L1), and the stem path they ride:
the mashup's fit from bar facts, both recipes' scripts, named stem windows split where a script
renders (`render.sources.SeparatingResolver`), the stem cache keyed by a song's bytes (C9), the
hosted stem picks falling through in order (C8), and an arrangement never taken for a word move
on a worker (C5). Pure or on tiny files: nothing is separated and no song is decoded.
"""

from __future__ import annotations

import dataclasses
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from selecta import flags, seam_making, stems
from selecta.analysis.song import Cue, SongInfo
from selecta.config import Settings
from selecta.planner_core import mashup_fit
from selecta.planner_core.recipes import all_recipes
from selecta.planner_core.recipes.acapella import MOST_SECONDS, acapella_out, voice_bars
from selecta.planner_core.recipes.mashup import (
    BAND_SWAP_BEATS,
    BAND_SWAP_FROM,
    VOICE_HIGHPASS_HZ,
    mashup,
    mashup_room,
    plan_for,
)
from selecta.render import script_json
from selecta.render.script import Part, Warp
from selecta.render.sources import LocalFiles, SeparatingResolver, SourceRef, stem_windows
from selecta.seam_kinds import CannotRender, SeamRequest
from selecta.workers import engine_core

PARTS = [("intro", 0, 8), ("verse", 8, 16), ("chorus", 16, 24)]


def _song(song_id: int, start: float = 0.1, bpm: float = 124.0, seconds: float = 92.0, **more):
    period = 60.0 / bpm
    beats = np.arange(start, seconds - 0.2, period)
    beats = beats[: beats.size // 4 * 4]
    bars = beats.size // 4
    voice = np.zeros(bars, dtype=np.float32)
    voice[8:24] = 0.8
    sections = [{"label": label, "start_bar": s, "end_bar": e} for label, s, e in PARTS]
    sections.append({"label": "outro", "start_bar": 24, "end_bar": bars})
    info = SongInfo(
        id=song_id,
        path=f"synthetic/{song_id}.wav",
        artist="Synthetic",
        title=f"song {song_id}",
        genre=None,
        family="dance",
        duration=seconds,
        bpm=bpm,
        beats=beats,
        bar_starts=np.arange(0, bars * 4, 4),
        beats_per_bar=4,
        constant_tempo=True,
        grid_confidence=1.0,
        sections=sections,
        camelot="8A",
        key_confidence=0.5,
        lufs=-14.0,
        peak_db=-3.0,
        energy=0.5,
        energy_bars=np.full(bars, 0.5),
        low_share_bars=np.full(bars, 0.3),
        vocal_bars=voice,
    )
    return replace(info, **more) if more else info


def _pair():
    a = _song(1)
    voice = a.vocal_bars.copy()
    voice[15] = 0.2  # a breath where B plays its fill
    a = replace(a, vocal_bars=voice)
    b = _song(2, start=0.3)
    energy = np.full(b.bar_starts.size, 0.4)
    energy[8:] = 0.6
    return a, replace(b, energy_bars=energy)


def _cue(song: SongInfo, bar: int, kind: str = "phrase") -> Cue:
    return Cue(bar, song.bar_time(bar), kind, 0.9, 8)


# --- the mashup's fit -----------------------------------------------------------------------------


def test_a_mashup_rides_a_whole_verse_and_chorus_into_b_s_hook_when_two_checks_pass():
    a, b = _pair()
    plan = mashup_fit.plan(a, b, 24, 0, 16)
    assert plan is not None
    assert (plan.a_start_bar, plan.a_end_bar, plan.b_entry_bar, plan.b_hook_bar) == (8, 24, 0, 16)
    assert len(plan.checks) >= mashup_fit.MIN_CHECKS
    assert "phrases meet" in plan.checks and "room for B's fills" in plan.checks
    assert plan.shift == 0 and plan.stretch == 0.0 and plan.fold == 1.0
    # the stem windows: A's run a bar either side, B's ride to two bars past its hook
    assert plan.a_window == (round(a.bar_time(7), 3), round(a.bar_time(25) - a.bar_time(7), 3))
    assert plan.a_window[1] <= mashup_fit.A_WINDOW_MOST_S
    assert plan.b_window[0] == round(b.bar_time(0) - mashup_fit.B_WINDOW_LEAD_S, 3)
    assert plan.b_window[1] <= mashup_fit.B_WINDOW_MOST_S


def test_no_mashup_lands_off_b_s_hook_too_far_in_tempo_or_short_of_its_checks():
    a, b = _pair()
    assert mashup_fit.plan(a, b, 24, 0, 12) is None  # B's bar 12 is no hook
    fast = _song(2, start=0.3, bpm=124.0 * 1.08)
    assert mashup_fit.plan(a, fast, 24, 0, 16) is None  # an 8% stretch
    plain = replace(b, energy_bars=np.full(b.bar_starts.size, 0.5))
    flat = replace(a, vocal_bars=np.where(a.vocal_bars > 0, 0.8, 0.0).astype(np.float32))
    found = mashup_fit.plan(flat, plain, 24, 0, 16)
    assert found is None or len(found.checks) >= mashup_fit.MIN_CHECKS


def test_the_voice_moves_key_only_by_the_least_rough_shift_within_its_reach():
    a, b = _pair()
    bars = a.bar_starts.size
    major = np.zeros(12)
    major[[0, 4, 7]] = 1.0
    # A's voice sits a semitone below B's chords: one step up is the least rough
    a = replace(a, chroma_bars=np.tile(np.roll(major, -1), (bars, 1)))
    b = replace(b, chroma_bars=np.tile(major, (b.bar_starts.size, 1)))
    assert mashup_fit.best_shift(a, b, (8, 24), (0, 16)) == 1
    # three semitones away: a sung voice can't reach, a rapped one can
    far_a = replace(a, chroma_bars=np.tile(np.roll(major, -3), (bars, 1)))
    assert abs(mashup_fit.best_shift(far_a, b, (8, 24), (0, 16))) <= mashup_fit.SUNG_SHIFT
    rap = replace(far_a, family="hiphop")
    assert mashup_fit.best_shift(rap, b, (8, 24), (0, 16)) == 3
    assert mashup_fit.best_shift(replace(a, chroma_bars=None), b, (8, 24), (0, 16)) == 0


# --- the scripts ----------------------------------------------------------------------------------


def test_the_mashup_script_plays_a_s_voice_over_b_s_band_into_b_s_own_voice():
    a, b = _pair()
    script = mashup(a, b, _cue(a, 24, "after chorus"), _cue(b, 0, "intro"), 16)
    assert script is not None and script.style == "mashup"
    voice = script.a
    band = next(part for part in script.extras if part.follows_b)
    assert voice.stem == "vocals" and voice.source_path is None
    assert band.stem == "band" and band.follows_b and script.b.stem is None
    assert voice.highpass is not None and voice.highpass.is_constant(VOICE_HIGHPASS_HZ)
    assert voice.wash is not None and voice.key_move is None
    assert not script.expects_beats_aligned
    # only the voice is stretched, within 5%; both of B's parts play as recorded
    assert abs(voice.warp.max_stretch) <= 0.05 + 1e-9
    assert script.b.warp.is_identity and band.warp.is_identity
    # A's band drops out where B's band comes in, and B's voice is back at its hook
    lead, hook_at = script.overlap
    assert script.meta["cut"] == pytest.approx(lead)
    assert script.meta["handoff"] == pytest.approx(hook_at)
    assert script.meta["voice_end"] <= hook_at + 0.5 * b.period + 1e-6
    # the named windows cover every second each stem part reads
    plan = plan_for(a, b, 24, 0, 16)
    windows = stem_windows(part.source for part in (script.a, script.b, *script.extras))
    assert windows == [(1, *plan.a_window), (2, *plan.b_window)]
    first = float(voice.warp.source_at(voice.render_from)) - 0.5
    last = float(voice.warp.source_at(voice.render_until)) + 0.5
    assert voice.window_origin <= first and last <= voice.window_origin + voice.stem_seconds
    # it travels as JSON with its windows named, and comes back the same
    again = script_json.from_dict(script_json.to_dict(script))
    at = next(index for index, part in enumerate(script.extras) if part is band)
    assert again.a.source == voice.source and again.extras[at].source == band.source


def test_the_mashup_room_is_where_b_enters_under_a_s_run():
    a, b = _pair()
    room = mashup_room(a, b, _cue(a, 24), _cue(b, 0), 16)
    assert room is not None
    assert (room.b_enters_bar, room.overlap_bars, room.loop_bars) == (8, 16, 16)
    assert mashup_room(a, b, _cue(a, 24), _cue(b, 2), 16) is None


def test_vocals_out_plays_a_s_voice_alone_for_a_bar_or_two_then_b_slams_on_the_one():
    a, b = _pair()
    assert voice_bars(a, 24) == 2
    script = acapella_out(a, b, _cue(a, 24), _cue(b, 16, "chorus"), 0)
    assert script is not None and script.style == "acapella_out"
    assert script.a.stem == "vocals" and script.a.warp.is_identity
    alone = script.meta["cut"] - script.meta["voice_at"]
    assert 0 < alone <= MOST_SECONDS
    assert script.meta["b_at"] == script.meta["cut"]
    assert float(script.b.warp.source_at(script.meta["cut"])) == pytest.approx(b.bar_time(16))
    # the seam starts where A drops to its voice, so B's level is weighed against A in full
    assert script.overlap[0] == script.meta["voice_at"] < script.meta["cut"] < script.overlap[1]
    # no voice alone where A isn't singing into the end of its phrase
    assert acapella_out(a, b, _cue(a, 30), _cue(b, 16), 0) is None


def _value(curve, time: float) -> float:
    return float(np.interp(time, curve.times, curve.values))


def test_the_beats_swap_over_one_beat_not_in_a_step():
    """Reel dj-craft-1: the owner heard B's beat replacing A's in one step as "too abrupt". A's
    band fades out under B's over a beat, its low end gone on the one, while B's mids and highs
    rise from half level."""
    a, b = _pair()
    script = mashup(a, b, _cue(a, 24, "after chorus"), _cue(b, 0, "intro"), 16)
    assert script is not None and not script.meta["mashup"]["early_cut"]
    lead, swap_end = script.meta["mashup"]["band_swap"]
    assert swap_end - lead == pytest.approx(BAND_SWAP_BEATS * script.meta["period"])
    a_band = next(part for part in script.extras if part.song is a and part.stem == "band")
    b_band = next(part for part in script.extras if part.follows_b)
    assert a_band.warp.is_identity
    assert _value(a_band.gain, lead + 0.05) > 0.5 and _value(a_band.gain, swap_end + 0.01) == 0.0
    assert _value(a_band.low, lead + 0.05) == 0.0
    assert _value(b_band.high, lead) == pytest.approx(BAND_SWAP_FROM)
    assert _value(b_band.high, swap_end) == pytest.approx(1.0)


def test_both_moves_are_listed_only_with_their_flags_and_stems_on():
    with flags.bound({"move.mashup": False, "move.acapella_out": False}):
        off = all_recipes()
    assert "mashup" not in off and "acapella_out" not in off
    with flags.bound({"stems": False}):
        assert "acapella_out" not in all_recipes()
    with flags.bound({"move.mashup": True, "move.acapella_out": True, "stems": True}):
        found = all_recipes()
    assert found["mashup"].room is not None and found["mashup"].fit is not None
    assert found["acapella_out"].room is not None and not found["acapella_out"].beatmatched


# --- named stem windows split where they render ---------------------------------------------------


def test_a_stem_part_nobody_split_names_its_song_file_only_to_split_it_from():
    a, _ = _pair()
    warp = Warp.identity(0.0, 10.0, 4.0)
    unsplit = Part(a, warp, stem="vocals", window_origin=9.0, stem_seconds=6.0)
    split = replace(unsplit, source_path="stems/vocals.wav")
    assert unsplit.source.unsplit and unsplit.source.mix_path == a.path
    assert not split.source.unsplit
    # the same name either way, and never a path in JSON
    assert unsplit.source == split.source
    assert "mix_path" not in str(unsplit.source.to_json())
    assert not Part(a, Warp.identity(0.0, 10.0, 4.0)).source.unsplit


def test_local_files_split_a_window_before_it_plays_never_the_full_mix(monkeypatch, tmp_path):
    asked = []

    def separate(settings, source, start, duration=46.0):
        asked.append((Path(source).name, start, duration))
        folder = tmp_path / "w"
        folder.mkdir(exist_ok=True)
        names = ("vocals", "drums", "bass", "other")
        return stems.StemWindow(*(folder / f"{n}.wav" for n in names))

    monkeypatch.setattr(stems, "separate_window", separate)
    monkeypatch.setattr(stems, "band_of", lambda window: window.vocals.parent / "band.wav")
    ref = SourceRef(7, "stem", "vocals", 9.0, 6.0, mix_path=str(tmp_path / "song.mp3"))
    resolver = SeparatingResolver(Settings(home=tmp_path))
    assert resolver.resolve(ref, str(tmp_path / "song.mp3")).endswith("vocals.wav")
    band = SourceRef(7, "stem", "band", 9.0, 6.0, mix_path=str(tmp_path / "song.mp3"))
    assert resolver.resolve(band, None).endswith("band.wav")
    assert LocalFiles().resolve(ref, str(tmp_path / "song.mp3")).endswith("vocals.wav")
    assert asked[0] == ("song.mp3", 9.0, 6.0)
    # a stem file already in hand, and a full mix, are served as they always were
    held = SourceRef(7, "stem", "vocals", 9.0, 6.0)
    assert LocalFiles().resolve(held, "stems/vocals.wav") == "stems/vocals.wav"
    assert LocalFiles().resolve(SourceRef(7), "song.mp3") == "song.mp3"


def test_split_here_points_each_stem_part_at_its_file_and_hears_both_voices(tmp_path):
    a, b = _pair()
    script = mashup(a, b, _cue(a, 24), _cue(b, 0), 16)
    rate = 44100
    made = {}

    class Files:
        def stem_file(self, ref):
            folder = tmp_path / f"{ref.song}"
            folder.mkdir(exist_ok=True)
            voice = np.zeros((int(ref.duration * rate), 2), dtype=np.float32)
            voice[rate : 3 * rate] = 0.3  # singing from a second in, for two seconds
            sf.write(folder / "vocals.wav", voice, rate)
            made[ref.song] = ref.start
            return str(folder / f"{ref.stem}.wav")

    split = seam_making.split_here(script, Files())
    assert split.a.source_path.endswith("vocals.wav") and split.extras[1].source_path
    assert split.extras[0].source_path is None and split.b.source_path is None
    spans = seam_making._named_spans(split)
    assert set(spans) == {"a", "b"}
    assert spans["a"][0][0] == pytest.approx(made[1] + 1.0, abs=0.06)
    assert spans["b"][0][0] == pytest.approx(made[2] + 1.0, abs=0.06)


def test_the_windows_a_named_stem_move_will_split_are_known_before_it_starts(monkeypatch):
    a, b = _pair()
    monkeypatch.setattr(
        seam_making,
        "_bar_cue_tries",
        lambda request, a, b, worked_before=None: [(_cue(a, 24), _cue(b, 0), 16, "here")],
    )
    with flags.bound({"move.mashup": True, "stems": True}):
        windows = seam_making.windows_for(SeamRequest(1, 2, "mashup"), a, b)
    plan = plan_for(a, b, 24, 0, 16)
    assert windows == [(a.path, *plan.a_window), (b.path, *plan.b_window)]


# --- the stem cache, keyed by a song's bytes (C9) ------------------------------------------------


def test_a_window_is_found_again_at_another_path_and_an_older_window_is_kept(monkeypatch, tmp_path):
    monkeypatch.setattr(stems, "spleeter_here", lambda: False)
    settings = Settings(home=tmp_path)
    one, two = tmp_path / "scratch-1.mp3", tmp_path / "scratch-2.mp3"
    one.write_bytes(b"the same song")
    two.write_bytes(b"the same song")
    here = stems._window_folder(settings, one, 30.0, 46.0)
    assert stems._window_folder(settings, two, 30.0, 46.0) == here
    assert stems._window_folder(settings, one, 30.5, 46.0) != here
    monkeypatch.setattr(stems, "spleeter_here", lambda: True)
    assert stems._window_folder(settings, one, 30.0, 46.0) != here
    # a window split before content keys keeps its place, so it isn't split again
    monkeypatch.setattr(stems, "spleeter_here", lambda: False)
    import hashlib

    origin = f"{one.resolve()}:{one.stat().st_mtime}:{30.0:.3f}:{46.0:.3f}"
    older = settings.home / "stems" / hashlib.sha256(origin.encode()).hexdigest()[:20]
    older.mkdir(parents=True)
    for name in ("vocals", "drums", "bass", "other"):
        (older / f"{name}.wav").write_bytes(b"")
    assert stems._window_folder(settings, one, 30.0, 46.0) == older
    assert stems.window_is_ready(settings, one, 30.0, 46.0)


# --- hosted stem moves (C5, C8) -------------------------------------------------------------------


def test_auto_mode_offers_a_ride_only_with_lyrics_and_tries_its_picks_in_order():
    a, b = _pair()
    used, recent = {"bass_swap_blend": 2}, ["bass_swap_blend", "filter_sweep"]
    picks = engine_core._auto_stem_moves(a, b, used, recent, None, None)
    assert "vocal_ride" not in picks
    assert picks and picks == [m for m in engine_core.AUTO_STEM_ORDER if m in picks]
    assert len(picks) <= engine_core.AUTO_STEM_TRIES
    # past the budget, only a move asked for by name
    assert engine_core._auto_stem_moves(a, b, {}, (), None, None) == []
    assert engine_core._auto_stem_moves(a, b, {}, (), None, {"stem_arrange"}) == ["stem_arrange"]


def test_a_stem_take_falls_through_to_the_next_pick(monkeypatch):
    a, b = _pair()
    asked = []

    def stem_render(settings, aligner, request, a, b, cache):
        asked.append(request.move)
        if request.move == "stem_intertwine":
            raise CannotRender("not here")

        class Report:
            passed = True
            failures = ()

        class Rendered:
            script = None

        return Rendered(), Report(), "why"

    monkeypatch.setattr(seam_making, "_stem_render", stem_render)
    take = engine_core._stem_take(a, b, ["stem_intertwine", "stem_arrange"], None, None)
    assert asked == ["stem_intertwine", "stem_arrange"]
    assert take.move == "stem_arrange"
    assert take.tried == [{"move": "stem_intertwine", "why": "not here"}]
    assert engine_core._stem_take(a, b, "word_blend", None, None) is None


def test_an_arrangement_on_a_worker_is_arranged_never_taken_for_a_word_move(monkeypatch):
    a, b = _pair()
    seen = []
    monkeypatch.setattr(seam_making, "_arranged", lambda *args: seen.append(args[1].move) or "made")
    request = SeamRequest(1, 2, "stem_arrange")
    assert seam_making._stem_render(Settings(home=Path(".")), None, request, a, b, None) == "made"
    assert seen == ["stem_arrange"]


def _weighted(song, sub_bass: float, level_db: float):
    bars = song.bar_starts.size
    return dataclasses.replace(
        song,
        sub_bass_bars=np.full(bars, sub_bass, dtype=np.float32),
        rms_db_bars=np.full(bars, level_db, dtype=np.float32),
    )


def test_a_mashup_never_drops_the_voice_onto_a_lighter_beat():
    """Reels dj-craft-1 and -2, clip 03: a raspy voice going from a hard beat to a light pop one
    "works audio wise but it's not nice". B's beat must hold A's sub bass and level."""
    a, b = _pair()
    hold = mashup_fit.beat_weight_holds
    heavy = _weighted(a, 0.5, 16.0)
    assert hold(heavy, _weighted(b, 0.5, 16.0 + a.gain_db - b.gain_db), 24, 0, 16)
    assert hold(heavy, _weighted(b, 0.7, 14.5 + a.gain_db - b.gain_db), 24, 0, 16)
    # lighter in the sub bass, or quieter as played by more than LEVEL_SLACK_DB: refused
    assert not hold(heavy, _weighted(b, 0.42, 16.0 + a.gain_db - b.gain_db), 24, 0, 16)
    assert not hold(heavy, _weighted(b, 0.5, 13.5 + a.gain_db - b.gain_db), 24, 0, 16)
    # nothing measured: it holds
    bare = dataclasses.replace(b, sub_bass_bars=None, rms_db_bars=None)
    assert hold(dataclasses.replace(a, sub_bass_bars=None, rms_db_bars=None), bare, 24, 0, 16)


# --- vocals out's variations (`vary.acapella_out`) -------------------------------------------


def test_vocals_out_with_todays_choices_is_todays_and_every_variation_plays(monkeypatch):
    from selecta.planner_core import variations
    from selecta.render import engine

    a, b = _pair()
    cues = (_cue(a, 24), _cue(b, 16, "chorus"))
    with flags.bound({"move.acapella_out": True, "vary.acapella_out": False}):
        today = script_json.to_dict(acapella_out(a, b, *cues, 0))
    on = {"move.acapella_out": True, "vary.acapella_out": True}
    seen = set()
    for pick_at in range(3):
        variations._CACHE.clear()
        monkeypatch.setattr(
            variations, "pick", lambda choices, k=pick_at: choices[min(k, len(choices) - 1)]
        )
        with flags.bound(on):
            made = acapella_out(a, b, *cues, 0)
        assert made is not None and engine.lacking(made) == frozenset()
        record = made.meta[variations.META_KEY]["acapella_out"]
        seen.add(record["name"])
        if pick_at == 0:
            data = script_json.to_dict(made)
            data["meta"].pop(variations.META_KEY)
            assert data == today
        if record["band_exit"] == "stop":
            assert len(made.extras) == 1  # the band stops dead: only A in full, then the voice
        if record["voice_out"] == "echo":
            assert made.a.echo is not None and made.a.echo_send is not None
    variations._CACHE.clear()
    assert len(seen) == 3
