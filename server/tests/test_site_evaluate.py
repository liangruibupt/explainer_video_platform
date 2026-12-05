"""Site evaluation (docs/SITE_CONTRACT.md §8) on small fixture site dirs. page.render_stills is
faked (writes generated PNGs and returns renderer.info dicts) except in the real-image test, which
screenshots a real WebGL page in Playwright Chromium with SwiftShader."""
import json
import os

import numpy as np
import pytest
from PIL import Image

from app.site import evaluate as ev

ASSET = {
    "id": "box-car-tester", "name": "Box Car", "source": "sketchfab", "uid": "abc123", "author": "tester",
    "author_url": "https://sketchfab.com/tester", "url": "https://sketchfab.com/3d-models/box-car-abc123",
    "license": "CC Attribution", "license_url": "https://creativecommons.org/licenses/by/4.0/",
    "deploy_ok": True, "attribution": "Box Car by tester, CC BY 4.0, modified (decimated, compressed)",
    "raw": {"file": "raw.glb", "bytes": 1000, "triangles": 240000},
    "web": {"file": "web.glb", "bytes": 500, "triangles": 120000, "textures": "webp", "draco": False, "meshopt": True},
    "bbox_m": [[-1.0, 0.0, -2.0], [1.0, 1.5, 2.0]],
    "parts": [{"name": "roof", "node": "roof", "center_m": [0.0, 1.4, 0.0], "bbox_m": [[-1, 1.3, -1], [1, 1.5, 1]]}],
}
FACTS = {"facts": [{"id": "f1", "claim": "长 4 米", "source_url": "https://example.org/a", "source_title": "A"},
                   {"id": "f2", "claim": "无出处", "source_url": None, "source_title": None}]}


def _plan(**over):
    hero = {"id": "intro", "kind": "hero", "heading": "盒子车", "body": "一个用于测试的模型。", "facts": [],
            "assets": [ASSET["id"]],
            "camera": {"keys": [{"p": 0, "pos": [8, 2, 9], "target": [0, 1, 0], "fov": 35},
                                {"p": 1, "pos": [-6, 2, 7], "target": [0, 1, 0], "fov": 30}]}, "hotspots": []}
    parts = {"id": "parts", "kind": "parts", "heading": "车顶", "body": "全长 4 米，约 2 米宽。", "facts": ["f1"],
             "assets": [ASSET["id"]],
             "camera": {"keys": [{"p": 0, "pos": [0, 3, 8], "target": [0, 1, 0], "fov": 35},
                                 {"p": 1, "pos": [2, 3, 8], "target": [0, 1, 0], "fov": 35}]},
             "hotspots": [{"asset": ASSET["id"], "part": "roof", "label": "车顶", "text": "平的", "at": 0.5}],
             "specs": [{"k": "长度", "v": "4 m", "fact": "f1"}]}
    plan = {"title": "测试站", "site_type": "showcase", "scene": {"world": "studio"}, "sections": [hero, parts]}
    plan.update(over)
    return plan


def _noise(path, w=160, h=90, seed=0):
    rng = np.random.default_rng(seed)
    Image.fromarray(rng.integers(0, 255, (h, w, 3), dtype=np.uint8)).save(path)


def _flat(path, w=160, h=90, seed=0):
    Image.new("RGB", (w, h), (20, 22, 26)).save(path)


def fake_render(blank=(), errors=None, tris=50000, calls=40):
    def render(site_dir, shots, out_dir, w=1600, h=900):
        paths, infos = [], []
        for i, (sid, p) in enumerate(shots):
            f = out_dir / f"{sid}_{p}.png"
            (_flat if (sid, p) in blank else _noise)(f, seed=i)
            paths.append(f)
            infos.append({"section": sid, "p": p, "errors": list(errors or []) if i == 0 else [],
                          "info": {"triangles": tris, "calls": calls, "frame_calls": calls + 4}})
        return paths, infos
    return render


