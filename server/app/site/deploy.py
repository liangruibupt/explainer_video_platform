"""Deploy a finished site to S3 + CloudFront (docs/SITE_CONTRACT.md §9).

One private bucket evp-sites-<account>-us-east-1 holds every site under <site_id>/; one
CloudFront distribution with an Origin Access Control serves all of them. The first deploy
creates the bucket (all public access blocked), the OAC, the distribution and the bucket
policy that lets only that distribution read; later deploys upload the files, remove stale keys
under the site's own prefix and create one invalidation for /<site_id>/*.

A site that uses any asset with deploy_ok false is refused (DeployRefused) before any AWS call.
The shared state (bucket, distribution id and domain, OAC id) is kept in
data/sites/_deploy.json; the result of each deploy in data/sites/<id>/deploy.json.
"""
from __future__ import annotations

import base64
import hashlib
import json
import mimetypes
import time
from pathlib import Path

from . import pipeline as P

REGION = "us-east-1"
COMMENT = "evp-sites: cinematic 3D websites (explainer_video_platform)"
OAC_NAME = "evp-sites-oac"
CACHING_OPTIMIZED = "658327ea-f89d-4fab-a63d-7e88639e58f6"  # AWS managed cache policy
TYPES = {".glb": "model/gltf-binary", ".gltf": "model/gltf+json", ".js": "text/javascript",
         ".mjs": "text/javascript", ".ktx2": "image/ktx2", ".wasm": "application/wasm",
         ".webp": "image/webp", ".json": "application/json", ".html": "text/html; charset=utf-8",
         ".css": "text/css", ".svg": "image/svg+xml", ".mp4": "video/mp4", ".txt": "text/plain"}


class DeployRefused(Exception):
    """The site may not be deployed (license, not finished, no dist/)."""


def bucket_name(account: str) -> str:
    return f"evp-sites-{account}-{REGION}"


def state_path() -> Path:
    return P.ROOT / "_deploy.json"


def _read_state() -> dict:
    try:
        return json.loads(state_path().read_text())
    except (OSError, ValueError):
        return {}


def _write_state(st: dict) -> None:
    state_path().parent.mkdir(parents=True, exist_ok=True)
    state_path().write_text(json.dumps(st, indent=1))


def content_type(p: Path) -> str:
    return TYPES.get(p.suffix.lower()) or mimetypes.guess_type(p.name)[0] or "application/octet-stream"


def cache_control(p: Path) -> str:
    # pages change on every deploy; everything else is versioned by the package step
    return "no-cache" if p.suffix.lower() == ".html" else "public, max-age=86400"


def check(site_id: str) -> tuple[dict, Path, list[dict]]:
    """(job, dist dir, asset records) or DeployRefused with the reason in Chinese."""
    job = P.read_job(site_id)
    if not job:
        raise DeployRefused("没有这个网站")
    if job.get("status") != "done":
        raise DeployRefused("网站还没有制作完成")
    dist = P.site_dir(site_id) / "dist"
    if not (dist / "index.html").is_file():
        raise DeployRefused("没有 dist/index.html，先完成打包")
    metas = P.used_assets(site_id)
    missing = {a["id"] for a in job.get("assets") or []} - {m.get("id") for m in metas}
    if missing:
        raise DeployRefused("找不到模型资产：" + "、".join(sorted(missing)))
    bad = [m for m in metas if m.get("deploy_ok") is not True]
    if bad:
        raise DeployRefused("这些模型的许可证不允许公开部署（只能本地预览）："
                            + "；".join(f"{m.get('name') or m.get('id')}（{m.get('license') or '许可证未知'}）"
                                        for m in bad))
    return job, dist, metas


def _session(session=None):
    if session is not None:
        return session
    import boto3
    return boto3.session.Session(region_name=REGION)


