"""Part A (site assets, docs/SITE_CONTRACT.md 3): licence gate, Sketchfab import (network
mocked), local GLB import, optimisation to web.glb (real gltf-transform run on small
self-generated GLBs), real-size scaling, axis normalisation, parts, thumbnails."""
import io
import json
import math
import shutil
import struct
from pathlib import Path

import pytest

from app import pipeline
from app.site import assets as A

SITE_NODE = Path(pipeline.TOOLS) / "site-node" / "node_modules" / "@gltf-transform" / "functions"
needs_node = pytest.mark.skipif(not SITE_NODE.is_dir() or shutil.which(A.NODE) is None,
                                reason="infra/site/setup.sh not run")


# ---------------------------------------------------------------- GLB fixtures

def _box(sx, sy, sz):
    """Axis-aligned box centred on the origin: 8 positions, 12 triangles."""
    p = [(x * sx / 2, y * sy / 2, z * sz / 2) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
    q = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    idx = [i for a, b, c, d in q for i in (a, b, c, a, c, d)]
    uv = [((x + 1) / 2, (y + 1) / 2) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
    return p, idx, uv


def _sphere(r, seg):
    """UV sphere with about 2*seg*seg triangles."""
    p, uv, idx = [], [], []
    for i in range(seg + 1):
        th = math.pi * i / seg
        for j in range(seg + 1):
            ph = 2 * math.pi * j / seg
            p.append((r * math.sin(th) * math.cos(ph), r * math.cos(th), r * math.sin(th) * math.sin(ph)))
            uv.append((j / seg, i / seg))
    w = seg + 1
    for i in range(seg):
        for j in range(seg):
            a, b = i * w + j, i * w + j + 1
            c, d = a + w, b + w
            idx += [a, c, b, b, c, d]
    return p, idx, uv


def _png(size):
    """A gradient (gltf-transform prune() folds solid-colour textures into factors)."""
    from PIL import Image
    b = io.BytesIO()
    Image.linear_gradient("L").resize(size).convert("RGB").save(b, "PNG")
    return b.getvalue()


def make_glb(path: Path, meshes, texture: bytes | None = None, wrapper: str | None = None) -> Path:
    """meshes = [(node_name, material_name, (positions, indices, uvs), translation)]."""
    gltf = {"asset": {"version": "2.0"}, "scenes": [{"nodes": []}], "scene": 0, "nodes": [],
            "meshes": [], "materials": [], "accessors": [], "bufferViews": [], "buffers": []}
    blob = bytearray()

    def view(data: bytes, target=None):
        while len(blob) % 4:
            blob.append(0)
        v = {"buffer": 0, "byteOffset": len(blob), "byteLength": len(data)}
        if target:
            v["target"] = target
        blob.extend(data)
        gltf["bufferViews"].append(v)
        return len(gltf["bufferViews"]) - 1

    if texture:
        gltf["images"] = [{"bufferView": view(texture), "mimeType": "image/png"}]
        gltf["textures"] = [{"source": 0}]
    roots = []
    for name, mat, (pos, idx, uv), tr in meshes:
        flat = [c for v in pos for c in v]
        pv = view(struct.pack(f"<{len(flat)}f", *flat), 34962)
        mn = [min(v[i] for v in pos) for i in range(3)]
        mx = [max(v[i] for v in pos) for i in range(3)]
        gltf["accessors"].append({"bufferView": pv, "componentType": 5126, "count": len(pos),
                                  "type": "VEC3", "min": mn, "max": mx})
        pa = len(gltf["accessors"]) - 1
        fuv = [c for v in uv for c in v]
        uvv = view(struct.pack(f"<{len(fuv)}f", *fuv), 34962)
        gltf["accessors"].append({"bufferView": uvv, "componentType": 5126, "count": len(uv), "type": "VEC2"})
        ua = len(gltf["accessors"]) - 1
        iv = view(struct.pack(f"<{len(idx)}I", *idx), 34963)
        gltf["accessors"].append({"bufferView": iv, "componentType": 5125, "count": len(idx), "type": "SCALAR"})
        ia = len(gltf["accessors"]) - 1
        m = {"name": mat, "pbrMetallicRoughness": {"baseColorFactor": [1, 1, 1, 1]}}
        if texture:
            m["pbrMetallicRoughness"]["baseColorTexture"] = {"index": 0}
        gltf["materials"].append(m)
        gltf["meshes"].append({"name": name + "_mesh", "primitives": [
            {"attributes": {"POSITION": pa, "TEXCOORD_0": ua}, "indices": ia,
             "material": len(gltf["materials"]) - 1}]})
        gltf["nodes"].append({"name": name, "mesh": len(gltf["meshes"]) - 1, "translation": list(tr)})
        roots.append(len(gltf["nodes"]) - 1)
    if wrapper:
        gltf["nodes"].append({"name": wrapper, "children": roots})
        roots = [len(gltf["nodes"]) - 1]
    gltf["scenes"][0]["nodes"] = roots
    while len(blob) % 4:
        blob.append(0)
    gltf["buffers"] = [{"byteLength": len(blob)}]
    js = json.dumps(gltf).encode()
    js += b" " * (-len(js) % 4)
    out = struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(js) + 8 + len(blob))
    out += struct.pack("<II", len(js), 0x4E4F534A) + js + struct.pack("<II", len(blob), 0x004E4942) + bytes(blob)
    path.write_bytes(out)
    return path


def glb_json(path: Path) -> tuple[dict, bytes]:
    b = path.read_bytes()
    clen = struct.unpack("<I", b[12:16])[0]
    js = json.loads(b[20:20 + clen])
    rest = b[20 + clen:]
    bin_ = rest[8:8 + struct.unpack("<I", rest[:4])[0]] if rest else b""
    return js, bin_


def vehicle(path: Path, texture=None, wrapper=None) -> Path:
    """Toy vehicle in Y-up / +Z forward units of 1: hull 2 x 1 x 4, turret 1 x 0.5 x 1 on top,
    barrel forward (+Z). Overall: x [-1, 1], y [0, 1.5], z [-2, 3.5]."""
    return make_glb(path, [
        ("Hull", "steel", _box(2, 1, 4), (0, 0.5, 0)),
        ("Turret", "steel", _box(1, 0.5, 1), (0, 1.25, 0)),
        ("Object_7", "Barrel", _box(0.2, 0.2, 2.5), (0, 1.25, 2.25)),
    ], texture=texture, wrapper=wrapper)


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "DATA", tmp_path / "data")
    return tmp_path


