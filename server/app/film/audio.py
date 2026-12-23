"""Score and sync: fit a library track to 90 s, find onsets, snap cuts to them, mix the bed
with the AI shots' native audio and normalise loudness.

Outputs under $EVP_FILM_HOME/audio/: beats.json, cuts.json (snapped cut list), mix.wav.
AI clips are read from $EVP_FILM_HOME/clips/<shot id>.mp4; missing clips are skipped.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from app.film import timeline

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "skills" / "explainer-video-pipeline" / "scripts"))
import music_fit  # noqa: E402

LIBRARY = ROOT / "music" / "library.json"
SNAP = 0.75          # a cut may move this far to land on an onset
SR = 48000
DUCK_DB = -10        # AI shot audio under the bed
FADE = 0.3
TARGET_LUFS = -16.0


def music_dir() -> Path:
    return Path(os.environ.get("EVP_TOOLS", Path.home() / ".cache" / "explainer-video")) / "music"


def pick_track(key: str | None = None) -> tuple:
    """(key, library entry, cached path). Defaults to the first library track."""
    lib = {k: v for k, v in json.loads(LIBRARY.read_text()).items() if not k.startswith("_")}
    key = key or next(iter(lib))
    entry = lib[key]
    path = music_dir() / entry["file"]
    if not path.exists():
        raise SystemExit(f"{path} missing: run scripts/fetch_music.sh")
    return key, entry, path


def cut_points(tl: dict) -> list:
    """Chapter boundaries and transition midpoints (a transition starts at the boundary)."""
    pts = []
    for i, tr in enumerate(tl["transitions"]):
        b = tl["chapters"][i + 1]["start"]
        pts.append({"id": f"{tr['from']}|{tr['to']}", "kind": "boundary", "t": float(b)})
        pts.append({"id": f"{tr['from']}|{tr['to']}", "kind": "transition_mid",
                    "t": b + tr["duration"] / 2})
    return pts


def snap_cuts(points: list, onsets: list, total: float = timeline.TOTAL, win: float = SNAP) -> list:
    """Move each cut to the nearest onset within win, keeping order and 0 < t < total.

    The ends (0 and total) are fixed, so the film length is unchanged."""
    out, prev = [], 0.0
    for p in points:
        cands = [o for o in onsets if abs(o - p["t"]) <= win and prev + 0.05 < o < total - 0.05]
        after = min(cands, key=lambda o: abs(o - p["t"])) if cands else p["t"]
        out.append({**p, "before": round(p["t"], 3), "after": round(after, 3),
                    "snapped": bool(cands)})
        prev = after
    for p in out:
        p.pop("t")
    return out


def fit_cmd(music: Path, plan: dict | None, total: float, out: Path) -> list:
    """Track fitted to total seconds: music_fit seam plan, else trim (or loop) with a fade-out."""
    if plan:
        fg = music_fit.filtergraph(plan, total) + ";[m]aresample=%d[o]" % SR
        return ["ffmpeg", "-y", "-v", "error", "-i", str(music), "-filter_complex", fg,
                "-map", "[o]", "-ac", "2", str(out)]
    fg = f"aloop=loop=-1:size=2147483647,atrim=0:{total:g},afade=t=out:st={total - 3:g}:d=3,aresample={SR}"
    return ["ffmpeg", "-y", "-v", "error", "-i", str(music), "-af", fg, "-ac", "2", str(out)]


def ai_clips(tl: dict, home: Path) -> list:
    """(shot id, start, duration, path) for every AI shot whose clip file exists."""
    out = []
    for ch in tl["chapters"]:
        for s in ch["shots"]:
            p = home / "clips" / f"{s['id']}.mp4"
            if s["kind"] == "ai" and p.exists():
                out.append((s["id"], s["start"], s["duration"], p))
    return out


def loudnorm(measured: dict | None) -> str:
    """loudnorm filter; with measured stats from a first pass it applies a linear gain."""
    f = f"loudnorm=I={TARGET_LUFS:g}:TP=-1.5:LRA=11"
    if measured:
        f += (f":measured_I={measured['input_i']}:measured_TP={measured['input_tp']}"
              f":measured_LRA={measured['input_lra']}:measured_thresh={measured['input_thresh']}"
              f":offset={measured['target_offset']}:linear=true")
    return f


def mix_cmd(bed: Path, clips: list, out: Path | None, total: float = timeline.TOTAL,
            measured: dict | None = None) -> list:
    """bed + each clip's audio at its timeline position, ducked with short fades, loudnorm.

    out=None builds the analysis pass (loudnorm prints its stats, output discarded)."""
    cmd = ["ffmpeg", "-y", "-v", "info" if out is None else "error", "-i", str(bed)]
    parts, labels = [f"[0:a]aresample={SR},atrim=0:{total:g},asetpts=PTS-STARTPTS[bed]"], ["[bed]"]
    for i, (_sid, start, dur, path) in enumerate(clips, 1):
        cmd += ["-i", str(path)]
        ms = int(round(start * 1000))
        parts.append(f"[{i}:a]aresample={SR},aformat=channel_layouts=stereo,atrim=0:{dur:g},"
                     f"asetpts=PTS-STARTPTS,volume={DUCK_DB}dB,afade=t=in:d={FADE},"
                     f"afade=t=out:st={max(dur - FADE, 0):g}:d={FADE},adelay={ms}|{ms}[c{i}]")
        labels.append(f"[c{i}]")
    parts.append(f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0:duration=longest,"
                 f"{loudnorm(measured)}{':print_format=json' if out is None else ''},aresample={SR},apad,atrim=0:{total:g}[mix]")
    cmd += ["-filter_complex", ";".join(parts), "-map", "[mix]", "-ac", "2"]
    return cmd + (["-f", "null", "-"] if out is None else ["-c:a", "pcm_s16le", str(out)])


def measure_pass(bed: Path, clips: list, total: float) -> dict:
    r = subprocess.run(mix_cmd(bed, clips, None, total), capture_output=True, text=True, check=True)
    return json.loads(r.stderr[r.stderr.rindex("{"):r.stderr.rindex("}") + 1])


def has_audio(path: Path) -> bool:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
                        "stream=index", "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    return bool(r.stdout.strip())


def duration(path: Path) -> float:
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                          "-of", "csv=p=0", str(path)], text=True))


def measure_lufs(path: Path) -> float:
    r = subprocess.run(["ffmpeg", "-nostats", "-i", str(path), "-af", "ebur128", "-f", "null", "-"],
                       capture_output=True, text=True)
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr)[-1])


def run(cmd: list) -> None:
    subprocess.run(cmd, check=True)


def build(tl: dict, home: Path, track: str | None = None) -> dict:
    total = float(tl["total_duration"])
    key, entry, music = pick_track(track)
    adir = home / "audio"
    adir.mkdir(parents=True, exist_ok=True)
    ons = music_fit.onsets(str(music), "ffmpeg")
    cuts = cut_points(tl)
    plan = music_fit.plan(total, duration(music), [c["t"] for c in cuts], ons)
    bed = adir / "bed.wav"
    run(fit_cmd(music, plan, total, bed))
    # onsets of the fitted bed are what the picture is cut to
    bed_ons = music_fit.onsets(str(bed), "ffmpeg")
    (adir / "beats.json").write_text(json.dumps(
        {"track": key, "title": entry["title"], "license": entry["license"],
         "fit": music_fit.describe(plan, total, duration(music)) if plan else "trimmed",
         "onsets": bed_ons}, indent=1))
    snapped = snap_cuts(cuts, bed_ons, total)
    (adir / "cuts.json").write_text(json.dumps(snapped, indent=1))
    clips = [c for c in ai_clips(tl, home) if has_audio(c[3])]
    mix = adir / "mix.wav"
    run(mix_cmd(bed, clips, mix, total, measure_pass(bed, clips, total)))
    return {"track": entry, "cuts": snapped, "clips": [c[0] for c in clips],
            "mix": mix, "seconds": duration(mix), "lufs": measure_lufs(mix),
            "onsets": bed_ons}
