"""Site page builder, still renderer and section checker (docs/SITE_CONTRACT.md §5, part C).

build_page(site_dir, plan, theme, sections, assets) -> site_dir/dist/index.html
    Fills runtime/index.html, copies the runtime (site.js, kit.js, fallback.js, vendored three),
    writes sections/<id>.js and copies each asset's web.glb to assets/<id>.glb. Plan sections
    without a source use the built-in title section (runtime/fallback.js).
render_stills(site_dir, shots, out_dir, w, h) -> (png paths, per-shot dicts)
    Headless Chromium with software WebGL (SwiftShader); the page is served from memory through
    Playwright request routing (no port), every other request is blocked and reported.
    Each dict: {section, p, globalP, path, ms, info (renderer.info), errors, console, camera
    (window.__cameraState() or null), hotspots ([{label, opacity, dot, card}] visible ones, CSS px
    rects {x0, y0, x1, y1}), copy ({panel, text} rects of the copy column), viewport {w, h}}.
check_section(src) -> problems of one section module source (empty = ok).
"""
from __future__ import annotations

import hashlib
import html
import json
import mimetypes
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

RUNTIME = Path(__file__).resolve().parent / "runtime"
RUNTIME_FILES = ("site.js", "kit.js", "fallback.js")
ORIGIN = "http://site.local"
CHROMIUM_ARGS = ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]
MAX_SECTION_CHARS = 40000

# The kit API exposed to section modules (for prompts; mirrors runtime/kit.js makeKit()).
KIT_API = [
    {"name": "camPath(keys, p, ease)", "does": "move the camera along [{p, pos, target, fov}] keys; returns {pos, target, fov}"},
    {"name": "lookAt(target)", "does": "point the camera at [x, y, z] or a Vector3"},
    {"name": "ease(name, t)", "does": "linear, easeIn/Out/InOutQuad, easeIn/Out/InOutCubic, easeOutQuart, easeInOutQuart, easeInOutSine, easeOutExpo, smoothstep"},
    {"name": "reveal(p, at, dur=0.12)", "does": "0..1 ramp starting at p=at"},
    {"name": "mood(name)", "does": "apply theme.moods[name] (light, env, sky, fog, ground); the runtime calls it on section enter"},
    {"name": "lightRig(mood)", "does": "lights from the mood's light spec or a preset studio|soft|dramatic|low-sun|night|flat|top"},
    {"name": "envMap(mood)", "does": "image-based lighting: room | gradient | none"},
    {"name": "fog(mood)", "does": "fog from {near, far} or {density}; null = off"},
    {"name": "ground(kind)", "does": "none | plane | shadow | disc | grid | terrain, or {kind, color, size, ...}"},
    {"name": "sky(mood)", "does": "background: color, palette token, {top, horizon, bottom} gradient, env, transparent"},
    {"name": "bloom(strength, radius, threshold)", "does": "0 = off"},
    {"name": "dof(focusDist, aperture=0.002, maxblur=0.008)", "does": "depth of field; 0 = off (expensive on software WebGL)"},
    {"name": "hotspot(part, label, text)", "does": "CSS label at a part ('name', {asset, part} or [x, y, z]); handle.show(alpha), handle.set(part)"},
    {"name": "partWorldPos(asset, part)", "does": "Vector3 centre of a part"},
    {"name": "bounds(asset)", "does": "Box3 of an asset in world space"},
    {"name": "highlight(asset, part, alpha)", "does": "accent emissive tint on a part"},
    {"name": "explode(asset, parts, t, distance?)", "does": "move parts outward from the asset centre by t (0..1); parts=null = all"},
    {"name": "textIn(el, p, at, dur)", "does": "fade/slide 'heading' | 'body' | 'kicker' | 'aside' or an element"},
    {"name": "specTable(el, rows, p, at, span)", "does": "table of [{k, v, fact}] into el, rows revealed in turn"},
    {"name": "rand(seed)", "does": "deterministic PRNG function; .range(lo, hi), .pick(arr)"},
    {"name": "terrain(opts)", "does": "procedural heightfield {size, res, height, scale, flat, seed, color, color2, faceted, wire, fade}; flat centre; fade = [from, to] rim fade into the fog colour (else palette bg), as fractions of the half size (default [0.35, 0.95]), false = off; returns {object, heightAt}"},
    {"name": "grid(opts)", "does": "fading line grid {size, step, color, opacity, y}"},
    {"name": "particles(opts)", "does": "drifting points {count, area:[x,y,z], size, color, seed, drift ([x,y,z] or one number), additive}; handle.set(t)"},
    {"name": "skyline(opts)", "does": "ring of instanced blocks with lit windows {count, radius, depth, height:[lo,hi], gap, seed, color, window_color, lit}"},
    {"name": "make({kind, ...opts})", "does": "any procedural element by kind"},
    {"name": "clamp(x, a, b) / lerp(a, b, t) / S", "does": "helpers; S = plan.scene.scale_m"},
    # motion: models move, not only the camera (asset.meta.movable lists the separately movable parts)
    {"name": "drive(asset, path, p, {terrain=true, bob=0.02, dust=true})",
     "does": "move a ground model along path [{p, pos:[x,y,z], yaw? (deg, +Z forward; omitted = direction of travel)}]; follows and tilts to the visible ground, bobs (model heights), kicks up dust, rolls movable spin parts (wheels) with the distance; returns {pos, yaw, distance, wheels}"},
    {"name": "fly(asset, path, p, {hover=0.15, bank=1, spin=30})",
     "does": "move an air/water model along path [{p, pos, yaw?}]; banks into turns, pitches with climb, hovers (model heights) when slow, turns movable spin parts (rotors, props) spin turns over p 0..1"},
    {"name": "spinPart(asset, name, turns)", "does": "rotate movable part `name` by turns about its axis from rest; false when the model has no such movable part"},
    {"name": "aim(asset, {yaw, pitch})", "does": "point the movable yaw part (turret/head) and pitch part (gun/arm, rides on the yaw part) in degrees from rest; no-op (false) without them"},
    {"name": "rotorDisc(asset, part, {rpm=300, t, opacity, color, scale})",
     "does": "fake rotor for fused geometry: translucent motion-blurred disc over the part's bbox, turned by rpm at time t (seconds, e.g. p * 8); follows the model"},
    {"name": "dust(asset, amount, phase, heading)", "does": "dust cloud behind the model's base; amount 0..1, phase (e.g. distance) moves it, heading (deg) = travel direction (default the model's yaw); drive() calls it"},
    {"name": "muzzleFlash(asset, part, p, at, {dur=0.04})", "does": "flash + light at the far end of a part (barrel), peaking at p = at; follows an aimed movable part; returns intensity 0..1"},
    {"name": "ambient(fn)", "does": "register fn(t) (t seconds) for idle motion (rotors, breathing, slow yaw) the runtime runs between scrolls (in capture t follows the scroll); call in setup; returns an unregister function: const stop = ambient(fn); stop() removes it"},
    {"name": "groundAt(x, z)", "does": "height of the visible ground (terrain, else 0) at world x, z"},
]

