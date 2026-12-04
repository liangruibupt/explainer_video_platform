"""/api/sites and the /sites/<id>/ preview (docs/SITE_CONTRACT.md §9). The pipeline thread,
part A's asset functions, deploy and record are faked; the router runs in a throwaway app."""
import json
import sys
import types

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.site as site_pkg
from app.site import api
from app.site import pipeline as P


class FakeAssets:
    def __init__(self, root):
        self.ROOT = root
        self.metas = {}
        self.calls = []

    def load_asset(self, aid):
        if aid not in self.metas:
            raise KeyError(aid)
        return dict(self.metas[aid])

    def check_license(self, meta):
        lab = meta.get("license") or ""
        if "NonCommercial" in lab or "NoDerivs" in lab:
            return False, False, "不允许改作或商用"
        if lab in ("CC Attribution", "CC0", "CC Attribution-ShareAlike"):
            return True, True, ""
        return True, False, "只能本地预览"

    def import_sketchfab(self, uid, token, real_size_m=None, log=None):
        self.calls.append(("sketchfab", uid, token, real_size_m))
        if uid.startswith("0"):
            raise ValueError("许可证 CC Attribution-NonCommercial 不允许导入")
        m = {"id": "model-x", "name": "X", "source": "sketchfab", "license": "CC Attribution",
             "deploy_ok": True, "thumb": "thumb.jpg", "parts": [{"name": "a"}]}
        self.metas[m["id"]] = m
        return m

    def confirm_owner(self, aid, confirmed=True):
        m = self.metas[aid]
        if m.get("license"):
            raise ValueError("这个模型有许可证，不需要确认版权")
        m.update(owner_confirmed=confirmed, deploy_ok=confirmed)
        return dict(m)

    def import_glb(self, path, meta, log=None):
        assert path.read_bytes()[:4] == b"glTF"
        self.calls.append(("glb", meta))
        m = {"id": "up-1", **meta, "deploy_ok": True}
        self.metas["up-1"] = m
        return m


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setattr(P, "ROOT", tmp_path / "sites")
    fa = FakeAssets(tmp_path / "sites" / "_assets")
    mod = types.ModuleType("app.site.assets")
    for k in ("ROOT", "load_asset", "check_license", "import_sketchfab", "import_glb", "confirm_owner"):
        setattr(mod, k, getattr(fa, k))
    mod.list_assets = lambda: [dict(m) for m in fa.metas.values()]
    monkeypatch.setitem(sys.modules, "app.site.assets", mod)
    monkeypatch.setattr(site_pkg, "assets", mod, raising=False)
    started = []
    monkeypatch.setattr(P, "run", lambda sid: started.append(sid))
    pdir = tmp_path / "presets"
    pdir.mkdir()
    (pdir / "dark-showroom.json").write_text(json.dumps(
        {"name": "暗场展厅", "summary": "s", "best_for": ["showcase"], "palette": {"bg": "#000"}}))
    monkeypatch.setattr(P, "PRESETS", pdir)
    monkeypatch.delenv("SKETCHFAB_TOKEN", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    app = FastAPI()
    app.include_router(api.router)

    @app.get("/{path:path}")
    def spa(path: str):
        return {"spa": path}
    c = TestClient(app)
    c.fa, c.started, c.tmp = fa, started, tmp_path
    return c


def done_site(c, **kw):
    r = c.post("/api/sites", json={"topic": "一个主题", **kw})
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    job = P.read_job(sid)
    job["status"] = "done"
    P.save(job)
    dist = P.site_dir(sid) / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>site</html>")
    (dist / "site.js").write_text("export{}")
    (dist / "credits.html").write_text("credits")
    (dist / "assets" / "m.glb").write_bytes(b"glTF")
    return sid


def test_create_list_get(env):
    env.fa.metas["a1"] = {"id": "a1", "name": "A", "deploy_ok": True, "license": "CC0"}
    env.fa.metas["a2"] = {"id": "a2", "name": "B", "deploy_ok": False, "license": "Free Standard"}
    r = env.post("/api/sites", json={"topic": "主题", "brief": "b", "site_type": "showcase",
                                     "style_preset": "dark-showroom", "sections": 5,
                                     "assets": [{"id": "a1"}, {"id": "a2"}], "sample_review": True})
    assert r.status_code == 201, r.text
    j = r.json()
    assert env.started == [j["id"]]
    assert j["assets"] == [{"id": "a1", "role": "hero"}, {"id": "a2", "role": "support"}]
    assert j["local_only"] is True  # a2 cannot be deployed
    assert [s["key"] for s in j["steps"]][:5] == ["research", "plan", "assets", "design", "sample_review"]
    lst = env.get("/api/sites").json()
    assert [s["id"] for s in lst] == [j["id"]] and lst[0]["preview_url"] is None
    g = env.get(f"/api/sites/{j['id']}").json()
    assert g["topic"] == "主题" and [x["id"] for x in g["credits"]] == ["a1", "a2"]
    assert g["credits"][1]["deploy_ok"] is False and g["preview_url"] is None


@pytest.mark.parametrize("body,code", [
    ({"topic": "x"}, 422),
    ({"topic": "主题", "site_type": "movie"}, 422),
    ({"topic": "主题", "style_preset": "nope"}, 422),
    ({"topic": "主题", "sections": 3}, 422),
    ({"topic": "主题", "sections": 11}, 422),
    ({"topic": "主题", "assets": [{"id": "missing"}]}, 422),
    ({"topic": "主题", "assets": [{"id": "../x"}]}, 422),
])
def test_create_validation(env, body, code):
    assert env.post("/api/sites", json=body).status_code == code
    assert env.started == []


def test_create_duplicate_assets(env):
    env.fa.metas["a1"] = {"id": "a1", "deploy_ok": True}
    r = env.post("/api/sites", json={"topic": "主题", "assets": [{"id": "a1"}, {"id": "a1"}]})
    assert r.status_code == 422


def test_get_delete_bad_ids(env):
    for bad in ("nope", "20260101-000000-zzzzzz"):
        assert env.get(f"/api/sites/{bad}").status_code == 404
    r = env.get("/api/sites/..%2F..%2Fetc")  # never reaches a site handler
    assert r.status_code == 404 or "spa" in r.json()
    assert env.delete("/api/sites/20260101-000000-abcdef").status_code == 404


def test_delete_refuses_running(env):
    sid = env.post("/api/sites", json={"topic": "主题"}).json()["id"]
    assert env.delete(f"/api/sites/{sid}").status_code == 409
    job = P.read_job(sid)
    job["status"] = "failed"
    P.save(job)
    assert env.delete(f"/api/sites/{sid}").json() == {"deleted": sid}
    assert not P.site_dir(sid).exists()


def test_sample_review(env):
    sid = env.post("/api/sites", json={"topic": "主题", "sample_review": True}).json()["id"]
    assert env.post(f"/api/sites/{sid}/sample-review", json={"action": "approve"}).status_code == 409
    job = P.read_job(sid)
    job["status"] = "waiting_review"
    P.save(job)
    assert env.post(f"/api/sites/{sid}/sample-review", json={"action": "bad"}).status_code == 422
    r = env.post(f"/api/sites/{sid}/sample-review", json={"action": "revise", "note": " 更暗一点 "})
    assert r.json() == {"ok": True}
    dec = json.loads((P.site_dir(sid) / "design" / "decision.json").read_text())
    assert dec["action"] == "revise" and dec["note"] == "更暗一点"


def test_files_index_and_reads(env):
    sid = done_site(env)
    d = P.site_dir(sid)
    (d / "design").mkdir()
    (d / "design" / "sample_0.png").write_bytes(b"\x89PNG")
    (d / "plan.json").write_text('{"title": "T"}')
    (d / "eval").mkdir()
    (d / "eval" / "report.json").write_text("{}")
    (d / "pipeline.log").write_text("log")
    (d / ".pages").mkdir()
    (d / ".pages" / "x.json").write_text("{}")
    idx = env.get(f"/api/sites/{sid}/files").json()
    assert idx["design"] == ["sample_0.png"] and "plan.json" in idx[""] and ".pages" not in idx
    assert env.get(f"/api/sites/{sid}/files/plan.json").json() == {"title": "T"}
    r = env.get(f"/api/sites/{sid}/files/design/sample_0.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert env.get(f"/api/sites/{sid}/files/pipeline.log").text == "log"


@pytest.mark.parametrize("path", [
    "job.json", "dist/index.html", ".pages/x.json", "design", "design/../job.json",
    "design/%2e%2e/job.json", "..%2Fjob.json", "design/.hidden.png", "design/x.exe",
    "%2Fetc%2Fpasswd", "design%5C..%5Cjob.json", "design/sample_0.png%00.png",
])
def test_files_rejects(env, path):
    sid = done_site(env)
    (P.site_dir(sid) / "design").mkdir()
    (P.site_dir(sid) / "design" / "sample_0.png").write_bytes(b"x")
    assert env.get(f"/api/sites/{sid}/files/{path}").status_code == 404


def test_preview_serves_dist_read_only(env):
    sid = done_site(env)
    r = env.get(f"/sites/{sid}/")
    assert r.status_code == 200 and r.text == "<html>site</html>"
    assert r.headers["content-type"].startswith("text/html")
    assert env.get(f"/sites/{sid}/site.js").headers["content-type"].startswith("text/javascript")
    assert env.get(f"/sites/{sid}/assets/m.glb").headers["content-type"] == "model/gltf-binary"
    assert env.get(f"/sites/{sid}/assets/").status_code == 404  # no index.html there
    assert env.post(f"/sites/{sid}/index.html").status_code in (404, 405)
    g = env.get(f"/api/sites/{sid}").json()
    assert g["preview_url"] == f"/sites/{sid}/" and g["credits_url"] == f"/sites/{sid}/credits.html"


@pytest.mark.parametrize("path", [
    "../job.json", "%2e%2e/job.json", "assets/../../job.json", "..%2Fjob.json", ".secret",
    "%2Fetc%2Fpasswd", "a%5C..%5Cjob.json", "link.html", "nope.js", "x.exe",
])
def test_preview_rejects(env, path, tmp_path):
    sid = done_site(env)
    dist = P.site_dir(sid) / "dist"
    (dist / ".secret").write_text("s")
    (dist / "x.exe").write_text("s")
    (tmp_path / "outside.html").write_text("leak")
    (dist / "link.html").symlink_to(tmp_path / "outside.html")
    r = env.get(f"/sites/{sid}/{path}")
    assert r.status_code == 404 or "spa" in r.text, (path, r.text)
    assert "leak" not in r.text and "topic" not in r.text


def test_preview_bad_id(env):
    assert env.get("/sites/nope/index.html").status_code == 404


def test_deploy_flow(env, monkeypatch):
    from app.site import deploy as DEP
    env.fa.metas["a1"] = {"id": "a1", "deploy_ok": True, "license": "CC0"}
    sid = done_site(env, assets=[{"id": "a1"}])
    assert env.post(f"/api/sites/{sid}/deploy", json={}).status_code == 400
    assert env.post(f"/api/sites/{sid}/deploy", json={"confirm": False}).status_code == 400
    got = []
    monkeypatch.setattr(DEP, "deploy", lambda s, log=None: got.append(s) or
                        {"status": "done", "url": "https://d.cloudfront.net/x/index.html"})
    r = env.post(f"/api/sites/{sid}/deploy", json={"confirm": True})
    assert r.status_code == 202 and r.json()["status"] == "running"
    for _ in range(100):
        if (P.read_job(sid).get("deploy") or {}).get("status") == "done":
            break
        __import__("time").sleep(0.02)
    assert got == [sid] and P.read_job(sid)["deploy"]["url"].startswith("https://")


def test_deploy_refused_on_license(env, monkeypatch):
    from app.site import deploy as DEP
    env.fa.metas["a1"] = {"id": "a1", "name": "坦克", "deploy_ok": False, "license": "Free Standard"}
    sid = done_site(env, assets=[{"id": "a1"}])
    monkeypatch.setattr(DEP, "deploy", lambda *a, **k: pytest.fail("must not deploy"))
    r = env.post(f"/api/sites/{sid}/deploy", json={"confirm": True})
    assert r.status_code == 409 and "Free Standard" in r.json()["detail"]
    assert P.read_job(sid)["deploy"] is None


def test_deploy_failure_recorded(env, monkeypatch):
    from app.site import deploy as DEP
    sid = done_site(env)

    def boom(s, log=None):
        raise RuntimeError("AccessDenied")
    monkeypatch.setattr(DEP, "deploy", boom)
    env.post(f"/api/sites/{sid}/deploy", json={"confirm": True})
    for _ in range(100):
        if (P.read_job(sid).get("deploy") or {}).get("status") == "failed":
            break
        __import__("time").sleep(0.02)
    assert "AccessDenied" in P.read_job(sid)["deploy"]["error"]


def test_record_endpoint(env, monkeypatch):
    sid = env.post("/api/sites", json={"topic": "主题"}).json()["id"]
    assert env.post(f"/api/sites/{sid}/record", json={}).status_code == 409  # not done
    sid = done_site(env)
    got = []
    monkeypatch.setattr(P, "start_record", lambda s, sec, lib: got.append((s, sec, lib)) or {"ok": 1})
    assert env.post(f"/api/sites/{sid}/record", json={"seconds": 200}).status_code == 422
    r = env.post(f"/api/sites/{sid}/record", json={"seconds": 12, "to_library": True})
    assert r.status_code == 202 and got == [(sid, 12, True)]


def test_start_record_updates_step(env, monkeypatch):
    sid = done_site(env)
    from app.site import record as REC

    def fake_record(s, seconds=30, log=None, **kw):
        p = P.site_dir(s) / "record.mp4"
        p.write_bytes(b"mp4")
        return p
    monkeypatch.setattr(REC, "record", fake_record)
    P.start_record(sid, 7)
    for _ in range(100):
        if P.step_of(P.read_job(sid), "record")["status"] == "done":
            break
        __import__("time").sleep(0.02)
    job = P.read_job(sid)
    assert P.step_of(job, "record")["status"] == "done" and job["recorded"]["file"] == "record.mp4"
    assert job["record_seconds"] == 7
    assert env.get(f"/api/sites/{sid}/files/record.mp4").content == b"mp4"


def test_presets(env):
    assert env.get("/api/sites/presets").json() == [
        {"id": "dark-showroom", "name": "暗场展厅", "summary": "s", "best_for": ["showcase"],
         "palette": {"bg": "#000"}, "layout": None}]


def test_assets_list_and_get(env):
    root = env.fa.ROOT
    (root / "m-a").mkdir(parents=True)
    meta = {"id": "m-a", "name": "A", "license": "CC0", "deploy_ok": True, "thumb": "thumb.jpg",
            "parts": [{"name": "p"}]}
    (root / "m-a" / "asset.json").write_text(json.dumps(meta))
    (root / "m-a" / "thumb.jpg").write_bytes(b"\xff\xd8jpg")
    env.fa.metas["m-a"] = meta
    lst = env.get("/api/sites/assets").json()
    assert lst[0]["id"] == "m-a" and lst[0]["parts"] == 1 and lst[0]["thumb_url"]
    assert env.get("/api/sites/assets/m-a").json()["parts"] == [{"name": "p"}]
    assert env.get("/api/sites/assets/m-a/thumb").content == b"\xff\xd8jpg"
    assert env.get("/api/sites/assets/nope").status_code == 404
    env.fa.metas["m-a"]["thumb"] = "../../job.json"
    assert env.get("/api/sites/assets/m-a/thumb").status_code == 404


def test_sketchfab_uid():
    u = "4599114a3a8946fa9e7c3ab8386739de"
    assert api.sketchfab_uid(u) == u
    assert api.sketchfab_uid(f"https://sketchfab.com/3d-models/some-name-{u}") == u
    assert api.sketchfab_uid(f"https://sketchfab.com/models/{u}/embed?autostart=1") == u
    assert api.sketchfab_uid(f"https://evil.example/{u}") is None
    assert api.sketchfab_uid("hello") is None


def test_sketchfab_token_order(env, monkeypatch, tmp_path):
    assert api.sketchfab_token() == ""
    (tmp_path / "home" / ".env").write_text("OTHER=1\nexport SKETCHFAB_TOKEN='from-file'\n")
    assert api.sketchfab_token() == "from-file"
    monkeypatch.setenv("SKETCHFAB_TOKEN", "from-env")
    assert api.sketchfab_token() == "from-env"


def test_sketchfab_info(env, monkeypatch):
    uid = "519df675d6c9482f8caae4b9ed6fa90a"
    monkeypatch.setattr(api, "fetch_sketchfab_meta", lambda u: {
        "name": "Model", "user": {"username": "someone", "profileUrl": "https://sketchfab.com/someone"},
        "viewerUrl": f"https://sketchfab.com/3d-models/{u}", "faceCount": 9424, "isDownloadable": True,
        "license": {"label": "CC Attribution", "slug": "by", "url": "https://creativecommons.org/licenses/by/4.0/"},
        "thumbnails": {"images": [{"url": "s.jpg", "width": 100}, {"url": "m.jpg", "width": 640}]}})
    r = env.get("/api/sites/assets/sketchfab/info", params={"url": uid}).json()
    assert r["license"] == "CC Attribution" and r["allowed"] and r["deploy_ok"]
    assert r["faces"] == 9424 and r["thumbnail"] == "m.jpg" and r["token"] is False
    assert env.get("/api/sites/assets/sketchfab/info", params={"url": "nope"}).status_code == 422


def test_sketchfab_import(env, monkeypatch):
    uid = "48bbc0e9092045c0a990ef7afdab4a49"
    r = env.post("/api/sites/assets/sketchfab", json={"url": uid})
    assert r.status_code == 409 and "token" in r.json()["detail"]
    monkeypatch.setenv("SKETCHFAB_TOKEN", "secret-token-value")
    r = env.post("/api/sites/assets/sketchfab",
                 json={"url": uid, "real_size_m": {"axis": "length", "value": 7.3}})
    assert r.status_code == 201 and r.json()["id"] == "model-x"
    assert "secret-token-value" not in r.text
    assert env.fa.calls[-1] == ("sketchfab", uid, "secret-token-value", {"axis": "length", "value": 7.3})
    bad = env.post("/api/sites/assets/sketchfab", json={"url": "0" * 32})
    assert bad.status_code == 422 and "NonCommercial" in bad.json()["detail"]
    assert "secret-token-value" not in bad.text


def test_upload(env):
    r = env.post("/api/sites/assets/upload", files={"file": ("x.glb", b"NOPE", "model/gltf-binary")})
    assert r.status_code == 415
    r = env.post("/api/sites/assets/upload", files={"file": ("my-model.glb", b"glTF\x02\x00\x00\x00", "model/gltf-binary")},
                 data={"license": "CC0", "author": "me", "axis": "height", "value": "2.5"})
    assert r.status_code == 201, r.text
    meta = env.fa.calls[-1][1]
    assert meta["name"] == "my-model" and meta["source"] == "upload"
    assert meta["real_size_m"] == {"axis": "height", "value": 2.5}
    assert not list((P.ROOT / ".uploads").iterdir())  # temp file removed


def test_library_import(env, monkeypatch, tmp_path):
    from app.assets import store
    glb = tmp_path / "file.glb"
    glb.write_bytes(b"glTF\x02")
    aid = "asset_20260101-000000-abcdef"
    monkeypatch.setattr(store, "get", lambda a: {"id": aid, "kind": "model", "name": "库模型"} if a == aid else {})
    monkeypatch.setattr(store, "asset_path", lambda a: glb)
    monkeypatch.setattr(store, "list_all", lambda kind="": [{"id": aid, "name": "库模型", "thumb": "t.jpg"}])
    assert env.get("/api/sites/assets/library").json()[0]["thumb_url"] == f"/api/assets/{aid}/thumb"
    r = env.post("/api/sites/assets/library", json={"asset_id": aid, "license": "CC0"})
    assert r.status_code == 201
    assert env.fa.calls[-1][1]["source"] == "library" and env.fa.calls[-1][1]["library_id"] == aid
    assert env.post("/api/sites/assets/library", json={"asset_id": "asset_20260101-000000-000000"}).status_code == 404
    assert env.post("/api/sites/assets/library", json={"asset_id": "../x"}).status_code == 422


def test_startup_hook_recovers(env):
    sid = env.post("/api/sites", json={"topic": "主题"}).json()["id"]
    job = P.read_job(sid)
    job["status"] = "running"
    P.save(job)
    app = FastAPI()
    app.include_router(api.router)
    with TestClient(app):
        pass
    assert P.read_job(sid)["status"] == "failed"


def test_owner_confirmation_endpoint(env):
    env.fa.metas["mine"] = {"id": "mine", "name": "M", "source": "upload", "license": "",
                            "deploy_ok": False, "owner_confirmed": False}
    env.fa.metas["cc"] = {"id": "cc", "name": "C", "source": "upload", "license": "CC0", "deploy_ok": True}
    row = next(a for a in env.get("/api/sites/assets").json() if a["id"] == "mine")
    assert row["needs_owner"] is True and row["owner_confirmed"] is False and row["deploy_ok"] is False
    r = env.post("/api/sites/assets/mine/owner", json={"confirmed": True})
    assert r.status_code == 200 and r.json()["deploy_ok"] is True and r.json()["owner_confirmed"] is True
    assert env.post("/api/sites/assets/cc/owner", json={"confirmed": True}).status_code == 422
    assert env.post("/api/sites/assets/nope/owner", json={"confirmed": True}).status_code == 404
