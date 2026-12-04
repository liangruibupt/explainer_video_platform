"""Deploy (docs/SITE_CONTRACT.md §9): S3 bucket + one CloudFront distribution with OAC,
invalidation, refusal on non-deployable assets. Fake boto3 clients only: no AWS calls."""
import json
import sys
import types

import pytest
from botocore.exceptions import ClientError

import app.site as site_pkg
from app.site import deploy as DEP
from app.site import pipeline as P


class FakeS3:
    def __init__(self, world):
        self.w = world

    def head_bucket(self, Bucket):
        self.w.calls.append(("head_bucket", Bucket))
        if self.w.head_error:
            raise ClientError({"Error": {"Code": self.w.head_error}}, "HeadBucket")
        if Bucket not in self.w.buckets:
            raise ClientError({"Error": {"Code": "404"}}, "HeadBucket")

    def create_bucket(self, Bucket, **kw):
        self.w.calls.append(("create_bucket", Bucket, kw))
        self.w.buckets[Bucket] = {}

    def put_public_access_block(self, Bucket, PublicAccessBlockConfiguration):
        self.w.calls.append(("pab", PublicAccessBlockConfiguration))

    def put_bucket_encryption(self, Bucket, ServerSideEncryptionConfiguration):
        self.w.calls.append(("encryption",))

    def put_bucket_policy(self, Bucket, Policy):
        self.w.calls.append(("policy", json.loads(Policy)))

    def put_object(self, Bucket, Key, Body, ContentType, CacheControl, ContentMD5):
        self.w.calls.append(("put", Key, ContentType, CacheControl))
        self.w.buckets[Bucket][Key] = Body

    def get_paginator(self, name):
        assert name == "list_objects_v2"
        w = self.w

        class Pg:
            def paginate(self, Bucket, Prefix):
                yield {"Contents": [{"Key": k} for k in w.buckets[Bucket] if k.startswith(Prefix)]}
        return Pg()

    def delete_objects(self, Bucket, Delete):
        keys = [o["Key"] for o in Delete["Objects"]]
        self.w.calls.append(("delete", keys))
        for k in keys:
            self.w.buckets[Bucket].pop(k, None)


class FakeCF:
    def __init__(self, world):
        self.w = world

    def get_paginator(self, name):
        w = self.w

        class Pg:
            def paginate(self):
                yield {"DistributionList": {"Items": list(w.dists)}}
        return Pg()

    def list_origin_access_controls(self):
        return {"OriginAccessControlList": {"Items": list(self.w.oacs)}}

    def create_origin_access_control(self, OriginAccessControlConfig):
        self.w.calls.append(("create_oac", OriginAccessControlConfig))
        o = {"Id": "OAC1", "Name": OriginAccessControlConfig["Name"]}
        self.w.oacs.append(o)
        return {"OriginAccessControl": o}

    def create_distribution(self, DistributionConfig):
        self.w.calls.append(("create_dist", DistributionConfig))
        d = {"Id": "E123", "DomainName": "d111.cloudfront.net",
             "ARN": "arn:aws:cloudfront::111122223333:distribution/E123",
             "Comment": DistributionConfig["Comment"]}
        self.w.dists.append(d)
        return {"Distribution": d}

    def create_invalidation(self, DistributionId, InvalidationBatch):
        self.w.calls.append(("invalidate", DistributionId, InvalidationBatch["Paths"]["Items"]))
        return {"Invalidation": {"Id": f"I{len(self.w.calls)}"}}


class World:
    def __init__(self):
        self.calls, self.buckets, self.dists, self.oacs = [], {}, [], []
        self.head_error = None
        self.clients = []

    def client(self, name, region_name=None):
        self.clients.append(name)
        if name == "sts":
            return types.SimpleNamespace(get_caller_identity=lambda: {"Account": "111122223333"})
        return {"s3": FakeS3, "cloudfront": FakeCF}[name](self)


@pytest.fixture
def site(monkeypatch, tmp_path):
    monkeypatch.setattr(P, "ROOT", tmp_path / "sites")
    metas = {"m1": {"id": "m1", "name": "M1", "deploy_ok": True, "license": "CC Attribution"}}
    mod = types.ModuleType("app.site.assets")
    mod.load_asset = lambda aid: dict(metas[aid]) if aid in metas else None
    monkeypatch.setitem(sys.modules, "app.site.assets", mod)
    monkeypatch.setattr(site_pkg, "assets", mod, raising=False)
    job = P.create_job(P.new_id(), "主题", assets=["m1"], start=False)
    job["status"] = "done"
    P.save(job)
    dist = P.site_dir(job["id"]) / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>")
    (dist / "credits.html").write_text("<html>credits")
    (dist / "site.js").write_text("export{}")
    (dist / "assets" / "m1.ab12.glb").write_bytes(b"glTF....")
    return job["id"], metas, dist


