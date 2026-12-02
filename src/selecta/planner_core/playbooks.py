"""Sub-genre DJ playbooks: turning broad family buckets into real club & open-format craft.

The research report ("Smooth Mixes Lock Beat, Phrase and Bass") shows that a single "dance" or
"afro" bucket conflates styles with opposing mixing rules: trance wants 32-64 bar tonal blends,
amapiano requires strict log-drum bass separation, UKG requires one-drummer swing/hat swaps,
DnB supports double drops, hip-hop relies on post-chorus exits and 4-8 bar beat loops, and
partner Latin (salsa/bachata) wants clean phrase finishes with near-zero overlap.

Pure module: reads only `SongInfo` facts, never touches disk, network, or audio.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np

from selecta.analysis.song import SongInfo


@dataclass(frozen=True)
class Playbook:
    name: str
    blend_bars: tuple[int, ...]
    preferred_moves: frozenset[str]
    key_relevance: float
    bass_swap_beats: float
    bass_crossover_hz: float
    protect_log_drum: bool = False
    strict_one_drummer: bool = False
    allow_double_drop: bool = False
    avoid_overlap: bool = False
    prefer_short_exits: bool = False


PLAYBOOKS: dict[str, Playbook] = {
    "house_techno": Playbook(
        name="house_techno",
        blend_bars=(16, 32, 8),
        preferred_moves=frozenset(
            {"bass_swap_blend", "filter_sweep", "loop_room", "tempo_bridge", "drop_swap"}
        ),
        key_relevance=0.75,
        bass_swap_beats=1.0,
        bass_crossover_hz=185.0,
        allow_double_drop=True,
    ),
    "trance_prog": Playbook(
        name="trance_prog",
        blend_bars=(32, 16, 64),
        preferred_moves=frozenset({"bass_swap_blend", "filter_sweep", "loop_room"}),
        key_relevance=1.0,
        bass_swap_beats=4.0,
        bass_crossover_hz=190.0,
    ),
    "afro_house": Playbook(
        name="afro_house",
        blend_bars=(16, 32, 8),
        preferred_moves=frozenset({"bass_swap_blend", "filter_sweep", "loop_room"}),
        key_relevance=0.70,
        bass_swap_beats=2.0,
        bass_crossover_hz=175.0,
    ),
    "amapiano": Playbook(
        name="amapiano",
        blend_bars=(8, 16),
        preferred_moves=frozenset({"bass_swap_blend", "filter_sweep", "loop_room", "echo_out"}),
        key_relevance=0.65,
        bass_swap_beats=1.0,
        bass_crossover_hz=145.0,
        protect_log_drum=True,
        strict_one_drummer=True,
    ),
    "dnb_jungle": Playbook(
        name="dnb_jungle",
        blend_bars=(16, 8),
        preferred_moves=frozenset(
            {"bass_swap_blend", "double_drop", "drop_swap", "filter_sweep", "hp_tension_cut"}
        ),
        key_relevance=0.70,
        bass_swap_beats=1.0,
        bass_crossover_hz=160.0,
        allow_double_drop=True,
    ),
    "ukg_dubstep_140": Playbook(
        name="ukg_dubstep_140",
        blend_bars=(8, 16),
        preferred_moves=frozenset(
            {"bass_swap_blend", "drop_swap", "hp_tension_cut", "loop_roll_build", "double_drop"}
        ),
        key_relevance=0.60,
        bass_swap_beats=1.0,
        bass_crossover_hz=150.0,
        strict_one_drummer=True,
        allow_double_drop=True,
    ),
    "hiphop_rnb": Playbook(
        name="hiphop_rnb",
        blend_bars=(8, 4),
        preferred_moves=frozenset(
            {
                "echo_out",
                "delay_throw",
                "loop_room",
                "drop_swap",
                "hp_tension_cut",
                "vinyl_brake",
                "bass_swap_blend",
            }
        ),
        key_relevance=0.35,
        bass_swap_beats=1.0,
        bass_crossover_hz=145.0,
        prefer_short_exits=True,
    ),
    "afrobeats_reggaeton": Playbook(
        name="afrobeats_reggaeton",
        blend_bars=(8, 16),
        preferred_moves=frozenset(
            {
                "bass_swap_blend",
                "filter_sweep",
                "echo_out",
                "hp_tension_cut",
                "loop_room",
                "drop_swap",
            }
        ),
        key_relevance=0.55,
        bass_swap_beats=1.0,
        bass_crossover_hz=165.0,
        strict_one_drummer=True,
    ),
    "pop_open_format": Playbook(
        name="pop_open_format",
        blend_bars=(8, 16),
        preferred_moves=frozenset(
            {
                "filter_sweep",
                "bass_swap_blend",
                "echo_out",
                "reverb_wash",
                "drop_swap",
                "hp_tension_cut",
                "tempo_bridge",
            }
        ),
        key_relevance=0.65,
        bass_swap_beats=2.0,
        bass_crossover_hz=185.0,
    ),
    "rock_live": Playbook(
        name="rock_live",
        blend_bars=(8,),
        preferred_moves=frozenset({"echo_out", "reverb_wash", "hp_tension_cut", "vinyl_brake"}),
        key_relevance=0.45,
        bass_swap_beats=2.0,
        bass_crossover_hz=190.0,
        prefer_short_exits=True,
    ),
    "partner_latin": Playbook(
        name="partner_latin",
        blend_bars=(),
        preferred_moves=frozenset({"echo_out", "reverb_wash", "cut_on_one"}),
        key_relevance=0.25,
        bass_swap_beats=1.0,
        bass_crossover_hz=180.0,
        avoid_overlap=True,
        prefer_short_exits=True,
    ),
}

_GENRE_RULES: tuple[tuple[str, str], ...] = (
    ("partner_latin", r"salsa|bachata|merengue|kizomba|tango|cha.?cha|bolero"),
    ("amapiano", r"amapiano"),
    ("afro_house", r"afro.?house|gqom|3.?step"),
    ("trance_prog", r"trance|progressive|melodic house|melodic techno|psytrance|uplifting"),
    ("dnb_jungle", r"drum.?(&|and|n).?bass|dnb|jungle|liquid|neurofunk|jump.?up"),
    ("ukg_dubstep_140", r"garage|ukg|2.?step|dubstep|grime|bassline|140|riddim|footwork"),
    (
        "house_techno",
        r"house|techno|tech.?house|deep|minimal|disco|nu.?disco|electro|edm|club|acid",
    ),
    ("afrobeats_reggaeton", r"afro|reggaeton|dembow|dancehall|soca|cumbia|baile|moombahton"),
    ("hiphop_rnb", r"hip.?hop|rap|trap|drill|r&b|rnb|soul|boom.?bap|lo.?fi|phonk"),
    ("rock_live", r"rock|metal|punk|indie|alternativ|grunge|folk|country|acoustic|jazz|blues"),
    ("pop_open_format", r"pop|k-pop|synthpop|funk|latin"),
)


def detect_playbook(song: SongInfo) -> Playbook:
    """Infer the most accurate DJ playbook from genre tags + measured acoustic traits."""
    text = (song.genre or "").lower()
    for name, pattern in _GENRE_RULES:
        if re.search(pattern, text):
            return PLAYBOOKS[name]

    bpm = float(song.bpm or 0.0)
    mean_swing = (
        float(np.median(song.swing_bars))
        if song.swing_bars is not None and song.swing_bars.size
        else 0.5
    )
    mean_low = float(np.median(song.low_share_bars)) if song.low_share_bars.size else 0.25

    if song.family == "afro":
        if 106.0 <= bpm <= 118.5 and mean_low >= 0.28:
            return PLAYBOOKS["amapiano"]
        if 118.5 < bpm <= 126.0:
            return PLAYBOOKS["afro_house"]
        return PLAYBOOKS["afrobeats_reggaeton"]
    if song.family == "dance":
        if bpm >= 160.0:
            return PLAYBOOKS["dnb_jungle"]
        if 127.0 <= bpm <= 145.0 and mean_swing >= 0.57:
            return PLAYBOOKS["ukg_dubstep_140"]
        return PLAYBOOKS["house_techno"]
    if song.family in {"hiphop", "rnb"}:
        return PLAYBOOKS["hiphop_rnb"]
    if song.family == "latin":
        return PLAYBOOKS["afrobeats_reggaeton"]
    if song.family == "rock":
        return PLAYBOOKS["rock_live"]
    if song.family == "pop":
        return PLAYBOOKS["pop_open_format"]

    # Tagless fallback using measured BPM & groove stability
    if not song.constant_tempo and song.grid_confidence < 0.65:
        return PLAYBOOKS["rock_live"]
    if bpm >= 162.0:
        return PLAYBOOKS["dnb_jungle"]
    if 118.0 <= bpm <= 136.0 and mean_low >= 0.25:
        return PLAYBOOKS["house_techno"]
    if 107.0 <= bpm <= 117.5 and mean_low >= 0.30:
        return PLAYBOOKS["amapiano"]
    if bpm <= 102.0:
        return PLAYBOOKS["hiphop_rnb"]
    return PLAYBOOKS["pop_open_format"]


def pair_playbook(a: SongInfo, b: SongInfo) -> Playbook:
    """Resolve the governing playbook for a transition from A into B."""
    pa, pb = detect_playbook(a), detect_playbook(b)
    if pa.name == pb.name:
        return pa
    if pa.avoid_overlap or pb.avoid_overlap:
        return PLAYBOOKS["partner_latin"]
    if pa.protect_log_drum or pb.protect_log_drum:
        return PLAYBOOKS["amapiano"]
    if pa.strict_one_drummer or pb.strict_one_drummer:
        return pb if pb.strict_one_drummer else pa
    # Prefer the incoming track's playbook when crossing genres (prepare the room for B)
    return pb