def _site(d, plan=None, asset=None, big=0, theme=None, job=None):
    plan = plan or _plan()
    (d / "plan.json").write_text(json.dumps(plan, ensure_ascii=False))
    (d / "theme.json").write_text(json.dumps(theme or {"layout": "left", "palette": {"bg": "#000"}}))
    (d / "research").mkdir()
    (d / "research" / "facts.json").write_text(json.dumps(FACTS, ensure_ascii=False))
    if job:
        (d / "job.json").write_text(json.dumps(job))
    dist = d / "dist"
    (dist / "vendor" / "three").mkdir(parents=True)
    (dist / "assets").mkdir()
    (dist / "index.html").write_text(
        '<!doctype html><script type="importmap">{"imports":{"three":"./vendor/three/three.module.js",'
        '"three/addons/":"./vendor/three/addons/"}}</script><link rel="stylesheet" href="site.css">'
        '<script type="module" src="site.js"></script>')
    (dist / "site.css").write_text("body{margin:0}")
    (dist / "site.js").write_text('import * as THREE from "three";\nimport { makeKit } from "./kit.js";\n')
    (dist / "kit.js").write_text('import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";\nexport function makeKit(){}\n')
    (dist / "vendor" / "three" / "three.module.js").write_bytes(b"x" * 1000)
    (dist / "vendor" / "three" / "addons" / "loaders").mkdir(parents=True)
    (dist / "vendor" / "three" / "addons" / "loaders" / "GLTFLoader.js").write_text("export class GLTFLoader{}")
    (dist / "vendor" / "three" / "addons" / "unused.js").write_bytes(b"y" * 5000)
    (dist / "assets" / "box.glb").write_bytes(b"g" * 2000)
    if big:
        with open(dist / "assets" / "big.glb", "wb") as f:
            f.truncate(big)
    return d


def _by(rep):
    return {c["name"]: c for c in rep["checks"]}


def test_good_site_passes_and_writes_report_and_credits(tmp_path):
    d = _site(tmp_path)
    rep = ev.evaluate(d, assets=[ASSET], render=fake_render())
    c = _by(rep)
    assert rep["passed"] and rep["deployable"], rep
    for n in ("js_errors", "stills", "dist_size", "initial_size", "triangles", "draw_calls", "deploy_ok",
              "camera_clip", "hotspots", "text_length"):
        assert c[n]["ok"] is True, c[n]
    assert c["vision_hotspot_copy"]["ok"] is None
    assert json.loads((d / "eval" / "report.json").read_text())["passed"] is True
    md = (d / "eval" / "report.md").read_text()
    assert "网站评估报告" in md and "可以部署：是" in md
    cr = (d / "dist" / "credits.html").read_text()
    for s in ("Box Car", "tester", "CC Attribution", "creativecommons.org/licenses/by/4.0",
              "已修改", "240,000 → 120,000", "sketchfab.com/3d-models/box-car-abc123", "three.js"):
        assert s in cr, s
    assert len(list((d / "eval" / "stills").glob("*.png"))) == 6
    assert (d / "eval" / "stills.json").exists()


def test_blank_still_and_js_error_fail(tmp_path):
    d = _site(tmp_path)
    rep = ev.evaluate(d, assets=[ASSET],
                      render=fake_render(blank={("parts", 0.5)}, errors=["TypeError: x is undefined"]))
    c = _by(rep)
    assert not rep["passed"]
    assert c["stills"]["ok"] is False and "parts@0.5" in c["stills"]["detail"]
    assert c["js_errors"]["ok"] is False and "TypeError" in c["js_errors"]["detail"]


def test_missing_section_still_fails(tmp_path):
    d = _site(tmp_path)

    def render(site_dir, shots, out_dir, w=1600, h=900):
        shots = [s for s in shots if s[0] != "parts"]
        return fake_render()(site_dir, shots, out_dir)
    c = _by(ev.evaluate(d, assets=[ASSET], render=render))
    assert c["stills"]["ok"] is False and "parts：没有截图" in c["stills"]["detail"]


def test_console_entries_only_errors_count(tmp_path):
    stills = ev._norm_infos(["a.png"], [{"console": [{"type": "log", "text": "hi"},
                                                     {"type": "error", "text": "boom"}],
                                         "page_errors": ["Uncaught X"]}], [("intro", 0.5)])
    assert sorted(stills[0]["errors"]) == ["Uncaught X", "boom"]


