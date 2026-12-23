"""Assemble chapter renders into the 1080p master and the graded 2560x1440 final with ffmpeg.

Chapter sources: code chapters come from $EVP_FILM_HOME/renders/<id>.mp4; AI chapters are built
from $EVP_FILM_HOME/ai/<shot>.mp4 (G1, ai_shots.ai_dir) (a titled colour card stands in for a missing clip).
Chapter 6 gets the particle overlay (renders/ch6_overlay.mp4) screen-blended on top and fades out
on its closing wide shot. Transitions are centred on G4's snapped cut list (audio/cuts.json).
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from app.film import ai_shots

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
MASTER = (1920, 1080)
FINAL = (2560, 1440)
CARD_COLOURS = ["0x1b1f3b", "0x2a1b3d", "0x14383a", "0x3d2a14", "0x1f3d1b", "0x3b1b2a"]
# film transition -> ffmpeg xfade transition
XFADE = {"particle_dissolve": "pixelize", "push_through": "zoomin", "match_cut": "fade",
         "data_dissolve": "dissolve", "crossfade": "fade"}
# per-pair override: the push through the "eye" at the end of chapter 5 is an iris opening
XFADE_PAIR = {("ch5", "ch6"): "circleopen"}
TITLE = "FROM THE BIG BANG TO AI"
SUBTITLE = "A 90 second journey"
END_TEXT = "THE STORY CONTINUES"
TITLE_SECONDS = 3.5
END_SECONDS = 4.0
OVERLAY_OPACITY = 0.65
FRAME_TOL = 2


def xfade_name(tr: dict) -> str:
    return XFADE_PAIR.get((tr["from"], tr["to"]), XFADE[tr["type"]])


def safe_text(s: str) -> str:
    return s.replace("\\", "").replace("'", "").replace(":", " ").replace("%", "")


def card_cmd(title: str, colour: str, seconds: float, out: Path, fps: int) -> list:
    """Titled colour card, used when a chapter or shot has no render yet."""
    vf = (f"drawtext=fontfile={FONT}:text='{safe_text(title)}':fontcolor=white:fontsize=64:"
          f"x=(w-text_w)/2:y=(h-text_h)/2")
    return ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
            "-i", f"color=c={colour}:s={MASTER[0]}x{MASTER[1]}:r={fps}:d={seconds}",
            "-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out)]


def cut_plan(tl: dict, cuts: list | None = None) -> list:
    """One entry per transition: start (output seconds), duration, mid (the cut), type, pair.

    Without a snapped list the transition starts at the chapter boundary. With G4's list the
    transition is centred on the snapped transition_mid, so the cut lands on the music onset."""
    mids = {c["id"]: c["after"] for c in (cuts or []) if c["kind"] == "transition_mid"}
    plan = []
    for i, tr in enumerate(tl["transitions"]):
        d = float(tr["duration"])
        key = f"{tr['from']}|{tr['to']}"
        mid = mids.get(key, tl["chapters"][i + 1]["start"] + d / 2)
        plan.append({"from": tr["from"], "to": tr["to"], "type": tr["type"], "duration": d,
                     "start": round(mid - d / 2, 3), "mid": round(mid, 3), "xfade": xfade_name(tr)})
    return plan


def chapter_lengths(tl: dict, plan: list | None = None) -> list:
    """Input length per chapter: from the previous transition's start to this one's end."""
    plan = plan or cut_plan(tl)
    total = float(tl["total_duration"])
    lens, prev = [], 0.0
    for i in range(len(tl["chapters"])):
        end = plan[i]["start"] + plan[i]["duration"] if i < len(plan) else total
        lens.append(round(end - prev, 3))
        prev = plan[i]["start"] if i < len(plan) else prev
    return lens


def check_cuts(plan: list, cuts: list, fps: int, tol: int = FRAME_TOL) -> list:
    """(pair, snapped time, assembled time, frames off, ok) for each transition cut."""
    snapped = {c["id"]: c["after"] for c in cuts if c["kind"] == "transition_mid"}
    rows = []
    for p in plan:
        key = f"{p['from']}|{p['to']}"
        want = snapped[key]
        got = round((p["start"] + p["duration"] / 2) * fps) / fps  # frame-quantised
        off = abs(got - want) * fps
        rows.append({"cut": key, "snapped": want, "assembled": round(got, 3),
                     "frames_off": round(off, 2), "ok": off <= tol})
    return rows


def shots_cmd(ch: dict, sources: list, overlay: Path | None, out: Path, fps: int) -> list:
    """Concatenate a chapter's shots (clip or card per shot), optionally screen-blend an overlay."""
    cmd = ["ffmpeg", "-y", "-v", "error"]
    for p in sources:
        cmd += ["-i", str(p)]
    parts = []
    for i, s in enumerate(ch["shots"]):
        parts.append(f"[{i}:v]scale={MASTER[0]}:{MASTER[1]}:force_original_aspect_ratio=increase,"
                     f"crop={MASTER[0]}:{MASTER[1]},fps={fps},setsar=1,format=yuv420p,"
                     f"tpad=stop_mode=clone:stop_duration={s['duration']:g},trim=duration={s['duration']:g},"
                     f"setpts=PTS-STARTPTS[s{i}]")
    n = len(ch["shots"])
    parts.append("".join(f"[s{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[base]")
    last = "base"
    if overlay is not None:
        cmd += ["-i", str(overlay)]
        parts.append(f"[{n}:v]scale={MASTER[0]}:{MASTER[1]},fps={fps},format=yuv420p,"
                     f"trim=duration={ch['duration']:g},setpts=PTS-STARTPTS[ov]")
        parts.append(f"[base][ov]blend=all_mode=screen:all_opacity={OVERLAY_OPACITY}[bl]")
        last = "bl"
        if ch["id"] == "ch6":  # close on the wide space shot: fade out over the last 2 s
            parts.append(f"[bl]fade=t=out:st={ch['duration'] - 2:g}:d=2[cl]")
            last = "cl"
    cmd += ["-filter_complex", ";".join(parts), "-map", f"[{last}]", "-r", str(fps),
            "-c:v", "libx264", "-preset", "fast", "-crf", "16", "-pix_fmt", "yuv420p", str(out)]
    return cmd


def master_cmd(tl: dict, inputs: list, out: Path, plan: list | None = None) -> list:
    """One ffmpeg command: normalise each chapter to its length, chain xfades, encode the master.

    The xfade of transition i starts at plan[i].start, so the total is exactly the film length."""
    fps = tl["fps"]
    plan = plan or cut_plan(tl)
    lengths = chapter_lengths(tl, plan)
    cmd = ["ffmpeg", "-y", "-v", "error"]
    for p in inputs:
        cmd += ["-i", str(p)]
    parts = []
    for i, ln in enumerate(lengths):
        parts.append(f"[{i}:v]scale={MASTER[0]}:{MASTER[1]},fps={fps},setsar=1,format=yuv420p,"
                     f"tpad=stop_mode=clone:stop_duration={ln:g},trim=duration={ln:g},"
                     f"setpts=PTS-STARTPTS[v{i}]")
    last = "v0"
    for i, p in enumerate(plan):
        name = f"x{i}"
        parts.append(f"[{last}][v{i + 1}]xfade=transition={p['xfade']}:"
                     f"duration={p['duration']:g}:offset={p['start']:g}[{name}]")
        last = name
    cmd += ["-filter_complex", ";".join(parts), "-map", f"[{last}]", "-r", str(fps),
            "-c:v", "libx264", "-preset", "fast", "-crf", "16", "-pix_fmt", "yuv420p", str(out)]
    return cmd


def grade_vf() -> str:
    """Unified grade: gentle S-curve, cool shadows / warm highlights, a touch of saturation, vignette."""
    return ("curves=all='0/0 0.25/0.21 0.5/0.5 0.75/0.81 1/1',"
            "colorbalance=bs=0.05:rs=-0.03:gh=0.0:bh=-0.04:rh=0.04,"
            "eq=saturation=1.08:contrast=1.03,vignette=PI/5")


def grain_vf() -> str:
    return "noise=alls=5:allf=t"


def title_vf(total: float) -> str:
    """Title card over the opening, end card over the close (fade to black, closing line)."""
    a = TITLE_SECONDS
    alpha = f"if(lt(t,0.6),t/0.6,if(lt(t,{a - 0.8:g}),1,max(0,({a:g}-t)/0.8)))"
    e0 = total - END_SECONDS
    ealpha = f"if(lt(t,{e0 + 0.8:g}),0,min(1,(t-{e0 + 0.8:g})/0.8))"
    fl = f"fontfile={FONT}:fontcolor=white"
    return (f"drawtext={fl}:text='{TITLE}':fontsize=84:x=(w-text_w)/2:y=(h-text_h)/2-30:"
            f"alpha='{alpha}':enable='lt(t,{a:g})',"
            f"drawtext={fl}:text='{SUBTITLE}':fontsize=40:x=(w-text_w)/2:y=(h/2)+60:"
            f"alpha='{alpha}':enable='lt(t,{a:g})',"
            f"fade=t=out:st={e0:g}:d=1.2,"
            f"drawtext={fl}:text='{END_TEXT}':fontsize=64:x=(w-text_w)/2:y=(h-text_h)/2:"
            f"alpha='{ealpha}':enable='gte(t,{e0:g})'")


def final_cmd(master: Path, mix: Path | None, out: Path, fps: int, total: float) -> list:
    """2560x1440 H.264 high profile with grade, grain, titles; AAC 48 kHz from the mix if present."""
    vf = (f"scale={FINAL[0]}:{FINAL[1]}:flags=lanczos,unsharp=5:5:0.5:5:5:0.0,"
          f"{grade_vf()},{grain_vf()},{title_vf(total)},format=yuv420p")
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(master)]
    if mix is not None:
        cmd += ["-i", str(mix)]
    cmd += ["-vf", vf, "-r", str(fps), "-c:v", "libx264", "-profile:v", "high", "-preset", "veryfast",
            "-crf", "21", "-pix_fmt", "yuv420p"]
    if mix is not None:
        cmd += ["-map", "0:v", "-map", "1:a", "-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
    return cmd + ["-t", f"{total:g}", "-movflags", "+faststart", str(out)]


def upscale_cmd(master: Path, out: Path, fps: int) -> list:
    """Picture-only 2K upscale without grade (kept for quick previews)."""
    vf = f"scale={FINAL[0]}:{FINAL[1]}:flags=lanczos,unsharp=5:5:0.5:5:5:0.0"
    return ["ffmpeg", "-y", "-v", "error", "-i", str(master), "-vf", vf, "-r", str(fps),
            "-c:v", "libx264", "-preset", "medium", "-crf", "17", "-pix_fmt", "yuv420p", str(out)]


def run(cmd: list) -> None:
    subprocess.run(cmd, check=True)


def build_chapter(i: int, ch: dict, home: Path, fps: int) -> Path:
    """Source file for chapter i: its render, or AI clips / cards (with the ch6 overlay)."""
    render = home / "renders" / f"{ch['id']}.mp4"
    if render.exists():
        return render
    cards = home / "cards"
    cards.mkdir(parents=True, exist_ok=True)
    sources = []
    for s in ch["shots"]:
        clip = ai_shots.ai_dir(home) / f"{s['id']}.mp4"
        if clip.exists():
            sources.append(clip)
            continue
        card = cards / f"{s['id']}.mp4"
        run(card_cmd(f"{s['id']}  {ch['title']}", CARD_COLOURS[i % len(CARD_COLOURS)],
                     s["duration"], card, fps))
        sources.append(card)
    overlay = home / "renders" / "ch6_overlay.mp4"
    out = cards / f"{ch['id']}.mp4"
    run(shots_cmd(ch, sources, overlay if ch["id"] == "ch6" and overlay.exists() else None, out, fps))
    return out


def assemble(tl: dict, home: Path) -> Path:
    """Build master + 2K final under home/final using G4's cuts and mix when they exist."""
    final_dir = home / "final"
    final_dir.mkdir(parents=True, exist_ok=True)
    cuts_f, mix = home / "audio" / "cuts.json", home / "audio" / "mix.wav"
    cuts = json.loads(cuts_f.read_text()) if cuts_f.exists() else None
    plan = cut_plan(tl, cuts)
    inputs = [build_chapter(i, ch, home, tl["fps"]) for i, ch in enumerate(tl["chapters"])]
    master, final = final_dir / "master_1080p.mp4", final_dir / "film_2k.mp4"
    run(master_cmd(tl, inputs, master, plan))
    run(final_cmd(master, mix if mix.exists() else None, final, tl["fps"], float(tl["total_duration"])))
    if cuts:
        (final_dir / "cut_check.json").write_text(json.dumps(check_cuts(plan, cuts, tl["fps"]), indent=1))
    return final
