"""A minimal REAL stand-in for part C's app/site/page.py, for the live smoke of part D.

Same signatures as the contract (§5.2 / §5.3): build_page, render_stills, check_section. It
builds a no-build static page (three 0.178.0 via importmap, a small kit with the §5.1 API,
procedural scene elements from plan.scene.procedural, one ES module per section) and renders
it in Playwright Chromium with software WebGL (SwiftShader). Models are not supported (the
smoke plan is procedural only). Part C's real runtime replaces all of this.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

THREE_DIR = Path(os.environ.get("EVP_THREE_DIR") or
                 Path.home() / ".cache/explainer-video/remotion-base/node_modules/three")
ARGS = ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist",
        "--allow-file-access-from-files"]
BANNED = [(r"\bfetch\s*\(", "fetch"), (r"XMLHttpRequest", "XMLHttpRequest"),
          (r"\bimport\s*\(", "dynamic import()"), (r"Math\.random", "Math.random"),
          (r"\bDate\b", "Date"), (r"performance\.now", "performance.now"),
          (r"\bsetTimeout\b", "setTimeout"), (r"\bsetInterval\b", "setInterval"),
          (r"requestAnimationFrame", "requestAnimationFrame"), (r"\beval\s*\(", "eval"),
          (r"new\s+Function\b", "Function"), (r"GLTFLoader|TextureLoader|\.load\s*\(", "loading assets"),
          (r"renderer\.set(Size|PixelRatio)|renderer\.(toneMapping|shadowMap)\s*=", "renderer settings")]


def available() -> bool:
    return (THREE_DIR / "build" / "three.module.js").is_file()


def check_section(src: str) -> list[str]:
    bad = []
    if not src or not src.strip():
        return ["empty source"]
    if not re.search(r"export\s+default\s*\{", src):
        bad.append("must `export default { id, setup(ctx), update(ctx, p), teardown(ctx) }`")
    for k in ("setup", "update", "teardown"):
        if not re.search(rf"\b{k}\s*\(", src):
            bad.append(f"missing {k}()")
    code = re.sub(r"//[^\n]*|/\*.*?\*/", "", src, flags=re.S)
    code = re.sub(r"(['\"`])(?:\\.|(?!\1).)*\1", "''", code, flags=re.S)
    bad += [f"uses {w}" for p, w in BANNED if re.search(p, code)]
    node = shutil.which("node")
    if node:
        with tempfile.NamedTemporaryFile("w", suffix=".mjs", delete=False) as f:
            f.write(src)
        try:
            r = subprocess.run([node, "--check", f.name], capture_output=True, text=True, timeout=30)
            if r.returncode:
                bad.append("syntax error: " + " | ".join((r.stderr or r.stdout).strip().splitlines())[-400:])
        finally:
            Path(f.name).unlink(missing_ok=True)
    return bad


FALLBACK = """export default { id: "__ID__", setup(ctx) {}, update(ctx, p) {
  ctx.kit.camPath(ctx.section.camera && ctx.section.camera.keys || [], p, "easeInOutCubic");
  ctx.kit.textIn(ctx.dom.heading, p, 0); ctx.kit.textIn(ctx.dom.body, p, 0.05); }, teardown(ctx) {} };
"""

HTML = """<!doctype html><html><head><meta charset="utf-8"><title>__TITLE__</title>
<style>
html,body{margin:0;height:100%;overflow:hidden;background:var(--bg);color:var(--ink);font-family:var(--fb)}
#gl{position:fixed;inset:0;width:100vw;height:100vh;display:block}
#col{position:fixed;top:0;bottom:0;width:34vw;padding:9vh 4vw;box-sizing:border-box;z-index:2;
 background:linear-gradient(var(--dir),color-mix(in srgb,var(--bg) 78%,transparent),transparent)}
#col.left{left:0;--dir:90deg} #col.right{right:0;--dir:270deg} #col.center{left:33vw;--dir:180deg;text-align:center}
#heading{font-family:var(--fh);font-size:var(--h2);line-height:1.15;margin:0 0 1.2rem;font-weight:700}
#body{font-size:var(--body);line-height:1.7;color:var(--ink);opacity:.92}
#aside{margin-top:1.4rem;font-size:var(--label);color:var(--dim)}
.hs{position:fixed;z-index:3;pointer-events:none;font-size:var(--label);color:var(--ink)}
.hs .dot{position:absolute;left:-5px;top:-5px;width:10px;height:10px;border-radius:50%;background:var(--accent)}
.hs .card{position:absolute;left:14px;top:-10px;white-space:nowrap;background:color-mix(in srgb,var(--bg) 80%,transparent);
 padding:4px 8px;border-left:2px solid var(--accent)} .hs b{display:block;color:var(--accent)}
