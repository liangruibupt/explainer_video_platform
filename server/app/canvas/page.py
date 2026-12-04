"""Shared core of the Canvas agent pipeline (docs/CANVAS_AGENTS_CONTRACT.md §4).

Every part builds pages and renders stills through these functions, so the page shell, the
static checks and the still renderer are the same for the design sample, the scene
sub-agents, the global review and the final capture.

build_page(...)      -> HTML string of a page that draws the given scenes (all, or a subset)
write_page(d, html)  -> writes it next to the job's clip_<id>/ folders, returns the path
render_stills(...)   -> PNGs of chosen global frames + the JS errors each frame raised
check_js(src)        -> static problems of one draw() / kit source (empty list = ok)
contact_sheet(...)   -> one JPEG grid of many stills (for one vision call)
scene_starts(frames) -> global start frame of every scene
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

FPS = 30
DEFAULT_THEME = {"bg": "#141210", "ink": "#f4ede4", "dim": "#9a8f85", "accent": "#e0603f",
                 "accent2": "#7fb0c8", "font": '"Noto Sans CJK SC","PingFang SC",sans-serif'}

# Banned in draw() and kit code: anything that makes a frame depend on more than f.
BANNED = [
    (r"\brequestAnimationFrame\b", "requestAnimationFrame"),
    (r"\bsetTimeout\b|\bsetInterval\b", "timers"),
    (r"\bDate\b", "Date"),
    (r"\bperformance\b", "performance"),
    (r"\bMath\.random\b", "Math.random (use T.k.rand(seed))"),
    (r"\bfetch\b|\bXMLHttpRequest\b|\bimport\s*\(", "network"),
    (r"\bdocument\b|\bwindow\b|\blocalStorage\b", "DOM/global access"),
    (r"\bnew\s+Image\b", "loading images"),
    (r"\beval\b|\bFunction\s*\(", "eval"),
]

SHELL = """<!doctype html>
<html><head><meta charset="utf-8"><style>html,body{margin:0;background:#141210;overflow:hidden}
canvas{display:block}</style></head><body><canvas id="c" width="__W__" height="__H__"></canvas>
<script>
const DUR = __DUR__; const FPS = 30; const W = __W__, H = __H__;
const T = __THEME__;
T.style = __STYLE__;
T.beats = __BEATS__;
const ctx = document.getElementById('c').getContext('2d');
const BG = __BG__;
const IMGS = __IMGS__;
window.__errors = [];
const loadImg = (src) => new Promise((ok) => { const im = new Image();
  im.onload = () => ok(im); im.onerror = () => ok(null); im.src = src; });
T.img = {};
const bgReady = Promise.all([
  BG ? loadImg(BG).then((im) => { if (im) T.bg_img = im; }) : null,
  ...Object.entries(IMGS).map(([k, src]) => loadImg(src).then((im) => { if (im) T.img[k] = im; })),
]);
// ---- design kit (design/kit.js): function makeKit(T) { ...; return {...} }
__KIT__
T.k = (typeof makeKit === 'function') ? makeKit(T) : {};
const SCENES = [
__SCENES__
];
const CLIPS = __CLIPS__;
T.clip = {};
for (const [k, n] of Object.entries(CLIPS)) {
  T.clip[k] = { n, frame: (i) => loadImg(`clip_${k}/${String(Math.min(Math.max(i, 0), n - 1) + 1).padStart(5, '0')}.jpg`) };
}
function paintBg() {
  ctx.fillStyle = T.bg; ctx.fillRect(0, 0, W, H);
  if (T.bg_img) ctx.drawImage(T.bg_img, 0, 0, W, H);
}
function fallback(ctx, f, n, W, H, T, title) {
  ctx.fillStyle = T.bg_img ? '#3a2a1c' : T.ink; ctx.font = `600 ${Math.round(H*0.06)}px ${T.font}`;
  ctx.textAlign = 'center'; ctx.globalAlpha = Math.min(1, f / 15);
  ctx.fillText(title, W/2, H*0.42); ctx.globalAlpha = 1; ctx.textAlign = 'left';
}
window.seek = async (frame) => {
  await bgReady;
  let start = 0, i = 0;
  while (i < DUR.length - 1 && frame >= start + DUR[i]) { start += DUR[i]; i++; }
  const f = Math.min(frame - start, DUR[i] - 1), n = DUR[i];
  const sc = SCENES[i];
  const cl = T.clip[sc.id];
  T.clipFrame = cl ? await cl.frame(f) : null;
  T.scene = sc.id; T.sceneBeats = T.beats[sc.id] || [];
  ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.globalAlpha = 1;
  paintBg();
  if (T.clipFrame) ctx.drawImage(T.clipFrame, 0, 0, W, H);
  ctx.save();
  try {
    if (!sc.draw) throw new Error('no draw() for this scene');
    sc.draw(ctx, f, n, W, H, T);
  } catch (e) {
    window.__errors.push({scene: sc.id, frame, f, error: String(e && e.message || e)});
    ctx.restore(); ctx.save(); ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.globalAlpha = 1;
    paintBg(); if (T.clipFrame) ctx.drawImage(T.clipFrame, 0, 0, W, H);
    fallback(ctx, f, n, W, H, T, sc.title);
  }
  ctx.restore();
};
</script></body></html>
"""


def scene_starts(frames: list[int]) -> list[int]:
    out, t = [], 0
    for n in frames:
        out.append(t)
        t += n
    return out


def beats_by_scene(beats: list[dict]) -> dict:
    """beats.json rows -> {scene_id: [{word, cue, frame}]} as exposed to draw() as T.sceneBeats."""
    out: dict = {}
    for b in beats or []:
        out.setdefault(b["scene"], []).append({"word": b["word"], "cue": b.get("cue", ""),
                                               "frame": int(b["frame"])})
    return out


def build_page(scenes: list[dict], frames: list[int], codes: dict, width: int, height: int, *,
               kit_js: str = "", theme: dict | None = None, style: dict | None = None,
               beats: list[dict] | None = None, bg_data_url: str = "",
               images: dict | None = None, clips: dict | None = None) -> str:
    """scenes/frames: the scenes this page draws, in order (a subset is fine: a sub-agent
    renders only its own group). codes: {scene_id: draw() source or None}; None or a missing
    id draws the title-card fallback. kit_js: design/kit.js. style: design/style.json, exposed
    as T.style. beats: beats.json rows. images: {scene_id: data URL}. clips: {scene_id: n}."""
    th = dict(DEFAULT_THEME, **((style or {}).get("theme") or {}), **(theme or {}))
    blocks = []
    for s in scenes:
        src = codes.get(s["id"])
        title = json.dumps(s.get("title") or s["id"], ensure_ascii=False)
        body = f"(() => {{ {src}\n return draw; }})()" if src else "null"
        blocks.append(f"{{id: {json.dumps(s['id'])}, title: {title}, draw: {body}}}")
    sub_clips = {k: v for k, v in (clips or {}).items() if any(s["id"] == k for s in scenes)}
    rep = {
        "__W__": str(width), "__H__": str(height), "__DUR__": json.dumps(list(frames)),
        "__THEME__": json.dumps(th, ensure_ascii=False),
        "__STYLE__": json.dumps(style or {}, ensure_ascii=False),
        "__BEATS__": json.dumps(beats_by_scene(beats or []), ensure_ascii=False),
        "__BG__": json.dumps(bg_data_url), "__IMGS__": json.dumps(images or {}),
        "__CLIPS__": json.dumps(sub_clips), "__KIT__": kit_js or "",
        "__SCENES__": ",\n".join(blocks),
    }
    html = SHELL
    for k in ("__W__", "__H__", "__DUR__", "__THEME__", "__STYLE__", "__BEATS__", "__BG__",
              "__IMGS__", "__CLIPS__"):
        html = html.replace(k, rep[k])
    # code last, so text inside scene code is never mistaken for a placeholder
    return html.replace("__KIT__", rep["__KIT__"], 1).replace("__SCENES__", rep["__SCENES__"], 1)


def write_page(d: Path, html: str, name: str = "") -> Path:
    """Write a page into the job dir (clip frames are loaded relative to it). name='' picks a
    unique scratch name under d/.pages/; the caller passes 'index.html' for the final page."""
    d = Path(d)
    if name:
        p = d / name
    else:
        (d / ".pages").mkdir(exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix="p_", suffix=".html", dir=d / ".pages")
        Path(tmp).unlink()
        p = Path(tmp)
    p.write_text(html)
    return p


def render_stills(page: Path, frames: list[int], out_dir: Path, width: int, height: int,
                  prefix: str = "f") -> tuple[list[Path], list[dict]]:
    """Seek the page to each global frame and save a PNG (out_dir/<prefix>_<frame>.png).
    Returns (paths in the order of frames, the draw() errors window.__errors collected).
    One browser per call; a page that fails to load raises RuntimeError."""
    from playwright.sync_api import sync_playwright
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    with sync_playwright() as p:
        b = p.chromium.launch()
        try:
            pg = b.new_page(viewport={"width": width, "height": height})
            page_errors = []
            pg.on("pageerror", lambda e: page_errors.append(str(e)))
            pg.goto(Path(page).resolve().as_uri())
            try:
                pg.wait_for_function('typeof window.seek === "function"', timeout=15000)
            except Exception as e:  # noqa: BLE001 - a syntax error stops the whole script
                raise RuntimeError("page did not load: " + "; ".join(page_errors or [str(e)]))
            pg.evaluate("document.fonts ? document.fonts.ready : null")
            for fr in frames:
                pg.evaluate("f => window.seek(f)", int(fr))
                path = out_dir / f"{prefix}_{int(fr):05d}.png"
                path.write_bytes(pg.screenshot(type="png"))
                paths.append(path)
            errors = pg.evaluate("window.__errors")
        finally:
            b.close()
    return paths, errors


def check_js(src: str, kind: str = "draw") -> list[str]:
    """Static problems of one source. kind='draw': must define function draw(ctx, f, n, W, H, T).
    kind='kit': must define function makeKit(T). Runs node --check when node is installed."""
    bad = []
    if not src or not src.strip():
        return ["empty source"]
    if kind == "draw" and not re.search(r"function\s+draw\s*\(\s*ctx\s*,\s*f\s*,\s*n\s*,\s*W\s*,\s*H\s*,\s*T\s*\)", src):
        bad.append("must define function draw(ctx, f, n, W, H, T)")
    if kind == "kit" and not re.search(r"function\s+makeKit\s*\(\s*T\s*\)", src):
        bad.append("must define function makeKit(T)")
    code = re.sub(r"//[^\n]*|/\*.*?\*/", "", src, flags=re.S)
    code = re.sub(r"(['\"`])(?:\\.|(?!\1).)*\1", "''", code, flags=re.S)  # drop string bodies
    for pat, what in BANNED:
        if re.search(pat, code):
            bad.append(f"uses {what}")
    if len(src) > 40000:
        bad.append(f"too long ({len(src)} chars, limit 40000)")
    node = shutil.which("node")
    if node:
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
            f.write(src)
            tmp = f.name
        try:
            r = subprocess.run([node, "--check", tmp], capture_output=True, text=True, timeout=30)
            if r.returncode != 0:
                msg = (r.stderr or r.stdout).strip().splitlines()
                bad.append("syntax error: " + " | ".join(x for x in msg if x.strip())[-400:])
        finally:
            Path(tmp).unlink(missing_ok=True)
    return bad


CJK_FONTS = (  # first one that exists labels the contact sheets (Chinese beat words)
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "C:/Windows/Fonts/msyh.ttc",
)


def cjk_font_path() -> str | None:
    """A font file that can draw Chinese: env EVP_CJK_FONT, a known CJK file, then
    `fc-match :lang=zh`; None when the machine has none."""
    cands = [os.environ.get("EVP_CJK_FONT") or "", *CJK_FONTS]
    fc = shutil.which("fc-match")
    if fc:
        try:
            cands.append(subprocess.run([fc, "-f", "%{file}", ":lang=zh"], capture_output=True,
                                        text=True, timeout=5).stdout.strip())
        except (OSError, subprocess.SubprocessError):
            pass
    return next((c for c in cands if c and Path(c).is_file()), None)


def label_font(size: int = 15):
    """PIL font for contact-sheet labels: the CJK font of cjk_font_path(), else PIL's default
    font (Chinese then shows as boxes)."""
    from PIL import ImageFont
    p = cjk_font_path()
    if p:
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            pass
    return ImageFont.load_default()


def contact_sheet(paths: list[Path], cols: int = 4, cell_w: int = 480,
                  labels: list[str] | None = None) -> bytes:
    """One JPEG grid of the given stills, each scaled to cell_w wide, optional label above
    (drawn with a CJK font when the machine has one, see label_font)."""
    import io

    from PIL import Image, ImageDraw
    ims = [Image.open(p).convert("RGB") for p in paths]
    if not ims:
        raise ValueError("no stills")
    cell_h = round(cell_w * ims[0].height / ims[0].width)
    lab = 22 if labels else 0
    rows = (len(ims) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cell_w, rows * (cell_h + lab)), "#000000")
    dr = ImageDraw.Draw(sheet)
    font = label_font(15) if labels else None
    for k, im in enumerate(ims):
        x, y = (k % cols) * cell_w, (k // cols) * (cell_h + lab)
        sheet.paste(im.resize((cell_w, cell_h)), (x, y + lab))
        if labels:
            dr.text((x + 4, y + 2), labels[k][:60], fill="#ffffff", font=font)
    buf = io.BytesIO()
    sheet.save(buf, "JPEG", quality=85)
    return buf.getvalue()
