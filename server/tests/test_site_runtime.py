"""Part C (site runtime): build_page, check_section, the kit in Node, and real SwiftShader renders.

The fixture model is a self-generated GLB (named box/cylinder parts), never a downloaded file.
"""
from __future__ import annotations

import json
import math
import re
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

from app.site import page

NODE = shutil.which("node")
RUNTIME = Path(page.__file__).resolve().parent / "runtime"


# ------------------------------------------------------------------------------- GLB fixture
def _box(sx, sy, sz):
    hx, hy, hz = sx / 2, sy / 2, sz / 2
    faces = [((1, 0, 0), [(hx, -hy, -hz), (hx, hy, -hz), (hx, hy, hz), (hx, -hy, hz)]),
             ((-1, 0, 0), [(-hx, -hy, hz), (-hx, hy, hz), (-hx, hy, -hz), (-hx, -hy, -hz)]),
             ((0, 1, 0), [(-hx, hy, -hz), (-hx, hy, hz), (hx, hy, hz), (hx, hy, -hz)]),
             ((0, -1, 0), [(-hx, -hy, hz), (-hx, -hy, -hz), (hx, -hy, -hz), (hx, -hy, hz)]),
             ((0, 0, 1), [(-hx, -hy, hz), (hx, -hy, hz), (hx, hy, hz), (-hx, hy, hz)]),
             ((0, 0, -1), [(hx, -hy, -hz), (-hx, -hy, -hz), (-hx, hy, -hz), (hx, hy, -hz)])]
    pos, nor, idx = [], [], []
    for n, quad in faces:
        b = len(pos)
        pos += quad
        nor += [n] * 4
        idx += [b, b + 1, b + 2, b, b + 2, b + 3]
    return pos, nor, idx


def _cyl(r, length, seg=24, axis="x"):
    pos, nor, idx = [], [], []
    h = length / 2

    def orient(v):   # generated along y, then mapped to the requested axis
        x, y, z = v
        return {"x": (y, x, z), "y": (x, y, z), "z": (x, z, y)}[axis]

    def p(a, y):
        return orient((math.cos(a) * r, y, math.sin(a) * r))

    def n(a):
        return orient((math.cos(a), 0, math.sin(a)))
    for i in range(seg):
        a0, a1 = 2 * math.pi * i / seg, 2 * math.pi * (i + 1) / seg
        b = len(pos)
        pos += [p(a0, -h), p(a1, -h), p(a1, h), p(a0, h)]
        nor += [n(a0), n(a1), n(a1), n(a0)]
        idx += [b, b + 2, b + 1, b, b + 3, b + 2]
        for y, sgn in ((h, 1), (-h, -1)):   # caps
            b = len(pos)
            pos += [orient((0, y, 0)), p(a0, y), p(a1, y)]
            nor += [orient((0, sgn, 0))] * 3
            idx += [b, b + 1, b + 2] if sgn < 0 else [b, b + 2, b + 1]
    return pos, nor, idx


def make_glb(path: Path, parts: list[dict], root_name: str = "model") -> dict:
    """Write a GLB with one named node per part. part = {name, shape: box|cyl, size | (r, len, axis),
    center: [x, y, z], color: [r, g, b], metal?, rough?}. Returns asset.json-style fields
    (bbox_m, parts, triangles)."""
    bin_ = bytearray()
    views, accs, meshes, mats, nodes = [], [], [], [], []
    tris = 0
    lo, hi = [1e9] * 3, [-1e9] * 3
    out_parts = []

    def add_view(data: bytes, target: int):
        while len(bin_) % 4:
            bin_.append(0)
        views.append({"buffer": 0, "byteOffset": len(bin_), "byteLength": len(data), "target": target})
        bin_.extend(data)
        return len(views) - 1
    for i, pt in enumerate(parts):
        if pt.get("shape", "box") == "box":
            pos, nor, idx = _box(*pt["size"])
        else:
            pos, nor, idx = _cyl(pt["r"], pt["len"], axis=pt.get("axis", "y"))
        pmin = [min(v[k] for v in pos) for k in range(3)]
        pmax = [max(v[k] for v in pos) for k in range(3)]
        vp = add_view(b"".join(struct.pack("<3f", *v) for v in pos), 34962)
        vn = add_view(b"".join(struct.pack("<3f", *v) for v in nor), 34962)
        vi = add_view(struct.pack(f"<{len(idx)}H", *idx), 34963)
        accs += [{"bufferView": vp, "componentType": 5126, "count": len(pos), "type": "VEC3", "min": pmin, "max": pmax},
                 {"bufferView": vn, "componentType": 5126, "count": len(nor), "type": "VEC3"},
                 {"bufferView": vi, "componentType": 5123, "count": len(idx), "type": "SCALAR"}]
        mats.append({"name": pt["name"] + "_mat", "pbrMetallicRoughness": {
            "baseColorFactor": [*pt.get("color", [0.7, 0.7, 0.7]), 1], "metallicFactor": pt.get("metal", 0.2),
            "roughnessFactor": pt.get("rough", 0.5)}})
        meshes.append({"name": pt["name"], "primitives": [{"attributes": {"POSITION": 3 * i, "NORMAL": 3 * i + 1},
                                                           "indices": 3 * i + 2, "material": i}]})
        c = pt["center"]
        nodes.append({"name": pt["name"], "mesh": i, "translation": c})
        tris += len(idx) // 3
        bmin = [c[k] + pmin[k] for k in range(3)]
        bmax = [c[k] + pmax[k] for k in range(3)]
        lo = [min(lo[k], bmin[k]) for k in range(3)]
        hi = [max(hi[k], bmax[k]) for k in range(3)]
        out_parts.append({"name": pt["name"], "node": pt["name"], "center_m": c, "bbox_m": [bmin, bmax]})
    nodes.append({"name": root_name, "children": list(range(len(parts)))})
    while len(bin_) % 4:
        bin_.append(0)
    gltf = {"asset": {"version": "2.0", "generator": "evp test fixture"}, "scene": 0,
            "scenes": [{"nodes": [len(nodes) - 1]}], "nodes": nodes, "meshes": meshes, "materials": mats,
            "accessors": accs, "bufferViews": views, "buffers": [{"byteLength": len(bin_)}]}
    js = json.dumps(gltf).encode()
    js += b" " * ((4 - len(js) % 4) % 4)
    body = struct.pack("<II", len(js), 0x4E4F534A) + js + struct.pack("<II", len(bin_), 0x004E4942) + bytes(bin_)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(struct.pack("<III", 0x46546C67, 2, 12 + len(body)) + body)
    return {"bbox_m": [lo, hi], "parts": out_parts, "triangles": tris}


ROVER_PARTS = [
    {"name": "chassis", "size": [4.2, 0.7, 2.2], "center": [0, 0.95, 0], "color": [0.55, 0.58, 0.6], "metal": 0.6, "rough": 0.35},
    {"name": "cabin", "size": [1.8, 0.9, 1.9], "center": [0.9, 1.75, 0], "color": [0.85, 0.86, 0.88], "metal": 0.3},
    {"name": "deck", "size": [1.8, 0.25, 2.0], "center": [-1.1, 1.42, 0], "color": [0.3, 0.32, 0.35]},
    {"name": "mast", "shape": "cyl", "r": 0.08, "len": 1.4, "axis": "y", "center": [-1.4, 2.25, 0.6], "color": [0.8, 0.8, 0.8]},
    {"name": "head", "size": [0.5, 0.35, 0.35], "center": [-1.4, 3.05, 0.6], "color": [0.9, 0.45, 0.2], "metal": 0.1},
    {"name": "wheel_fl", "shape": "cyl", "r": 0.6, "len": 0.45, "axis": "z", "center": [1.35, 0.6, 1.25], "color": [0.12, 0.12, 0.13], "rough": 0.9},
    {"name": "wheel_fr", "shape": "cyl", "r": 0.6, "len": 0.45, "axis": "z", "center": [1.35, 0.6, -1.25], "color": [0.12, 0.12, 0.13], "rough": 0.9},
    {"name": "wheel_rl", "shape": "cyl", "r": 0.6, "len": 0.45, "axis": "z", "center": [-1.35, 0.6, 1.25], "color": [0.12, 0.12, 0.13], "rough": 0.9},
    {"name": "wheel_rr", "shape": "cyl", "r": 0.6, "len": 0.45, "axis": "z", "center": [-1.35, 0.6, -1.25], "color": [0.12, 0.12, 0.13], "rough": 0.9},
]


def make_rover(d: Path) -> dict:
    """A small vehicle-like test model (9 named parts) as an asset.json record in d/rover/."""
    adir = d / "rover"
    info = make_glb(adir / "web.glb", ROVER_PARTS, root_name="rover")
    meta = {"id": "rover", "name": "Test rover", "source": "upload", "license": "CC0", "deploy_ok": True,
            "attribution": "test fixture", "real_size_m": {"axis": "length", "value": 5.4},
            "web": {"file": "web.glb", "bytes": (adir / "web.glb").stat().st_size, "triangles": info["triangles"]},
            "bbox_m": info["bbox_m"], "parts": info["parts"], "_dir": str(adir)}
    (adir / "asset.json").write_text(json.dumps(meta, indent=1))
    return meta