def test_size_budgets(tmp_path):
    d = _site(tmp_path, big=16 * 1024 * 1024)
    c = _by(ev.evaluate(d, assets=[ASSET], render=fake_render()))
    assert c["dist_size"]["ok"] is True
    assert c["initial_size"]["ok"] is False
    d2 = tmp_path / "b"
    d2.mkdir()
    _site(d2)
    with open(d2 / "dist" / "record.mp4", "wb") as f:  # not loaded by the page
        f.truncate(41 * 1024 * 1024)
    c = _by(ev.evaluate(d2, assets=[ASSET], render=fake_render()))
    assert c["dist_size"]["ok"] is False and c["initial_size"]["ok"] is True


def test_initial_files_follow_imports_and_importmap(tmp_path):
    d = _site(tmp_path)
    names = {p.name for p in ev.initial_files(d / "dist")}
    assert {"index.html", "site.js", "kit.js", "site.css", "three.module.js", "GLTFLoader.js", "box.glb"} <= names
    assert "unused.js" not in names and "credits.html" not in names
    (d / "dist" / "manifest.json").write_text(json.dumps({"initial": ["index.html"]}))
    assert {p.name for p in ev.initial_files(d / "dist")} == {"index.html"}


def test_triangle_and_draw_call_budgets(tmp_path):
    d = _site(tmp_path)
    c = _by(ev.evaluate(d, assets=[ASSET], render=fake_render(tris=450000, calls=301)))
    assert c["triangles"]["ok"] is False and c["triangles"]["value"] == 450000
    assert c["draw_calls"]["ok"] is False and c["draw_calls"]["value"] == 301
    big = {**ASSET, "web": {**ASSET["web"], "triangles": 410000}}
    c = _by(ev.evaluate(d, assets=[big], render=fake_render()))
    assert c["triangles"]["ok"] is False


def test_deploy_ok_gate_and_local_only(tmp_path):
    std = {**ASSET, "license": "Free Standard", "deploy_ok": False}
    d = _site(tmp_path)
    rep = ev.evaluate(d, assets=[std], render=fake_render())
    assert not rep["passed"] and "deploy_ok" in rep["failed"] and not rep["deployable"]
    assert "Free Standard" in _by(rep)["deploy_ok"]["detail"]
    d2 = tmp_path / "local"
    d2.mkdir()
    _site(d2, job={"local_only": True})
    rep = ev.evaluate(d2, assets=[std], render=fake_render())
    assert rep["passed"] and not rep["deployable"] and rep["local_only"]
    assert "仅本地" in (d2 / "eval" / "report.md").read_text()


def test_unknown_asset_record_fails_deploy(tmp_path):
    d = _site(tmp_path)
    c = _by(ev.evaluate(d, assets=[], render=fake_render()))
    assert c["deploy_ok"]["ok"] is False and "找不到资产记录" in c["deploy_ok"]["detail"]


def test_camera_clip_detected_with_margin_and_placement(tmp_path):
    plan = _plan()
    plan["sections"][0]["camera"]["keys"][1]["pos"] = [0, 1, 0]   # flies into the box
    c = _by(ev.evaluate(_site(tmp_path, plan=plan), assets=[ASSET], render=fake_render()))
    assert c["camera_clip"]["ok"] is False and "intro" in c["camera_clip"]["detail"]
    # 0.2 m outside the box is inside the 0.3 m margin
    assert ev.check_camera_clip({"sections": [{"id": "s", "assets": [ASSET["id"]], "camera": {"keys": [
        {"p": 0, "pos": [1.2, 1, 0], "target": [0, 1, 0]}]}}]}, {ASSET["id"]: ASSET})["ok"] is False
    # moving the model away by placement clears it
    p2 = {"scene": {"placements": [{"asset": ASSET["id"], "pos": [20, 0, 0]}]}, "sections": [
        {"id": "s", "assets": [ASSET["id"]], "camera": {"keys": [{"p": 0, "pos": [0, 1, 0], "target": [0, 1, 5]}]}}]}
    assert ev.check_camera_clip(p2, {ASSET["id"]: ASSET})["ok"] is True
    # the same placed boxes as plan.scene_boxes (rot_y in degrees, scale)
    from app.site import plan as P
    p3 = {"scene": {"placements": [{"asset": ASSET["id"], "pos": [5, 0, 0], "rot_y": 90, "scale": 2}]},
          "sections": [{"id": "s", "assets": [ASSET["id"]]}]}
    lo, hi = P.scene_boxes(p3, [ASSET])[ASSET["id"]]
    probe = [(lo[i] + hi[i]) / 2 for i in range(3)]
    p3["sections"][0]["camera"] = {"keys": [{"p": 0, "pos": probe, "target": [0, 1, 0]}]}
    assert ev.check_camera_clip(p3, {ASSET["id"]: ASSET})["ok"] is False