BANNED = [
    (r"\bMath\s*\.\s*random\b", "Math.random (use ctx.kit.rand(seed))"),
    (r"\bDate\b", "Date"),
    (r"\bperformance\b", "performance"),
    (r"\bsetTimeout\b|\bsetInterval\b|\bsetImmediate\b", "timers"),
    (r"\brequestAnimationFrame\b|\brequestIdleCallback\b", "requestAnimationFrame"),
    (r"\bfetch\b|\bXMLHttpRequest\b|\bWebSocket\b|\bEventSource\b|\bnavigator\s*\.\s*sendBeacon\b", "network"),
    (r"\bimport\s*\(|^\s*import\b|\brequire\s*\(", "imports (everything comes in through ctx)"),
    (r"\bnew\s+(?:[\w$]+\s*\.\s*)*\w*Loader\b|\.loadAsync\s*\(", "loading models or textures"),
    (r"\brenderer\s*\.\s*(?:set\w*\s*\(|\w+(?:\s*\.\s*\w+)*\s*=(?!=))", "changing renderer settings"),
    (r"\bwindow\b|\blocation\b|\blocalStorage\b|\bsessionStorage\b|\bdocument\s*\.\s*cookie\b", "window/location/storage access"),
    (r"\beval\s*\(|\bnew\s+Function\b|\bFunction\s*\(", "eval"),
    (r"\bnew\s+Image\b|\bnew\s+Worker\b", "loading images/workers"),
]


# ------------------------------------------------------------------------------------- helpers
def _json_for_script(obj) -> str:
    """JSON safe inside <script type="application/json">."""
    s = json.dumps(obj, ensure_ascii=False)
    return s.replace("</", "<\\/").replace("<!--", "<\\!--")


def _link_or_copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() or dst.is_symlink():
        dst.unlink()
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def _assets_root() -> Path:
    from app import pipeline
    return pipeline.DATA / "sites" / "_assets"