def ensure_bucket(s3, bucket: str, log) -> bool:
    """Creates the private bucket when it does not exist. Returns True when created."""
    from botocore.exceptions import ClientError
    try:
        s3.head_bucket(Bucket=bucket)
        return False
    except ClientError as e:
        code = str(e.response.get("Error", {}).get("Code"))
        if code not in ("404", "NoSuchBucket", "NotFound"):
            raise
    log(f"deploy: creating bucket {bucket}")
    s3.create_bucket(Bucket=bucket)  # us-east-1: no LocationConstraint
    s3.put_public_access_block(Bucket=bucket, PublicAccessBlockConfiguration={
        "BlockPublicAcls": True, "IgnorePublicAcls": True,
        "BlockPublicPolicy": True, "RestrictPublicBuckets": True})
    s3.put_bucket_encryption(Bucket=bucket, ServerSideEncryptionConfiguration={
        "Rules": [{"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}]})
    return True


def _find_distribution(cf) -> dict | None:
    for page in cf.get_paginator("list_distributions").paginate():
        for d in (page.get("DistributionList") or {}).get("Items") or []:
            if d.get("Comment") == COMMENT:
                return d
    return None


def _ensure_oac(cf, log) -> str:
    page = cf.list_origin_access_controls()
    for o in (page.get("OriginAccessControlList") or {}).get("Items") or []:
        if o.get("Name") == OAC_NAME:
            return o["Id"]
    log("deploy: creating origin access control")
    r = cf.create_origin_access_control(OriginAccessControlConfig={
        "Name": OAC_NAME, "Description": "evp-sites bucket access",
        "SigningProtocol": "sigv4", "SigningBehavior": "always", "OriginAccessControlOriginType": "s3"})
    return r["OriginAccessControl"]["Id"]


def distribution_config(bucket: str, oac_id: str, caller_ref: str) -> dict:
    origin_id = f"s3-{bucket}"
    return {
        "CallerReference": caller_ref, "Comment": COMMENT, "Enabled": True,
        "PriceClass": "PriceClass_100", "HttpVersion": "http2and3", "IsIPV6Enabled": True,
        "DefaultRootObject": "",
        "Origins": {"Quantity": 1, "Items": [{
            "Id": origin_id, "DomainName": f"{bucket}.s3.{REGION}.amazonaws.com",
            "OriginAccessControlId": oac_id, "S3OriginConfig": {"OriginAccessIdentity": ""}}]},
        "DefaultCacheBehavior": {
            "TargetOriginId": origin_id, "ViewerProtocolPolicy": "redirect-to-https",
            "CachePolicyId": CACHING_OPTIMIZED, "Compress": True,
            "AllowedMethods": {"Quantity": 2, "Items": ["GET", "HEAD"],
                               "CachedMethods": {"Quantity": 2, "Items": ["GET", "HEAD"]}}},
    }


def bucket_policy(bucket: str, dist_arn: str) -> dict:
    return {"Version": "2012-10-17", "Statement": [{
        "Sid": "AllowCloudFrontOAC", "Effect": "Allow",
        "Principal": {"Service": "cloudfront.amazonaws.com"}, "Action": "s3:GetObject",
        "Resource": f"arn:aws:s3:::{bucket}/*",
        "Condition": {"StringEquals": {"AWS:SourceArn": dist_arn}}}]}


def ensure_distribution(cf, s3, bucket: str, account: str, log) -> dict:
    st = _read_state()
    if st.get("bucket") == bucket and st.get("distribution_id"):
        return st
    d = _find_distribution(cf)
    if d is None:
        oac = _ensure_oac(cf, log)
        log("deploy: creating CloudFront distribution")
        r = cf.create_distribution(DistributionConfig=distribution_config(
            bucket, oac, f"evp-sites-{int(time.time())}"))
        d = r["Distribution"]
        did, domain, arn = d["Id"], d["DomainName"], d.get("ARN")
    else:
        did, domain, arn = d["Id"], d["DomainName"], d.get("ARN")
        oac = st.get("oac_id")
    arn = arn or f"arn:aws:cloudfront::{account}:distribution/{did}"
    s3.put_bucket_policy(Bucket=bucket, Policy=json.dumps(bucket_policy(bucket, arn)))
    st = {"bucket": bucket, "account": account, "distribution_id": did, "domain": domain,
          "distribution_arn": arn, "oac_id": oac, "created": time.time()}
    _write_state(st)
    return st


def upload(s3, bucket: str, site_id: str, dist: Path, log) -> tuple[int, int, int]:
    """Uploads dist/ to <site_id>/ and removes keys under that prefix that dist/ no longer has.
    Returns (files, bytes, removed)."""
    prefix = f"{site_id}/"
    keys, n, size = set(), 0, 0
    base = dist.resolve()
    for p in sorted(dist.rglob("*")):
        if not p.is_file() or p.is_symlink() or not p.resolve().is_relative_to(base):
            continue
        key = prefix + p.relative_to(dist).as_posix()
        body = p.read_bytes()
        s3.put_object(Bucket=bucket, Key=key, Body=body, ContentType=content_type(p),
                      CacheControl=cache_control(p),
                      ContentMD5=base64.b64encode(hashlib.md5(body).digest()).decode())
        keys.add(key)
        n += 1
        size += len(body)
    stale = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        stale += [o["Key"] for o in page.get("Contents") or [] if o["Key"] not in keys]
    for i in range(0, len(stale), 1000):
        s3.delete_objects(Bucket=bucket, Delete={"Objects": [{"Key": k} for k in stale[i:i + 1000]],
                                                 "Quiet": True})
    log(f"deploy: uploaded {n} files ({size} bytes), removed {len(stale)} stale")
    return n, size, len(stale)


def deploy(site_id: str, *, session=None, log=None) -> dict:
    """Uploads a finished site and returns (and stores in deploy.json) its public URL."""
    log = log or (lambda m: None)
    job, dist, _metas = check(site_id)
    ses = _session(session)
    account = ses.client("sts").get_caller_identity()["Account"]
    bucket = bucket_name(account)
    s3, cf = ses.client("s3", region_name=REGION), ses.client("cloudfront")
    created = ensure_bucket(s3, bucket, log)
    st = ensure_distribution(cf, s3, bucket, account, log)
    files, size, removed = upload(s3, bucket, site_id, dist, log)
    inv = cf.create_invalidation(DistributionId=st["distribution_id"], InvalidationBatch={
        "Paths": {"Quantity": 1, "Items": [f"/{site_id}/*"]},
        "CallerReference": f"{site_id}-{int(time.time() * 1000)}"})
    out = {"status": "done", "url": f"https://{st['domain']}/{site_id}/index.html",
           "bucket": bucket, "prefix": f"{site_id}/", "distribution_id": st["distribution_id"],
           "invalidation_id": inv["Invalidation"]["Id"], "files": files, "bytes": size,
           "removed": removed, "bucket_created": created, "at": time.time()}
    (P.site_dir(site_id) / "deploy.json").write_text(json.dumps(out, indent=1))
    return out
