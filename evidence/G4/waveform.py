"""Draw mix.wav's waveform with onsets (grey) and cuts before (red) / after (green) snapping.
Usage: waveform.py EVP_FILM_HOME out.png"""
import json, subprocess, sys
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw
home, out = Path(sys.argv[1]), sys.argv[2]
a = home / "audio"
raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(a / "mix.wav"), "-ac", "1", "-ar", "8000",
                      "-f", "s16le", "-"], capture_output=True, check=True).stdout
x = np.abs(np.frombuffer(raw, np.int16)) / 32768
W, H = 1800, 400
im = Image.new("RGB", (W, H), (10, 12, 24)); d = ImageDraw.Draw(im)
px = lambda t: int(t / 90 * (W - 1))
for o in json.loads((a / "beats.json").read_text())["onsets"]:
    d.line([(px(o), 0), (px(o), H)], fill=(40, 44, 64))
for i, c in enumerate(np.array_split(x, W)):
    h = int(c.max() * H * 0.9 / 2); d.line([(i, H // 2 - h), (i, H // 2 + h)], fill=(127, 216, 255))
for c in json.loads((a / "cuts.json").read_text()):
    d.line([(px(c["before"]), 0), (px(c["before"]), H // 2)], fill=(255, 90, 90), width=2)
    d.line([(px(c["after"]), H // 2), (px(c["after"]), H)], fill=(90, 255, 120), width=2)
for s in range(0, 91, 15):
    d.text((px(s) + 3, 3), f"{s}s", fill=(255, 255, 255))
im.save(out)