def asset_file(meta: dict) -> Path | None:
    """The GLB the site should load: web.glb, else raw.glb (asset.json §3.2). `_dir` / `dir` in
    the record overrides the default data/sites/_assets/<id>/ folder."""
    d = Path(meta.get("_dir") or meta.get("dir") or (_assets_root() / meta["id"]))
    for key in ("web", "raw"):
        f = (meta.get(key) or {}).get("file")
        if f and (d / f).is_file():
            return d / f
    return None


def _runtime_meta(meta: dict) -> dict:
    keep = ("id", "name", "bbox_m", "parts", "real_size_m", "attribution", "license", "deploy_ok")
    return {k: meta[k] for k in keep if k in meta}


def _noscript(plan: dict) -> str:
    out = [f"<h1>{html.escape(plan.get('title') or '')}</h1>"]
    if plan.get("subtitle"):
        out.append(f"<p>{html.escape(plan['subtitle'])}</p>")
    for s in plan.get("sections") or []:
        if s.get("heading"):
            out.append(f"<h2>{html.escape(s['heading'])}</h2>")
        if s.get("body"):
            out.append(f"<p>{html.escape(s['body'])}</p>")
    return "".join(out)


# ------------------------------------------------------------------------------------- build
def build_page(site_dir: Path, plan: dict, theme: dict, sections: dict[str, str],
               assets: list[dict]) -> Path:
    """Write site_dir/dist/ (index.html, runtime/, sections/, assets/) and return index.html.
    sections = {section_id: module source}; plan sections without one use the built-in title
    section. assets = asset.json records; only assets some section lists (or plan.scene.placements
    names) are copied. Runtime and GLB files are hard-linked when possible."""
    dist = Path(site_dir) / "dist"
    dist.mkdir(parents=True, exist_ok=True)
    # runtime
    rt = dist / "runtime"
    if rt.exists():
        shutil.rmtree(rt)
    for f in RUNTIME_FILES:
        _link_or_copy(RUNTIME / f, rt / f)
    vend = RUNTIME / "vendor" / "three"
    for src in vend.rglob("*"):
        if src.is_file():
            _link_or_copy(src, rt / "vendor" / "three" / src.relative_to(vend))
    # sections
    sec_dir = dist / "sections"
    if sec_dir.exists():
        shutil.rmtree(sec_dir)
    sec_dir.mkdir()
    plan_ids = [s["id"] for s in plan.get("sections") or []]
    mods = {}
    for sid in plan_ids:
        src = (sections or {}).get(sid)
        if not src or not src.strip():
            continue
        safe = re.sub(r"[^A-Za-z0-9_-]", "_", sid)
        (sec_dir / f"{safe}.js").write_text(src)
        h = hashlib.sha1(src.encode()).hexdigest()[:10]
        mods[sid] = f"./sections/{safe}.js?v={h}"
    # assets
    used = {a for s in plan.get("sections") or [] for a in s.get("assets") or []}
    used |= {pl.get("asset") for pl in ((plan.get("scene") or {}).get("placements") or [])
             if isinstance(pl, dict)}
    a_dir = dist / "assets"
    a_dir.mkdir(exist_ok=True)
    manifest = []
    for meta in assets or []:
        if meta.get("id") not in used:
            continue
        f = asset_file(meta)
        url = None
        if f:
            name = re.sub(r"[^A-Za-z0-9_.-]", "_", meta["id"]) + ".glb"
            _link_or_copy(f, a_dir / name)
            url = f"./assets/{name}"
        manifest.append({"id": meta["id"], "url": url, "meta": _runtime_meta(meta)})
    tpl = (RUNTIME / "index.html").read_text()
    rep = {
        "TITLE": html.escape(plan.get("title") or ""),
        "THEME": _json_for_script(theme or {}),
        "PLAN": _json_for_script(plan),
        "SECTIONS": _json_for_script(mods),
        "ASSETS": _json_for_script(manifest),
        "NOSCRIPT": _noscript(plan),
    }
    # one pass, so placeholder-like text inside the JSON is never replaced again
    out = re.sub(r"__(TITLE|THEME|PLAN|SECTIONS|ASSETS|NOSCRIPT)__", lambda m: rep[m.group(1)], tpl)
    index = dist / "index.html"
    index.write_text(out)
    return index


# ------------------------------------------------------------------------------------- stills
def _dist_of(site_dir: Path) -> Path:
    p = Path(site_dir)
    if p.is_file():
        return p.parent
    return p / "dist" if (p / "dist" / "index.html").is_file() else p