def test_first_deploy_creates_bucket_oac_distribution(site):
    sid, _, _ = site
    w = World()
    r = DEP.deploy(sid, session=w)
    bucket = "evp-sites-111122223333-us-east-1"
    names = [c[0] for c in w.calls]
    assert names[:4] == ["head_bucket", "create_bucket", "pab", "encryption"]
    assert ("create_bucket", bucket, {}) in w.calls  # us-east-1: no LocationConstraint
    pab = next(c[1] for c in w.calls if c[0] == "pab")
    assert all(pab.values())
    oac = next(c[1] for c in w.calls if c[0] == "create_oac")
    assert oac["SigningBehavior"] == "always" and oac["OriginAccessControlOriginType"] == "s3"
    cfg = next(c[1] for c in w.calls if c[0] == "create_dist")
    origin = cfg["Origins"]["Items"][0]
    assert origin["OriginAccessControlId"] == "OAC1"
    assert origin["DomainName"] == f"{bucket}.s3.us-east-1.amazonaws.com"
    assert origin["S3OriginConfig"] == {"OriginAccessIdentity": ""}
    assert cfg["DefaultCacheBehavior"]["ViewerProtocolPolicy"] == "redirect-to-https"
    pol = next(c[1] for c in w.calls if c[0] == "policy")
    st = pol["Statement"][0]
    assert st["Principal"] == {"Service": "cloudfront.amazonaws.com"} and st["Action"] == "s3:GetObject"
    assert st["Condition"]["StringEquals"]["AWS:SourceArn"].endswith("distribution/E123")
    puts = {c[1]: (c[2], c[3]) for c in w.calls if c[0] == "put"}
    assert puts[f"{sid}/index.html"] == ("text/html; charset=utf-8", "no-cache")
    assert puts[f"{sid}/site.js"][0] == "text/javascript"
    assert puts[f"{sid}/assets/m1.ab12.glb"][0] == "model/gltf-binary"
    assert ("invalidate", "E123", [f"/{sid}/*"]) in w.calls
    assert r["url"] == f"https://d111.cloudfront.net/{sid}/index.html"
    assert r["files"] == 4 and r["bucket_created"] is True and r["removed"] == 0
    assert json.loads((P.site_dir(sid) / "deploy.json").read_text())["url"] == r["url"]
    assert json.loads(DEP.state_path().read_text())["distribution_id"] == "E123"


def test_second_deploy_only_uploads_and_invalidates(site):
    sid, _, dist = site
    w = World()
    DEP.deploy(sid, session=w)
    (dist / "site.js").unlink()
    w.calls.clear()
    r = DEP.deploy(sid, session=w)
    names = [c[0] for c in w.calls]
    assert "create_bucket" not in names and "create_dist" not in names and "create_oac" not in names
    assert "policy" not in names
    assert ("delete", [f"{sid}/site.js"]) in w.calls
    assert names[-1] == "invalidate" and r["removed"] == 1 and r["files"] == 3


def test_lost_state_reuses_existing_distribution(site):
    sid, _, _ = site
    w = World()
    DEP.deploy(sid, session=w)
    DEP.state_path().unlink()
    w.calls.clear()
    DEP.deploy(sid, session=w)
    names = [c[0] for c in w.calls]
    assert "create_dist" not in names and "create_oac" not in names and "policy" in names


def test_refuses_non_deployable_asset_before_any_aws_call(site):
    sid, metas, _ = site
    metas["m1"]["deploy_ok"] = False
    metas["m1"]["license"] = "Free Standard"
    w = World()
    with pytest.raises(DEP.DeployRefused, match="Free Standard"):
        DEP.deploy(sid, session=w)
    assert w.clients == [] and w.calls == []


def test_refuses_unknown_license_flag_and_missing_asset(site):
    sid, metas, _ = site
    metas["m1"].pop("deploy_ok")
    with pytest.raises(DEP.DeployRefused, match="许可证"):
        DEP.check(sid)
    metas.clear()
    with pytest.raises(DEP.DeployRefused, match="找不到"):
        DEP.check(sid)


def test_refuses_unfinished_or_unbuilt(site):
    sid, _, dist = site
    job = P.read_job(sid)
    job["status"] = "running"
    P.save(job)
    with pytest.raises(DEP.DeployRefused, match="完成"):
        DEP.check(sid)
    job["status"] = "done"
    P.save(job)
    (dist / "index.html").unlink()
    with pytest.raises(DEP.DeployRefused, match="index.html"):
        DEP.check(sid)
    with pytest.raises(DEP.DeployRefused):
        DEP.check("20260101-000000-000000")


def test_head_bucket_forbidden_is_raised(site):
    sid, _, _ = site
    w = World()
    w.head_error = "403"
    with pytest.raises(ClientError):
        DEP.deploy(sid, session=w)
    assert "create_bucket" not in [c[0] for c in w.calls]


def test_upload_skips_symlinks(site, tmp_path):
    sid, _, dist = site
    (tmp_path / "secret").write_text("x")
    (dist / "leak.txt").symlink_to(tmp_path / "secret")
    w = World()
    DEP.deploy(sid, session=w)
    assert f"{sid}/leak.txt" not in [c[1] for c in w.calls if c[0] == "put"]