def test_projection_centre_and_behind():
    cam = ev.camera_at([{"p": 0, "pos": [0, 1, 10], "target": [0, 1, 0], "fov": 40}], 0.3)
    x, y, z = ev.project(cam, [0, 1, 0])
    assert abs(x - 0.5) < 1e-9 and abs(y - 0.5) < 1e-9 and abs(z - 10) < 1e-9
    assert ev.project(cam, [0, 1, 20]) is None
    x, y, _ = ev.project(cam, [1, 2, 0])
    assert x > 0.5 and y < 0.5


def test_camera_interpolates_between_keys():
    keys = [{"p": 0, "pos": [0, 0, 0], "target": [0, 0, -1], "fov": 30},
            {"p": 1, "pos": [10, 0, 0], "target": [0, 0, -1], "fov": 50}]
    c = ev.camera_at(keys, 0.5)
    assert np.allclose(c["pos"], [5, 0, 0]) and c["fov"] == 40


def test_hotspot_offscreen_behind_and_over_copy(tmp_path):
    meta = {ASSET["id"]: ASSET}
    plan = _plan()
    assert ev.check_hotspots(plan, {"layout": "left"}, meta)["ok"] is True
    # camera looks away to the right: roof (at x=0) lands in the left copy column
    plan["sections"][1]["camera"]["keys"] = [{"p": 0, "pos": [0, 1.4, 8], "target": [1.6, 1.4, 0], "fov": 35}]
    r = ev.check_hotspots(plan, {"layout": "left"}, meta)
    assert r["ok"] is False and "压住文案栏" in r["detail"]
    assert ev.check_hotspots(plan, {"layout": "right"}, meta)["ok"] is True
    plan["sections"][1]["camera"]["keys"] = [{"p": 0, "pos": [0, 1.4, 8], "target": [9, 1.4, 0], "fov": 35}]
    assert "出画" in ev.check_hotspots(plan, {"layout": "right"}, meta)["detail"]
    plan["sections"][1]["camera"]["keys"] = [{"p": 0, "pos": [0, 1.4, 8], "target": [0, 1.4, 20], "fov": 35}]
    assert "相机后面" in ev.check_hotspots(plan, {}, meta)["detail"]
    plan["sections"][1]["hotspots"][0]["part"] = "nope"
    assert "找不到部件" in ev.check_hotspots(plan, {}, meta)["detail"]
    plan["sections"][1]["camera"]["keys"] = [{"p": 0, "pos": [0, 1.4, 8], "target": [1.6, 1.4, 0], "fov": 35}]
    plan["sections"][1]["hotspots"][0]["part"] = "roof"
    assert ev.check_hotspots(plan, {"copy_box": {"x0": 0.9, "y0": 0, "x1": 1, "y1": 1}}, meta)["ok"] is True


def _rect(x0, y0, x1, y1):
    return {"x0": x0, "y0": y0, "x1": x1, "y1": y1}


def _mstill(sid, p, hotspots, text=_rect(96, 300, 600, 560), camera=None):
    return {"section": sid, "p": p, "hotspots": hotspots, "camera": camera,
            "copy": {"panel": _rect(96, 0, 640, 900), "text": text}, "viewport": {"w": 1600, "h": 900}}


def _hs(label, x, y, card_w=200, opacity=1.0):
    return {"label": label, "opacity": opacity, "dot": _rect(x, y, x + 12, y + 12),
            "card": _rect(x + 20, y - 10, x + 20 + card_w, y + 40)}


