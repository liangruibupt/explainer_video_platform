"""Idempotent setup of the AgentCore Gateway that fronts AgentCore Web Search.

Creates (or reuses) in us-east-1:
- gateway `evp-websearch-gw` (MCP, IAM inbound auth, role `evp-websearch-gateway-role`),
- target `web-search-tool` (connector `web-search`, outbound auth = gateway IAM role),
waits for both to be READY, prints the gateway URL and writes `{"gateway_url": ...}` to
`<data dir>/websearch.json` (data dir = $EVP_DATA or <repo>/data; extra dirs via --also).

The IAM role must already exist (see README.md); this script never creates or edits IAM.
The caller needs iam:PassRole on the role plus bedrock-agentcore:*Gateway* control-plane
permissions. Re-running is safe: existing resources are found by name and reused.

Usage: python infra/websearch/setup_gateway.py [--also /path/to/other/data] [--check]
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

import boto3

REGION = "us-east-1"
GATEWAY = "evp-websearch-gw"
TARGET = "web-search-tool"
ROLE = "evp-websearch-gateway-role"
TAGS = {"project": "explainer_video_platform"}
ROOT = Path(__file__).resolve().parents[2]


def _role_arn() -> str:
    acct = boto3.client("sts", region_name=REGION).get_caller_identity()["Account"]
    return f"arn:aws:iam::{acct}:role/{ROLE}"


def _wait(get, what: str, timeout: float = 600) -> dict:
    t0 = time.time()
    while True:
        r = get()
        st = r.get("status")
        if st == "READY":
            return r
        if st and "FAIL" in st:
            raise RuntimeError(f"{what} is {st}: {r.get('statusReasons')}")
        if time.time() - t0 > timeout:
            raise TimeoutError(f"{what} still {st} after {timeout:.0f}s")
        print(f"  {what}: {st} ...", flush=True)
        time.sleep(5)


def find_gateway(c) -> dict | None:
    for page in c.get_paginator("list_gateways").paginate():
        for g in page.get("items", []):
            if g["name"] == GATEWAY:
                return c.get_gateway(gatewayIdentifier=g["gatewayId"])
    return None


def ensure_gateway(c) -> dict:
    g = find_gateway(c)
    if g is None:
        print(f"creating gateway {GATEWAY}", flush=True)
        r = c.create_gateway(name=GATEWAY, protocolType="MCP", authorizerType="AWS_IAM",
                             roleArn=_role_arn(), tags=TAGS,
                             description="explainer_video_platform: AgentCore Web Search")
        gid = r["gatewayId"]
    else:
        gid = g["gatewayId"]
        print(f"gateway {GATEWAY} exists: {gid} ({g['status']})", flush=True)
    return _wait(lambda: c.get_gateway(gatewayIdentifier=gid), f"gateway {gid}")


def ensure_target(c, gid: str) -> dict:
    for page in c.get_paginator("list_gateway_targets").paginate(gatewayIdentifier=gid):
        for t in page.get("items", []):
            if t["name"] == TARGET:
                print(f"target {TARGET} exists: {t['targetId']} ({t['status']})", flush=True)
                tid = t["targetId"]
                break
        else:
            continue
        break
    else:
        print(f"creating target {TARGET}", flush=True)
        r = c.create_gateway_target(
            gatewayIdentifier=gid, name=TARGET,
            targetConfiguration={"mcp": {"connector": {
                "source": {"connectorId": "web-search"},
                "configurations": [{"name": "WebSearch", "parameterValues": {}}]}}},
            credentialProviderConfigurations=[{"credentialProviderType": "GATEWAY_IAM_ROLE"}])
        tid = r["targetId"]
    return _wait(lambda: c.get_gateway_target(gatewayIdentifier=gid, targetId=tid),
                 f"target {tid}")


def write_config(url: str, dirs: list[Path]) -> list[Path]:
    """Write {"gateway_url": url} to <dir>/websearch.json for each dir; returns the paths."""
    out = []
    for d in dirs:
        d.mkdir(parents=True, exist_ok=True)
        p = d / "websearch.json"
        p.write_text(json.dumps({"gateway_url": url, "region": REGION}, indent=1) + "\n")
        out.append(p)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--also", action="append", default=[], type=Path,
                    help="another data dir to write websearch.json into")
    ap.add_argument("--check", action="store_true", help="run one test search at the end")
    a = ap.parse_args(argv)
    c = boto3.client("bedrock-agentcore-control", region_name=REGION)
    g = ensure_gateway(c)
    ensure_target(c, g["gatewayId"])
    url = g["gatewayUrl"]
    data = Path(os.environ.get("EVP_DATA", ROOT / "data")).resolve()
    for p in write_config(url, [data, *a.also]):
        print(f"wrote {p}")
    print(url)
    if a.check:
        sys.path.insert(0, str(ROOT / "server"))
        os.environ["EVP_WEBSEARCH_URL"] = url
        from app.canvas import websearch
        rows = websearch.search("Amazon Bedrock AgentCore", max_results=3)
        for r in rows:
            print(" -", r["title"], r["url"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
