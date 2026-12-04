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


# ---- cached kits (docs/CANVAS_MODES_CONTRACT.md §2) -------------------------------------------

from app.canvas.presets import build_kits as B  # noqa: E402


def test_has_kit_and_load_kit_for_every_preset():
    for pid in ALL:
        assert P.has_kit(pid), pid
        style, kit = P.load_kit(pid)
        assert style["preset"] == pid and "function makeKit(T)" in kit
    assert not P.has_kit("no-such-preset") and not P.has_kit("../etc")
    with pytest.raises(KeyError):
        P.load_kit("no-such-preset")


@pytest.mark.parametrize("pid", ALL)
def test_cached_style_and_kit_format(pid):
    p = P.get_preset(pid)
    style, kit = P.load_kit(pid)
    assert style["theme"] == P.seed_style(p)["theme"] and style["type"] == p["type"]
    for k in ("kit_api", "motifs", "theme", "type", "safe", "transition", "motion", "notes"):
        assert k in style, k
    api = {a["name"] for a in style["kit_api"]}
    assert api >= set(design.REQUIRED)
    assert api >= set(P.extras_names(p["kit_extras"])) - {"rng"}  # preset helpers, for draw()
    for m in style["motifs"]:
        assert B.IDENT.match(m["helper"]) and m["helper"] in api
        assert m["helper"] not in P.extras_names(p["kit_extras"])
    # already normalised: normalize_style changes none of the contract fields
    again = design.normalize_style({k: v for k, v in style.items() if k != "preset"}, style)
    for k in ("theme", "type", "safe", "transition", "motion", "motifs"):
        assert again[k] == style[k], k
    assert page.check_js(kit, "kit") == []
    for name in P.extras_names(p["kit_extras"]):
        assert f"function {name}(" in kit
    run = json.loads((P.PREVIEWS / "runs" / f"{pid}.json").read_text())
    assert run["kind"] == "cached-kit" and run["kit_ok"] is True


def test_cached_kits_probe_and_samples_render(tmp_path):
    """Real Playwright: every cached kit passes design.probe_kit (all REQUIRED_API, kit_api and
    motif helpers), and its sample.js draws the preview frames without a draw() error."""
    for pid in ALL:
        style, kit = P.load_kit(pid)
        assert B.check_kit(tmp_path / pid, style, kit) == [], pid
        sample = P.DIR / pid / "sample.js"
        if not sample.exists():  # preview kept from the earlier live design run (its record says so)
            run = json.loads((P.PREVIEWS / "runs" / f"{pid}.json").read_text())
            assert run["preview_run"]["kind"] == "live", pid
            continue
        code = sample.read_text()
        assert page.check_js(code, "draw") == [], pid
        paths, errors = B.render_preview(pid, tmp_path / pid, style, kit, code)
        assert errors == [] and len(paths) == 4, (pid, errors[:2])


def _kit():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from test_canvas_design import KIT, STYLE
    return KIT, STYLE


@pytest.mark.parametrize("pid", ALL)
def test_cached_kit_files_are_the_final_form_merged_once(pid):
    """load_kit runs design.finish_style + merge_extras; the committed files are already in that
    form (no double wrapping, the older build_kits merge format is gone), and merging again
    changes nothing."""
    p = P.get_preset(pid)
    style, kit = P.load_kit(pid)
    d = P.kit_dir(pid)
    assert kit == (d / "kit.js").read_text()
    assert style == json.loads((d / "style.json").read_text())
    assert design.merge_extras(kit, p) == kit
    assert design.LEGACY_MARK not in kit
    assert kit.count(design.MERGE_MARK) == 1 and kit.count("function __presetKit(T)") == 1
    assert kit.count("function makeKit(T)") == 1 and kit.count("function __modelKit(T)") == 1
    assert design.unmerge_extras(kit).count("function makeKit(T)") == 1
    assert style["theme"] == design.seed_style(p)["theme"]


def test_merge_extras_unwraps_the_legacy_format(tmp_path):
    """A kit in the older build_kits merge format is merged once (not wrapped twice) and
    still probes; the preset's helper wins a clash."""
    kit, style = _kit()
    p = P.get_preset("paper-ink")
    clash = kit.replace("return {", "function seal() { return 'base'; }\n  return { seal,", 1)
    extra = P.kit_extras_js(p).replace("function makeKit(T)", "function __presetKit(T)", 1)
    ind = lambda s: "\n".join("  " + x if x.strip() else x for x in s.strip().splitlines())  # noqa: E731
    legacy = ("function makeKit(T) {\n" + ind(clash.replace("function makeKit(T)",
              "function __baseKit(T)", 1)) + "\n  " + design.LEGACY_MARK + " (paper-ink)\n"
              + ind(extra) + "\n  return Object.assign({}, __baseKit(T), __presetKit(T));\n}\n")
    assert design.unmerge_extras(legacy).strip() == clash.strip()
    m = design.merge_extras(legacy, p)
    assert m == design.merge_extras(clash, p) and design.merge_extras(m, p) == m
    assert design.LEGACY_MARK not in m and m.count("function __presetKit(T)") == 1
    names = design.kit_names(tmp_path, m, style)
    assert set(names) >= set(design.REQUIRED) | set(P.extras_names(p["kit_extras"]))
    st = design.finish_style(style, None, p, names)
    assert B.check_kit(tmp_path, st, m) == []
    probe = ("function draw(ctx, f, n, W, H, T) { const r = T.k.seal(ctx, 50, 50, 40, '印');"
             " if (r === 'base') throw new Error('base seal won'); }")
    html = page.build_page([{"id": "s", "title": "s"}], [10], {"s": probe}, W, H, kit_js=m, style=st)
    _, errors = page.render_stills(page.write_page(tmp_path, html), [2], tmp_path / "st", W, H)
    assert errors == []