# ------------------------------------------------------------------------------- demo site
THEME = {
    "palette": {"bg": "#0d0f12", "ink": "#eef1f4", "dim": "#8b94a0", "accent": "#ff8a3d", "accent2": "#6cc4ff"},
    "font": {"head": '"Noto Sans CJK SC", sans-serif', "body": '"Noto Sans CJK SC", sans-serif'},
    "type": {"h1": 4.0, "h2": 2.4, "body": 1.0, "label": 0.8},
    "moods": {
        "studio": {"light": "studio", "env": "room", "fog": None, "ground": {"kind": "disc", "color": "#1b1f25"},
                   "sky": {"top": "#1c2129", "bottom": "#0b0c0f"}},
        "dusk": {"light": {"preset": "low-sun"}, "env": {"kind": "gradient", "top": "#3b4a78", "horizon": "#f0a070", "bottom": "#1a1410"},
                 "fog": {"near": 30, "far": 160}, "ground": "none",
                 "sky": {"top": "#27325a", "horizon": "#e8946a", "bottom": "#2a1d16"}},
    },
    "mood_default": "studio", "post": {"bloom": 0, "dof": None, "grain": 0.25, "vignette": 0.5},
    "layout": "left", "hotspot_style": "line",
}

PLAN = {
    "title": "演示站点", "subtitle": "运行时自测", "language": "zh", "site_type": "showcase",
    "scene": {"world": "studio", "scale_m": 20, "procedural": [{"kind": "particles", "count": 400, "seed": 2,
                                                                 "area": [40, 10, 40], "size": 0.12, "opacity": 0.5}]},
    "sections": [
        {"id": "intro", "kind": "hero", "heading": "一台测试车", "body": "这一节没有模块，用内置标题节兜底。",
         "assets": ["rover"], "mood": "studio",
         "camera": {"keys": [{"p": 0, "pos": [9, 2.6, 9], "target": [0, 1.4, 0], "fov": 35},
                             {"p": 1, "pos": [6.5, 1.6, 8], "target": [0, 1.2, 0], "fov": 30}], "ease": "easeInOutCubic"},
         "hotspots": [{"asset": "rover", "part": "head", "label": "传感器", "text": "兜底节也能显示标注", "at": 0.3}]},
        {"id": "anatomy", "kind": "parts", "heading": "部件分解", "body": "滚动时部件沿离心方向分开，标注跟随部件。",
         "assets": ["rover"], "mood": "studio",
         "hotspots": [{"asset": "rover", "part": "mast", "label": "桅杆", "text": "约 1.4 米", "at": 0.15},
                      {"asset": "rover", "part": "cabin", "label": "驾驶舱", "text": "", "at": 0.25},
                      {"asset": "rover", "part": "wheel_fl", "label": "车轮", "text": "直径约 1.2 米", "at": 0.35}],
         "specs": [{"k": "长度", "v": "约 5.4 m"}, {"k": "部件数", "v": "9", "fact": "f1"}, {"k": "轮数", "v": "4"}]},
        {"id": "field", "kind": "chapter", "heading": "程序化场景", "body": "地形、天际线、粒子和网格全部由 kit 生成，没有模型。",
         "assets": [], "mood": "dusk"},
        {"id": "outro", "kind": "outro", "heading": "结束", "body": "没有相机关键帧时运行时自动取景。", "assets": [], "mood": "studio"},
    ],
}

SECTION_ANATOMY = r"""
// anatomy: orbit + explode + highlight + hotspots + spec table
let spots = [];
export default {
  id: 'anatomy',
  setup(ctx) {
    const k = ctx.kit;
    spots = (ctx.section.hotspots || []).map((h) => ({ h: k.hotspot({ asset: h.asset, part: h.part }, h.label, h.text), at: h.at }));
  },
  update(ctx, p) {
    const k = ctx.kit, T = ctx.THREE;
    const bb = ctx.assets.rover.meta.bbox_m;
    const c = new T.Vector3((bb[0][0] + bb[1][0]) / 2, (bb[0][1] + bb[1][1]) / 2, (bb[0][2] + bb[1][2]) / 2);
    const r = new T.Vector3(bb[1][0] - bb[0][0], bb[1][1] - bb[0][1], bb[1][2] - bb[0][2]).length();
    const a = 0.95 - k.ease('easeInOutSine', p) * 1.7;
    const dist = r * (1.7 - 0.15 * k.ease('easeInOutCubic', p));
    ctx.camera.position.set(c.x + Math.sin(a) * dist, c.y + r * 0.42 - p * r * 0.18, c.z + Math.cos(a) * dist);
    k.lookAt([c.x - 0.6, c.y * 0.9, c.z]);
    const ex = k.reveal(p, 0.45, 0.25) * (1 - k.reveal(p, 0.88, 0.1));
    k.explode('rover', ['wheel_fl', 'wheel_fr', 'wheel_rl', 'wheel_rr', 'mast', 'head', 'cabin'], ex, 1.1);
    k.highlight('rover', 'cabin', k.reveal(p, 0.18, 0.08) * (1 - k.reveal(p, 0.5, 0.1)));
    for (const s of spots) s.h.show(k.reveal(p, s.at, 0.08));
    k.textIn('kicker', p, 0, 0.05);
    k.textIn('heading', p, 0, 0.06);
    k.textIn('body', p, 0.03, 0.08);
    k.specTable('aside', ctx.section.specs, p, 0.2, 0.4);
    k.bloom(0.25, 0.4, 0.85);
  },
  teardown(ctx) {},
};
"""

SECTION_FIELD = r"""
// field: purely procedural world (terrain, skyline, particles, grid), fog and bloom
let ter, city, dust, lines;
export default {
  id: 'field',
  setup(ctx) {
    const k = ctx.kit, S = k.S;
    ter = k.terrain({ size: S * 14, res: 150, height: S * 0.9, flat: S * 0.9, seed: 3, color: '#3a3026', color2: '#d3a77c', faceted: true });
    city = k.skyline({ count: 140, radius: S * 2.4, depth: S * 1.4, height: [S * 0.25, S * 1.3], seed: 5, gap: 0.8, window_color: 'accent' , lit: 0.4 });
    dust = k.particles({ count: 1500, area: [S * 4, S * 0.8, S * 4], size: S * 0.01, color: 'accent', seed: 9 });
    lines = k.grid({ size: S * 3, step: S * 0.1, color: 'accent2', opacity: 0.45, y: 0.03 });
  },
  update(ctx, p) {
    const k = ctx.kit, S = k.S;
    k.camPath([
      { p: 0, pos: [S * 1.6, S * 0.45, S * 1.9], target: [0, S * 0.15, 0], fov: 42 },
      { p: 0.5, pos: [S * 0.2, S * 0.25, S * 1.1], target: [0, S * 0.3, -S * 1.5], fov: 36 },
      { p: 1, pos: [-S * 1.1, S * 0.7, S * 1.2], target: [S * 0.3, S * 0.25, -S * 1.8], fov: 34 }], p, 'easeInOutSine');
    dust.set(p * 40);
    lines.object.material.opacity = 1 - k.reveal(p, 0.55, 0.3);
    k.fog({ near: S * 1.2, far: S * (7 - 1.5 * p) });
    k.bloom(0.7, 0.5, 0.6);
    k.textIn('heading', p, 0, 0.08);
    k.textIn('body', p, 0.04, 0.1);
  },
};
"""


def demo_site(d: Path) -> tuple[Path, dict]:
    meta = make_rover(d / "_assets")
    idx = page.build_page(d, PLAN, THEME, {"anatomy": SECTION_ANATOMY, "field": SECTION_FIELD}, [meta])
    return idx, meta


# ------------------------------------------------------------------------------- unit tests
def test_check_section_ok():
    assert page.check_section(SECTION_ANATOMY) == []
    assert page.check_section(SECTION_FIELD) == []


@pytest.mark.parametrize("snippet,what", [
    ("const r = Math.random();", "Math.random"),
    ("const t = Date.now();", "Date"),
    ("setTimeout(() => 0, 10);", "timers"),
    ("requestAnimationFrame(() => 0);", "requestAnimationFrame"),
    ("fetch('x.json');", "network"),
    ("const m = await import('./x.js');", "imports"),
    ("ctx.renderer.toneMappingExposure = 2;", "renderer"),
    ("ctx.renderer.setPixelRatio(2);", "renderer"),
    ("new ctx.THREE.TextureLoader();", "loading"),
    ("window.scrollTo(0, 0);", "window"),
    ("const x = performance.now();", "performance"),
])
def test_check_section_banned(snippet, what):
    src = "export default { update(ctx, p) { %s } };" % snippet
    probs = page.check_section(src)
    assert any(what in x for x in probs), probs


def test_check_section_static_import_and_shape():
    assert any("imports" in x for x in page.check_section("import * as T from 'three';\nexport default { update() {} };"))
    assert any("export default" in x for x in page.check_section("const a = { update() {} };"))
    assert any("update" in x for x in page.check_section("export default { setup() {} };"))
    assert page.check_section("") == ["empty source"]


def test_check_section_ignores_comments_and_strings():
    src = "// Math.random is banned, Date too\nexport default { update(ctx, p) { const s = 'fetch Date window'; } };"
    assert page.check_section(src) == []