def test_measured_hotspots_override_projection():
    meta = {ASSET["id"]: ASSET}
    plan = _plan()
    # plan projection says the roof is over the left copy column ...
    plan["sections"][1]["camera"]["keys"] = [{"p": 0, "pos": [0, 1.4, 8], "target": [1.6, 1.4, 0], "fov": 35}]
    assert ev.check_hotspots(plan, {"layout": "left"}, meta)["ok"] is False
    # ... but the rendered page shows the label clear of the copy text: measured wins
    ok = [_mstill("parts", 0.5, [_hs("车顶", 900, 400)])]
    r = ev.check_hotspots(plan, {"layout": "left"}, meta, ok)
    assert r["ok"] is True and "实测" in r["detail"]
    # label not in the DOM, no camera state: plan projection (0.34, 0.5), but against the
    # measured copy text (top third only) instead of the whole column
    top = [_mstill("parts", 0.5, [], text=_rect(96, 60, 640, 300))]
    assert ev.check_hotspots(plan, {"layout": "left"}, meta, top)["ok"] is True
    mid = [_mstill("parts", 0.5, [], text=_rect(96, 300, 640, 600))]
    assert ev.check_hotspots(plan, {"layout": "left"}, meta, mid)["ok"] is False
    # measured overlap with the copy text (card reaches into it)
    over = [_mstill("parts", 0.5, [_hs("车顶", 500, 400)])]
    r = ev.check_hotspots(_plan(), {"layout": "left"}, meta, over)
    assert r["ok"] is False and "压住文案栏（实测" in r["detail"]
    # card cut by the right viewport edge; dot off screen
    r = ev.check_hotspots(_plan(), {}, meta, [_mstill("parts", 0.5, [_hs("车顶", 1500, 400)])])
    assert "裁切" in r["detail"]
    r = ev.check_hotspots(_plan(), {}, meta, [_mstill("parts", 0.5, [_hs("车顶", 1700, 400)])])
    assert "出画" in r["detail"]
    # half faded in or less is not counted; a label only the section code adds is checked too
    faint = [_mstill("parts", 0.5, [_hs("车顶", 900, 400), _hs("额外", 500, 400, opacity=0.3)])]
    assert ev.check_hotspots(_plan(), {}, meta, faint)["ok"] is True
    extra = [_mstill("parts", 0.5, [_hs("车顶", 900, 400), _hs("额外", 500, 400)])]
    r = ev.check_hotspots(_plan(), {}, meta, extra)
    assert r["ok"] is False and "parts/额外" in r["detail"] and r["value"] == 1


def _three_camera(pos, target, fov=35.0, aspect=16 / 9, near=0.05, far=100.0):
    """viewMatrix / projMatrix as three.js Matrix4.elements (column-major)."""
    pos, target = np.asarray(pos, float), np.asarray(target, float)
    f = target - pos
    f /= np.linalg.norm(f)
    r = np.cross(f, [0, 1, 0])
    r /= np.linalg.norm(r)
    u = np.cross(r, f)
    V = np.eye(4)
    V[0, :3], V[1, :3], V[2, :3] = r, u, -f
    V[:3, 3] = -V[:3, :3] @ pos
    t = 1 / np.tan(np.radians(fov) / 2)
    P = np.zeros((4, 4))
    P[0, 0], P[1, 1] = t / aspect, t
    P[2, 2], P[2, 3], P[3, 2] = -(far + near) / (far - near), -2 * far * near / (far - near), -1
    return {"pos": list(pos), "target": list(target), "fov": fov, "aspect": aspect, "near": near, "far": far,
            "viewMatrix": list(V.T.reshape(-1)), "projMatrix": list(P.T.reshape(-1))}


def test_measured_camera_projection_matches_and_is_used():
    cam = _three_camera([0, 1.4, 8], [1.6, 1.4, 0])
    a = ev.project_measured(cam, [0, 1.4, 0])
    b = ev.project(ev.camera_at([{"p": 0, "pos": [0, 1.4, 8], "target": [1.6, 1.4, 0], "fov": 35}], 0), [0, 1.4, 0])
    assert np.allclose(a, b, atol=1e-6)
    assert ev.project_measured(cam, [0, 1.4, 20]) is None
    assert ev.project_measured({"viewMatrix": None}, [0, 0, 0]) is None
    meta = {ASSET["id"]: ASSET}
    plan = _plan()  # plan camera: roof in the middle of the screen, fine
    assert ev.check_hotspots(plan, {"layout": "left"}, meta)["ok"] is True
    # the section code moved the camera: the measured camera puts the roof over the copy text.
    # No still shows the label in the DOM, so the measured camera nearest to at=0.5 is used.
    st = [_mstill("parts", 0.15, [], camera=_three_camera([0, 3, 8], [0, 1, 0])),
          _mstill("parts", 0.5, [], text=_rect(0, 0, 640, 900), camera=cam)]
    r = ev.check_hotspots(plan, {"layout": "left"}, meta, st)
    assert r["ok"] is False and "实测相机 p=0.5" in r["detail"]
    # camera null (runtime without __cameraState) and no DOM label -> plan projection
    st = [_mstill("parts", 0.5, [])]
    assert ev.check_hotspots(plan, {"layout": "left"}, meta, st)["ok"] is True