def test_finish_style_splits_drops_and_pins_preset_values(tmp_path):
    kit, style = _kit()
    p = P.get_preset("chalkboard")
    raw = json.loads(json.dumps(style))
    raw["theme"]["bg"] = "#ffffff"
    raw["type"]["title"] = 0.08
    raw["transition"] = {"in_frames": 29}
    raw["motifs"] = [{"name": "line", "helper": "gpuIcon / chalkLine", "desc": "d"},
                     {"name": "no", "helper": "notThere", "desc": "d"},
                     {"name": "lbl", "helper": "label", "desc": "d"}]
    raw["kit_api"] = [{"name": "a, b", "sig": "", "desc": ""}]
    m = design.merge_extras(kit, p)
    st = design.finish_style(raw, None, p, design.kit_names(tmp_path, m, raw))
    seed = design.seed_style(p)
    assert st["theme"] == seed["theme"] and st["type"] == seed["type"]
    assert st["transition"]["in_frames"] == seed["transition"]["in_frames"]
    assert st["preset"] == "chalkboard" and "chalkboard" in st["notes"]
    helpers = [x["helper"] for x in st["motifs"]]
    assert "chalkLine" not in helpers  # a preset helper: kit_api only (other signature)
    assert "notThere" not in helpers and "gpuIcon" not in helpers and "label" not in helpers
    api = {a["name"] for a in st["kit_api"]}
    assert "chalkLine" in api and "a" not in api and "b" not in api


def test_build_kit_mocked_with_one_rewrite(tmp_path, monkeypatch):
    """build_kit -> design.make_kit with llm.ask mocked: a kit missing beatAt is rewritten once
    with the problem, then written to presets/<id>/ (DIR redirected to tmp) in load_kit form."""
    from app import llm
    kit, style = _kit()
    broken = kit.replace("beatAt, enter", "enter")
    replies = iter([broken, kit])
    seen = []

    def fake(system, user, max_tokens=8000, **kw):
        seen.append(user)
        return ("=== SAMPLE ===\n{\"scene\": \"parts\", \"reason\": \"r\"}\n=== STYLE ===\n"
                + json.dumps(style) + "\n=== KIT ===\n" + next(replies))
    monkeypatch.setattr(llm, "ask", fake)
    monkeypatch.setattr(B, "DIR", tmp_path / "presets")
    monkeypatch.setattr(P, "DIR", tmp_path / "presets")
    rec = B.build_kit("editorial", tmp_path / "work", log=lambda m: None)
    assert rec["kit_ok"], rec
    assert len(seen) == 2 and "beatAt" in seen[1] and "CACHED KIT" in seen[0]
    assert "ADDED TO THE KIT BY CODE" in seen[0]  # preset helpers are merged by code
    out = tmp_path / "presets" / "editorial"
    st = json.loads((out / "style.json").read_text())
    k = (out / "kit.js").read_text()
    assert st["preset"] == "editorial" and "kicker" in k and k.count(design.MERGE_MARK) == 1
    assert st["theme"] == design.seed_style(P.get_preset("editorial"))["theme"]


def test_main_refuses_without_run_live(monkeypatch):
    monkeypatch.delenv("RUN_LIVE", raising=False)
    assert B.main(["dark-keynote", "--stage", "kits"]) == 2


@pytest.mark.parametrize("pid", ALL)
def test_cached_type_scale_is_readable(pid):
    """Fast-mode scenes must be readable: labels >= 0.032H, titles >= 0.055H in every preset."""
    style, _ = P.load_kit(pid)
    assert style["type"]["label"] >= 0.032 and style["type"]["title"] >= 0.055
    assert style["type"]["subtitle"] >= 0.042


def test_static_background_cache_draws_the_same_pixels(tmp_path):
    """design.STATIC_BG helpers are cached in an OffscreenCanvas by merge_extras: the sample
    frames of every preset that has one look the same as with direct drawing (real render)."""
    import numpy as np
    from PIL import Image
    checked = 0
    for pid in ALL:
        style, kit = P.load_kit(pid)
        if "__memoBg(" not in kit or not (P.DIR / pid / "sample.js").exists():
            continue
        code = (P.DIR / pid / "sample.js").read_text()
        direct = kit.replace("typeof OffscreenCanvas === 'undefined'", "true")
        for sub in ("memo", "direct"):
            (tmp_path / pid / sub).mkdir(parents=True)
        a, ea = B.render_preview(pid, tmp_path / pid / "memo", style, kit, code)
        b, eb = B.render_preview(pid, tmp_path / pid / "direct", style, direct, code)
        assert ea == [] and eb == [], pid
        for x, y in zip(a, b):
            d = np.abs(np.asarray(Image.open(x).convert("RGB"), dtype=float)
                       - np.asarray(Image.open(y).convert("RGB"), dtype=float)).mean()
            assert d < 1.5, (pid, d)
        checked += 1
    assert checked >= 5