@pytest.fixture
def no_turntable(monkeypatch):
    calls = []

    def fake(preview, bbox, d, log=None):
        calls.append((Path(preview).stat().st_size, bbox))
        (d / "thumb.jpg").write_bytes(b"jpg")
        return {"thumb.jpg": "thumb.jpg"}
    monkeypatch.setattr(A, "_turntable", fake)
    return calls


# ---------------------------------------------------------------- licence

@pytest.mark.parametrize("label,slug,expect", [
    ("CC Attribution", "by", (True, True)),
    ("CC Attribution-ShareAlike", "by-sa", (True, True)),
    ("CC0 Public Domain", "cc0", (True, True)),
    ("CC BY 4.0", "", (True, True)),
    ("Free Standard", "", (True, False)),
    ("Standard", "", (True, False)),
    ("CC Attribution-NonCommercial", "by-nc", (False, False)),
    ("CC Attribution-NoDerivs", "by-nd", (False, False)),
    ("CC Attribution-NonCommercial-ShareAlike", "by-nc-sa", (False, False)),
    ("Some custom licence", "", (False, False)),
])
def test_check_license(label, slug, expect):
    ok, dep, why = A.check_license({"license": {"label": label, "slug": slug}})
    assert (ok, dep) == expect and why


def test_check_license_own_material_and_missing():
    assert A.check_license({"source": "upload"})[:2] == (True, False)   # own material: confirm first
    assert A.check_license({"source": "upload", "owner_confirmed": True})[:2] == (True, True)
    assert A.check_license({"source": "sketchfab"})[:2] == (False, False)


def test_attribution_text():
    text, short, url = A._attribution("Thing", "maker", {"license": {
        "label": "CC Attribution", "slug": "by", "url": "http://creativecommons.org/licenses/by/4.0/"}})
    assert text == "Thing by maker, CC BY 4.0, modified (decimated, compressed)"
    assert short == "CC BY 4.0" and url == "https://creativecommons.org/licenses/by/4.0/"
    assert A._attribution("T", "", {"license": "CC0"})[1:] == (
        "CC0 1.0", "https://creativecommons.org/publicdomain/zero/1.0/")


# ---------------------------------------------------------------- small helpers

def test_parse_uid():
    uid = "0123456789abcdef0123456789abcdef"
    assert A.parse_uid(uid) == uid
    assert A.parse_uid(f"https://sketchfab.com/3d-models/some-name-{uid.upper()}") == uid
    with pytest.raises(A.AssetError):
        A.parse_uid("https://sketchfab.com/3d-models/nothing")