def _route(dist: Path, blocked: list[str]):
    root = dist.resolve()

    def handler(route):
        url = route.request.url
        if not url.startswith(ORIGIN + "/"):
            blocked.append(url)
            return route.abort()
        rel = url[len(ORIGIN) + 1:].split("?", 1)[0].split("#", 1)[0] or "index.html"
        from urllib.parse import unquote
        f = (root / unquote(rel)).resolve()
        if root not in f.parents and f != root or not f.is_file():
            return route.fulfill(status=404, body="not found")
        ctype = {".js": "text/javascript", ".mjs": "text/javascript", ".wasm": "application/wasm",
                 ".glb": "model/gltf-binary", ".json": "application/json",
                 ".html": "text/html; charset=utf-8"}.get(f.suffix) or mimetypes.guess_type(f.name)[0] \
            or "application/octet-stream"
        return route.fulfill(status=200, body=f.read_bytes(), headers={"content-type": ctype})
    return handler


# Measured after each seek: the camera the section's update left (window.__cameraState from the
# runtime, null when the runtime lacks it), the on-screen rect of each visible hotspot (dot and
# card) and of the copy column (#copy, and the union of its visible text children).
_MEASURE_JS = """() => {
  const R = (el) => { const r = el.getBoundingClientRect();
    return {x0: r.left, y0: r.top, x1: r.right, y1: r.bottom}; };
  const vis = (el) => { const cs = getComputedStyle(el);
    return cs.display !== 'none' && cs.visibility !== 'hidden'
      && (el.checkVisibility ? el.checkVisibility() : true); };
  let camera = null;
  try { camera = typeof window.__cameraState === 'function' ? window.__cameraState() : null; }
  catch (e) { camera = null; }
  const hotspots = [];
  for (const el of document.querySelectorAll('.hs')) {
    if (!vis(el)) continue;
    const op = parseFloat(el.style.opacity || getComputedStyle(el).opacity || '1');
    if (!(op > 0.01)) continue;
    const dot = el.querySelector('.hs-dot'), card = el.querySelector('.hs-card');
    const b = el.querySelector('b');
    hotspots.push({label: b ? b.textContent : '', opacity: op,
                   dot: R(dot || el), card: card ? R(card) : null});
  }
  const copy = document.getElementById('copy');
  let panel = null, text = null;
  if (copy && vis(copy)) {
    panel = R(copy);
    for (const c of copy.querySelectorAll('#kicker, #heading, #body, #aside, h1, h2, p')) {
      if (!vis(c) || !c.textContent.trim()) continue;
      if (parseFloat(getComputedStyle(c).opacity) <= 0.05) continue;
      const r = R(c);
      if (r.x1 - r.x0 < 1 || r.y1 - r.y0 < 1) continue;
      text = text ? {x0: Math.min(text.x0, r.x0), y0: Math.min(text.y0, r.y0),
                     x1: Math.max(text.x1, r.x1), y1: Math.max(text.y1, r.y1)} : r;
    }
  }
  return {camera, hotspots, copy: {panel, text},
          viewport: {w: innerWidth, h: innerHeight}};
}"""


