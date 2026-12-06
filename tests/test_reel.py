import json
import random
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from helpers import song_from_track
from synth import make_track
from test_dj_craft_mashup import _cue, _pair
from typer.testing import CliRunner

from selecta import cli
from selecta import seams as seams_module
from selecta.api import FreshFiles
from selecta.audit.checks import AuditReport
from selecta.config import Settings
from selecta.planner import reel
from selecta.planner.choose import heard_seam
from selecta.planner.reel import _pick_pairs, lead_artist
from selecta.planner_core.recipes.acapella import acapella_out
from selecta.render.engine import Rendered
from selecta.seam_kinds import SeamRequest


def _library(tmp_path):
    songs = []
    for index, artist in enumerate(("Ana", "Ana feat. Bo", "Cy", "Di", "Ed")):
        song = song_from_track(tmp_path, f"s{index}", make_track(bars=48, seed=index))
        song.artist = artist
        songs.append(song)
    return songs


def test_a_reel_page_is_never_reused_without_asking_and_audio_can_still_seek(tmp_path):
    (tmp_path / "index.html").write_text("<p>reel</p>", "utf-8")
    (tmp_path / "clip.flac").write_bytes(b"0" * 5000)
    server = FastAPI()
    server.mount("/", FreshFiles(directory=tmp_path, html=True))
    client = TestClient(server)
    assert client.get("/").headers["cache-control"] == "no-cache"
    part = client.get("/clip.flac", headers={"Range": "bytes=100-199"})
    assert part.status_code == 206
    assert len(part.content) == 100


def test_featured_credits_count_as_the_same_artist(tmp_path):
    first, second, *_ = _library(tmp_path)
    assert lead_artist(first) == lead_artist(second)


def test_a_reel_never_pairs_an_artist_with_itself_or_reuses_one(tmp_path):
    library = _library(tmp_path)

    pairs = _pick_pairs("cut_on_one", library, {"cy"}, random.Random(1))

    assert pairs
    for _, a, b in pairs:
        assert lead_artist(a) != lead_artist(b)
        assert "cy" not in {lead_artist(a), lead_artist(b)}


# --- where the dev tools say the seam is (T-20261204-1543) ---------------------------------------


def _vocals_out():
    """Vocals out, rendered as silence: its overlap starts where A's band falls away, a bar or
    two before its cut, where B lands on A's exit cue (bar 24)."""
    a, b = _pair()
    script = acapella_out(a, b, _cue(a, 24), _cue(b, 16, "chorus"), 0)
    assert script is not None
    quiet = np.zeros((4800, 2), dtype=np.float32)
    return a, b, Rendered(script, quiet, quiet, quiet)


def test_vocals_out_is_heard_at_its_cut_and_a_move_without_one_where_its_overlap_starts():
    a, _b, rendered = _vocals_out()
    script = rendered.script
    assert script.overlap[0] < script.meta["cut"]
    assert heard_seam(script) == script.meta["cut"]
    assert float(script.a.warp.source_at(heard_seam(script))) == pytest.approx(a.bar_time(24))
    assert heard_seam(replace(script, meta={})) == script.overlap[0]
    for odd in (float("nan"), -1.0, script.duration + 1.0, True, "6.0", None):
        assert heard_seam(replace(script, meta={"cut": odd})) == script.overlap[0]


def test_the_reel_marks_the_seam_and_the_exit_bar_where_vocals_out_hands_over(
    tmp_path, monkeypatch
):
    a, b, rendered = _vocals_out()
    cut = rendered.script.meta["cut"]
    monkeypatch.setattr(reel, "in_context", lambda *_: (np.zeros((480, 2), np.float32), 16.0))
    report = AuditReport()
    candidate = SimpleNamespace(
        reasons=["why"], bars=0, exit_cue=_cue(a, 24), entry_cue=_cue(b, 16, "chorus")
    )
    chosen = reel._entry(1, SimpleNamespace(rendered=rendered, report=report, candidate=candidate),
                         tmp_path, None)
    assert chosen.seam_at == round(16.0 + cut, 2)
    line = SimpleNamespace(text="words")
    take = SimpleNamespace(
        rendered=rendered, report=report, link=SimpleNamespace(line_a=line, line_b=line)
    )
    spoken = reel.word_entry(2, take, tmp_path, None)
    assert (spoken.seam_at, spoken.exit_bar) == (round(16.0 + cut, 2), 24)


def test_selecta_mix_and_a_seam_s_preview_say_the_seam_is_where_b_lands(tmp_path, monkeypatch):
    a, b, rendered = _vocals_out()
    cut = rendered.script.meta["cut"]
    choice = SimpleNamespace(
        rendered=rendered,
        report=AuditReport(),
        candidate=SimpleNamespace(recipe=SimpleNamespace(name="acapella_out"), reasons=["why"],
                                  bars=0),
        fell_back=False,
        attempts=[],
    )
    monkeypatch.setattr(cli, "_open", lambda: (None, None))
    monkeypatch.setattr("selecta.analysis.song.load_song", lambda _c, _s, song: {1: a, 2: b}[song])
    monkeypatch.setattr("selecta.planner.choose.choose_transition", lambda *_a, **_k: choice)
    in_context = lambda *_: (np.zeros((480, 2), np.float32), 16.0)  # noqa: E731
    monkeypatch.setattr("selecta.render.engine.in_context", in_context)
    said = CliRunner().invoke(cli.app, ["mix", "1", "2", "-o", str(tmp_path / "mix.flac")])
    assert said.exit_code == 0, said.output
    assert f"The seam is at {16.0 + cut:.1f} s." in " ".join(said.output.split())

    monkeypatch.setattr(seams_module, "in_context", in_context)
    store = seams_module.SeamStore(Settings(tmp_path / "home"))
    saved = store._save(SeamRequest(a.id, b.id, "acapella_out"), rendered, AuditReport(), "why",
                        False)
    assert saved["preview_seam"] == 16.0 + cut
    kept = json.loads((store.folder(saved["key"]) / "seam.json").read_text("utf-8"))
    assert kept["preview_seam"] == 16.0 + cut