@pytest.mark.skipif(not NODE, reason="node not installed")
def test_check_section_syntax_error():
    probs = page.check_section("export default { update(ctx, p) { if ( } };")
    assert any(x.startswith("syntax error") for x in probs), probs


def test_build_page(tmp_path):
    meta = make_rover(tmp_path / "_assets")
    plan = json.loads(json.dumps(PLAN))
    plan["sections"][0]["body"] = "</script><script>alert(1)</script> __THEME__"
    other = dict(meta, id="unused")
    missing = {"id": "ghost", "name": "no file", "_dir": str(tmp_path / "nope"), "web": {"file": "web.glb"}}
    plan["sections"][2]["assets"] = ["ghost"]
    idx = page.build_page(tmp_path, plan, THEME, {"anatomy": SECTION_ANATOMY, "nosuch": "x"}, [meta, other, missing])
    dist = tmp_path / "dist"
    assert idx == dist / "index.html"
    html = idx.read_text()
    for ph in ("TITLE", "THEME", "PLAN", "SECTIONS", "ASSETS", "NOSCRIPT"):
        assert f">__{ph}__<" not in html, ph
    assert "<title>演示站点</title>" in html
    assert "</script><script>alert" not in html  # the plan text cannot close the JSON tag

    def blob(i):
        m = re.search(rf'<script type="application/json" id="{i}">(.*?)</script>', html, re.S)
        return json.loads(m.group(1))
    assert blob("site-plan")["sections"][0]["body"].startswith("</script>")
    assert blob("site-plan")["sections"][0]["body"].endswith("__THEME__")
    assert blob("site-theme")["palette"]["accent"] == "#ff8a3d"
    mods = blob("site-sections")
    assert set(mods) == {"anatomy"} and mods["anatomy"].startswith("./sections/anatomy.js?v=")
    assets = {a["id"]: a for a in blob("site-assets")}
    assert set(assets) == {"rover", "ghost"}            # 'unused' is not referenced by any section
    assert assets["rover"]["url"] == "./assets/rover.glb" and assets["ghost"]["url"] is None
    assert "_dir" not in assets["rover"]["meta"] and assets["rover"]["meta"]["parts"]
    assert (dist / "assets" / "rover.glb").read_bytes()[:4] == b"glTF"
    assert (dist / "sections" / "anatomy.js").read_text() == SECTION_ANATOMY
    for f in ("site.js", "kit.js", "fallback.js", "vendor/three/build/three.module.js", "vendor/three/LICENSE",
              "vendor/three/examples/jsm/loaders/GLTFLoader.js", "vendor/three/examples/jsm/libs/basis/basis_transcoder.wasm"):
        assert (dist / "runtime" / f).is_file(), f
    assert "<noscript><h1>演示站点</h1>" in html
    # rebuilding drops stale section files
    page.build_page(tmp_path, plan, THEME, {}, [meta])
    assert not (dist / "sections" / "anatomy.js").exists()


def test_vendor_version_and_license():
    v = RUNTIME / "vendor" / "three"
    assert json.loads((v / "package.json").read_text())["version"] == "0.178.0"
    assert "MIT" in (v / "LICENSE").read_text()
    listed = [x[2:] for x in (v / "VENDORED.md").read_text().splitlines() if x.startswith("- ")]
    assert listed and all((v / x).is_file() for x in listed)
    for need in ("GLTFLoader", "meshopt_decoder", "KTX2Loader", "RoomEnvironment", "EffectComposer",
                 "UnrealBloomPass", "BokehPass", "CSS2DRenderer"):
        assert any(need in x for x in listed), need


def test_runtime_has_no_topic_or_network():
    src = "".join((RUNTIME / f).read_text() for f in page.RUNTIME_FILES)
    for bad in ("http://", "https://", "Math.random", "Date.now", "fetch("):
        assert bad not in src.replace("https://creativecommons", ""), bad
    tpl = (RUNTIME / "index.html").read_text()
    for ph in ("__TITLE__", "__THEME__", "__PLAN__", "__SECTIONS__", "__ASSETS__"):
        assert ph in tpl


def test_kit_api_matches_kit_js():
    kit = (RUNTIME / "kit.js").read_text()
    ret = kit[kit.rindex("return {"):]
    for row in page.KIT_API:
        for name in re.findall(r"(\w+)\(", row["name"]):
            assert re.search(rf"\b{name}\b", ret), name


KIT_NODE = r"""
import * as THREE from '%(three)s';
import { makeKit, makeStage, ease, rand } from '%(kit)s';
const renderer = { toneMappingExposure: 1 };
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(35, 16 / 9, 0.1, 1000);
const stage = makeStage({ THREE, scene, camera, renderer, theme: {}, plan: { scene: { scale_m: 10 } } });
const kit = makeKit({ THREE, scene, camera, renderer, theme: {}, plan: {}, stage, assets: {}, dom: {}, section: { assets: [] } });
const keys = [{ p: 0, pos: [10, 2, 0], target: [0, 0, 0], fov: 40 }, { p: 1, pos: [0, 2, 10], target: [0, 1, 0], fov: 30 }];
const a = kit.camPath(keys, 0), b = kit.camPath(keys, 1), m1 = kit.camPath(keys, 0.37), m2 = kit.camPath(keys, 0.37);
const r1 = rand(42), r2 = rand(42);
const t1 = kit.terrain({ size: 20, res: 16, seed: 4 }).object.geometry.attributes.position.array;
const t2 = kit.terrain({ size: 20, res: 16, seed: 4 }).object.geometry.attributes.position.array;
const g = kit.grid({ size: 10, step: 1 }).object.geometry.attributes.color.itemSize;
kit.lightRig('dramatic'); const nLights = stage.cache.rig.children.filter((x) => x.isLight).length;
kit.lightRig({ key: { color: 'accent', intensity: 2, dir: [0, 1, 0] } }); const nOwn = stage.cache.rig.children.filter((x) => x.isLight).length;
kit.fog({ near: 5, far: 50 }); const fogNear = scene.fog.near; kit.fog(null); const fogOff = scene.fog === null;
const keys3 = [...keys.slice(0, 1), { p: 0.5, pos: [5, 5, 5], target: [0, 0, 0], fov: 35 }, keys[1]];
const mid3 = kit.camPath(keys3, 0.5);
console.log(JSON.stringify({
  a: a.pos.toArray(), b: b.pos.toArray(), fa: a.fov, fb: b.fov, same: m1.pos.equals(m2.pos),
  mid3: mid3.pos.toArray(), ease0: ease('easeInOutCubic', 0), ease1: ease('easeInOutCubic', 1), easeH: ease('easeInOutCubic', 0.5),
  r: [r1(), r1(), r1()], r2: [r2(), r2(), r2()], rv: [kit.reveal(0.1, 0.2), kit.reveal(0.5, 0.2), kit.reveal(0.26, 0.2)],
  terr: t1.length === t2.length && t1.every((v, i) => v === t2[i]), terrH: Math.max(...t1.filter((_, i) => i %% 3 === 1)),
  g, nLights, nOwn, fogNear, fogOff, cam: camera.position.toArray() }));
"""