def test_hotspots_shown_at_their_moment():
    plan = _plan()
    plan["sections"][1]["hotspots"].append({"asset": ASSET["id"], "part": "roof", "label": "第二个", "text": "", "at": 0.8})
    # no still at any `at`: skipped, not passed
    assert ev.check_hotspots_shown(plan, [_mstill("parts", 0.15, [])])["ok"] is None
    bare = _plan()
    bare["sections"][1]["hotspots"] = []
    assert ev.check_hotspots_shown(bare, None)["ok"] is None
    good = [_mstill("parts", 0.5, [_hs("车顶", 900, 400)]), _mstill("parts", 0.8, [_hs("第二个", 900, 400)])]
    r = ev.check_hotspots_shown(plan, good)
    assert r["ok"] is True and r["level"] == "soft"
    # the visible-label check passes when a planned hotspot is simply missing; this one does not
    missing = [_mstill("parts", 0.5, [_hs("车顶", 900, 400)]), _mstill("parts", 0.8, [])]
    r = ev.check_hotspots_shown(plan, missing)
    assert r["ok"] is False and r["value"] == 1 and "parts/第二个" in r["detail"] and "p=0.8" in r["detail"]
    # half faded in is not shown
    faint = [_mstill("parts", 0.5, [_hs("车顶", 900, 400, opacity=0.35)]), _mstill("parts", 0.8, [_hs("第二个", 9, 9)])]
    r = ev.check_hotspots_shown(plan, faint)
    assert r["ok"] is False and "0.35" in r["detail"]
    n, m, bad = ev.hotspots_shown_problems(plan, faint)
    assert (n, m) == (2, 2) and bad[0][0] == "parts"


def test_evaluate_reports_hotspots_shown(tmp_path):
    rep = ev.evaluate(_site(tmp_path), assets=[ASSET], render=fake_render())
    c = _by(rep)
    assert c["hotspots_shown"]["level"] == "soft" and "hotspots_shown" in [x["name"] for x in rep["checks"]]


def test_shots_include_hotspot_moments_and_measurements_survive(tmp_path):
    plan = _plan()
    plan["sections"][1]["hotspots"][0]["at"] = 0.62
    assert ("parts", 0.62) in ev.shots_for(plan) and ev.shots_for(plan).count(("parts", 0.5)) == 1
    infos = [{"section": "parts", "p": 0.5, "hotspots": [_hs("车顶", 900, 400)], "camera": None,
              "copy": {"panel": None, "text": None}, "viewport": {"w": 1600, "h": 900}}]
    out = ev._norm_infos([tmp_path / "a.png"], infos, [("parts", 0.5)])
    assert out[0]["hotspots"][0]["label"] == "车顶" and out[0]["camera"] is None


def test_text_length():
    plan = _plan()
    plan["sections"][0]["body"] = "字" * 121
    plan["sections"][1]["hotspots"][0]["text"] = "长" * 41
    r = ev.check_text_length(plan)
    assert r["ok"] is False and r["value"] == 2


def test_fact_sources():
    fx = ev._facts(None, FACTS)
    assert ev.check_fact_sources(_plan(), fx)["ok"] is True
    plan = _plan()
    plan["sections"][0]["body"] = "Z-10 和 ZTZ-99A 是型号，约 3 米不需要出处。"
    assert ev.check_fact_sources(plan, fx)["ok"] is True
    plan["sections"][0]["body"] = "重 52 吨。"
    r = ev.check_fact_sources(plan, fx)
    assert r["ok"] is False and "52" in r["detail"]
    plan = _plan()
    plan["sections"][1]["facts"] = ["f2"]
    r = ev.check_fact_sources(plan, fx)
    assert r["ok"] is False and "没有出处链接" in r["detail"]
    plan = _plan()
    plan["sections"][1]["specs"] = [{"k": "速度", "v": "70 km/h", "fact": "f9"}]
    assert "速度" in ev.check_fact_sources(plan, fx)["detail"]