table.spec{border-collapse:collapse;width:100%} table.spec td{padding:4px 0;border-bottom:1px solid color-mix(in srgb,var(--dim) 40%,transparent)}
table.spec td:last-child{text-align:right;color:var(--ink)}
</style>
<script type="importmap">{"imports":{"three":"./vendor/three/three.module.js"}}</script>
</head><body><canvas id="gl"></canvas>
<div id="col"><h2 id="heading"></h2><div id="body"></div><div id="aside"></div></div>
<script id="plan" type="application/json">__PLAN__</script>
<script id="theme" type="application/json">__THEME__</script>
<script type="module" src="./site.js"></script></body></html>"""

KIT = r"""import * as THREE from 'three';
const EASE = {linear: t => t, easeInOutCubic: t => t < .5 ? 4*t*t*t : 1 - Math.pow(-2*t + 2, 3)/2,
  easeOutCubic: t => 1 - Math.pow(1 - t, 3), easeInOutSine: t => -(Math.cos(Math.PI*t) - 1)/2,
  easeOutQuart: t => 1 - Math.pow(1 - t, 4), easeInCubic: t => t*t*t};
const clamp = t => Math.max(0, Math.min(1, t));
export function makeKit(ctx) {
  const {scene, camera, theme} = ctx;
  const moods = theme.moods || {};
  const mood = m => moods[m] || moods[theme.mood_default] || Object.values(moods)[0] || {};
  const v3 = a => new THREE.Vector3(a[0], a[1], a[2]);
  let rig = null, ground = null;
  const hs = [];
  const kit = {
    ease(name, t) { return (EASE[name] || EASE.easeInOutCubic)(clamp(t)); },
    reveal(p, at, dur) { return kit.ease('easeOutCubic', (p - at) / Math.max(1e-3, dur || .15)); },
    lookAt(t) { camera.lookAt(v3(t)); },
    camPath(keys, p, ease) {
      if (!keys || !keys.length) return null;
      const q = kit.ease(ease || 'easeInOutCubic', p);
      let a = keys[0], b = keys[keys.length - 1];
      for (let i = 0; i < keys.length - 1; i++) if (q >= keys[i].p && q <= keys[i+1].p) { a = keys[i]; b = keys[i+1]; break; }
      const t = b.p > a.p ? clamp((q - a.p) / (b.p - a.p)) : 0;
      const pos = v3(a.pos).lerp(v3(b.pos), t), tg = v3(a.target).lerp(v3(b.target), t);
      const fov = (a.fov || 35) + ((b.fov || 35) - (a.fov || 35)) * t;
      camera.position.copy(pos); camera.fov = fov; camera.updateProjectionMatrix(); camera.lookAt(tg);
      return {pos, target: tg, fov};
    },
    lightRig(m) {
      const L = mood(m).light || {};
      if (rig) scene.remove(rig);
      rig = new THREE.Group();
      const key = new THREE.DirectionalLight(L.key || '#ffffff', L.key_intensity ?? 2.5);
      key.position.copy(v3(L.key_dir || [4, 6, 3])); rig.add(key);
      const fill = new THREE.DirectionalLight(L.fill || '#8899ff', L.fill_intensity ?? .6);
      fill.position.set(-5, 3, 4); rig.add(fill);
      const rim = new THREE.DirectionalLight(L.rim || '#ffffff', L.rim_intensity ?? 1);
      rim.position.set(0, 4, -8); rig.add(rim);
      rig.add(new THREE.AmbientLight('#ffffff', L.ambient ?? .25));
      scene.add(rig); return rig;
    },
    envMap(m) { const e = mood(m).env || {}; const h = new THREE.HemisphereLight(
      (mood(m).sky || {}).top || '#ffffff', (mood(m).ground || {}).color || '#222222', (e.intensity ?? .8) * .6);
      if (rig) rig.add(h); return h; },
    fog(m) { const f = mood(m).fog; scene.fog = f ? new THREE.Fog(f.color, f.near, f.far) : null;
      const s = mood(m).sky || {}; const c = document.createElement('canvas'); c.width = 2; c.height = 256;
      const g = c.getContext('2d'); const gr = g.createLinearGradient(0, 0, 0, 256);
      gr.addColorStop(0, s.top || theme.palette.bg); gr.addColorStop(1, s.bottom || s.top || theme.palette.bg);
      g.fillStyle = gr; g.fillRect(0, 0, 2, 256); const tx = new THREE.CanvasTexture(c);
      tx.colorSpace = THREE.SRGBColorSpace; scene.background = tx; },
    ground(kind) {
      if (ground) scene.remove(ground);
      const G = mood().ground || {}; kind = kind || G.kind || 'plane';
      if (kind === 'none') { ground = null; return null; }
      if (kind === 'grid') ground = new THREE.GridHelper(200, 200, G.color || '#ffffff', G.color || '#888888');
      else { ground = new THREE.Mesh(new THREE.PlaneGeometry(400, 400), new THREE.MeshStandardMaterial(
        {color: G.color || '#222222', roughness: G.roughness ?? .8})); ground.rotation.x = -Math.PI/2; }
      scene.add(ground); return ground;
    },
    bloom(s) { ctx.post.bloom = s; }, dof(f, a) { ctx.post.dof = [f, a]; },
    partWorldPos(asset, part) { return Array.isArray(part) ? v3(part) : new THREE.Vector3(); },
    highlight() {}, explode() {},
    hotspot(part, label, text) {
      const el = document.createElement('div'); el.className = 'hs';
      el.innerHTML = '<div class="dot"></div><div class="card"><b></b><span></span></div>';
      el.querySelector('b').textContent = label || ''; el.querySelector('span').textContent = text || '';
      document.body.appendChild(el); const at = Array.isArray(part) ? v3(part) : new THREE.Vector3();
      const h = {el, show(a) { camera.updateMatrixWorld(); const s = at.clone().project(camera);
        el.style.left = ((s.x + 1) / 2 * innerWidth) + 'px'; el.style.top = ((1 - s.y) / 2 * innerHeight) + 'px';
        el.style.opacity = s.z < 1 ? clamp(a) : 0; }, remove() { el.remove(); }};
      hs.push(h); h.show(0); return h;
    },
    textIn(el, p, at) { if (!el) return; const a = kit.reveal(p, at || 0, .18);
      el.style.opacity = a; el.style.transform = `translateY(${(1 - a) * 24}px)`; },
    specTable(el, rows, p) { if (!el) return; el.innerHTML = '<table class="spec">' + (rows || []).map((r, i) =>
      `<tr style="opacity:${kit.reveal(p, .1 + i * .08, .12)}"><td>${r.k}</td><td>${r.v}</td></tr>`).join('') + '</table>'; },
    rand(seed) { let s = (seed >>> 0) || 1; return () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; }; },
  };
  return kit;
}
"""

SITE = r"""import * as THREE from 'three';
import { makeKit } from './kit.js';
import MODS from './sections.js';
window.__errors = [];
addEventListener('error', e => window.__errors.push(String(e.message || e)));
const plan = JSON.parse(document.getElementById('plan').textContent);
const theme = JSON.parse(document.getElementById('theme').textContent);
const pal = theme.palette || {}, ty = theme.type || {}, font = theme.font || {};
const R = document.documentElement.style;
for (const [k, v] of Object.entries(pal)) R.setProperty('--' + k, v);
R.setProperty('--fh', font.head || 'sans-serif'); R.setProperty('--fb', font.body || 'sans-serif');
for (const [k, v] of Object.entries(ty)) R.setProperty('--' + k, v + 'rem');
const col = document.getElementById('col'); col.className = theme.layout || 'left';
const renderer = new THREE.WebGLRenderer({canvas: document.getElementById('gl'), antialias: true, preserveDrawingBuffer: true});
renderer.setPixelRatio(1); renderer.setSize(innerWidth, innerHeight, false);
renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.outputColorSpace = THREE.SRGBColorSpace;
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(35, innerWidth / innerHeight, 0.05, 2000);
const ctx = {THREE, scene, camera, renderer, theme, plan, section: null, assets: {}, post: {},
  dom: {heading: document.getElementById('heading'), body: document.getElementById('body'), aside: document.getElementById('aside')}};