@pytest.mark.skipif(not NODE, reason="node not installed")
def test_kit_in_node(tmp_path):
    f = tmp_path / "k.mjs"
    f.write_text(KIT_NODE % {"three": (RUNTIME / "vendor/three/build/three.module.js").as_uri(),
                             "kit": (RUNTIME / "kit.js").as_uri()})
    r = subprocess.run([NODE, str(f)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    o = json.loads(r.stdout.strip().splitlines()[-1])
    assert o["a"] == [10, 2, 0] and o["b"] == [0, 2, 10] and o["fa"] == 40 and o["fb"] == 30
    assert o["same"] and o["mid3"] == [5, 5, 5]
    assert o["ease0"] == 0 and o["ease1"] == 1 and o["easeH"] == 0.5
    assert o["r"] == o["r2"] and len(set(o["r"])) == 3 and all(0 <= x < 1 for x in o["r"])
    assert o["rv"][0] == 0 and o["rv"][1] == 1 and 0 < o["rv"][2] < 1
    assert o["terr"] and o["terrH"] > 0
    assert o["g"] == 4
    assert o["nLights"] >= 3 and o["nOwn"] == 1
    assert o["fogNear"] == 5 and o["fogOff"]


# ------------------------------------------------------------------------------- real renders
def _chromium_ok() -> bool:
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            p.chromium.launch(args=page.CHROMIUM_ARGS).close()
        return True
    except Exception:  # noqa: BLE001
        return False


needs_browser = pytest.mark.skipif(not _chromium_ok(), reason="playwright chromium not available")


def _variance(path: Path) -> float:
    from PIL import Image, ImageStat
    im = Image.open(path).convert("L").resize((160, 90))
    return ImageStat.Stat(im).var[0]


@needs_browser
def test_render_stills_real(tmp_path):
    idx, _ = demo_site(tmp_path)
    shots = [("intro", 0.5), ("anatomy", 0.1), ("anatomy", 0.6), ("field", 0.4), ("outro", 0.5), ("anatomy", 0.6)]
    paths, rows = page.render_stills(tmp_path, shots, tmp_path / "stills", w=800, h=450)
    assert len(paths) == len(rows) == len(shots)
    for row in rows:
        assert row["errors"] == [], row
        assert row["info"]["triangles"] > 0 and 0 < row["info"]["calls"] < 300
    assert all(_variance(p) > 20 for p in paths), [_variance(p) for p in paths]
    # same p -> same frame, whatever came before (anatomy 0.6 after field/outro)
    assert paths[2].read_bytes() == paths[5].read_bytes() or _diff(paths[2], paths[5]) < 0.5
    # the procedural section draws far more than the model section
    assert rows[3]["info"]["triangles"] > rows[1]["info"]["triangles"]
    assert "bloom" in rows[3]["info"]["post"]
    # measurements for the evaluation: camera state (null without window.__cameraState),
    # visible hotspot rects and the copy column rect, in CSS px of the 800x450 viewport
    for row in rows:
        assert "camera" in row and isinstance(row["hotspots"], list)
        assert row["viewport"] == {"w": 800, "h": 450}
        panel = row["copy"]["panel"]
        assert panel and 0 <= panel["x0"] < panel["x1"] <= 800
        for hs in row["hotspots"]:
            assert hs["opacity"] > 0.01 and hs["dot"]["x1"] > hs["dot"]["x0"]
        if row["camera"] is not None:
            assert len(row["camera"]["viewMatrix"]) == 16 and len(row["camera"]["projMatrix"]) == 16


def _diff(a: Path, b: Path) -> float:
    from PIL import Image, ImageChops, ImageStat
    d = ImageChops.difference(Image.open(a).convert("RGB"), Image.open(b).convert("RGB"))
    return max(ImageStat.Stat(d).mean)


@needs_browser
def test_render_stills_errors_and_fallback(tmp_path):
    meta = make_rover(tmp_path / "_assets")
    plan = json.loads(json.dumps(PLAN))
    plan["sections"] = plan["sections"][:3]
    bad_update = "export default { update(ctx, p) { if (p > 0.3) throw new Error('boom'); } };"
    bad_syntax = "export default { update(ctx, p) { if ( } };"
    page.build_page(tmp_path, plan, THEME, {"intro": bad_update, "anatomy": bad_syntax,
                                            "field": "export default { update(ctx, p) { fetch('https://example.com/x'); } };"},
                    [meta])
    paths, rows = page.render_stills(tmp_path, [("intro", 0.1), ("intro", 0.5), ("anatomy", 0.5), ("field", 0.5)],
                                     tmp_path / "s", w=640, h=360)
    allerr = " ".join(e for r in rows for e in r["errors"])
    assert "anatomy load" in allerr                     # syntax error -> fallback title section
    assert "intro update" in allerr and "boom" in allerr
    assert "blocked request: https://example.com/x" in allerr
    assert all(_variance(p) > 5 for p in paths)       # fallbacks still draw the scene and the text


@needs_browser
def test_render_stills_unknown_section(tmp_path):
    demo_site(tmp_path)
    with pytest.raises(ValueError):
        page.render_stills(tmp_path, [("nope", 0.5)], tmp_path / "s", w=320, h=180)


# ------------------------------------------------------------------------------- layout (fix wave R)
SECTION_LAYOUT = r"""
// layout probe: two hotspots pinned to screen positions (right edge, inside the copy column)
let edge, inside;
export default {
  setup(ctx) {
    edge = ctx.kit.hotspot([0, 0, 0], 'Edge label', 'a long description that would run past the right edge');
    inside = ctx.kit.hotspot([0, 0, 0], 'Copy label', 'sits where the copy column is');
  },
  update(ctx, p) {
    const k = ctx.kit, S = k.S;
    k.camPath([{ p: 0, pos: [S * 0.9, S * 0.3, S * 0.9], target: [0, S * 0.05, 0], fov: 40 },
               { p: 1, pos: [S * 0.5, S * 0.4, S * 1.2], target: [0, S * 0.1, 0], fov: 30 }], p);
    ctx.camera.position.y += S * 0.05;          // an offset the plan's camera keys do not know about
    ctx.camera.updateMatrixWorld();
    const at = (x, y) => new ctx.THREE.Vector3(x, y, 0.5).unproject(ctx.camera);
    edge.set(at(0.97, 0.2)).show(1);
    inside.set(at(-0.6, 0.05)).show(1);
    for (const el of ['kicker', 'heading', 'body']) k.textIn(el, 1, 0);
  },
};
"""

_ORPHANS_JS = """() => {
  const el = document.getElementById('heading');
  const r = document.createRange(), tops = [];
  const t = el.firstChild;
  for (let i = 0; i < t.data.length; i++) {
    if (/\\s/.test(t.data[i])) continue;
    r.setStart(t, i); r.setEnd(t, i + 1);
    const q = [...r.getClientRects()].find((x) => x.width > 0);
    if (q) tops.push(Math.round(q.top));
  }
  const fs = parseFloat(getComputedStyle(el).fontSize);
  const lines = [];
  for (const y of tops.sort((a, b) => a - b)) {
    if (lines.length && y - lines[lines.length - 1].y < fs / 2) lines[lines.length - 1].n++;
    else lines.push({ y, n: 1 });
  }
  return { counts: lines.map((l) => l.n), fs };
}"""


def _open(tmp_path, w, h):
    from playwright.sync_api import sync_playwright
    pw = sync_playwright().start()
    b = pw.chromium.launch(args=page.CHROMIUM_ARGS)
    ctx = b.new_context(viewport={"width": w, "height": h}, device_scale_factor=1)
    ctx.route("**/*", page._route(tmp_path / "dist", []))
    pg = ctx.new_page()
    pg.goto(page.ORIGIN + "/index.html?capture=1")
    pg.wait_for_function("window.__ready === true", timeout=120000)
    return pw, b, pg


@needs_browser
def test_layout_heading_hotspots_camera(tmp_path):
    meta = make_rover(tmp_path / "_assets")
    plan = json.loads(json.dumps(PLAN))
    plan["sections"] = [dict(plan["sections"][0], id="probe", kind="feature", hotspots=[], camera={},
                             heading="一二三四五六七八", body="short body")]
    page.build_page(tmp_path, plan, THEME, {"probe": SECTION_LAYOUT}, [meta])
    W, H = 800, 450
    pw, b, pg = _open(tmp_path, W, H)
    try:
        pg.evaluate("() => window.__seekSection('probe', 0.5)")
        assert pg.evaluate("window.__errors") == []
        # 1. no heading line holds a single character (balance + JS fallback)
        o = pg.evaluate(_ORPHANS_JS)
        assert len(o["counts"]) >= 1 and (len(o["counts"]) == 1 or 1 not in o["counts"]), o
        # ... also when CSS balance is unavailable: the JS fallback shrinks the font (>= 70%)
        base = o["fs"]
        pg.add_style_tag(content="h1,h2{text-wrap:wrap!important}")
        pg.evaluate("() => { document.getElementById('heading').__fitKey = null; window.__seekSection('probe', 0.5); }")
        o2 = pg.evaluate(_ORPHANS_JS)
        assert 1 not in o2["counts"] or len(o2["counts"]) == 1, o2
        assert o2["fs"] >= base * 0.7 - 0.5
        # 2. cards stay inside the viewport and off the copy column
        rects = pg.evaluate("""() => {
          const c = ['kicker','heading','body'].map((i) => document.getElementById(i).getBoundingClientRect());
          const copy = {l: Math.min(...c.map((r) => r.left)), t: Math.min(...c.map((r) => r.top)),
                        r: Math.max(...c.map((r) => r.right)), b: Math.max(...c.map((r) => r.bottom))};
          const cards = [...document.querySelectorAll('#labels .hs-card')].map((e) => {
            const r = e.getBoundingClientRect(); return {l: r.left, t: r.top, r: r.right, b: r.bottom}; });
          return {copy, cards};
        }""")
        assert len(rects["cards"]) == 2
        for c in rects["cards"]:
            assert c["l"] >= 0 and c["t"] >= 0 and c["r"] <= W and c["b"] <= H, rects
            cp = rects["copy"]
            assert c["r"] <= cp["l"] or c["l"] >= cp["r"] or c["b"] <= cp["t"] or c["t"] >= cp["b"], rects
        # 3. camera state after the section's own update (incl. its offset)
        cam = pg.evaluate("() => window.__cameraState()")
        assert set(cam) >= {"pos", "target", "fov", "aspect", "near", "far", "viewMatrix", "projMatrix"}
        assert len(cam["viewMatrix"]) == 16 and len(cam["projMatrix"]) == 16
        assert abs(cam["aspect"] - W / H) < 1e-6 and abs(cam["fov"] - 35) < 1e-6   # keys at p=0.5 -> 35
        S = plan.get("scene", {}).get("scale_m") or 20
        assert abs(cam["pos"][1] - 0.40 * S) < 1e-3 * S, cam["pos"]                   # keys 0.35 S + offset
        # projecting the target lands at the screen centre; the edge hotspot lands near x=0.97
        import numpy as np
        V = np.array(cam["viewMatrix"]).reshape(4, 4).T
        P = np.array(cam["projMatrix"]).reshape(4, 4).T

        def ndc(pt):
            v = P @ V @ np.array([*pt, 1.0])
            return v[:3] / v[3]
        assert np.allclose(ndc(cam["target"])[:2], 0, atol=1e-3)
    finally:
        b.close()
        pw.stop()


# ------------------------------------------------------------------------------- plan hotspots (fix wave 2 H)
SECTION_HS_PARTIAL = r"""
// makes every plan hotspot (own anchors) but only ever shows the first; adds one extra label
let spots = [], extra;
export default {
  setup(ctx) {
    spots = ctx.section.hotspots.map((h) => ctx.kit.hotspot({ asset: h.asset, part: h.part }, h.label, h.text));
    extra = ctx.kit.hotspot({ asset: 'rover', part: 'deck' }, 'Extra', 'section-owned');
  },
  update(ctx, p) {
    spots.forEach((h, i) => h.show(i === 0 && p > 0.95 ? 1 : 0));
    extra.show(p > 0.9 ? 1 : 0);
    for (const el of ['kicker', 'heading', 'body']) ctx.kit.textIn(el, 1, 0);
  },
};
"""

SECTION_TYPO = r"""
// typography probe: a hard-edged panel background (what section modules used to set) and one card
let spot;
export default {
  setup(ctx) {
    ctx.dom.panel.style.background = 'linear-gradient(90deg, rgba(7,8,10,0.9) 0%, rgba(7,8,10,0.9) 100%)';
    spot = ctx.kit.hotspot([0, 0, 0], 'Card title', 'card text line');
  },
  update(ctx, p) {
    const k = ctx.kit, S = k.S;
    k.camPath([{ p: 0, pos: [S * 0.9, S * 0.3, S * 0.9], target: [0, S * 0.05, 0], fov: 40 },
               { p: 1, pos: [S * 0.9, S * 0.3, S * 0.9], target: [0, S * 0.05, 0], fov: 40 }], p);
    ctx.camera.updateMatrixWorld();
    spot.set(new ctx.THREE.Vector3(0.4, 0, 0.5).unproject(ctx.camera)).show(1);
    for (const el of ['kicker', 'heading', 'body']) k.textIn(el, 1, 0);
    k.specTable('aside', ctx.section.specs, 1, 0, 0.1);
  },
};
"""

SECTION_HS_CLAIM = r"""
// claims the second plan hotspot and keeps it hidden; never builds the others
export default {
  setup(ctx) { ctx.claimHotspot(ctx.section.hotspots[1].label); },
  update(ctx, p) { for (const el of ['kicker', 'heading', 'body']) ctx.kit.textIn(el, 1, 0); },
};
"""

_HS_JS = """() => [...document.querySelectorAll('#labels .hs')]
  .filter((e) => getComputedStyle(e).display !== 'none')
  .map((e) => [e.querySelector('b').textContent, parseFloat(e.style.opacity || '1')])"""


@needs_browser
def test_plan_hotspots_always_show(tmp_path):
    meta = make_rover(tmp_path / "_assets")
    plan = json.loads(json.dumps(PLAN))
    hs = [{"asset": "rover", "part": "mast", "label": "桅杆", "text": "a", "at": 0.1},
          {"asset": "rover", "part": "cabin", "label": "驾驶舱", "text": "b", "at": 0.3},
          {"asset": "rover", "part": "wheel_fl", "label": "车轮", "text": "c", "at": 0.5},
          {"asset": "rover", "part": "head", "label": "传感器", "text": "d", "at": 0.85}]
    base = plan["sections"][1]
    plan["sections"] = [dict(base, id="partial", hotspots=hs), dict(base, id="claim", hotspots=hs[:3]),
                        dict(base, id="nomod", hotspots=hs[:2])]
    page.build_page(tmp_path, plan, THEME, {"partial": SECTION_HS_PARTIAL, "claim": SECTION_HS_CLAIM}, [meta])
    pw, b, pg = _open(tmp_path, 800, 450)

    def shown(sid, p):
        pg.evaluate("([s, p]) => window.__seekSection(s, p)", [sid, p])
        return {k: v for k, v in pg.evaluate(_HS_JS) if v > 0.01}
    try:
        # every plan hotspot is fully visible at its own `at`, no duplicates of section-made ones
        for h in hs:
            s = shown("partial", h["at"])
            assert s.get(h["label"], 0) >= 0.99, (h, s)
            assert pg.evaluate("() => [...document.querySelectorAll('#labels .hs b')].filter((b) => b.textContent === '%s').length" % h["label"]) == 1
        # ... and gone before the next one
        assert "桅杆" not in shown("partial", 0.28)
        assert "车轮" not in shown("partial", 0.75)
        # section-owned extra labels stay the section's
        assert shown("partial", 0.92).get("Extra") == 1
        # a claimed hotspot is left to the section (hidden here); unclaimed ones get runtime handles
        assert "驾驶舱" not in shown("claim", 0.3)
        assert shown("claim", 0.1).get("桅杆", 0) >= 0.99 and shown("claim", 0.5).get("车轮", 0) >= 0.99
        # fallback (no module) sections follow the same schedule
        assert shown("nomod", 0.3).get("驾驶舱", 0) >= 0.99
        assert pg.evaluate("window.__errors") == []
    finally:
        b.close()
        pw.stop()


_TYPO_JS = """() => {
  const px = (el) => parseFloat(getComputedStyle(el).fontSize);
  const copy = document.getElementById('copy');
  const cs = getComputedStyle(copy), bs = getComputedStyle(copy, '::before');
  const card = document.querySelector('.hs-card');
  const cc = getComputedStyle(card);
  const rect = copy.getBoundingClientRect();
  return {
    body: px(document.getElementById('body')), kicker: px(document.getElementById('kicker')),
    th: px(document.querySelector('table.specs th')), td: px(document.querySelector('table.specs td')),
    cardTitle: px(card.querySelector('b')), cardText: px(card.querySelector('span')),
    copyBg: cs.backgroundImage, copyBgColor: cs.backgroundColor,
    before: { content: bs.content, image: bs.backgroundImage, left: parseFloat(bs.left), right: parseFloat(bs.right) },
    copyLeft: rect.left,
    cardBg: cc.backgroundColor, cardBlur: cc.backdropFilter || cc.webkitBackdropFilter,
  };
}"""


def _alpha(css: str) -> float:
    """Alpha of a computed colour: rgba(...), rgb(...) or color(srgb r g b / a)."""
    m = re.search(r"/\s*([\d.]+)\s*\)", css) or re.search(r"rgba\([^)]*,\s*([\d.]+)\s*\)", css)
    return float(m.group(1)) if m else 1.0


@needs_browser
@pytest.mark.parametrize("w,h", [(1600, 900), (1920, 1080)])
def test_typography_floors_soft_panel_and_card_backdrop(tmp_path, w, h):
    """Readability floors hold even for a theme below them (THEME has body 1.0, label 0.8 rem); the
    copy-panel backdrop is the runtime's soft gradient (a section's hard-edged panel background is
    dropped) and fades over >= 160 px past the column; hotspot cards have a solid blurred backdrop."""
    meta = make_rover(tmp_path / "_assets")
    plan = json.loads(json.dumps(PLAN))
    anatomy = next(s for s in plan["sections"] if s.get("specs"))
    plan["sections"] = [dict(anatomy, id="typo", hotspots=[], camera={})]
    page.build_page(tmp_path, plan, THEME, {"typo": SECTION_TYPO}, [meta])
    pw, b, pg = _open(tmp_path, w, h)
    try:
        pg.evaluate("() => window.__seekSection('typo', 0.5)")
        assert pg.evaluate("window.__errors") == []
        r = pg.evaluate(_TYPO_JS)
        assert r["body"] >= 17 and r["th"] >= 15 and r["td"] >= 15, r
        assert r["cardTitle"] >= 15 and r["cardText"] >= 13 and r["kicker"] >= 12, r
        # the section's hard-edged background on ctx.dom.panel does not show
        assert r["copyBg"] == "none" and _alpha(r["copyBgColor"]) == 0, r
        bf = r["before"]
        assert bf["content"] not in ("none", "normal") and "gradient" in bf["image"], bf
        assert -bf["right"] >= 160, bf                     # fade zone past the column
        assert bf["image"].rstrip(")").rstrip().endswith(("transparent", "0)", "0) 100%", "transparent 100%")), bf
        assert abs(r["copyLeft"] + bf["left"]) <= 1, r     # starts at the page edge: no left edge
        assert _alpha(r["cardBg"]) >= 0.82 and "blur" in (r["cardBlur"] or ""), r
        if w == 1920:
            assert r["body"] > 17.5, r                     # the root grows with the viewport
    finally:
        b.close()
        pw.stop()


# ------------------------------------------------------------------------------- ambient motion
SECTION_AMBIENT = r"""
// ambient probe: the model spins by itself (kit.ambient) and a marker bobs (section export ambient)
let marker;
export default {
  setup(ctx) {
    const T = ctx.THREE;
    marker = new T.Mesh(new T.BoxGeometry(0.6, 0.6, 0.6), new T.MeshStandardMaterial({ color: 0xff8a3d }));
    ctx.group.add(marker);
    ctx.kit.ambient((t) => { ctx.assets.rover.root.rotation.y = t * 1.5; });
    // the documented kit API: ambient() returns an unregister function (regression: it returned a handle)
    const un = ctx.kit.ambient(() => {});
    if (typeof un !== 'function') throw new Error('kit.ambient must return an unregister function');
    un();
  },
  update(ctx, p) {
    ctx.kit.camPath([{ p: 0, pos: [8, 3, 8], target: [0, 1, 0], fov: 35 },
                     { p: 1, pos: [8, 3, 8], target: [0, 1, 0], fov: 35 }], p);
  },
  ambient(ctx, t) { marker.position.set(3, 1 + Math.sin(t * 3) * 0.8, 0); },
};
"""


# ------------------------------------------------------------------------------- motion helpers (motion A)
MOTION_NODE = r"""
import * as THREE from '%(three)s';
import { makeKit, makeStage } from '%(kit)s';
const renderer = { toneMappingExposure: 1 };
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(35, 16 / 9, 0.1, 1000);
const stage = makeStage({ THREE, scene, camera, renderer, theme: {}, plan: { scene: { scale_m: 20 } } });
const box = (sx, sy, sz) => new THREE.Mesh(new THREE.BoxGeometry(sx, sy, sz), new THREE.MeshBasicMaterial());
const cyl = (r, l) => { const g = new THREE.CylinderGeometry(r, r, l, 16); g.rotateZ(Math.PI / 2); return new THREE.Mesh(g, new THREE.MeshBasicMaterial()); };
// a tank-like model: +Z forward, turret (yaw) on the body, gun (pitch) parented by meta only
// (not in the scene graph), one wheel (spin, axis x), a nested sensor (yaw) inside the turret node
const root = new THREE.Group(); root.name = 'tank';
const body = box(3, 1, 5); body.position.set(0, 0.9, 0);
const tur = new THREE.Group(); tur.name = 'mv_turret'; tur.position.set(0, 1.4, -0.3);
const tm = box(1.8, 0.6, 2); tm.position.set(0, 0.3, 0); tur.add(tm);
const gun = new THREE.Group(); gun.name = 'mv_gun'; gun.position.set(0, 1.7, 0.6);
const gm = box(0.2, 0.2, 3); gm.position.set(0, 0, 1.5); gun.add(gm);
const wheel = new THREE.Group(); wheel.name = 'mv_wheel'; wheel.position.set(1.6, 0.5, 1.5);
wheel.add(cyl(0.5, 0.4));
const sensor = new THREE.Group(); sensor.name = 'mv_sensor'; sensor.position.set(0.5, 0.6, 0); tur.add(sensor);
sensor.add(box(0.2, 0.2, 0.2));
root.add(body, tur, gun, wheel);
scene.add(root);
root.traverse((o) => { o.userData.__rest = { pos: o.position.clone(), quat: o.quaternion.clone(), scale: o.scale.clone(), vis: true }; });
const meta = { bbox_m: [[-1.5, 0, -2.5], [1.5, 2, 2.5]], parts: [{ name: 'hull', node: 'nohull', bbox_m: [[-1.5, 0.4, -2.5], [1.5, 1.4, 2.5]] }],
  movable: [
    { name: 'turret', node: 'mv_turret', kind: 'yaw', axis: [0, 1, 0], pivot_m: [0, 1.4, -0.3], parent: null, quality: 'ok' },
    { name: 'gun', node: 'mv_gun', kind: 'pitch', axis: [1, 0, 0], pivot_m: [0, 1.7, 0.6], parent: 'turret', quality: 'ok' },
    { name: 'wheel', node: 'mv_wheel', kind: 'spin', axis: [1, 0, 0], pivot_m: [1.6, 0.5, 1.5], parent: null, quality: 'ok' },
    { name: 'sensor', node: 'mv_sensor', kind: 'spin', axis: [0, 1, 0], pivot_m: [0.5, 2.0, -0.3], parent: 'turret', quality: 'ok' },
    { name: 'bad', node: 'mv_bad', kind: 'spin', axis: [0, 1, 0], quality: 'rough' }] };
const assets = { tank: { root, meta }, plain: { root: new THREE.Group(), meta: { bbox_m: [[-1, 0, -1], [1, 1, 1]] } } };
scene.add(assets.plain.root);
const kit = makeKit({ THREE, scene, camera, renderer, theme: {}, plan: {}, stage, assets, dom: {}, section: { id: 's', assets: ['tank'] }, group: scene });
const W = (o) => { o.updateMatrixWorld(true); return new THREE.Vector3().setFromMatrixPosition(o.matrixWorld).toArray().map((v) => +v.toFixed(4)); };
const tipOf = () => { gm.updateMatrixWorld(true); return gm.localToWorld(new THREE.Vector3(0, 0, 1.5)).toArray().map((v) => +v.toFixed(3)); };
const out = {};
out.tip0 = tipOf();
out.aimOk = kit.aim('tank', { yaw: 90, pitch: 0 });
out.tipYaw = tipOf();          // gun rides on the turret although it is not its scene child
out.gunPos = W(gun);
kit.aim('tank', { yaw: 0, pitch: -20 });
out.tipPitch = tipOf();
kit.aim('tank', { yaw: 90, pitch: -20 }); const a1 = tipOf();
kit.aim('tank', { yaw: 10, pitch: 5 }); kit.aim('tank', { yaw: 90, pitch: -20 }); const a2 = tipOf();
out.aimRepeat = JSON.stringify(a1) === JSON.stringify(a2);
kit.aim('tank', {});
out.tipBack = tipOf();
out.plainAim = kit.aim('plain', { yaw: 30 });
out.spinNo = kit.spinPart('tank', 'bad', 1);
out.spinOk = kit.spinPart('tank', 'wheel', 0.25);
out.wheelPos = W(wheel);
const wq = wheel.quaternion.clone();
out.wheelAngle = +(2 * Math.acos(Math.min(1, Math.abs(wq.w))) / Math.PI * 180).toFixed(2);
// drive on flat ground, then on terrain
const path = [{ p: 0, pos: [0, 0, -10] }, { p: 1, pos: [0, 0, 10] }];
const d0 = kit.drive('tank', path, 0, { dust: false, bob: 0 }), d1 = kit.drive('tank', path, 0.5, { dust: false, bob: 0 });
out.d1 = { pos: d1.pos.toArray(), yaw: d1.yaw, dist: +d1.distance.toFixed(3), wheels: d1.wheels };
out.wheelTurned = +(2 * Math.acos(Math.min(1, Math.abs(wheel.quaternion.w)))).toFixed(4);
const d1b = kit.drive('tank', path, 0.5, { dust: false, bob: 0 });
out.driveSame = d1b.pos.equals(d1.pos) && wheel.quaternion.equals(wheel.quaternion.clone());
const yawPath = [{ p: 0, pos: [0, 0, 0], yaw: 0 }, { p: 1, pos: [10, 0, 0], yaw: 350 }];
out.yawShort = +kit.drive('tank', yawPath, 0.5, { dust: false, terrain: false }).yaw.toFixed(3);
out.yawTangent = +kit.drive('tank', [{ p: 0, pos: [0, 0, 0] }, { p: 1, pos: [10, 0, 0] }], 0.5, { dust: false }).yaw.toFixed(3);
const ter = kit.terrain({ size: 200, res: 100, height: 12, flat: 4, seed: 3 });
const hill = [{ p: 0, pos: [30, 0, -40] }, { p: 1, pos: [30, 0, 40] }];
const samples = [];
for (const p of [0.1, 0.3, 0.5, 0.7, 0.9]) {
  const r = kit.drive('tank', hill, p, { dust: false, bob: 0 });
  samples.push({ y: r.pos.y, g: kit.groundAt(r.pos.x, r.pos.z), pitch: root.rotation.x, roll: root.rotation.z });
}
out.onGround = samples.every((s) => s.y >= s.g - 1e-6 && s.y - s.g < 2);
out.tilts = samples.some((s) => Math.abs(s.pitch) > 0.01 || Math.abs(s.roll) > 0.01);
out.groundVaries = Math.max(...samples.map((s) => s.g)) - Math.min(...samples.map((s) => s.g)) > 0.3;
ter.object.visible = false;
out.groundHidden = kit.groundAt(30, 0);
// fly: banks into a turn, level on a straight
const arc = [{ p: 0, pos: [-20, 8, 0] }, { p: 0.5, pos: [0, 10, 20] }, { p: 1, pos: [20, 8, 0] }];
const f = kit.fly('tank', arc, 0.5, { hover: 0 });
out.bank = +f.bank.toFixed(2);
const fr = kit.fly('tank', arc.map((k) => ({ p: k.p, pos: [-k.pos[0], k.pos[1], k.pos[2]] })), 0.5, { hover: 0 });
out.bankMirror = +fr.bank.toFixed(2);
const fs = kit.fly('tank', [{ p: 0, pos: [0, 5, -20] }, { p: 1, pos: [0, 5, 20] }], 0.5, { hover: 0 });
out.bankStraight = +fs.bank.toFixed(3);
out.flyY = +f.pos.y.toFixed(3);
// ambient: the kit delegates to the runtime's registry (site.js stage.addAmbient); unregister removes
stage.ambientFns = [];
stage.addAmbient = (owner, fn) => { const h = { owner, fn }; stage.ambientFns.push(h);
  return { remove() { const k = stage.ambientFns.indexOf(h); if (k >= 0) stage.ambientFns.splice(k, 1); } }; };
const un = kit.ambient((t) => kit.spinPart('tank', 'wheel', t));
out.amb1 = stage.ambientFns.length;
stage.ambientFns[0].fn(0.5);
un(); out.amb2 = stage.ambientFns.length;
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(not NODE, reason="node not installed")
def test_kit_motion_in_node(tmp_path):
    f = tmp_path / "m.mjs"
    f.write_text(MOTION_NODE % {"three": (RUNTIME / "vendor/three/build/three.module.js").as_uri(),
                                "kit": (RUNTIME / "kit.js").as_uri()})
    r = subprocess.run([NODE, str(f)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    o = json.loads(r.stdout.strip().splitlines()[-1])
    # aim: yaw 90 swings the gun (meta parent only) round the turret pivot (0, 1.4, -0.3)
    assert o["tip0"] == [0, 1.7, 3.6]
    assert o["aimOk"] and o["gunPos"] == [0.9, 1.7, -0.3]
    assert o["tipYaw"] == [3.9, 1.7, -0.3]
    assert o["tipPitch"][1] > 2.5 and o["tipPitch"][2] < 3.6     # pitch -20 deg lifts the muzzle
    assert o["aimRepeat"] and o["tipBack"] == o["tip0"]
    assert o["plainAim"] is False and o["spinNo"] is False      # no movable parts / rough part: no-op
    assert o["spinOk"] and o["wheelPos"] == [1.6, 0.5, 1.5] and abs(o["wheelAngle"] - 90) < 0.01
    # drive: half way along a 20 m straight, heading +Z, wheel rolled distance / radius
    assert o["d1"]["pos"] == [0, 0, 0] and o["d1"]["yaw"] == 0 and o["d1"]["wheels"] == 1
    assert abs(o["d1"]["dist"] - 10) < 0.01
    assert abs(o["wheelTurned"] - (10 / 0.5) % (2 * math.pi)) < 0.01 or abs(o["wheelTurned"] - (2 * math.pi - (10 / 0.5) % (2 * math.pi))) < 0.01
    assert o["driveSame"]
    assert abs(o["yawShort"] - (-5)) < 1e-3                    # 0 -> 350 turns the short way
    assert abs(o["yawTangent"] - 90) < 1e-3                    # +X travel faces +X
    assert o["onGround"] and o["tilts"] and o["groundVaries"]
    assert o["groundHidden"] == 0
    assert o["bank"] != 0 and o["bankMirror"] == -o["bank"] and o["bankStraight"] == 0
    assert abs(o["flyY"] - 10) < 0.01
    assert o["amb1"] == 1 and o["amb2"] == 0


DRONE_PARTS = [
    {"name": "fuselage", "size": [1.2, 0.5, 2.4], "center": [0, 0.45, 0], "color": [0.35, 0.4, 0.46], "metal": 0.5},
    {"name": "rotor", "size": [3.2, 0.04, 0.18], "center": [0, 0.9, 0], "color": [0.15, 0.15, 0.15]},
]

SECTION_MOTION = r"""
// motion probe: rover drives across terrain, the drone flies a banked arc with a fake rotor
export default {
  setup(ctx) {
    ctx.kit.terrain({ size: 160, res: 120, height: 6, flat: 6, seed: 5, color: '#4a4134', color2: '#9c8a6c' });
  },
  update(ctx, p) {
    const k = ctx.kit;
    // the fixture rover faces +X (normalised models face +Z), so its yaw is given
    k.drive('rover', [{ p: 0, pos: [-14, 0, 6], yaw: -23 }, { p: 0.5, pos: [0, 0, 12], yaw: 0 }, { p: 1, pos: [14, 0, 6], yaw: 23 }], p);
    k.fly('drone', [{ p: 0, pos: [-16, 9, -6] }, { p: 0.5, pos: [0, 11, 6] }, { p: 1, pos: [16, 9, -6] }], p);
    k.rotorDisc('drone', 'rotor', { rpm: 400, t: p * 8 });
    const c = k.bounds('rover').getCenter(new ctx.THREE.Vector3());
    k.camPath([{ p: 0, pos: [c.x + 2, 8, 34], target: [c.x * 0.6, 4, 4] }, { p: 1, pos: [c.x + 2, 8, 34], target: [c.x * 0.6, 4, 4] }], 0);
    k.textIn('heading', 1, 0);
  },
};
"""


def _ambient_site(tmp_path):
    meta = make_rover(tmp_path / "_assets")
    plan = json.loads(json.dumps(PLAN))
    plan["sections"] = [dict(plan["sections"][0], id="spin", kind="feature", hotspots=[], camera={},
                             heading="", body="", length=2),
                        dict(plan["sections"][3], id="end", length=1)]
    page.build_page(tmp_path, plan, THEME, {"spin": SECTION_AMBIENT}, [meta])


def test_check_section_allows_ambient_export():
    assert page.check_section(SECTION_AMBIENT) == []


def _open_live(tmp_path, w, h, query="", reduced=None):
    from playwright.sync_api import sync_playwright
    pw = sync_playwright().start()
    b = pw.chromium.launch(args=page.CHROMIUM_ARGS)
    kw = {"reduced_motion": reduced} if reduced else {}
    ctx = b.new_context(viewport={"width": w, "height": h}, device_scale_factor=1, **kw)
    ctx.route("**/*", page._route(tmp_path / "dist", []))
    pg = ctx.new_page()
    pg.goto(page.ORIGIN + "/index.html" + query)
    pg.wait_for_function("window.__ready === true", timeout=120000)
    return pw, b, pg


@needs_browser
def test_ambient_live_loop_moves(tmp_path):
    _ambient_site(tmp_path)
    pw, b, pg = _open_live(tmp_path, 480, 270)
    try:
        st = pg.evaluate("window.__ambient()")
        assert st["live"] and st["running"] and not st["capture"] and not st["reduced"] and st["fns"] == 1
        pg.wait_for_timeout(1000)
        a = pg.screenshot(type="png")
        t1 = pg.evaluate("window.__state.t")
        pg.wait_for_timeout(1000)
        c = pg.screenshot(type="png")
        t2 = pg.evaluate("window.__state.t")
        assert t2 > t1 + 0.3, (t1, t2)                 # wall-clock time drives the live page
        assert a != c
        (tmp_path / "a.png").write_bytes(a)
        (tmp_path / "c.png").write_bytes(c)
        assert _diff(tmp_path / "a.png", tmp_path / "c.png") > 0.3
        assert pg.evaluate("window.__errors") == []
        # the first __seek hands time over to the progress: the loop stops, t = globalP x 2 s x length
        pg.evaluate("() => window.__seek(0.25)")
        st = pg.evaluate("window.__ambient()")
        assert not st["live"] and not st["running"]
        assert abs(pg.evaluate("window.__state.t") - 0.25 * 3 * 2) < 1e-9
    finally:
        b.close()
        pw.stop()


@needs_browser
def test_ambient_capture_is_reproducible(tmp_path):
    _ambient_site(tmp_path)
    pw, b, pg = _open_live(tmp_path, 480, 270, "?capture=1")
    try:
        assert not pg.evaluate("window.__ambient()")["running"]
        shots = []
        for p in (0.3, 0.7, 0.3):
            pg.evaluate("p => window.__seekSection('spin', p)", p)
            pg.wait_for_timeout(300)
            shots.append((pg.screenshot(type="png"), pg.evaluate("window.__state.t")))
        assert shots[0][0] == shots[2][0] and shots[0][1] == shots[2][1]
        # spin section is 2 of 3 length units: p=0.3 -> globalP 0.2 -> t = 0.2 x 3 x 2 s
        assert abs(shots[0][1] - 1.2) < 1e-9 and abs(shots[1][1] - 2.8) < 1e-9
        assert shots[0][0] != shots[1][0]
        assert pg.evaluate("window.__errors") == []
    finally:
        b.close()
        pw.stop()


@needs_browser
def test_ambient_reduced_motion_has_no_loop(tmp_path):
    _ambient_site(tmp_path)
    pw, b, pg = _open_live(tmp_path, 480, 270, reduced="reduce")
    try:
        st = pg.evaluate("window.__ambient()")
        assert st["reduced"] and not st["live"] and not st["running"]
        pg.wait_for_timeout(700)                         # the loading overlay fades out over 0.4 s
        a = pg.screenshot(type="png")
        pg.wait_for_timeout(1000)
        assert pg.screenshot(type="png") == a
        assert pg.evaluate("window.__state.t") == 0      # pose from the progress (top of the page)
    finally:
        b.close()
        pw.stop()


def motion_site(d: Path) -> Path:
    rover = make_rover(d / "_assets")
    ddir = d / "_assets" / "drone"
    info = make_glb(ddir / "web.glb", DRONE_PARTS, root_name="drone")
    drone = {"id": "drone", "name": "Test drone", "source": "upload", "license": "CC0", "deploy_ok": True,
             "web": {"file": "web.glb", "bytes": (ddir / "web.glb").stat().st_size, "triangles": info["triangles"]},
             "bbox_m": info["bbox_m"], "parts": info["parts"], "_dir": str(ddir)}
    plan = {"title": "motion", "subtitle": "", "language": "en", "site_type": "showcase",
            "scene": {"world": "field", "scale_m": 30},
            "sections": [{"id": "move", "kind": "feature", "heading": "Moving models", "body": "",
                          "assets": ["rover", "drone"], "mood": "dusk"}]}
    return page.build_page(d, plan, THEME, {"move": SECTION_MOTION}, [rover, drone])


@needs_browser
def test_motion_render(tmp_path):
    motion_site(tmp_path)
    shots = [("move", 0.0), ("move", 0.35), ("move", 0.7), ("move", 0.35)]
    paths, rows = page.render_stills(tmp_path, shots, tmp_path / "stills", w=800, h=450)
    for row in rows:
        assert row["errors"] == [], row
    assert _diff(paths[0], paths[1]) > 1 and _diff(paths[1], paths[2]) > 1     # the models move
    assert _diff(paths[1], paths[3]) < 0.5                                      # deterministic in p


# ------------------------------------------------------------------ rotor disc
# rotorDisc read as a near-white plate (opacity 0.45, #d8dde3). It is a faint theme-tinted disc
# now: clear hub, faint rim, a few low-alpha blur streaks, opacity capped at 0.2.
ROTOR_SECTION = r"""
export default {
  update(ctx, p) {
    const k = ctx.kit;
    k.fly('drone', [{ p: 0, pos: [0, 4, 0] }, { p: 1, pos: [0, 4, 0] }], p);
    %(disc)s
    k.camPath([{ p: 0, pos: [0, 9, 7], target: [0, 4.5, 0] }, { p: 1, pos: [0, 9, 7], target: [0, 4.5, 0] }], 0);
  },
};
"""


def _rotor_site(d: Path, disc: str) -> Path:
    ddir = d / "_assets" / "drone"
    info = make_glb(ddir / "web.glb", DRONE_PARTS, root_name="drone")
    drone = {"id": "drone", "name": "Test drone", "source": "upload", "license": "CC0", "deploy_ok": True,
             "web": {"file": "web.glb", "bytes": (ddir / "web.glb").stat().st_size, "triangles": info["triangles"]},
             "bbox_m": info["bbox_m"], "parts": info["parts"], "_dir": str(ddir)}
    plan = {"title": "rotor", "subtitle": "", "language": "en", "site_type": "showcase",
            "scene": {"world": "studio", "scale_m": 10},
            "sections": [{"id": "rot", "kind": "feature", "heading": "", "body": "", "assets": ["drone"]}]}
    page.build_page(d, plan, THEME, {"rot": ROTOR_SECTION % {"disc": disc}}, [drone])
    return d


@needs_browser
def test_rotor_disc_is_faint_and_deterministic(tmp_path):
    from PIL import Image, ImageChops, ImageStat
    variants = {"none": "",
                "default": "k.rotorDisc('drone', 'rotor', { rpm: 400, t: p * 8 });",
                "bright": "k.rotorDisc('drone', 'rotor', { rpm: 400, t: p * 8, opacity: 0.45, color: '#d8dde3' });"}
    shots = {}
    for name, disc in variants.items():
        d = _rotor_site(tmp_path / name, disc)
        paths, rows = page.render_stills(d, [("rot", 0.4), ("rot", 0.7)], d / "stills", w=640, h=360)
        again, rows2 = page.render_stills(d, [("rot", 0.7), ("rot", 0.4)], d / "again", w=640, h=360)
        paths = paths + [again[1]]
        for row in rows + rows2:
            assert row["errors"] == [], row
        shots[name] = [Image.open(p).convert("L") for p in paths]
    # the disc region: where the default disc changes the frame
    box = ImageChops.difference(shots["none"][0], shots["default"][0]).point(lambda v: 255 if v > 2 else 0).getbbox()
    assert box, "rotor disc not drawn"
    # brightness the disc adds over the dark backdrop (not over the light fuselage) inside that region
    none = shots["none"][0]
    mask = none.point(lambda v: 255 if v < 90 else 0).crop(box)
    lift = {k: ImageStat.Stat(ImageChops.subtract(shots[k][0], none).crop(box), mask).mean[0]
            for k in ("default", "bright")}
    # the old near-white plate added ~15 here; the faint disc ~4.6, ~6.7 with the old bright args
    assert 1 < lift["default"] < 9, lift             # visible but faint, not a plate
    assert lift["bright"] < 10, lift                 # an author's old bright settings are capped
    for k in ("default", "bright"):
        assert ImageStat.Stat(shots[k][0].crop(box)).extrema[0][1] < 250      # nothing blows out
    # the blur streaks turn with t; same p -> same frame
    assert ImageStat.Stat(ImageChops.difference(shots["default"][0], shots["default"][1]).crop(box)).mean[0] > 0.2
    for v in shots.values():
        assert ImageChops.difference(v[0], v[2]).getbbox() is None


# ------------------------------------------------------------------ terrain on a dark palette
# The default terrain / ground colours are derived from palette.bg. Derived in THREE's linear
# working space (offsetHSL), +0.06 lightness turned a near-black bg into a mid grey and the peaks
# into a light grey, which the key light then showed as a light band behind the models whenever
# the mood's fog did not reach the hills. The lift is in sRGB now, and the terrain fades into the
# fog colour (else bg) toward its rim.
TERRAIN_NODE = r"""
import * as THREE from '%(three)s';
import { makeKit, makeStage } from '%(kit)s';
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(35, 16 / 9, 0.1, 1000);
const theme = { palette: { bg: '#07080a' } };
const stage = makeStage({ THREE, scene, camera, renderer: {}, theme, plan: { scene: { scale_m: 30 } } });
const kit = makeKit({ THREE, scene, camera, renderer: {}, theme, plan: {}, stage, assets: {}, dom: {}, section: { assets: [] } });
const t = kit.terrain({ seed: 1 }).object;
const c = t.geometry.attributes.color.array, tmp = new THREE.Color(), hsl = {};
let maxL = 0;
for (let i = 0; i < c.length; i += 3) { tmp.setRGB(c[i], c[i + 1], c[i + 2]); tmp.getHSL(hsl, THREE.SRGBColorSpace); maxL = Math.max(maxL, hsl.l); }
const sh = { vertexShader: '#include <common>\n#include <begin_vertex>', fragmentShader: '#include <common>\n#include <fog_fragment>', uniforms: {} };
t.material.onBeforeCompile(sh);
const off = kit.terrain({ fade: false }).object.material;
console.log(JSON.stringify({ maxL, fade: t.material.userData.fade, vs: sh.vertexShader, fs: sh.fragmentShader,
  key: t.material.customProgramCacheKey(), offHook: off.onBeforeCompile.toString().includes('tP') }));
"""


@pytest.mark.skipif(not NODE, reason="node not installed")
def test_terrain_dark_palette_and_rim_fade(tmp_path):
    f = tmp_path / "t.mjs"
    f.write_text(TERRAIN_NODE % {"three": (RUNTIME / "vendor/three/build/three.module.js").as_uri(),
                                 "kit": (RUNTIME / "kit.js").as_uri()})
    r = subprocess.run([NODE, str(f)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    o = json.loads(r.stdout.strip().splitlines()[-1])
    assert o["maxL"] < 0.32, o["maxL"]          # was ~0.5 (light grey) with the linear-space lift
    assert o["fade"] == {"from": 0.35, "to": 0.95}
    assert "tP = position.xz" in o["vs"] and "fogColor" in o["fs"] and "smoothstep(0.3500, 0.9500" in o["fs"]
    assert o["fs"].index("smoothstep") < o["fs"].index("#include <fog_fragment>")
    assert o["key"].startswith("terrain-fade:") and not o["offHook"]


@needs_browser
def test_world_terrain_stays_dark_behind_models(tmp_path):
    """A world terrain (plan.scene.procedural) under a strong overhead key, fog ending well past
    the hills, camera looking across them: the band above the models must stay near the bg."""
    meta = make_rover(tmp_path / "_assets")
    theme = json.loads(json.dumps(THEME))
    theme["palette"]["bg"] = "#07080a"
    theme["moods"]["steel"] = {"light": {"key": {"color": "#fff4e2", "intensity": 3.6, "dir": [2, 8, 4]},
                                         "ambient": {"color": "#ffffff", "intensity": 0.1}},
                               "env": {"kind": "room", "intensity": 0.5}, "fog": {"color": "#08090b", "near": 24, "far": 95},
                               "ground": {"kind": "plane", "color": "#0f1013"},
                               "sky": {"top": "#07080a", "bottom": "#08090b", "horizon": "#101218"}}
    plan = json.loads(json.dumps(PLAN))
    plan["scene"] = {"world": "outdoor", "scale_m": 30, "procedural": [{"kind": "terrain"}]}
    plan["sections"] = [{"id": "look", "kind": "chapter", "heading": "地形", "body": "", "assets": ["rover"], "mood": "steel",
                         "camera": {"keys": [{"p": 0, "pos": [12, 7.5, 3], "target": [-0.5, 2, -1], "fov": 34},
                                             {"p": 1, "pos": [12, 7.5, 3], "target": [-0.5, 2, -1], "fov": 34}]}}]
    page.build_page(tmp_path, plan, theme, {}, [meta])
    paths, rows = page.render_stills(tmp_path, [("look", 0.5)], tmp_path / "stills", w=800, h=450)
    assert rows[0]["errors"] == [], rows[0]
    from PIL import Image, ImageStat
    top = Image.open(paths[0]).convert("L").crop((400, 0, 800, 135))     # right half, top 30 %
    assert ImageStat.Stat(top).mean[0] < 60, ImageStat.Stat(top).mean[0]     # 85 before the fix, 48 after
