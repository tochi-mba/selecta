"""End-to-end regression suite for the Selecta Transition Engine & Lucy Intelligence upgrades.

Covers:
- Phase 0: Audit vocal-overlap crash fix & outro->intro limits, FAR_KEYS FX safety, tempo_ramp
  4.5%..8.5% dead-zone bridge, MAX_PER_MOVE repair pivoting, smart fallback_candidate, active
  `_tighten_rendered` / `_shape_rescue` / near-miss preference, and `_reusable_seam` filtering.
- Phase 1: Genre playbooks, Faraldo EDMA chroma key + keyness, vocal_activity_bars, loop_room /
  tempo_bridge unblocking via vocal_bars, Ishizaki asymmetric tempo comfort, and engine_store
  optional-array wire round-trip.
- Phase 2: Parametric `MoveShape` per-track-pair shaping (amapiano log-drum protection, mid-clash
  carve, BPM-aware echo subdivisions, brightness filter trajectories) and `double_drop` recipe.
- Phase 3: Cloud selective auto-stem budget & rescue (`_pick_auto_stem_move`).
- Phase 4: Lucy transition intelligence (`predict_transition`, `rank_mixable_tracks`,
  `sequence_tracks`, `preview_mix_seams`, bridge recommendations).
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from selecta import flags
from selecta.analysis.features import extract as extract_features
from selecta.analysis.key import chroma_key_edma, keyness_from_chroma
from selecta.analysis.song import Cue, SongInfo
from selecta.audit.checks import _vocal_overlap
from selecta.engine_store.facts import decode_arrays, encode_array
from selecta.lucy.transition_context import (
    predict_transition,
    preview_mix_seams,
    rank_mixable_tracks,
    sequence_tracks,
)
from selecta.planner.choose import choose_transition
from selecta.planner_core.choose import enumerate_candidates, fallback_candidate
from selecta.planner_core.fit import ishizaki_tempo_comfort
from selecta.planner_core.playbooks import detect_playbook, pair_playbook
from selecta.planner_core.recipes import all_recipes
from selecta.planner_core.recipes.blend import double_drop
from selecta.planner_core.repair import Attempted, AuditFacts, FailedCheck, Option, next_step
from selecta.planner_core.shaping import shape_for
from selecta.render.script import Curve, Part, TransitionScript, Warp
from selecta.workers.engine_core import _pick_auto_stem_move


def _make_song(
    song_id: int = 1,
    *,
    bpm: float = 124.0,
    camelot: str = "8A",
    key: str = "A minor",
    energy: float = 0.68,
    family: str = "dance",
    genre: str = "house",
    bars: int = 64,
    grid_confidence: float = 0.92,
    key_confidence: float = 0.85,
    vocals_known: bool = False,
    instrumental: bool = False,
    vocal_bars: np.ndarray | None = None,
    keyness_bars: np.ndarray | None = None,
    centroid_bars: np.ndarray | None = None,
    sub_bass_bars: np.ndarray | None = None,
    chroma_override: np.ndarray | None = None,
    with_drop: bool = False,
) -> SongInfo:
    beats_per_bar = 4
    period = 60.0 / bpm
    n_beats = bars * beats_per_bar
    beats = np.arange(n_beats, dtype=np.float64) * period
    bar_starts = np.arange(0, n_beats, beats_per_bar, dtype=np.int32)
    duration = float(n_beats * period)

    energy_bars = np.full(bars, energy, dtype=np.float32)
    energy_bars[:16] = max(0.35, energy - 0.15)
    energy_bars[-16:] = max(0.35, energy - 0.15)
    low_share_bars = np.full(bars, 0.28, dtype=np.float32)
    if with_drop:
        energy_bars[12:16] = 0.30
        energy_bars[16:32] = min(0.95, energy + 0.18)
        low_share_bars[12:16] = 0.12
        low_share_bars[16:32] = 0.36

    rms_db_bars = np.full(bars, -11.0, dtype=np.float32)
    if chroma_override is not None:
        chroma_bars = chroma_override.astype(np.float32)
    else:
        chroma_bars = np.zeros((bars, 12), dtype=np.float32)
        chroma_bars[:, [9, 0, 4]] = 0.8  # A minor triad
    mfcc_bars = np.zeros((bars, 13), dtype=np.float32)
    mfcc_bars[:, 0] = -120.0

    sections = [
        {
            "start_bar": 0,
            "end_bar": 16,
            "start": float(beats[0]),
            "end": float(beats[16 * 4]),
            "label": "intro",
            "energy": float(energy_bars[:16].mean()),
        },
        {
            "start_bar": 16,
            "end_bar": 32,
            "start": float(beats[16 * 4]),
            "end": float(beats[32 * 4]),
            "label": "chorus",
            "energy": float(energy_bars[16:32].mean()),
        },
        {
            "start_bar": 32,
            "end_bar": 48,
            "start": float(beats[32 * 4]),
            "end": float(beats[48 * 4]),
            "label": "verse",
            "energy": float(energy_bars[32:48].mean()),
        },
        {
            "start_bar": 48,
            "end_bar": 64,
            "start": float(beats[48 * 4]),
            "end": duration,
            "label": "outro",
            "energy": float(energy_bars[48:].mean()),
        },
    ]

    return SongInfo(
        id=song_id,
        path=f"/fake/song_{song_id}.wav",
        artist=f"Artist {song_id}",
        title=f"Track {song_id}",
        duration=duration,
        bpm=bpm,
        constant_tempo=True,
        grid_confidence=grid_confidence,
        beats=beats,
        bar_starts=bar_starts,
        beats_per_bar=beats_per_bar,
        camelot=camelot,
        key_confidence=key_confidence,
        lufs=-10.0,
        peak_db=-0.8,
        energy=energy,
        energy_bars=energy_bars,
        low_share_bars=low_share_bars,
        rms_db_bars=rms_db_bars,
        chroma_bars=chroma_bars,
        mfcc_bars=mfcc_bars,
        sections=sections,
        vocals_known=vocals_known,
        instrumental=instrumental,
        family=family,
        genre=genre,
        vocal_bars=vocal_bars,
        keyness_bars=keyness_bars,
        centroid_bars=centroid_bars,
        sub_bass_bars=sub_bass_bars,
    )


# ---------------------------------------------------------------------------
# Phase 0: Immediate Cut-Rate Bug Fixes
# ---------------------------------------------------------------------------


def test_audit_vocal_overlap_handles_part_without_exit_time_and_allows_outro_intro():
    a = _make_song(1, bpm=124.0, vocals_known=False)
    b = _make_song(2, bpm=124.0, vocals_known=False)
    # 16-bar outro -> intro blend (~31s overlap), previously crashed on script.a.exit_time
    overlap = (4.0, 35.0)
    part_a = Part(
        song=a,
        warp=Warp(np.array([0.0, 35.0]), np.array([a.duration - 35.0, a.duration])),
        gain=Curve([(0.0, 1.0), (35.0, 0.0)]),
    )
    part_b = Part(
        song=b,
        warp=Warp(np.array([4.0, 40.0]), np.array([0.0, 36.0])),
        gain=Curve([(4.0, 0.0), (35.0, 1.0)]),
    )
    script = TransitionScript(
        style="bass_swap_blend",
        duration=40.0,
        a=part_a,
        b=part_b,
        overlap=overlap,
        meta={"a_duration": a.duration, "safe_outro_intro": True},
    )
    check = _vocal_overlap(script, int(40.0 * 44100))
    assert check is not None and check.passed, (
        f"Expected safe 16-bar outro->intro blend to pass audit, got {check}"
    )

    # Mid-song overlap > 8s without known vocals must still fail
    mid_a = Part(
        song=a,
        warp=Warp(np.array([0.0, 20.0]), np.array([30.0, 50.0])),
        gain=Curve([(0.0, 1.0), (20.0, 0.0)]),
    )
    mid_b = Part(
        song=b,
        warp=Warp(np.array([4.0, 20.0]), np.array([45.0, 61.0])),
        gain=Curve([(4.0, 0.0), (20.0, 1.0)]),
    )
    mid_script = TransitionScript(
        style="bass_swap_blend",
        duration=24.0,
        a=mid_a,
        b=mid_b,
        overlap=(4.0, 20.0),
        meta={"a_duration": a.duration},
    )
    mid_check = _vocal_overlap(mid_script, int(24.0 * 44100))
    assert mid_check is not None and not mid_check.passed


def test_dance_16bar_outro_intro_blend_opens_without_lyrics():
    a = _make_song(1, bpm=124.0, family="dance", genre="house", vocals_known=False)
    b = _make_song(2, bpm=125.0, family="dance", genre="house", vocals_known=False)
    with flags.bound({"analysis.vocal_sense": False}):
        pool = enumerate_candidates(a, b)
    blends_16 = [c for c in pool if c.recipe.name == "bass_swap_blend" and c.bars == 16]
    assert blends_16, "Dance 16-bar outro->intro blends must open even when vocals_known=False"


def test_far_keys_blocks_long_blends_but_preserves_fx_exits():
    # 8A vs 2A = 6 Camelot steps (tritone / FAR_KEYS)
    a = _make_song(1, bpm=124.0, camelot="8A", key="A minor", vocals_known=True, instrumental=True)
    b = _make_song(2, bpm=124.0, camelot="2A", key="Eb minor", vocals_known=True, instrumental=True)
    pool = enumerate_candidates(a, b)
    names = {c.recipe.name for c in pool}
    assert "bass_swap_blend" not in names
    assert names & {"echo_out", "hp_tension_cut", "reverb_wash", "vinyl_brake"}


def test_tempo_ramp_unlocks_in_45_to_85_percent_dead_zone():
    # 120 BPM -> 128 BPM = 6.67% gap (previously a dead zone without tempo_bridge lyrics)
    a = _make_song(1, bpm=120.0, vocals_known=False)
    b = _make_song(2, bpm=128.0, vocals_known=False)
    pool = enumerate_candidates(a, b)
    names = {c.recipe.name for c in pool}
    assert "tempo_ramp" in names


def test_repair_pivots_across_move_families_with_max_per_move_cap():
    cue_a1 = (48, 96.0, "outro", 0.9, 16)
    cue_a2 = (52, 104.0, "outro", 0.85, 12)
    cue_a3 = (56, 112.0, "outro", 0.8, 8)
    cue_b = (0, 0.0, "intro", 0.9, 16)
    options = [
        Option(move="bass_swap_blend", bars=16, exit_cue=cue_a1, entry_cue=cue_b),
        Option(move="bass_swap_blend", bars=8, exit_cue=cue_a2, entry_cue=cue_b),
        Option(move="bass_swap_blend", bars=8, exit_cue=cue_a3, entry_cue=cue_b),
        Option(move="filter_sweep", bars=8, exit_cue=cue_a1, entry_cue=cue_b),
        Option(move="echo_out", bars=0, exit_cue=cue_a1, entry_cue=cue_b),
    ]
    fail = AuditFacts(
        passed=False,
        failures=(FailedCheck("low end clash", 1.5, 1.0, "change_recipe"),),
    )
    heard = [Attempted(0, fail), Attempted(1, fail)]
    step = next_step(options, heard, max_repairs=4)
    # Must NOT try index 2 (third bass_swap_blend); must pivot to filter_sweep (index 3)
    assert step.action == "try"
    assert step.option == 3


def test_smart_fallback_avoids_dry_cut_and_respects_exclusions():
    a = _make_song(1, bpm=124.0, energy=0.70)
    b = _make_song(2, bpm=110.0, energy=0.50)
    fb = fallback_candidate(a, b)
    assert fb.recipe.name != "cut_on_one"
    fb_after_exclude = fallback_candidate(
        a, b, exclude={"echo_out", "hp_tension_cut", "reverb_wash", "vinyl_brake", "drop_swap"}
    )
    assert fb_after_exclude.recipe.name == "cut_on_one"


def test_choose_transition_shape_rescue_and_near_miss_beat_dry_cut(monkeypatch):
    import selecta.planner.choose as choose_mod

    a = _make_song(1, bpm=124.0, vocals_known=True, instrumental=True)
    b = _make_song(2, bpm=124.0, vocals_known=True, instrumental=True)
    calls: list[TransitionScript] = []

    def fake_render(script, _cache):
        calls.append(script)
        return SimpleNamespace(script=script, seconds=12.0, audio=None)

    def fake_audit(rendered):
        # First render fails low end clash; rescued render (with tighter dip) passes!
        low_vals = rendered.script.a.low.values if rendered.script.a.low else ()
        if any(abs(float(val) - 0.45) < 1e-3 for val in low_vals):
            return SimpleNamespace(passed=True, failures=[], checks=[])
        fail = SimpleNamespace(name="low end clash", value=1.5, limit=1.0, passed=False)
        return SimpleNamespace(passed=False, failures=[fail], checks=[fail])

    monkeypatch.setattr(choose_mod, "audit", fake_audit)
    choice = choose_transition(a, b, style="bass_swap_blend", render_fn=fake_render)
    assert choice.report.passed and not choice.fell_back
    assert choice.candidate.recipe.name == "bass_swap_blend"
    assert len(calls) == 2


# ---------------------------------------------------------------------------
# Phase 1: Playbooks, EDMA Key, Vocal Bars, Loop Unlock, Facts Wire
# ---------------------------------------------------------------------------


def test_genre_playbooks_detect_amapiano_dnb_ukg_and_latin():
    ama = _make_song(1, bpm=113.0, genre="Amapiano", family="afro")
    assert detect_playbook(ama).name == "amapiano"
    assert detect_playbook(ama).protect_log_drum is True

    dnb = _make_song(2, bpm=174.0, genre="Drum and Bass", family="dance")
    assert detect_playbook(dnb).name == "dnb_jungle"
    assert detect_playbook(dnb).allow_double_drop is True

    ukg = _make_song(3, bpm=138.0, genre="UK Garage", family="dance")
    assert detect_playbook(ukg).name == "ukg_dubstep_140"

    salsa = _make_song(4, bpm=96.0, genre="Salsa", family="latin")
    assert detect_playbook(salsa).name == "partner_latin"
    assert pair_playbook(salsa, salsa).avoid_overlap is True


def test_edma_chroma_key_and_keyness():
    # Pure A minor template (A=9, C=0, E=4)
    chroma = np.zeros((32, 12), dtype=np.float32)
    chroma[:, 9] = 1.0
    chroma[:, 0] = 0.75
    chroma[:, 4] = 0.70
    key_name, conf = chroma_key_edma(chroma)
    assert key_name == "A minor"
    assert conf > 0.35

    tonal = keyness_from_chroma(chroma)
    flat = keyness_from_chroma(np.ones((32, 12), dtype=np.float32))
    assert float(tonal.mean()) > 0.5
    assert float(flat.mean()) < 0.1


def test_vocal_activity_bars_separates_voice_band_from_sub_bass():
    sr = 22050
    dur = 8.0
    t = np.arange(int(sr * dur), dtype=np.float32) / sr
    # First 4s (bars 0-1): pure 60 Hz sub-bass; last 4s (bars 2-3): rich syllabic vocal harmonics
    audio = np.zeros_like(t)
    half = len(t) // 2
    audio[:half] = 0.6 * np.sin(2 * np.pi * 60.0 * t[:half])
    env = 0.55 + 0.45 * np.sin(2 * np.pi * 4.5 * t[half:])  # 4.5 Hz syllabic modulation
    audio[half:] = env * (
        0.4 * np.sin(2 * np.pi * 440.0 * t[half:])
        + 0.3 * np.sin(2 * np.pi * 880.0 * t[half:])
        + 0.25 * np.sin(2 * np.pi * 1320.0 * t[half:])
    )
    bar_times = np.array([0.0, 2.0, 4.0, 6.0], dtype=np.float64)
    feats = extract_features(audio, bar_times, dur)
    assert feats.vocal_bars is not None
    vb = feats.vocal_bars
    assert vb.shape == (4,)
    assert float(vb[:2].mean()) < 0.25
    assert float(vb[2:].mean()) > 0.40
    assert (
        feats.keyness_bars is not None
        and feats.centroid_bars is not None
        and feats.sub_bass_bars is not None
    )


def test_loop_room_and_tempo_bridge_unlock_from_vocal_bars_without_lyrics():
    # Singing up to bar 44 -> 4 vocal-free bars before exit bar 48 unlocks loop_room (4 < 8)
    vb_4 = np.full(64, 0.72, dtype=np.float32)
    vb_4[44:48] = 0.12
    # Singing up to bar 40 -> 8 vocal-free bars before bar 48 unlocks tempo_bridge (WINDOW_BARS=8)
    vb_8 = np.full(64, 0.72, dtype=np.float32)
    vb_8[40:48] = 0.12
    vb_clean_intro = np.full(64, 0.12, dtype=np.float32)

    a_none = _make_song(10, bpm=120.0, vocals_known=False, vocal_bars=None)
    a_4 = _make_song(1, bpm=120.0, vocals_known=False, vocal_bars=vb_4)
    a_8 = _make_song(4, bpm=120.0, vocals_known=False, vocal_bars=vb_8)
    b_close = _make_song(2, bpm=122.0, vocals_known=False, vocal_bars=vb_clean_intro)
    b_bridge = _make_song(3, bpm=128.0, vocals_known=False, vocal_bars=vb_clean_intro)

    exit_cue = Cue(48, a_4.bar_time(48), "after section", 0.9, 4)
    entry_cue = Cue(0, b_close.bar_time(0), "intro", 0.9, 16)
    recipes = all_recipes()
    assert recipes["loop_room"].make(a_none, b_close, exit_cue, entry_cue, 8) is None
    assert recipes["tempo_bridge"].make(a_none, b_bridge, exit_cue, entry_cue, 16) is None
    assert recipes["loop_room"].make(a_4, b_close, exit_cue, entry_cue, 8) is not None
    assert recipes["tempo_bridge"].make(a_8, b_bridge, exit_cue, entry_cue, 16) is not None


def test_ishizaki_tempo_comfort_favors_speeding_up_over_slowing_down():
    a = _make_song(1, bpm=120.0)
    b_up = _make_song(2, bpm=124.0)  # +3.3%
    b_down = _make_song(3, bpm=116.0)  # -3.3%
    assert ishizaki_tempo_comfort(a, b_up) > ishizaki_tempo_comfort(a, b_down)


def test_engine_store_facts_round_trips_extra_optional_arrays():
    bars = 32
    n_beats = bars * 4
    wire = {
        "beats": encode_array("beats", np.arange(n_beats, dtype=np.float64) * 0.5),
        "bar_starts": encode_array("bar_starts", np.arange(0, n_beats, 4, dtype=np.int32)),
        "energy_bars": encode_array("energy_bars", np.full(bars, 0.6, dtype=np.float32)),
        "low_share_bars": encode_array("low_share_bars", np.full(bars, 0.25, dtype=np.float32)),
        "rms_db_bars": encode_array("rms_db_bars", np.full(bars, -10.0, dtype=np.float32)),
        "chroma_bars": encode_array("chroma_bars", np.full((bars, 12), 0.1, dtype=np.float32)),
        "mfcc_bars": encode_array("mfcc_bars", np.zeros((bars, 13), dtype=np.float32)),
        "vocal_bars": encode_array("vocal_bars", np.full(bars, 0.2, dtype=np.float32)),
        "keyness_bars": encode_array("keyness_bars", np.full(bars, 0.7, dtype=np.float32)),
        "centroid_bars": encode_array("centroid_bars", np.full(bars, 1800.0, dtype=np.float32)),
        "sub_bass_bars": encode_array("sub_bass_bars", np.full(bars, 0.18, dtype=np.float32)),
    }
    decoded = decode_arrays(wire)
    for name in ("vocal_bars", "keyness_bars", "centroid_bars", "sub_bass_bars"):
        assert name in decoded
        assert decoded[name].shape == (bars,)


# ---------------------------------------------------------------------------
# Phase 2: Per-Track-Pair Move Shaping & Double Drop Recipe
# ---------------------------------------------------------------------------


def test_move_shaping_adapts_to_playbook_tempo_and_roughness():
    ama_a = _make_song(1, bpm=113.0, genre="Amapiano", family="afro")
    ama_b = _make_song(2, bpm=114.0, genre="Amapiano", family="afro")
    exit_c = Cue(48, ama_a.bar_time(48), "outro", 0.9, 16)
    entry_c = Cue(0, ama_b.bar_time(0), "intro", 0.9, 16)
    ama_shape = shape_for(ama_a, ama_b, exit_c, entry_c, 16, "bass_swap_blend")
    assert ama_shape.playbook == "amapiano"
    assert ama_shape.swap_beats == pytest.approx(1.0)
    assert ama_shape.swap_mid_dip <= 0.52

    # High harmonic roughness triggers outgoing mid-band carve
    chroma_clash = np.zeros((64, 12), dtype=np.float32)
    chroma_clash[:, [10, 1, 5]] = 0.8  # Bb minor vs A minor = semitone clash
    clash_b = _make_song(3, bpm=124.0, chroma_override=chroma_clash)
    house_a = _make_song(4, bpm=124.0, genre="house", family="dance")
    clash_shape = shape_for(house_a, clash_b, exit_c, entry_c, 8, "bass_swap_blend")
    assert clash_shape.mid_carve_a < 1.0

    # BPM-musical echo subdivisions: DnB >= 150 -> 0.5, House clean intro -> 0.75, Hip-Hop -> 1.0
    dnb_a = _make_song(5, bpm=174.0, genre="DnB", family="dance")
    dnb_b = _make_song(6, bpm=174.0, genre="DnB", family="dance")
    house_clean_b = _make_song(
        9, bpm=124.0, genre="house", family="dance", vocal_bars=np.full(64, 0.10, dtype=np.float32)
    )
    rap_a = _make_song(7, bpm=90.0, genre="Hip-Hop", family="hiphop")
    rap_b = _make_song(8, bpm=90.0, genre="Hip-Hop", family="hiphop")
    assert shape_for(
        dnb_a, dnb_b, exit_c, entry_c, 0, "echo_out"
    ).echo_delay_beats == pytest.approx(0.5)
    assert shape_for(
        house_a, house_clean_b, exit_c, entry_c, 0, "echo_out"
    ).echo_delay_beats == pytest.approx(0.75)
    assert shape_for(
        rap_a, rap_b, exit_c, entry_c, 0, "echo_out"
    ).echo_delay_beats == pytest.approx(1.0)


def test_double_drop_recipe_registered_and_builds_aligned_script():
    assert "double_drop" in all_recipes()
    a = _make_song(1, bpm=174.0, genre="DnB", family="dance", with_drop=True)
    b = _make_song(2, bpm=174.0, genre="DnB", family="dance", with_drop=True)
    exit_c = Cue(32, a.bar_time(32), "after chorus", 0.9, 16)
    entry_c = Cue(16, b.bar_time(16), "drop", 0.95, 16)
    script = double_drop(a, b, exit_c, entry_c, 16)
    assert script is not None
    assert script.style == "double_drop"
    assert script.expects_beats_aligned is True
    assert script.meta["a_duration"] == pytest.approx(a.duration)


# ---------------------------------------------------------------------------
# Phase 3: Cloud Selective Auto-Stems
# ---------------------------------------------------------------------------


def test_auto_stem_selector_respects_budget_preferred_and_rescue():
    a = _make_song(1, bpm=124.0, camelot="8A", vocal_bars=np.full(64, 0.65, dtype=np.float32))
    b = _make_song(2, bpm=125.0, camelot="9A", vocal_bars=np.full(64, 0.15, dtype=np.float32))

    # First seam in mix without preferred hint stays normal (total == 0)
    assert _pick_auto_stem_move(a, b, {}, (), None, None) is None

    # After 2 normal seams (0 stem used), 1/3 <= 0.35 -> allows a creative stem moment
    picked = _pick_auto_stem_move(
        a,
        b,
        {"bass_swap_blend": 1, "filter_sweep": 1},
        ["bass_swap_blend", "filter_sweep"],
        None,
        None,
    )
    assert picked in {"vocal_ride", "stem_intertwine", "stem_arrange"}

    # Never repeats two stem moves back-to-back in normal mode
    assert (
        _pick_auto_stem_move(
            a,
            b,
            {"bass_swap_blend": 3, "vocal_ride": 1},
            ["bass_swap_blend", "vocal_ride"],
            None,
            None,
        )
        is None
    )

    # Explicit preferred hint overrides budget
    assert _pick_auto_stem_move(a, b, {}, (), None, {"stem_intertwine"}) == "stem_intertwine"

    # Rescue mode overrides budget even on first seam
    assert _pick_auto_stem_move(a, b, {}, (), None, None, rescue=True) in {
        "vocal_ride",
        "stem_intertwine",
        "stem_arrange",
    }


# ---------------------------------------------------------------------------
# Phase 4: Lucy Transition Intelligence
# ---------------------------------------------------------------------------


def test_lucy_predict_transition_and_half_double_time():
    facts = {
        1: {
            "bpm": 124.0,
            "key": "8A",
            "energy": 0.65,
            "grid_confidence": 0.92,
            "blendable": True,
            "intro_bars": 16,
            "outro_bars": 16,
        },
        2: {
            "bpm": 125.0,
            "key": "9A",
            "energy": 0.70,
            "grid_confidence": 0.90,
            "blendable": True,
            "intro_bars": 16,
            "outro_bars": 16,
        },
        3: {"bpm": 87.0, "key": "8A", "energy": 0.60, "grid_confidence": 0.88, "blendable": True},
        4: {"bpm": 174.0, "key": "8A", "energy": 0.82, "grid_confidence": 0.90, "blendable": True},
        5: {"bpm": 92.0, "key": "2A", "energy": 0.40, "grid_confidence": 0.55, "blendable": False},
    }
    golden = predict_transition(1, 2, facts)
    assert golden.compat_score >= 80
    assert golden.tier == "golden"
    assert golden.predicted_move in {"bass_swap_blend", "filter_sweep"}

    half_double = predict_transition(3, 4, facts)
    assert half_double.half_double is True
    assert half_double.compat_score >= 70

    cliff = predict_transition(1, 5, facts)
    assert cliff.tier in {"rough", "cut_risk"}
    assert cliff.compat_score < golden.compat_score - 25


def test_lucy_rank_mixable_sequence_and_preview_with_bridges():
    facts = {
        10: {
            "bpm": 100.0,
            "key": "8A",
            "energy": 0.45,
            "grid_confidence": 0.90,
            "blendable": True,
            "title": "Warm",
            "artist": "A",
        },
        11: {
            "bpm": 128.0,
            "key": "2A",
            "energy": 0.92,
            "grid_confidence": 0.90,
            "blendable": True,
            "title": "Peak",
            "artist": "B",
        },
        12: {
            "bpm": 102.0,
            "key": "9A",
            "energy": 0.55,
            "grid_confidence": 0.90,
            "blendable": True,
            "title": "Groove",
            "artist": "C",
        },
        13: {
            "bpm": 126.0,
            "key": "1A",
            "energy": 0.86,
            "grid_confidence": 0.90,
            "blendable": True,
            "title": "Drive",
            "artist": "D",
        },
        14: {
            "bpm": 114.0,
            "key": "10A",
            "energy": 0.70,
            "grid_confidence": 0.90,
            "blendable": True,
            "title": "Bridge",
            "artist": "E",
        },
    }
    candidates = [{"id": sid, **facts[sid]} for sid in (11, 12, 13, 14)]
    # Seamless matches from 10 (100 BPM / 8A) should pick 12 (102 BPM / 9A) first
    matches = rank_mixable_tracks(10, candidates, facts, mode="seamless")
    assert matches[0].song_id == 12

    # Scrambled alternating order has terrible flow; sequence_tracks fixes it
    scrambled = [10, 11, 12, 13, 14]
    before = preview_mix_seams(scrambled, facts)
    sequenced = sequence_tracks(scrambled, facts, arc="build", feel="balanced")
    assert set(sequenced.order) == set(scrambled)
    assert sequenced.flow_score > before["flow_score"]
    assert sequenced.cut_risk_count <= before["cut_risk_count"]

    # Rough pair preview flags cut risk / rough jump on 100 -> 128 BPM + 6 Camelot step cliff
    rough_preview = preview_mix_seams([10, 11], facts)
    assert rough_preview["cut_risk_count"] + rough_preview["rough_count"] >= 1
    # Inserting bridge song 14 (114 BPM / 10A) raises flow score cleanly
    bridged_preview = preview_mix_seams([10, 14, 11], facts)
    assert bridged_preview["flow_score"] > rough_preview["flow_score"]


def test_afrobeats_short_chorus_ending_and_long_intro_never_collapse_to_cut(monkeypatch):
    """Real-world Afrobeats -> Afrobeats -> Stevie Wonder (120/1A -> 125/1A -> 124/12B -> 122/12A):
    chorus endings into long intros, syncopated 28 ms beat readings, and 7.5 dB intro level falls
    must keep blends/FX moves instead of collapsing into consecutive `cut_on_one` warnings."""
    from collections import Counter

    import selecta.planner.choose as choose_mod
    from selecta.seam_kinds import fallback_order
    from selecta.seams import ENGINE_REV, _swapped_by_old_fallback

    # Short 2:13 Afrobeats track ending directly on a chorus (no outro section)
    s_a = _make_song(4, bpm=120.0, camelot="1A", family="afro", genre="Afrobeats", bars=64)
    s_a.sections[-1]["label"] = "chorus"
    # Next track at 125 BPM / 1A with a long 24-bar intro
    s_b = _make_song(5, bpm=125.0, camelot="1A", family="afro", genre="Afrobeats", bars=68)
    s_b.sections[0]["end_bar"] = 24
    s_b.sections[1]["start_bar"] = 24

    pool = enumerate_candidates(s_a, s_b)
    blend_names = {c.recipe.name for c in pool if c.recipe.beatmatched}
    assert blend_names & {"bass_swap_blend", "filter_sweep"}

    # Even if syncopated percussion reads 28 ms beat alignment and intro drops 7.5 dB,
    # choose_transition must keep a musical move ahead of a warning cut_on_one
    def fake_render(script, _cache):
        return SimpleNamespace(script=script, seconds=12.0, audio=None)

    def fake_audit(rendered):
        if rendered.script.style == "cut_on_one":
            fail = SimpleNamespace(name="level fall", value=7.5, limit=3.5, passed=False)
            return SimpleNamespace(passed=False, failures=[fail], checks=[fail])
        if rendered.script.expects_beats_aligned:
            f1 = SimpleNamespace(name="beat alignment", value=28.0, limit=20.0, passed=False)
            f2 = SimpleNamespace(name="level fall", value=7.5, limit=3.5, passed=False)
            return SimpleNamespace(passed=False, failures=[f1, f2], checks=[f1, f2])
        fail = SimpleNamespace(name="level fall", value=7.5, limit=3.5, passed=False)
        return SimpleNamespace(passed=False, failures=[fail], checks=[fail])

    monkeypatch.setattr(choose_mod, "audit", fake_audit)
    choice = choose_transition(s_a, s_b, render_fn=fake_render)
    assert choice.candidate.recipe.name != "cut_on_one"

    # Desktop & legacy worker fallback_order exposes the expanded creative move palette
    order = fallback_order(4, 5, False, Counter())
    assert {"drop_swap", "hp_tension_cut", "vinyl_brake", "loop_roll_build"} <= set(order)
    assert order[-1] == "reverb_wash"

    # Legacy cached auto `cut_on_one` warnings self-heal once, while rev-2 / blends stay cached
    stale_cut = {
        "status": "ready",
        "style": "cut_on_one",
        "fell_back": True,
        "passed": False,
        "tried": [],
        "request": {"move": "auto"},
    }
    assert _swapped_by_old_fallback(stale_cut) is True
    assert _swapped_by_old_fallback({**stale_cut, "engine_rev": ENGINE_REV}) is False
    assert _swapped_by_old_fallback({**stale_cut, "style": "bass_swap_blend"}) is False