ctx.kit = makeKit(ctx);
const rnd = ctx.kit.rand(7);
for (const pr of (plan.scene && plan.scene.procedural) || []) {
  if (pr.kind === 'grid') scene.add(new THREE.GridHelper(80, 80, pal.dim || '#888', pal.dim || '#444'));
  else if (pr.kind === 'particles') { const n = 1500, a = new Float32Array(n * 3);
    for (let i = 0; i < n * 3; i += 3) { a[i] = (rnd() - .5) * 60; a[i+1] = rnd() * 20; a[i+2] = (rnd() - .5) * 60; }
    const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.BufferAttribute(a, 3));
    scene.add(new THREE.Points(g, new THREE.PointsMaterial({color: pal.accent2 || '#fff', size: .06}))); }
  else if (pr.kind === 'terrain') { const g = new THREE.PlaneGeometry(120, 120, 120, 120); const p = g.attributes.position;
    for (let i = 0; i < p.count; i++) p.setZ(i, Math.sin(p.getX(i) * .15) * Math.cos(p.getY(i) * .12) * 1.6);
    g.computeVertexNormals(); const m = new THREE.Mesh(g, new THREE.MeshStandardMaterial({color: pal.dim || '#555', roughness: .95}));
    m.rotation.x = -Math.PI / 2; m.position.y = -.01; scene.add(m); }
}
const secs = plan.sections || [];
const ready = new Set(); let cur = -1;
function enter(i) {
  if (cur === i) return;
  if (cur >= 0) try { MODS[cur].teardown(ctx); } catch (e) { window.__errors.push(secs[cur].id + ': ' + e); }
  cur = i; const s = secs[i]; ctx.section = s;
  ctx.dom.heading.textContent = s.heading || ''; ctx.dom.body.textContent = s.body || ''; ctx.dom.aside.innerHTML = '';
  const m = s.mood || theme.mood_default;
  ctx.kit.lightRig(m); ctx.kit.envMap(m); ctx.kit.fog(m); ctx.kit.ground();
  if (!ready.has(i)) { ready.add(i); try { MODS[i].setup(ctx); } catch (e) { window.__errors.push(s.id + ' setup: ' + e); } }
}
function show(i, p) {
  enter(i);
  try { MODS[i].update(ctx, p); } catch (e) { window.__errors.push(secs[i].id + ' update: ' + e); }
  renderer.render(scene, camera);
  return {triangles: renderer.info.render.triangles, calls: renderer.info.render.calls};
}
window.__seek = g => { const n = secs.length, i = Math.min(n - 1, Math.floor(g * n)); return show(i, Math.min(1, g * n - i)); };
window.__shot = (id, p) => { const before = window.__errors.length; const i = secs.findIndex(s => s.id === id);
  const info = show(i, p); return {section: id, p, ...info, errors: window.__errors.slice(before)}; };
