#!/usr/bin/env python3
"""Capture an HTML/Canvas/SVG/GSAP/p5.js animation frame by frame in headless Chromium.
Usage: capture_html.py page.html out.mp4 --frames N [--fps 30] [--size 1920x1080]
                       [--errors-out errors.json] [--start S] [--end E]
The page must define  window.seek = async (frame) => {...}  which draws exactly that
frame from the frame number alone (no requestAnimationFrame, no wall clock, no
Math.random without a seed). Frames are piped straight into ffmpeg (H.264, yuv420p).
--errors-out: after the last frame, write the page's window.__errors (draw() exceptions the
page recorded, e.g. the Canvas page shell's [{scene, frame, f, error}]) as JSON, one entry per
scene + message with its first frame and a count; [] when the page defines no __errors.
--start / --end: capture only frames S .. E-1 of the N-frame page (default 0 .. N), so a long
page can be captured in parallel chunks and concatenated losslessly (same encoder settings).
--image jpeg|png: how each frame leaves Chromium (default jpeg at quality 95: PNG encoding of a
textured 1080p frame costs ~3x the whole capture, and the H.264 encode at crf 18 is lossy anyway;
measured PSNR jpeg-vs-png path 50 dB).
Needs: pip install playwright && playwright install chromium; FFMPEG env or ffmpeg on PATH.
"""
import argparse, json, os, pathlib, shutil, subprocess
from playwright.sync_api import sync_playwright

ap = argparse.ArgumentParser(); ap.add_argument('page'); ap.add_argument('out')
ap.add_argument('--frames', type=int, required=True); ap.add_argument('--fps', type=int, default=30)
ap.add_argument('--size', default='1920x1080'); ap.add_argument('--errors-out')
ap.add_argument('--start', type=int, default=0); ap.add_argument('--end', type=int)
ap.add_argument('--image', choices=('jpeg', 'png'), default='jpeg')
a = ap.parse_args()
end = a.frames if a.end is None else min(a.end, a.frames)
if not 0 <= a.start < end:
    raise SystemExit(f'bad frame range {a.start}..{end} of {a.frames}')
w, h = map(int, a.size.split('x'))
FF = os.environ.get('FFMPEG') or shutil.which('ffmpeg')
enc = subprocess.Popen([FF, '-y', '-v', 'error', '-f', 'image2pipe', '-framerate', str(a.fps),
                        '-c:v', 'png' if a.image == 'png' else 'mjpeg', '-i', '-', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '18', a.out],
                       stdin=subprocess.PIPE)
with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(viewport={'width': w, 'height': h})
    pg.goto(pathlib.Path(a.page).resolve().as_uri())
    pg.wait_for_function('typeof window.seek === "function"')
    pg.evaluate('document.fonts ? document.fonts.ready : null')
    for f in range(a.start, end):
        pg.evaluate('f => window.seek(f)', f)
        enc.stdin.write(pg.screenshot(type='png') if a.image == 'png'
                        else pg.screenshot(type='jpeg', quality=95))
        if f % 150 == 0:
            print(f'frame {f}/{a.frames}')
    if a.errors_out:
        raw = pg.evaluate('Array.isArray(window.__errors) ? window.__errors : []') or []
        seen = {}
        for e in raw:
            key = (str(e.get('scene')), str(e.get('error')))
            if key in seen:
                seen[key]['count'] += 1
            else:
                seen[key] = dict(e, count=1)
        pathlib.Path(a.errors_out).write_text(json.dumps(list(seen.values()), ensure_ascii=False,
                                                         indent=1))
        if seen:
            print('draw() errors:', len(raw), 'in', sorted({k[0] for k in seen}))
    b.close()
enc.stdin.close(); enc.wait()
print('wrote', a.out, end - a.start, 'frames')