def test_vision_check_mocked(tmp_path):
    d = _site(tmp_path)
    calls = []

    def ask(system, user, images, max_tokens=2000):
        calls.append(len(images))
        return '好的 {"issues": [{"image": 2, "detail": "车顶标注压住正文"}]}'
    rep = ev.evaluate(d, assets=[ASSET], render=fake_render(), vision=True, ask_images=ask)
    c = _by(rep)["vision_hotspot_copy"]
    assert calls == [3] and c["ok"] is False and "parts@0.5" in c["detail"]
    assert rep["passed"] and "vision_hotspot_copy" in rep["soft_failed"]


def test_without_page_module_reuses_saved_stills(tmp_path, monkeypatch):
    d = _site(tmp_path)
    import builtins
    real_import = builtins.__import__

    def no_page(name, *a, **k):
        if name == "page" or name.endswith("site.page"):
            raise ImportError("no page.py")
        return real_import(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", no_page)
    rep = ev.evaluate(d, assets=[ASSET])
    assert {"js_errors", "stills", "draw_calls"} <= set(rep["skipped"])
    (d / "eval" / "stills").mkdir(exist_ok=True)
    saved = []
    for sid in ("intro", "parts"):
        f = d / "eval" / "stills" / f"{sid}.png"
        _noise(f)
        saved.append({"path": str(f), "section": sid, "p": 0.5, "errors": [], "triangles": 10, "calls": 5})
    (d / "eval" / "stills.json").write_text(json.dumps(saved))
    rep = ev.evaluate(d, assets=[ASSET])
    assert rep["passed"] and _by(rep)["stills"]["ok"] is True


def test_render_exception_is_recorded(tmp_path):
    def boom(*a, **k):
        raise RuntimeError("chromium crashed")
    rep = ev.evaluate(_site(tmp_path), assets=[ASSET], render=boom)
    c = _by(rep)
    assert c["stills"]["ok"] is None and "chromium crashed" in c["stills"]["detail"]
    assert (tmp_path / "eval" / "report.md").exists()


def test_assets_loaded_from_asset_records(tmp_path, monkeypatch):
    from app import pipeline
    monkeypatch.setattr(pipeline, "DATA", tmp_path / "data")
    rec = tmp_path / "data" / "sites" / "_assets" / ASSET["id"]
    rec.mkdir(parents=True)
    (rec / "asset.json").write_text(json.dumps(ASSET))
    d = tmp_path / "site"
    d.mkdir()
    rep = ev.evaluate(_site(d), render=fake_render())
    assert _by(rep)["deploy_ok"]["ok"] is True and "Box Car" in (d / "dist" / "credits.html").read_text()


def test_credits_without_assets_and_escaping(tmp_path):
    h = ev.credits_html({"title": "<x>"}, [])
    assert "没有使用第三方" in h and "&lt;x&gt;" in h
    raw = {**ASSET, "web": {}, "name": "<b>"}
    h = ev.credits_html({}, [raw])
    assert "未修改" in h and "&lt;b&gt;" in h


WEBGL_PAGE = """<!doctype html><body style="margin:0;background:#111">
<canvas id=c width=640 height=360></canvas><script>
const gl = document.getElementById('c').getContext('webgl');
gl.clearColor(0.05, 0.06, 0.08, 1); gl.clear(gl.COLOR_BUFFER_BIT);
const vs = gl.createShader(gl.VERTEX_SHADER);
gl.shaderSource(vs, 'attribute vec2 a; varying vec2 v; void main(){ v=a; gl_Position=vec4(a,0,1); }');
gl.compileShader(vs);
const fs = gl.createShader(gl.FRAGMENT_SHADER);
gl.shaderSource(fs, 'precision mediump float; varying vec2 v; void main(){ gl_FragColor=vec4(v*0.5+0.5,0.6,1); }');
gl.compileShader(fs);
const pr = gl.createProgram(); gl.attachShader(pr, vs); gl.attachShader(pr, fs); gl.linkProgram(pr); gl.useProgram(pr);
gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-0.8,-0.8, 0.8,-0.8, 0,0.8]), gl.STATIC_DRAW);
gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
gl.drawArrays(gl.TRIANGLES, 0, 3);
window.__info = {triangles: 1, calls: 1, frame_calls: 1};
</script></body>"""


def test_real_webgl_stills_with_swiftshader(tmp_path):
    """Real Chromium screenshots: a WebGL triangle page is not blank, an empty page is."""
    sync_api = pytest.importorskip("playwright.sync_api")
    d = _site(tmp_path)
    (d / "dist" / "gl.html").write_text(WEBGL_PAGE)
    (d / "dist" / "blank.html").write_text("<!doctype html><body style='margin:0;background:#111'></body>")

    def render(site_dir, shots, out_dir, w=1600, h=900):
        paths, infos = [], []
        with sync_api.sync_playwright() as p:
            b = p.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
            page = b.new_page(viewport={"width": 640, "height": 360})
            errs = []
            page.on("pageerror", lambda e: errs.append(str(e)))
            for sid, pp in shots:
                name = "blank.html" if (sid, pp) == ("parts", 0.85) else "gl.html"
                page.goto((site_dir / "dist" / name).as_uri())
                f = out_dir / f"{sid}_{pp}.png"
                page.screenshot(path=str(f))
                info = page.evaluate("window.__info || null")
                paths.append(f)
                infos.append({"section": sid, "p": pp, "errors": list(errs), "info": info or {}})
            b.close()
        return paths, infos
    rep = ev.evaluate(d, assets=[ASSET], render=render)
    c = _by(rep)
    assert c["js_errors"]["ok"] is True
    assert c["stills"]["ok"] is False and "parts@0.85" in c["stills"]["detail"]
    st = json.loads((d / "eval" / "stills.json").read_text())
    gl = [s for s in st if s["section"] == "intro"]
    assert all(ev.still_variance(s["path"]) > ev.BLANK_VAR for s in gl)
    assert ev.still_variance(d / "eval" / "stills" / "parts_0.85.png") <= ev.BLANK_VAR
    assert c["draw_calls"]["value"] == 1


def test_lab_conversion_round_trip():
    lab = ev.srgb_to_lab([255, 255, 255])
    assert abs(lab[0] - 100) < 0.1 and abs(lab[1]) < 0.1 and abs(lab[2]) < 0.1
    assert ev.lab_to_hex(ev.srgb_to_lab([45, 49, 63])) == "#2d313f"
    assert ev.delta_e([0, 0, 0], [3, 4, 0]) == 5.0


def test_sky_consistency_advisory(tmp_path):
    """Advisory check: top 20% band mean Lab of each section's p=0.5 still; adjacent ΔE > 12 fails
    (soft), the copy column is left out of the band."""
    def render(colour_of):
        def r(site_dir, shots, out_dir, w=1600, h=900):
            paths, infos = [], []
            for sid, p in shots:
                f = out_dir / f"{sid}_{p}.png"
                a = np.random.default_rng(1).integers(0, 255, (90, 160, 3), dtype=np.uint8)
                a[:18, 64:] = colour_of(sid)          # sky band right of the copy column
                a[:18, :64] = (255, 255, 255)        # copy column (left layout): ignored
                Image.fromarray(a).save(f)
                paths.append(f)
                infos.append({"section": sid, "p": p, "errors": [], "info": {"triangles": 1, "calls": 1}})
            return paths, infos
        return r
    d = _site(tmp_path)
    c = _by(ev.evaluate(d, assets=[ASSET], render=render(lambda s: (12, 10, 10))))["sky_consistency"]
    assert c["ok"] is True and c["level"] == "soft" and c["value"] < 1
    d2 = tmp_path / "b"
    d2.mkdir()
    _site(d2)
    rep = ev.evaluate(d2, assets=[ASSET], render=render(lambda s: (45, 49, 63) if s == "parts" else (12, 10, 10)))
    c = _by(rep)["sky_consistency"]
    assert c["ok"] is False and c["value"] > 12 and "intro→parts" in c["detail"]
    assert rep["passed"] and "sky_consistency" in rep["soft_failed"]
    assert ev.check_sky_consistency(_plan(), {}, None)["ok"] is None