def test_read_token_order(data, monkeypatch, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.delenv("SKETCHFAB_TOKEN", raising=False)
    assert A.read_token() == ""
    (home / ".env").write_text("OTHER=1\nexport SKETCHFAB_TOKEN='from-dotenv'\n")
    assert A.read_token() == "from-dotenv"
    monkeypatch.setenv("SKETCHFAB_TOKEN", "from-env")
    assert A.read_token() == "from-env"
    from app.settings import store
    (store.root() / "sketchfab.json").write_text(json.dumps({"token": "from-settings"}))
    assert A.read_token() == "from-settings"


def test_real_size_and_axes_validation():
    assert A.check_real_size(None) is None
    assert A.check_real_size({"axis": "length", "value": "7.5"}) == {"axis": "length", "value": 7.5}
    for bad in ({"axis": "depth", "value": 1}, {"axis": "length", "value": 0}, {"axis": "height"}):
        with pytest.raises(A.AssetError):
            A.check_real_size(bad)
    assert A._check_axes("z", "-y") == ("z", "-y")
    assert A._check_axes("+y", "z") == ("y", "+z")
    with pytest.raises(A.AssetError):
        A._check_axes("y", "-y")
    with pytest.raises(A.AssetError):
        A._check_axes("up", "+z")


def test_load_asset_rejects_bad_ids(data):
    for bad in ("../x", "", "A B", "x" * 200):
        with pytest.raises(KeyError):
            A.load_asset(bad)
    with pytest.raises(KeyError):
        A.load_asset("missing-asset")
    assert A.list_assets() == []


# ---------------------------------------------------------------- Sketchfab (network mocked)

UID = "aabbccddeeff00112233445566778899"


def _mock_sketchfab(monkeypatch, src: Path, license_label="CC Attribution", slug="by", downloadable=True):
    calls = []

    def http_json(url, token=""):
        calls.append((url, bool(token)))
        if url.endswith(f"/models/{UID}"):
            return {"uid": UID, "name": "Toy Rover Mk2", "faceCount": 36, "isDownloadable": downloadable,
                    "viewerUrl": f"https://sketchfab.com/3d-models/toy-rover-{UID}",
                    "user": {"username": "someone", "profileUrl": "https://sketchfab.com/someone"},
                    "license": {"label": license_label, "slug": slug,
                                "url": "http://creativecommons.org/licenses/by/4.0/"}}
        if url.endswith(f"/models/{UID}/download"):
            assert token == "tok-123"
            return {"glb": {"url": "https://example.invalid/model.glb", "size": src.stat().st_size}}
        raise AssertionError(url)

    def download(url, dest):
        shutil.copyfile(src, dest)
        return dest.stat().st_size

    monkeypatch.setattr(A, "_http_json", http_json)
    monkeypatch.setattr(A, "_download", download)
    return calls


@needs_node
def test_import_sketchfab_records_licence_and_optimises(data, monkeypatch, no_turntable):
    src = vehicle(data / "src.glb", wrapper="Sketchfab_model")
    calls = _mock_sketchfab(monkeypatch, src)
    logs = []
    rec = A.import_sketchfab(f"https://sketchfab.com/3d-models/toy-{UID}", "tok-123",
                             {"axis": "length", "value": 11.0}, log=logs.append)
    assert rec["id"] == "toy-rover-mk2-someone"
    assert rec["source"] == "sketchfab" and rec["uid"] == UID and rec["author"] == "someone"
    assert rec["deploy_ok"] is True and rec["license"] == "CC Attribution"
    assert rec["attribution"] == "Toy Rover Mk2 by someone, CC BY 4.0, modified (decimated, compressed)"
    assert rec["license_url"] == "https://creativecommons.org/licenses/by/4.0/"
    d = A.root() / rec["id"]
    assert (d / "raw.glb").is_file() and (d / "web.glb").is_file() and (d / "thumb.jpg").is_file()
    assert rec["raw"]["triangles"] == 36 and rec["web"]["triangles"] == 36
    assert rec["web"]["meshopt"] is True and rec["web"]["draco"] is False
    (mn, mx) = rec["bbox_m"]
    assert mx[2] - mn[2] == pytest.approx(11.0, rel=1e-3)
    assert mn[1] == pytest.approx(0, abs=1e-4)
    assert A.load_asset(rec["id"])["web"]["bytes"] == (d / "web.glb").stat().st_size
    # the token only goes to the download endpoint and is never logged or stored
    assert [c[1] for c in calls] == [False, True]
    assert not any("tok-123" in m for m in logs)
    assert "tok-123" not in (d / "asset.json").read_text()
    # importing the same model again reuses the id
    again = A.import_sketchfab(UID, "tok-123", log=None)
    assert again["id"] == rec["id"] and len(A.list_assets()) == 1


@needs_node
def test_import_sketchfab_standard_is_local_only(data, monkeypatch, no_turntable):
    _mock_sketchfab(monkeypatch, vehicle(data / "src.glb"), "Free Standard", "")
    rec = A.import_sketchfab(UID, "tok-123")
    assert rec["deploy_ok"] is False and "部署" in rec["license_note"]


def test_import_sketchfab_refusals(data, monkeypatch):
    src = vehicle(data / "src.glb")
    _mock_sketchfab(monkeypatch, src, "CC Attribution-NonCommercial", "by-nc")
    with pytest.raises(A.AssetError, match="拒绝"):
        A.import_sketchfab(UID, "tok-123")
    _mock_sketchfab(monkeypatch, src, downloadable=False)
    with pytest.raises(A.AssetError, match="下载"):
        A.import_sketchfab(UID, "tok-123")
    _mock_sketchfab(monkeypatch, src)
    monkeypatch.setattr(A, "read_token", lambda: "")
    with pytest.raises(A.AssetError, match="token"):
        A.import_sketchfab(UID, "")
    assert not (A.root()).exists() or A.list_assets() == []


def test_import_sketchfab_rejects_non_glb_download(data, monkeypatch):
    bad = data / "bad.glb"
    bad.write_bytes(b"not a glb at all, just bytes")
    _mock_sketchfab(monkeypatch, bad)
    with pytest.raises(A.AssetError):
        A.import_sketchfab(UID, "tok-123")
    assert A.list_assets() == []


# ---------------------------------------------------------------- local GLB + optimise

@needs_node
def test_import_glb_scales_grounds_and_extracts_parts(data, no_turntable):
    src = vehicle(data / "toy.glb")
    rec = A.import_glb(src, {"name": "Toy", "source": "upload", "real_size_m": {"axis": "width", "value": 3.0}})
    assert rec["source"] == "upload" and rec["deploy_ok"] is False and rec["owner_confirmed"] is False
    assert A.confirm_owner(rec["id"])["deploy_ok"] is True
    assert A.load_asset(rec["id"])["owner_confirmed"] is True
    assert rec["thumb"] == "thumb.jpg" and rec["thumb_kind"] == "textured"
    mn, mx = rec["bbox_m"]
    assert mx[0] - mn[0] == pytest.approx(3.0, rel=1e-3)          # width 2 -> 3 m: scale 1.5
    assert mx[1] - mn[1] == pytest.approx(1.5 * 1.5, rel=1e-3)
    assert mn[1] == pytest.approx(0, abs=1e-4)                    # ground at y = 0
    assert (mn[0] + mx[0]) / 2 == pytest.approx(0, abs=1e-4)      # centred in XZ
    assert (mn[2] + mx[2]) / 2 == pytest.approx(0, abs=1e-4)
    assert rec["scale"] == pytest.approx(1.5, rel=1e-4)
    parts = {p["node"]: p for p in rec["parts"]}
    assert set(parts) == {"Hull", "Turret", "Object_7"}
    assert parts["Object_7"]["name"] == "Barrel"                  # generic node -> material name
    assert parts["Hull"]["name"] == "Hull"
    # the barrel points forward: its centre is in front (+Z) of the hull's
    assert parts["Object_7"]["center_m"][2] > parts["Hull"]["center_m"][2] + 1
    assert parts["Turret"]["center_m"][1] > parts["Hull"]["center_m"][1]
    for p in rec["parts"]:
        (a, b) = p["bbox_m"]
        assert all(a[i] <= p["center_m"][i] <= b[i] for i in range(3))
    # web.glb really is meshopt compressed and keeps the part node names
    js, _ = glb_json(A.root() / rec["id"] / "web.glb")
    assert "EXT_meshopt_compression" in js["extensionsUsed"]
    assert {"Hull", "Turret", "Object_7", "asset_root"} <= {n.get("name") for n in js["nodes"]}
    assert "size_note" not in rec


@needs_node
def test_no_real_size_keeps_units_and_notes_it(data, no_turntable):
    rec = A.import_glb(vehicle(data / "toy.glb"), {"name": "Toy"})
    mn, mx = rec["bbox_m"]
    assert mx[2] - mn[2] == pytest.approx(5.5, rel=1e-3) and rec["scale"] == 1
    assert "原尺寸" in rec["size_note"]
    # a researched size later rebuilds web.glb at that size
    rec2 = A.set_real_size(rec["id"], {"axis": "length", "value": 11.0})
    mn, mx = rec2["bbox_m"]
    assert mx[2] - mn[2] == pytest.approx(11.0, rel=1e-3) and "size_note" not in rec2


@needs_node
def test_z_up_source_is_normalised(data, no_turntable):
    # the same toy authored Z-up with the barrel along -Y: rotate (x, y, z) -> (x, -z, y)
    def rot(geom):
        p, i, uv = geom
        return [(x, -z, y) for x, y, z in p], i, uv
    src = make_glb(data / "zup.glb", [
        ("Hull", "steel", rot(_box(2, 1, 4)), (0, 0, 0.5)),
        ("Turret", "steel", rot(_box(1, 0.5, 1)), (0, 0, 1.25)),
        ("Barrel", "steel", rot(_box(0.2, 0.2, 2.5)), (0, -2.25, 1.25)),
    ])
    rec = A.import_glb(src, {"name": "Zup", "up": "z", "forward": "-y"})
    mn, mx = rec["bbox_m"]
    assert [round(mx[i] - mn[i], 3) for i in range(3)] == [2.0, 1.5, 5.5]
    parts = {p["node"]: p for p in rec["parts"]}
    assert parts["Barrel"]["center_m"][2] > 1                      # forward is +Z again
    assert parts["Turret"]["center_m"][1] > parts["Hull"]["center_m"][1]
    assert rec["source_up"] == "z" and rec["source_forward"] == "-y"
    assert rec["up"] == "y" and rec["forward"] == "+z"


@needs_node
def test_budget_simplifies_and_textures_become_webp(data, no_turntable):
    from PIL import Image
    src = make_glb(data / "dense.glb", [("Ball", "skin", _sphere(1.0, 100), (0, 1, 0)),
                                        ("Stand", "metal", _box(0.5, 0.5, 0.5), (0, 0.25, 0))],
                   texture=_png((3000, 1500)))
    rec = A.import_glb(src, {"name": "Dense", "budget_tris": 3000})
    assert rec["raw"]["triangles"] == 2 * 100 * 100 + 12
    assert 0 < rec["web"]["triangles"] <= 3000
    assert rec["web"]["textures"] == "webp"
    js, bin_ = glb_json(A.root() / rec["id"] / "web.glb")
    assert "EXT_texture_webp" in js["extensionsUsed"]
    img = js["images"][0]
    assert img["mimeType"] == "image/webp"
    bv = js["bufferViews"][img["bufferView"]]
    data_ = bin_[bv.get("byteOffset", 0): bv.get("byteOffset", 0) + bv["byteLength"]]
    with Image.open(io.BytesIO(data_)) as im:
        assert im.format == "WEBP" and max(im.size) <= 2048 and im.size == (2048, 1024)
    assert rec["web"]["bytes"] < rec["raw"]["bytes"]
    # re-optimising with a new budget updates the record
    rec2 = A.optimize(rec["id"], 1000)
    assert rec2["web"]["triangles"] <= 1000 and rec2["budget_tris"] == 1000


_PRIMS_JS = r"""
const { createRequire } = require("node:module");
const req = createRequire(process.argv[1] + "/package.json");
const core = req("@gltf-transform/core"), ext = req("@gltf-transform/extensions"), mo = req("meshoptimizer");
(async () => {
  await mo.MeshoptDecoder.ready;
  const io = new core.NodeIO().registerExtensions(ext.ALL_EXTENSIONS)
    .registerDependencies({ "meshopt.decoder": mo.MeshoptDecoder });
  const doc = await io.read(process.argv[2]);
  const out = {};
  for (const n of doc.getRoot().listNodes()) {
    const m = n.getMesh(); if (!m) continue;
    for (const p of m.listPrimitives()) {
      const idx = p.getIndices(), uv = p.getAttribute("TEXCOORD_0");
      let wrap = 0; const a = [0, 0], b = [0, 0];
      for (let i = 0; uv && i < idx.getCount(); i += 3) {
        const us = [0, 1, 2].map((k) => { uv.getElement(idx.getScalar(i + k), a); return a[0]; });
        if (Math.max(...us) - Math.min(...us) > 0.5) wrap++;
      }
      out[n.getName()] = { tris: idx.getCount() / 3, uv_wrapping_tris: wrap };
    }
  }
  console.log(JSON.stringify(out));
})();
"""


def _prims(glb: Path) -> dict:
    """{node: {tris, uv_wrapping_tris}} of a (meshopt-compressed) GLB."""
    import subprocess
    r = subprocess.run([A.NODE, "-e", _PRIMS_JS, str(SITE_NODE), str(glb)], capture_output=True, text=True,
                       timeout=120)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


@needs_node
def test_budget_keeps_small_separate_parts_and_uv_seams(data, no_turntable):
    """A dense primitive must not eat the budget of small separate pieces, and the UV seam of
    the sphere (u = 0 | 1) must not be collapsed into triangles stretched across the texture."""
    src = make_glb(data / "mixed.glb", [
        ("Ball", "skin", _sphere(1.0, 100), (0, 1, 0)),             # 20000 triangles
        ("Mantlet", "steel", _box(0.3, 0.3, 0.2), (0, 1, 1.2)),     # 12
        ("Hook", "steel", _box(0.05, 0.05, 0.3), (0.5, 0.2, 1.0)),  # 12, thin
        ("Rim", "rubber", _sphere(0.2, 10), (1.2, 0.2, 0)),         # 200
    ], texture=_png((256, 256)))
    rec = A.import_glb(src, {"name": "Mixed", "budget_tris": 3000})
    assert 0 < rec["web"]["triangles"] <= 3000
    prims = _prims(A.root() / rec["id"] / "web.glb")
    assert prims["Mantlet"]["tris"] == 12 and prims["Hook"]["tris"] == 12
    assert prims["Rim"]["tris"] >= 24                       # min share: max(24, 0.4 % of the budget)
    assert prims["Ball"]["tris"] >= 2500                    # the rest of the budget goes to it
    assert prims["Ball"]["uv_wrapping_tris"] == 0
    assert sum(p["tris"] for p in prims.values()) == rec["web"]["triangles"]


@needs_node
def test_budget_is_never_exceeded_with_many_small_parts(data, no_turntable):
    """More primitives than the minimum shares fit in: the shares shrink, the budget holds."""
    parts = [(f"Bolt{i}", "steel", _box(0.1, 0.1, 0.1), (i * 0.2, 0.05, 0)) for i in range(40)]
    parts.append(("Body", "steel", _sphere(1.0, 40), (0, 1, 0)))  # 3200
    src = make_glb(data / "bolts.glb", parts, texture=_png((64, 64)))
    rec = A.import_glb(src, {"name": "Bolts", "budget_tris": 400})
    assert 0 < rec["web"]["triangles"] <= 400


def test_import_glb_validation(data):
    good = vehicle(data / "toy.glb")
    with pytest.raises(A.AssetError):
        A.import_glb(data / "missing.glb", {"name": "x"})
    bad = data / "bad.glb"
    bad.write_bytes(b"glTF\x02\x00\x00\x00\xff\xff\xff\xff" + b"\x00" * 12)
    with pytest.raises(A.AssetError):
        A.import_glb(bad, {"name": "x"})
    with pytest.raises(A.AssetError, match="source"):
        A.import_glb(good, {"name": "x", "source": "sketchfab"})
    with pytest.raises(A.AssetError, match="拒绝"):
        A.import_glb(good, {"name": "x", "license": "CC BY-NC 4.0"})
    with pytest.raises(A.AssetError):
        A.import_glb(good, {"name": "x", "real_size_m": {"axis": "depth", "value": 2}})


@needs_node
def test_import_library_reads_the_asset_library(data, monkeypatch, no_turntable):
    from app.assets import store as library
    src = vehicle(data / "lib.glb")
    monkeypatch.setattr(library, "get", lambda i: {"id": i, "kind": "model", "name": "Library Toy"} if i == "asset_1" else {})
    monkeypatch.setattr(library, "asset_path", lambda i: src)
    rec = A.import_library("asset_1", {"budget_tris": A.PROP_TRIS})
    assert rec["source"] == "library" and rec["uid"] == "asset_1" and rec["budget_tris"] == A.PROP_TRIS
    assert rec["id"] == "library-toy"
    with pytest.raises(A.AssetError):
        A.import_library("asset_2")


def test_missing_node_packages_is_a_clear_error(data, monkeypatch, tmp_path):
    monkeypatch.setenv("EVP_SITE_NODE", str(tmp_path / "nowhere"))
    with pytest.raises(A.AssetError, match="setup.sh"):
        A.inspect_glb(vehicle(data / "toy.glb"))


@needs_node
def test_inspect_glb(data):
    r = A.inspect_glb(vehicle(data / "toy.glb"))
    assert r["triangles"] == 36 and set(r["node_names"]) == {"Hull", "Turret", "Object_7"}
    assert r["bbox"] == [[-1, 0, -2], [1, 1.5, 3.5]]


# ---------------------------------------------------------------- real turntable (3D previs)

@needs_node
def test_real_turntable_thumbnail(data):
    """Calls app.previs.assets_build.turntable for real (Remotion + SwiftShader, about 30 s)."""
    if not (Path(pipeline.TOOLS) / "remotion-base" / "node_modules" / ".bin" / "remotion").exists():
        pytest.skip("no Remotion base")
    rec = A.import_glb(vehicle(data / "toy.glb"), {"name": "Toy TT", "real_size_m": {"axis": "length", "value": 5.5}})
    rec = A.optimize(rec["id"], turntable=True)   # the clay turntable is optional now
    d = A.root() / rec["id"]
    assert rec["thumb"] == "thumb.jpg" and rec["turntable"] == "turntable.mp4"
    from PIL import Image, ImageStat
    with Image.open(d / "thumb.jpg") as im:
        assert im.size[0] >= 640
        assert max(ImageStat.Stat(im.convert("L")).stddev) > 5    # not a blank frame
    assert (d / "turntable.mp4").stat().st_size > 10_000


# ---------------------------------------------------------------- integration: labels, sizes

def test_label_parts_renders_textured_views_and_merges_vision_parts(data):
    """Real runtime renders (SwiftShader) of web.glb from 6 angles; the vision call is mocked.
    Vision parts come first, node parts stay; a later real-size rebuild rescales them."""
    rec = A.import_glb(vehicle(data / "toy.glb"), {"name": "Toy L", "source": "upload"})
    seen = {}

    def fake_ask_images(system, user, images, max_tokens=0):
        seen["n"], seen["user"] = len(images), user
        return json.dumps({"object": "toy vehicle", "parts": [
            {"name": "Front Barrel", "label": "炮管", "x": [0.45, 0.55], "y": [0.7, 0.9], "z": [0.7, 1.0]},
            {"name": "hull", "label": "车体", "x": [0, 1], "y": [0, 0.6], "z": [0, 0.75]},
            {"name": "bad", "x": [0.5, 0.5], "y": [0, 1], "z": [0, 1]}]})
    out = A.label_parts(rec["id"], ask_images=fake_ask_images)
    assert seen["n"] == 6 and "screen right" in seen["user"] and "front view" in seen["user"]
    names = [p["name"] for p in out["parts"]]
    assert names[:2] == ["front-barrel", "hull"] and "bad" not in names
    assert all(p["source"] == "node" for p in out["parts"][2:]) and len(out["parts"]) > 2
    lo, hi = out["bbox_m"]
    barrel = out["parts"][0]
    assert barrel["center_m"][2] == pytest.approx(lo[2] + (hi[2] - lo[2]) * 0.85, abs=1e-3)
    assert out["thumb_kind"] == "textured"
    from PIL import Image, ImageStat
    with Image.open(A.root() / rec["id"] / "thumb.jpg") as im:
        assert max(ImageStat.Stat(im.convert("L")).stddev) > 5
    # cached: no second call
    assert A.label_parts(rec["id"], ask_images=lambda *a, **k: 1 / 0)["parts"][0]["name"] == "front-barrel"
    # rebuilding at twice the size scales the vision parts with it
    z_before = barrel["center_m"][2]
    length = hi[2] - lo[2]
    big = A.set_real_size(rec["id"], {"axis": "length", "value": round(length * 2, 3)})
    assert big["parts"][0]["name"] == "front-barrel"
    assert big["parts"][0]["center_m"][2] == pytest.approx(z_before * 2, rel=1e-2)


def test_sizes_from_facts_checks_the_quote(data):
    rec = A.import_glb(vehicle(data / "toy.glb"), {"name": "Toy S", "source": "upload"})
    facts = {"facts": [{"id": "f1", "claim": "Toy S 车长 11.0 米"}, {"id": "f2", "claim": "别的东西"}]}

    def ask(system, user, max_tokens=0):
        assert "Toy S" in user and "f1: Toy S 车长 11.0 米" in user
        return json.dumps({"sizes": [
            {"asset": rec["id"], "axis": "length", "value": 11.0, "fact": "f1", "quote": "11.0"},
            {"asset": rec["id"], "axis": "height", "value": 3.0, "fact": "f2", "quote": "3.0"},   # not in f2
            {"asset": "nope", "axis": "length", "value": 2, "fact": "f1", "quote": "11.0"}]})
    sizes = A.sizes_from_facts([rec], facts, ask=ask)
    assert sizes == [{"asset": rec["id"], "axis": "length", "value": 11.0, "fact": "f1"}]
    res = A.apply_sizes(sizes)
    assert res[0]["applied"] is True
    after = A.load_asset(rec["id"])
    assert after["real_size_m"] == {"axis": "length", "value": 11.0} and after["real_size_fact"] == "f1"
    assert after["bbox_m"][1][2] - after["bbox_m"][0][2] == pytest.approx(11.0, rel=1e-3)
    assert A.apply_sizes(sizes)[0]["applied"] is False      # already that size
    assert A.sizes_from_facts([rec], {"facts": []}, ask=ask) == []


def test_owner_confirmation_only_for_unlicensed_material(data):
    rec = A.import_glb(vehicle(data / "toy.glb"), {"name": "Toy CC", "source": "upload",
                                                  "license": "CC Attribution", "author": "x"})
    assert rec["deploy_ok"] is True and not A.needs_owner(rec)
    with pytest.raises(A.AssetError):
        A.confirm_owner(rec["id"])
    own = A.import_glb(vehicle(data / "toy2.glb"), {"name": "Mine", "source": "mesh", "owner_confirmed": True})
    assert own["deploy_ok"] is True and own["owner_confirmed"] is True
    assert A.confirm_owner(own["id"], False)["deploy_ok"] is False


# ---------------------------------------------------------------- movable parts

MODEL = [[-2.0, 0.0, -3.0], [2.0, 2.0, 3.0]]


@pytest.mark.parametrize("name,box,kind", [
    ("main-rotor", [[-2, 1.8, -2.5], [2, 2.0, 2.5]], "spin"),
    ("wheel-axle-2", [[-1.2, 0, 0], [1.2, 0.8, 0.8]], "spin"),
    ("turret", [[-0.8, 1.2, -1], [0.8, 1.7, 0.6]], "yaw"),
    ("main-gun", [[-0.1, 1.3, 0.5], [0.1, 1.5, 3.0]], "pitch"),
    ("gun-shield", [[-0.6, 1.3, 0.5], [0.6, 1.7, 1.0]], None),          # a gun word, not long and thin
    ("left-track", [[-2, 0, -2.5], [-1.4, 0.7, 2.5]], None),            # tracks do not spin
    ("smoke-launchers", [[-1, 1.4, 0], [1, 1.6, 0.3]], None),
    ("hull", [[-2, 0.2, -3], [2, 1.2, 3]], None),
    ("thing", [[-1.8, 1.85, -2], [1.8, 1.98, 2]], "spin"),              # unnamed flat disc on top
])
def test_classify_part_is_generic(name, box, kind):
    assert A.classify_part({"name": name, "bbox_m": box}, MODEL) == kind


def test_movable_specs_parent_and_nested_attachments():
    vis = [{"name": n, "bbox_m": b, "source": "vision"} for n, b in [
        ("hull", [[-2, 0.2, -3], [2, 1.2, 3]]),
        ("turret", [[-0.8, 1.2, -1], [0.8, 1.7, 0.6]]),
        ("turret-cupola", [[-0.5, 1.5, -0.8], [-0.1, 1.7, -0.4]]),      # inside the turret: rides on it
        ("main-gun", [[-0.1, 1.3, 0.55], [0.1, 1.5, 3.0]]),
        ("wheel-1", [[-1.2, 0, 0], [1.2, 0.8, 0.8]]),
    ]]
    specs = {s["name"]: s for s in A.movable_specs({"bbox_m": MODEL, "parts": vis})}
    assert set(specs) == {"turret", "main-gun", "wheel-1"}
    assert specs["main-gun"]["parent"] == "turret" and specs["turret"]["parent"] is None
    # children are selected first, so the gun's triangles do not land in the turret
    order = [s["name"] for s in A._order(list(specs.values()))]
    assert order.index("main-gun") < order.index("turret")
    # a wheel box over both sides only takes the outer bands, about the x axle
    r = A._region(specs["wheel-1"], MODEL)
    assert r["mirror_x"] and r["cyl"]["axis"] == 0 and r["min"][0] > 0.5


def _toy_with_vision(data, extra=()):
    rec = A.import_glb(vehicle(data / "toy.glb"), {"name": "Toy", "source": "upload"})
    by = {p["node"]: p for p in rec["parts"]}
    for p in by.values():  # vision boxes are a little loose around the real part
        a, b = p["bbox_m"]
        e = [b[i] - a[i] for i in range(3)]
        p["bbox_m"] = [[a[i] - 0.06 * e[i] for i in range(3)], [b[i] + 0.06 * e[i] for i in range(3)]]
    vis = [{"name": "hull", "label": "hull", "bbox_m": by["Hull"]["bbox_m"], "source": "vision",
            "center_m": by["Hull"]["center_m"]},
           {"name": "turret", "label": "turret", "bbox_m": by["Turret"]["bbox_m"], "source": "vision",
            "center_m": by["Turret"]["center_m"]},
           {"name": "main-gun", "label": "gun", "bbox_m": by["Object_7"]["bbox_m"], "source": "vision",
            "center_m": by["Object_7"]["center_m"]}, *extra]
    rec["parts"] = vis + rec["parts"]
    A._write(A._dir(rec["id"]), rec)
    return rec, by


def _node(js, name):
    return next(n for n in js["nodes"] if n.get("name") == name)


@needs_node
def test_split_movable_turret_and_gun(data, no_turntable):
    rec, by = _toy_with_vision(data)
    rec = A.split_movable(rec["id"])
    d = A.root() / rec["id"]
    assert (d / "web.unsplit.glb").is_file() and rec["web"]["unsplit"] == "web.unsplit.glb"
    mv = {m["name"]: m for m in rec["movable"]}
    assert set(mv) == {"turret", "main-gun"} and rec["movable_rough"] == []
    t, g = mv["turret"], mv["main-gun"]
    assert t["node"] == "mv_turret" and t["kind"] == "yaw" and t["axis"] == [0, 1, 0]
    tb = by["Turret"]["bbox_m"]
    # toy turret y [1, 1.5], z [-1.25, -0.25]; barrel z [0.25, 2.75] (model centred at z 0.75)
    assert t["pivot_m"][1] == pytest.approx(1.0, abs=1e-3)            # base of the turret
    assert t["pivot_m"][2] == pytest.approx(-0.75, abs=1e-3)
    assert tb[0][1] < t["pivot_m"][1]
    assert g["parent"] == "turret" and g["kind"] == "pitch" and g["axis"] == [1, 0, 0]
    gb = by["Object_7"]["bbox_m"]
    assert g["pivot_m"][2] == pytest.approx(0.25, abs=1e-3)           # rear end, next to the turret
    assert g["pivot_m"][1] == pytest.approx(1.25, abs=1e-3) and gb[0][2] < 0.25
    # the turret's floor stays with the hull it sits on (the region starts above the body top)
    assert t["triangles"] >= 10 and g["triangles"] == 12 and t["quality"] == g["quality"] == "ok"
    js, _ = glb_json(d / "web.glb")
    tn, gn = _node(js, "mv_turret"), _node(js, "mv_main-gun")
    names = [n.get("name") for n in js["nodes"]]
    assert names.index("mv_main-gun") in tn["children"]               # the gun rides on the turret
    assert tn["translation"] == pytest.approx(t["pivot_m"], abs=1e-3)  # origin = pivot
    assert gn["translation"] == pytest.approx([g["pivot_m"][i] - t["pivot_m"][i] for i in range(3)], abs=1e-3)
    info = A.inspect_glb(d / "web.glb")
    assert info["triangles"] == 36                                    # nothing lost
    ub = A.inspect_glb(d / "web.unsplit.glb")["bbox"]
    for i in (0, 1):                                                  # the model did not move
        assert info["bbox"][i] == pytest.approx(ub[i], abs=1e-3)
    # running again starts from web.unsplit.glb (no double split)
    rec2 = A.split_movable(rec["id"])
    assert [m["name"] for m in rec2["movable"]] == [m["name"] for m in rec["movable"]]
    assert A.inspect_glb(d / "web.glb")["triangles"] == 36


@needs_node
def test_split_movable_rough_and_rejected_parts_are_not_listed(data, no_turntable):
    rec, by = _toy_with_vision(data)
    hb = by["Hull"]["bbox_m"]
    # a "turret" box that cuts through the middle of the hull: its triangles cross the box
    cut = [[hb[0][0] - 0.1, hb[0][1] - 0.1, -0.5], [hb[1][0] + 0.1, hb[1][1] + 0.1, 0.5]]
    rec = A.split_movable(rec["id"], specs=[{"name": "slab", "kind": "yaw", "bbox_m": cut},
                                            {"name": "main-gun", "kind": "pitch"}], reject=["main-gun"])
    assert rec["movable"] == []
    rough = {r["name"]: r for r in rec["movable_rough"]}
    assert rough["slab"]["quality"] == "rough" and rough["main-gun"]["reason"] == "visual"
    js, _ = glb_json(A.root() / rec["id"] / "web.glb")
    assert not any(str(n.get("name", "")).startswith("mv_") for n in js["nodes"])


@needs_node
def test_optimize_resplits_movable_parts(data, no_turntable):
    rec, _ = _toy_with_vision(data)
    A.split_movable(rec["id"], specs=[{"name": "turret", "kind": "yaw"}])
    rec = A.set_real_size(rec["id"], {"axis": "width", "value": 4.0})   # rebuild at scale 2
    assert [m["name"] for m in rec["movable"]] == ["turret"]
    js, _ = glb_json(A.root() / rec["id"] / "web.glb")
    tb = next(p for p in rec["parts"] if p["name"] == "turret")["bbox_m"]
    assert tb[0][1] == pytest.approx(0.97 * 2, abs=0.01)                # the vision box was rescaled
    assert _node(js, "mv_turret")["translation"][1] == pytest.approx(2.0, abs=1e-3)  # base y 1 -> 2
    assert rec["movable"][0]["triangles"] >= 10


def test_split_movable_spec_validation(data):
    d = A.root() / "x"
    d.mkdir(parents=True)
    A._write(d, {"id": "x", "web": {"file": "web.glb"}, "bbox_m": MODEL, "parts": []})
    with pytest.raises(A.AssetError):
        A.split_movable("x", specs=[{"name": "a", "kind": "wobble", "bbox_m": MODEL}])
    with pytest.raises(A.AssetError):
        A.split_movable("x", specs=[{"name": "nope", "kind": "yaw"}])
