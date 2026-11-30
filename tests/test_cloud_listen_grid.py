"""Listen's beat grid for a cloud library song (cloud.listen_grid).

Listen in Cloud built a song's detail from its waveform alone, so the countdown to a transition
said "Beat grid unavailable" though the cloud studio had measured every beat (staging,
2026-11-30). The grid route sends the Desktop's song detail numbers: beats, bars, sections.
"""

# ruff: noqa: F811  (each test takes the `cloud` fixture imported below)
from __future__ import annotations

from test_cloud_brain_routes import ALICE, _auth, _infos, cloud  # noqa: F401  (the fixture)


def test_a_measured_song_answers_its_beats_bars_and_sections(cloud):
    song_id = cloud["ids"][0]
    answer = cloud["client"].get(f"/api/song-facts/{song_id}/grid", headers=_auth(ALICE))
    assert answer.status_code == 200, answer.text
    grid = answer.json()
    (info,) = _infos([song_id])
    assert grid["id"] == song_id
    assert grid["beats_per_bar"] == info.beats_per_bar
    assert grid["beat_times"] == [round(float(at), 3) for at in info.beats]
    assert grid["bar_times"] == [round(float(at), 3) for at in info.bar_times]
    assert len(grid["beat_times"]) > len(grid["bar_times"]) > 0
    assert all(section["start"] <= section["end"] for section in grid["sections"])
    # numbers only: no path, file, audio or waveform rides along
    assert set(grid) == {"id", "bpm", "beats_per_bar", "beat_times", "bar_times", "sections"}


def test_a_song_never_measured_is_not_measured(cloud):
    unmeasured = cloud["unmeasured"]
    answer = cloud["client"].get(f"/api/song-facts/{unmeasured}/grid", headers=_auth(ALICE))
    assert answer.status_code == 404
    assert answer.json()["detail"]["code"] == "not_measured"


def test_another_account_cannot_read_the_grid(cloud):
    answer = cloud["client"].get(f"/api/song-facts/{cloud['ids'][0]}/grid")
    assert answer.status_code == 401


def test_the_grid_is_refused_with_its_flag_off(cloud):
    from selecta import flags

    flags.use("-cloud.listen_grid")
    answer = cloud["client"].get(f"/api/song-facts/{cloud['ids'][0]}/grid", headers=_auth(ALICE))
    assert answer.status_code == 403
    assert answer.json()["code"] == "flag_off"
