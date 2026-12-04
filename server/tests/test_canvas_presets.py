"""Canvas style presets (docs/CANVAS_PRESETS.md): schema, list/get/pick, kit_extras checks,
previews, and a real Playwright render of one frame per preset."""
import json

import pytest

from app.canvas import design, page
from app.canvas import presets as P

W, H = 640, 360
ALL = P.ids()


def test_library_size_and_ids():
    assert 8 <= len(ALL) <= 12
    for pid in ALL:
        assert (P.DIR / f"{pid}.json").exists()
        assert P.get_preset(pid)["id"] == pid


@pytest.mark.parametrize("pid", ALL)
def test_every_preset_validates(pid):
    assert P.validate(P.get_preset(pid)) == []


def test_validate_reports_problems():
    p = P.get_preset(ALL[0])
    p["theme"]["accent"] = "red"
    p["type"]["title"] = 0.2
    p["motion"]["ease"] = "bouncy"
    p["prompt"] = "x" * 1300
    p["kit_extras"] = "function makeKit(T) { const t = Math.random(); }\nfunction a() { return Date.now(); }"
    del p["dont"]
    assert P.validate(p) == ["missing key dont"]
    p["dont"] = ["x"]
    bad = " | ".join(P.validate(p))
    for frag in ("theme.accent", "type.title", "motion.ease", "prompt is 1300", "Math.random",
                 "Date"):
        assert frag in bad, frag
    p2 = P.get_preset(ALL[0])
    p2["theme"]["font"] = '"No Such Font",sans-serif'
    assert any("CJK" in x for x in P.validate(p2))
    if P.installed_fonts() is not None:
        assert any("not installed" in x for x in P.validate(p2))
    p3 = P.get_preset(ALL[0])
    p3["kit_extras"] = "function broken( {"
    assert any("syntax" in x for x in P.validate(p3))


def test_list_and_get():
    rows = P.list_presets()
    assert [r["id"] for r in rows] == ALL
    for r in rows:
        assert set(r) == {"id", "name", "summary", "best_for", "preview"}
        assert r["preview"] and r["preview"].endswith(f"{r['id']}.jpg")
    with pytest.raises(KeyError):
        P.get_preset("no-such-preset")
    a = P.get_preset(ALL[0])
    a["name"] = "changed"
    assert P.get_preset(ALL[0])["name"] != "changed"  # a copy


@pytest.mark.parametrize("topic,want", [
    ("唐朝长安的兴衰", {"lacquer-gold", "paper-ink"}),
    ("丝绸之路地图", {"paper-ink"}),
    ("二次函数与导数", {"math-dark"}),
    ("GPU 芯片架构工程", {"blueprint"}),
    ("搜索引擎发展史 时间线", {"neon-timeline"}),
    ("新产品发布会", {"shotcraft-promo"}),
    ("经济观点评论", {"editorial"}),
    ("像素游戏的历史", {"pixel-16bit"}),
    ("光合作用科普 给小朋友", {"flat-infographic"}),
    ("LLM 推理的 Prefill 和 Decode", {"dark-keynote"}),
    ("hello", {P.DEFAULT_ID}),
])
def test_pick(topic, want):
    assert P.pick(topic) in want


def test_pick_uses_scenes_and_is_deterministic():
    scenes = [{"title": "坐标轴", "narration": "这个函数的导数", "visual": "公式逐项出现"}]
    assert P.pick("一个问题", scenes) == "math-dark"
    assert P.pick("一个问题", scenes) == P.pick("一个问题", scenes)


def test_resolve():
    assert P.resolve(None, "x") is None and P.resolve("", "x") is None
    assert P.resolve("auto", "二次函数") == "math-dark"
    assert P.resolve("blueprint", "x") == "blueprint"
    with pytest.raises(KeyError):
        P.resolve("nope", "x")


@pytest.mark.parametrize("pid", ALL)
def test_kit_extras_check_js(pid):
    p = P.get_preset(pid)
    assert P.extras_names(p["kit_extras"])
    assert page.check_js(P.kit_extras_js(p), "kit") == []
    assert page.check_js(P.demo_draw(p), "draw") == []


@pytest.mark.parametrize("pid", ALL)
def test_seed_style_and_design_note(pid):
    p = P.get_preset(pid)
    st = P.seed_style(p)
    assert st["theme"]["bg"] == p["theme"]["bg"] and st["theme"]["accent"] == p["theme"]["accent"]
    assert st["type"] == p["type"]  # already inside the clamps: unchanged by normalize_style
    assert st["transition"]["in_frames"] == p["transition"]["in_frames"]
    assert st["motion"]["ease"] == p["motion"]["ease"]
    assert {a["name"] for a in st["kit_api"]} >= set(design.REQUIRED)
    note = P.design_note(p)
    assert p["prompt"] in note and p["theme"]["bg"] in note
    for name in P.extras_names(p["kit_extras"]):
        assert name == "rng" or name + "(" in note
    assert "function makeKit" not in note  # helper ideas, not code to copy


@pytest.mark.parametrize("pid", ALL)
def test_preview_exists_and_small(pid):
    pv = P.preview_path(pid)
    assert pv.exists(), pv
    assert pv.stat().st_size <= 150 * 1024
    from PIL import Image
    with Image.open(pv) as im:
        assert im.format == "JPEG" and im.width == 1280


def test_sources_cited():
    for pid in ALL:
        src = P.get_preset(pid)["source"]
        assert src["repo"] in ("yihui-dev/awesome-opus5-5-videos", "Vincentwei1021/video-shotcraft")
        assert src["author"].startswith("@") and src["item"].startswith("https://")


def test_render_one_frame_per_preset(tmp_path):
    """Real Playwright: one page with one scene per preset; each scene's kit = that preset's
    kit_extras (makeKit is per page, so each preset gets its own page), draws its demo."""
    from PIL import Image
    for pid in ALL:
        p = P.get_preset(pid)
        style = P.seed_style(p)
        html = page.build_page([{"id": "s", "title": pid}], [60], {"s": P.demo_draw(p)}, W, H,
                               kit_js=P.kit_extras_js(p), style=style)
        pg = page.write_page(tmp_path, html)
        paths, errors = page.render_stills(pg, [30], tmp_path / "st", W, H, prefix=pid)
        assert errors == [], (pid, errors)
        with Image.open(paths[0]) as im:
            im = im.convert("RGB")
            bg = tuple(int(p["theme"]["bg"][i:i + 2], 16) for i in (1, 3, 5))
            corner = im.getpixel((W - 3, H // 2))
            # background painted in (about) the theme colour, and something drawn on it
            assert max(abs(a - b) for a, b in zip(corner, bg)) < 60, (pid, corner, bg)
            assert len(im.resize((64, 36)).getcolors(4096) or []) > 8, pid
