import copy

import pytest

from app.film import audio, timeline


@pytest.fixture
def tl():
    return copy.deepcopy(timeline.load())


def test_cut_points_boundaries_and_midpoints(tl):
    pts = audio.cut_points(tl)
    assert len(pts) == 10
    assert [p["t"] for p in pts[:2]] == [15.0, 15.5]
    assert pts[0]["kind"] == "boundary" and pts[1]["kind"] == "transition_mid"


def test_snap_within_window_and_nearest():
    pts = [{"id": "a", "kind": "boundary", "t": 15.0}, {"id": "b", "kind": "boundary", "t": 30.0}]
    out = audio.snap_cuts(pts, [14.5, 15.6, 31.0])
    assert out[0]["after"] == 14.5 and out[0]["snapped"]       # 0.5 away beats 0.6
    assert out[1]["after"] == 30.0 and not out[1]["snapped"]   # 1.0 s away: stays


def test_snap_bounds_order_and_total(tl):
    pts = audio.cut_points(tl)
    ons = [p["t"] + d for p in pts for d in (-0.7, 0.2)] + [0.1, 89.95]
    out = audio.snap_cuts(pts, ons)
    afters = [p["after"] for p in out]
    assert afters == sorted(afters)
    assert all(0 < a < timeline.TOTAL for a in afters)
    assert all(abs(p["after"] - p["before"]) <= audio.SNAP + 1e-9 for p in out)
    # ends are fixed, so chapter lengths still sum to 90
    edges = [0.0] + [p["after"] for p in out if p["kind"] == "boundary"] + [timeline.TOTAL]
    assert sum(b - a for a, b in zip(edges, edges[1:])) == pytest.approx(90.0)


def test_snap_no_onsets_leaves_cuts():
    pts = [{"id": "a", "kind": "boundary", "t": 15.0}]
    assert audio.snap_cuts(pts, [])[0]["after"] == 15.0


def test_mix_cmd_music_only():
    cmd = audio.mix_cmd(audio.Path("bed.wav"), [], audio.Path("mix.wav"))
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert cmd.count("-i") == 1 and "amix=inputs=1" in fc
    assert "loudnorm=I=-16" in fc and "atrim=0:90" in fc and cmd[-1] == "mix.wav"


def test_mix_cmd_with_clips_ducked_and_placed():
    clips = [("ch3-s1", 30.0, 8.0, audio.Path("a.mp4")), ("ch4-s1", 45.0, 7.5, audio.Path("b.mp4"))]
    cmd = audio.mix_cmd(audio.Path("bed.wav"), clips, audio.Path("mix.wav"))
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert cmd.count("-i") == 3 and "amix=inputs=3" in fc
    assert "volume=-10dB" in fc and "adelay=30000|30000" in fc and "adelay=45000|45000" in fc
    assert "afade=t=in:d=0.3" in fc and "afade=t=out:st=7.7:d=0.3" in fc


def test_mix_cmd_analysis_and_linear_pass():
    a = audio.mix_cmd(audio.Path("bed.wav"), [], None)
    assert "print_format=json" in a[a.index("-filter_complex") + 1] and a[-2:] == ["null", "-"]
    m = {"input_i": "-20", "input_tp": "-3", "input_lra": "4", "input_thresh": "-30", "target_offset": "0.5"}
    b = audio.mix_cmd(audio.Path("bed.wav"), [], audio.Path("o.wav"), measured=m)
    assert "linear=true" in b[b.index("-filter_complex") + 1]


def test_ai_clips_skips_missing(tl, tmp_path):
    assert audio.ai_clips(tl, tmp_path) == []
    (tmp_path / "clips").mkdir()
    (tmp_path / "clips" / "ch3-s1.mp4").write_bytes(b"x")
    assert [c[0] for c in audio.ai_clips(tl, tmp_path)] == ["ch3-s1"]
