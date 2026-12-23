import copy
from pathlib import Path

import pytest

from app.film import __main__ as cli
from app.film import assemble as asm
from app.film import timeline


@pytest.fixture
def tl():
    return copy.deepcopy(timeline.load())


def test_spec_loads_and_shape(tl):
    assert [c["id"] for c in tl["chapters"]] == [f"ch{i}" for i in range(1, 7)]
    assert timeline.code_chapters(tl) == ["ch1", "ch2", "ch5"]
    ai = [s for c in tl["chapters"] for s in c["shots"] if s["kind"] == "ai"]
    assert len(ai) == 6 and {s["model"] for s in ai} <= set(timeline.MODELS)
    assert len(tl["transitions"]) == 5


def test_gap_detected(tl):
    tl["chapters"][1]["start"] += 1
    with pytest.raises(timeline.TimelineError, match="gap"):
        timeline.validate(tl)


def test_overlap_detected(tl):
    tl["chapters"][2]["shots"][1]["start"] -= 1
    with pytest.raises(timeline.TimelineError, match="overlap"):
        timeline.validate(tl)


def test_total_must_be_90(tl):
    last = tl["chapters"][-1]
    last["duration"] = 10
    last["shots"][-1]["duration"] -= 5
    with pytest.raises(timeline.TimelineError, match="total duration"):
        timeline.validate(tl)


def test_unknown_model(tl):
    tl["chapters"][2]["shots"][0]["model"] = "Nope-V1"
    with pytest.raises(timeline.TimelineError, match="unknown model"):
        timeline.validate(tl)


def test_unknown_transition(tl):
    tl["transitions"][0]["type"] = "wipe"
    with pytest.raises(timeline.TimelineError, match="unknown type"):
        timeline.validate(tl)


def test_master_cmd_offsets_keep_total_90(tl):
    cmd = asm.master_cmd(tl, [Path(f"c{i}.mp4") for i in range(6)], Path("m.mp4"))
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert graph.count("xfade=") == 5
    assert "transition=pixelize:duration=1:offset=15" in graph
    assert "transition=fade:duration=0.5:offset=45" in graph  # match_cut
    assert graph.endswith("[x4]")
    lengths = asm.chapter_lengths(tl)
    assert lengths == [16, 16, 15.5, 16, 16, 15]
    # chain: last xfade offset + last chapter length == 90
    assert 75 + lengths[-1] == 90


def test_upscale_cmd_is_2k_lanczos_unsharp():
    cmd = asm.upscale_cmd(Path("m.mp4"), Path("f.mp4"), 30)
    vf = cmd[cmd.index("-vf") + 1]
    assert "scale=2560:1440:flags=lanczos" in vf and "unsharp" in vf
    assert "libx264" in cmd and "yuv420p" in cmd


def test_card_cmd_strips_unsafe_text():
    cmd = asm.card_cmd("A: it's 100%", "0x111111", 15, Path("c.mp4"), 30)
    vf = cmd[cmd.index("-vf") + 1]
    assert "text='A  its 100'" in vf


def test_render_cmd_maps_chapter_to_composition():
    cmd = cli.render_cmd("ch5", Path("out.mp4"), 2)
    assert cmd[1:4] == ["render", "src/index.ts", "Ch5"]


def test_render_rejects_ai_chapter():
    with pytest.raises(SystemExit):
        cli.render("ch3")


def test_plan_prints(capsys):
    assert cli.main(["plan"]) == 0
    assert "ch3-s2" in capsys.readouterr().out


def test_particle_math_js():
    """Unit tests for the Ch1/Ch2 particle math (seeded field, spiral arms, rotation curve, colour ramp)."""
    import shutil
    import subprocess

    node = shutil.which("node")
    assert node, "node is required for the film JS tests"
    js = Path(cli.JS) / "src"
    r = subprocess.run([node, "--test", str(js / "fieldmath.test.mjs")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_ch5_math_js():
    """Unit tests for the Ch5 math (preferential attachment, force layout, Kuramoto phase locking, iris, camera)."""
    import shutil
    import subprocess

    node = shutil.which("node")
    assert node, "node is required for the film JS tests"
    js = Path(cli.JS) / "src"
    r = subprocess.run([node, "--test", str(js / "netmath.test.mjs")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
