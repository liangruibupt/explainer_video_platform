"""Suno configuration (API key and base URL). Background music still comes from YuE2
(app.music); nothing in the pipeline calls Suno yet. See docs/MUSIC.md §10.

Suno has no public self-serve API (as of 2026-12): its developer API is a beta for chosen
partners, and other access goes through third-party gateways. So the key is stored with
the base URL of whichever service issued it. The key is never logged, and the settings
API only returns it masked.
"""
from __future__ import annotations

import json
import os
from pathlib import Path


def _dotenv(name: str) -> str:
    try:
        for line in (Path.home() / ".env").read_text().splitlines():
            k, _, v = line.partition("=")
            if k.strip().removeprefix("export ").strip() == name:
                return v.strip().strip("'\"")
    except OSError:
        pass
    return ""


def config() -> dict:
    """{"api_key", "base_url", "source": settings|env|dotenv|None}. Settings
    (data/settings/suno.json) win, then SUNO_API_KEY / SUNO_API_BASE, then ~/.env."""
    try:
        from .settings import store
        p = store.root() / "suno.json"
        cur = json.loads(p.read_text()) if p.is_file() else {}
    except (OSError, ValueError):
        cur = {}
    key = str(cur.get("api_key") or "").strip()
    base = str(cur.get("base_url") or "").strip()
    if key:
        return {"api_key": key, "base_url": base, "source": "settings"}
    if os.environ.get("SUNO_API_KEY", "").strip():
        return {"api_key": os.environ["SUNO_API_KEY"].strip(),
                "base_url": base or os.environ.get("SUNO_API_BASE", "").strip(), "source": "env"}
    key = _dotenv("SUNO_API_KEY")
    if key:
        return {"api_key": key, "base_url": base or _dotenv("SUNO_API_BASE"), "source": "dotenv"}
    return {"api_key": "", "base_url": base, "source": None}