window.__ready = true;
"""


def build_page(site_dir: Path, plan: dict, theme: dict, sections: dict, assets: list) -> Path:
    dist = Path(site_dir) / "dist"
    (dist / "sections").mkdir(parents=True, exist_ok=True)
    vend = dist / "vendor" / "three"
    vend.mkdir(parents=True, exist_ok=True)
    for f in ("three.module.js", "three.core.js"):
        shutil.copyfile(THREE_DIR / "build" / f, vend / f)
    imports, names = [], []
    for k, s in enumerate(plan.get("sections") or []):
        src = sections.get(s["id"]) or FALLBACK.replace("__ID__", s["id"])
        (dist / "sections" / f"m{k}.js").write_text(src)
        imports.append(f"import m{k} from './sections/m{k}.js';")
        names.append(f"m{k}")
    (dist / "sections.js").write_text("\n".join(imports) + f"\nexport default [{', '.join(names)}];\n")
    (dist / "kit.js").write_text(KIT)
    (dist / "site.js").write_text(SITE)
    safe = lambda o: json.dumps(o, ensure_ascii=False).replace("</", "<\\/")  # noqa: E731
    html = (HTML.replace("__TITLE__", str(plan.get("title") or "")).replace("__PLAN__", safe(plan))
            .replace("__THEME__", safe(theme)))
    (dist / "index.html").write_text(html)
    return dist / "index.html"


def render_stills(site_dir: Path, shots: list, out_dir: Path, w=1600, h=900):
    from playwright.sync_api import sync_playwright
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    index = Path(site_dir) / "dist" / "index.html"
    paths, infos = [], []
    with sync_playwright() as pw:
        b = pw.chromium.launch(args=ARGS)
        try:
            pg = b.new_page(viewport={"width": w, "height": h})
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
            pg.goto(index.resolve().as_uri())
            try:
                pg.wait_for_function("window.__ready === true", timeout=30000)
            except Exception as e:  # noqa: BLE001
                raise RuntimeError("page did not load: " + "; ".join(errs or [str(e)])[:800])
            pg.evaluate("document.fonts ? document.fonts.ready : null")
            for k, (sid, p) in enumerate(shots):
                n0 = len(errs)
                info = pg.evaluate("([s, p]) => window.__shot(s, p)", [sid, float(p)])
                path = out_dir / f"{k:02d}_{sid}_{int(round(p * 100)):03d}.png"
                path.write_bytes(pg.screenshot(type="png"))
                info["errors"] = list(info.get("errors") or []) + errs[n0:]
                paths.append(path)
                infos.append(info)
        finally:
            b.close()
    return paths, infos
