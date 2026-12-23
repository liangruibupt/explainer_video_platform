"""Assemble chapter renders into the 1080p master and the 2560x1440 final with ffmpeg."""
from __future__ import annotations

import subprocess
from pathlib import Path

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
MASTER = (1920, 1080)
FINAL = (2560, 1440)
CARD_COLOURS = ["0x1b1f3b", "0x2a1b3d", "0x14383a", "0x3d2a14", "0x1f3d1b", "0x3b1b2a"]
# film transition -> ffmpeg xfade transition (replaced by real effects in later issues)
XFADE = {"particle_dissolve": "pixelize", "push_through": "zoomin", "match_cut": "fade",
         "data_dissolve": "dissolve", "crossfade": "fade"}


def card_cmd(title: str, colour: str, seconds: float, out: Path, fps: int) -> list:
    """Titled colour card, used when a chapter has no render yet."""
    text = title.replace("\\", "").replace("'", "").replace(":", " ").replace("%", "")
    vf = f"drawtext=fontfile={FONT}:text='{text}':fontcolor=white:fontsize=64:x=(w-text_w)/2:y=(h-text_h)/2"
    return ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
            "-i", f"color=c={colour}:s={MASTER[0]}x{MASTER[1]}:r={fps}:d={seconds}",
            "-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out)]


def chapter_lengths(tl: dict) -> list:
    """Input length per chapter: its own duration plus the following transition, which xfade eats."""
    trs = {t["from"]: t["duration"] for t in tl["transitions"]}
    return [c["duration"] + trs.get(c["id"], 0.0) for c in tl["chapters"]]


def master_cmd(tl: dict, inputs: list, out: Path) -> list:
    """One ffmpeg command: normalise each chapter to length+tail, chain xfades, encode the master.

    Chapter i is padded (last frame held) or trimmed to duration_i + d_i, so the xfade of d_i at
    offset = end of chapter i keeps the total at exactly the sum of chapter durations."""
    fps = tl["fps"]
    lengths = chapter_lengths(tl)
    cmd = ["ffmpeg", "-y", "-v", "error"]
    for p in inputs:
        cmd += ["-i", str(p)]
    parts = []
    for i, ln in enumerate(lengths):
        parts.append(f"[{i}:v]scale={MASTER[0]}:{MASTER[1]},fps={fps},setsar=1,format=yuv420p,"
                     f"tpad=stop_mode=clone:stop_duration={ln:g},trim=duration={ln:g},"
                     f"setpts=PTS-STARTPTS[v{i}]")
    last, end = "v0", 0.0
    for i, tr in enumerate(tl["transitions"]):
        end += tl["chapters"][i]["duration"]
        name = f"x{i}"
        parts.append(f"[{last}][v{i + 1}]xfade=transition={XFADE[tr['type']]}:"
                     f"duration={tr['duration']:g}:offset={end:g}[{name}]")
        last = name
    cmd += ["-filter_complex", ";".join(parts), "-map", f"[{last}]", "-r", str(fps),
            "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p", str(out)]
    return cmd


def upscale_cmd(master: Path, out: Path, fps: int) -> list:
    vf = f"scale={FINAL[0]}:{FINAL[1]}:flags=lanczos,unsharp=5:5:0.5:5:5:0.0"
    return ["ffmpeg", "-y", "-v", "error", "-i", str(master), "-vf", vf, "-r", str(fps),
            "-c:v", "libx264", "-preset", "medium", "-crf", "17", "-pix_fmt", "yuv420p", str(out)]


def run(cmd: list) -> None:
    subprocess.run(cmd, check=True)


def assemble(tl: dict, home: Path) -> Path:
    """Build master + 2K final under home/final; missing chapter renders become colour cards."""
    final_dir, cards = home / "final", home / "cards"
    final_dir.mkdir(parents=True, exist_ok=True)
    cards.mkdir(parents=True, exist_ok=True)
    inputs = []
    for i, ch in enumerate(tl["chapters"]):
        render = home / "renders" / f"{ch['id']}.mp4"
        if render.exists():
            inputs.append(render)
            continue
        card = cards / f"{ch['id']}.mp4"
        run(card_cmd(f"{ch['id'].upper()}  {ch['title']}", CARD_COLOURS[i % len(CARD_COLOURS)],
                     ch["duration"], card, tl["fps"]))
        inputs.append(card)
    master, final = final_dir / "master_1080p.mp4", final_dir / "film_2k.mp4"
    run(master_cmd(tl, inputs, master))
    run(upscale_cmd(master, final, tl["fps"]))
    return final