def render_stills(site_dir: Path, shots: list[tuple[str, float]], out_dir: Path, w: int = 1600,
                  h: int = 900, timeout_s: float = 120) -> tuple[list[Path], list[dict]]:
    """Render [(section_id, p)] to out_dir/<section>_<p>.png. site_dir may be the site folder
    (with dist/), the dist folder or its index.html. Returns the paths (in shot order) and one
    dict per shot: section, p, globalP, path, ms (seek + screenshot), info (renderer.info of the
    scene pass: calls, triangles, points, lines; frame_calls/frame_triangles incl. post passes;
    geometries, textures, programs, post), errors (section/asset/page errors and blocked
    requests that appeared since the previous shot; the first shot also carries load errors) and
    console (console errors/warnings, same scheme), camera / hotspots / copy / viewport (measured
    after the seek, see _MEASURE_JS). Raises RuntimeError when the page never gets
    ready and ValueError for an unknown section id."""
    from playwright.sync_api import sync_playwright
    dist = _dist_of(site_dir)
    if not (dist / "index.html").is_file():
        raise FileNotFoundError(f"no index.html in {dist}")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    rows: list[dict] = []
    with sync_playwright() as pw:
        b = pw.chromium.launch(args=CHROMIUM_ARGS)
        try:
            ctx = b.new_context(viewport={"width": w, "height": h}, device_scale_factor=1)
            blocked: list[str] = []
            ctx.route("**/*", _route(dist, blocked))
            pg = ctx.new_page()
            page_errors: list[str] = []
            console: list[str] = []
            pg.on("pageerror", lambda e: page_errors.append(f"pageerror: {e}"))
            pg.on("console", lambda m: console.append(f"{m.type}: {m.text}")
                  if m.type in ("error", "warning") else None)
            t0 = time.monotonic()
            pg.goto(ORIGIN + "/index.html?capture=1")
            try:
                pg.wait_for_function("window.__ready === true", timeout=timeout_s * 1000)
            except Exception as e:  # noqa: BLE001 - module syntax errors stop the whole runtime
                raise RuntimeError("page did not get ready: " + "; ".join(page_errors + console or [str(e)]))
            if page_errors and not pg.evaluate("typeof window.__seekSection === 'function'"):
                raise RuntimeError("runtime failed: " + "; ".join(page_errors))
            pg.evaluate("document.fonts ? document.fonts.ready.then(() => 1) : 1")
            load_ms = round((time.monotonic() - t0) * 1000)
            known = [s["id"] for s in pg.evaluate("window.__sections || []")]
            for sid, _p in shots:
                if sid not in known:
                    raise ValueError(f"unknown section {sid!r} (have {known})")
            n_err = n_con = n_blk = n_pe = 0
            for k, (sid, p) in enumerate(shots):
                t = time.monotonic()
                inf = pg.evaluate("([id, p]) => window.__seekSection(id, p)", [sid, float(p)])
                safe = re.sub(r"[^A-Za-z0-9_-]", "_", sid)
                path = out_dir / f"{safe}_{float(p):.3f}.png"
                path.write_bytes(pg.screenshot(type="png"))
                ms = round((time.monotonic() - t) * 1000)
                try:
                    meas = pg.evaluate(_MEASURE_JS)
                except Exception as e:  # noqa: BLE001 - a measurement must not stop the stills
                    meas = {"camera": None, "hotspots": None, "copy": None, "error": str(e)[:200]}
                errs = pg.evaluate("window.__errors")
                new = [f"{e['section']} {e['phase']}: {e['error']}" for e in errs[n_err:]]
                new += page_errors[n_pe:] + [f"blocked request: {u}" for u in blocked[n_blk:]]
                n_err, n_pe, n_blk = len(errs), len(page_errors), len(blocked)
                con, n_con = console[n_con:], len(console)
                info = {k2: v for k2, v in inf.items() if k2 not in ("section", "p", "globalP")}
                row = {"section": sid, "p": float(p), "globalP": inf.get("globalP"), "path": str(path),
                       "ms": ms, "info": info, "errors": new, "console": con,
                       "camera": meas.get("camera"), "hotspots": meas.get("hotspots"),
                       "copy": meas.get("copy"), "viewport": meas.get("viewport") or {"w": w, "h": h}}
                if k == 0:
                    row["load_ms"] = load_ms
                rows.append(row)
                paths.append(path)
        finally:
            b.close()
    return paths, rows


# ------------------------------------------------------------------------------------- checks
def _strip(src: str) -> str:
    code = re.sub(r"/\*.*?\*/", " ", src, flags=re.S)
    code = re.sub(r"(?<![:\\])//[^\n]*", " ", code)
    return re.sub(r"(['\"`])(?:\\.|(?!\1).)*\1", "''", code, flags=re.S)


def check_section(src: str) -> list[str]:
    """Static problems of one section module (§5.2): must `export default {id?, setup?, update,
    teardown?}`; banned APIs (randomness, clocks, timers, rAF, network, imports, loaders,
    renderer settings, window/storage, eval); size limit; `node --check` as an ES module."""
    if not src or not src.strip():
        return ["empty source"]
    bad = []
    code = _strip(src)
    if not re.search(r"\bexport\s+default\b", code):
        bad.append("must `export default { setup(ctx), update(ctx, p), teardown(ctx) }`")
    if not re.search(r"\bupdate\s*\(|\bupdate\s*:", code):
        bad.append("default export must have update(ctx, p)")
    for pat, what in BANNED:
        if re.search(pat, code, flags=re.M):
            bad.append(f"uses {what}")
    if len(src) > MAX_SECTION_CHARS:
        bad.append(f"too long ({len(src)} chars, limit {MAX_SECTION_CHARS})")
    node = shutil.which("node")
    if node:
        with tempfile.NamedTemporaryFile("w", suffix=".mjs", delete=False) as f:
            f.write(src)
            tmp = f.name
        try:
            r = subprocess.run([node, "--check", tmp], capture_output=True, text=True, timeout=30)
            if r.returncode != 0:
                msg = [x for x in (r.stderr or r.stdout).strip().splitlines() if x.strip()]
                bad.append("syntax error: " + " | ".join(msg)[-400:])
        finally:
            Path(tmp).unlink(missing_ok=True)
    return bad
