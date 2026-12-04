"""Scroll recording of a built site (docs/SITE_CONTRACT.md §9): window.__seek(p) per frame in
headless Chromium (software WebGL via SwiftShader, as in render_stills), screenshots piped to
FFmpeg -> data/sites/<id>/record.mp4 (1920x1080, 30 fps, H.264).

The page is served to the browser through Playwright request routing from dist/ (no socket is
opened; ES modules do not load from file://). Requests outside dist/ get 404.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from urllib.parse import unquote, urlsplit

from .. import pipeline as _core
from . import pipeline as P

ORIGIN = "http://site.invalid"
CHROMIUM_ARGS = ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]
LOAD_TIMEOUT_MS = 120_000


def _types():
    from .deploy import content_type
    return content_type


def serve_file(dist: Path, url: str) -> Path | None:
    """The file under dist/ for a routed URL, or None (outside dist/, missing, a directory)."""
    path = unquote(urlsplit(url).path)
    if "\x00" in path or "\\" in path:
        return None
    rel = path.lstrip("/") or "index.html"
    if rel.endswith("/"):
        rel += "index.html"
    base = dist.resolve()
    p = (base / rel).resolve()
    if not p.is_relative_to(base) or not p.is_file():
        return None
    return p


def record_dist(dist: Path, out: Path, *, seconds: float = 30, fps: int = 30, width: int = 1920,
                height: int = 1080, log=None) -> dict:
    """Records dist/index.html scrolled from p=0 to p=1 over `seconds`. Returns
    {"file", "frames", "errors"}; raises RuntimeError when the page has no window.__seek."""
    from playwright.sync_api import sync_playwright
    log = log or (lambda m: None)
    dist, out = Path(dist), Path(out)
    n = max(2, int(round(seconds * fps)))
    ctype = _types()
    errors: list[str] = []
    tmp = out.with_suffix(".part.mp4")
    ff = subprocess.Popen([_core.FFMPEG, "-y", "-v", "error", "-f", "image2pipe", "-framerate", str(fps),
                           "-c:v", "png", "-i", "-", "-vf", f"scale={width}:{height}",
                           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", "-preset", "medium",
                           "-r", str(fps), "-movflags", "+faststart", str(tmp)],
                          stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch(args=CHROMIUM_ARGS)
            try:
                pg = b.new_page(viewport={"width": width, "height": height})
                pg.on("pageerror", lambda e: errors.append(str(e)))
                pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)

                def route(r):
                    f = serve_file(dist, r.request.url)
                    if f is None:
                        r.fulfill(status=404, body="not found")
                    else:
                        r.fulfill(status=200, body=f.read_bytes(), headers={"Content-Type": ctype(f)})
                pg.route(f"{ORIGIN}/**", route)
                pg.route(lambda u: not u.startswith(ORIGIN), lambda r: r.abort())  # no network
                # capture mode: no live ambient loop; ambient time follows the seek progress
                pg.goto(f"{ORIGIN}/index.html?capture=1")
                try:
                    pg.wait_for_function('typeof window.__seek === "function"', timeout=LOAD_TIMEOUT_MS)
                except Exception as e:  # noqa: BLE001
                    raise RuntimeError("page has no window.__seek: " + "; ".join(errors[:5] or [str(e)]))
                pg.evaluate("document.fonts ? document.fonts.ready : null")
                for i in range(n):
                    pg.evaluate("p => window.__seek(p)", i / (n - 1))
                    ff.stdin.write(pg.screenshot(type="png"))
                    if i % (fps * 5) == 0:
                        log(f"record: frame {i}/{n}")
            finally:
                b.close()
        ff.stdin.close()
        rc = ff.wait(timeout=600)
        if rc != 0:
            raise RuntimeError("ffmpeg failed: " + ff.stderr.read().decode(errors="replace")[-400:])
        tmp.replace(out)
    finally:
        if ff.poll() is None:
            ff.kill()
        tmp.unlink(missing_ok=True)
    return {"file": str(out), "frames": n, "errors": errors[:50]}


def record(site_id: str, seconds: float = 30, *, fps: int = 30, width: int = 1920,
           height: int = 1080, log=None) -> Path:
    """data/sites/<id>/record.mp4 from dist/; errors go to record_errors.json."""
    d = P.site_dir(site_id)
    dist = d / "dist"
    if not (dist / "index.html").is_file():
        raise RuntimeError("没有 dist/index.html，网站还没有打包")
    r = record_dist(dist, d / "record.mp4", seconds=seconds, fps=fps, width=width, height=height,
                    log=log)
    (d / "record_errors.json").write_text(json.dumps(r["errors"], ensure_ascii=False, indent=1))
    return d / "record.mp4"
