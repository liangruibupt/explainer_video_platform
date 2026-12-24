"""AI shots (issue #92): keyframes via image.generate, clips via video.generate, normalised.

Everything big lives in $EVP_FILM_HOME/ai/ (keyframes/, cache/, <shot>.mp4, ledger.json).
The ledger caps total generated video seconds (retries included); a cache keyed on
(prompt, model, duration, keyframe) means a re-run never pays twice.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import time
from pathlib import Path

from app.film import timeline

CAP_SECONDS = 90.0
KEYFRAME_GAP = 61.0  # the image deployment allows 1 request per minute
MANIFEST = Path(__file__).parent / "ai_manifest.json"
SIZE = (1920, 1080)


class CapExceeded(RuntimeError):
    pass


def ai_dir(home: Path | None = None) -> Path:
    return (home or timeline.film_home()) / "ai"


def ai_shots(tl: dict) -> list:
    return [s for c in tl["chapters"] for s in c["shots"] if s["kind"] == "ai"]


def full_prompt(shot: dict, style: dict) -> str:
    """Shot keyframe prompt plus the timeline style block."""
    pal = ", ".join(f"{k} {v}" for k, v in style.get("palette", {}).items())
    return (f"{shot['keyframe_prompt']} Style: {style.get('lens', '')}; {style.get('grain', '')}; "
            f"colour palette {pal}. Cinematic 16:9 frame, no text, no logos.")


def clip_hash(prompt: str, model: str, duration: float, keyframe: bytes) -> str:
    h = hashlib.sha256()
    for part in (prompt, model, f"{duration:g}"):
        h.update(part.encode() + b"\0")
    h.update(keyframe)
    return h.hexdigest()[:16]


# ---- ledger -------------------------------------------------------------------------------
def load_ledger(d: Path) -> dict:
    p = d / "ledger.json"
    return json.loads(p.read_text()) if p.exists() else {"cap": CAP_SECONDS, "total": 0.0, "entries": []}


def charge(d: Path, shot: str, model: str, seconds: float, digest: str) -> None:
    """Record a generation before it runs; refuse if it would exceed the cap."""
    led = load_ledger(d)
    if led["total"] + seconds > CAP_SECONDS + 1e-9:
        raise CapExceeded(f"{shot}: {seconds:g} s would take generated video to "
                          f"{led['total'] + seconds:g} s, over the {CAP_SECONDS:g} s cap. "
                          "Ask the owner before spending more.")
    led["total"] = round(led["total"] + seconds, 3)
    led["entries"].append({"shot": shot, "model": model, "seconds": seconds, "hash": digest,
                           "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
    d.mkdir(parents=True, exist_ok=True)
    (d / "ledger.json").write_text(json.dumps(led, indent=2))


# ---- normalisation ------------------------------------------------------------------------
def probe_has_audio(path: Path) -> bool:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
                          "stream=index", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return bool(out.strip())


def normalise_cmd(src: Path, out: Path, duration: float, fps: int, has_audio: bool) -> list:
    """1920x1080 at fps, exactly `duration` long: longer clips are trimmed (MiniMax), shorter
    ones hold their last frame. Always carries an audio stream (silent when the source has none)."""
    w, h = SIZE
    vf = (f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,fps={fps},"
          f"tpad=stop_mode=clone:stop_duration={duration:g},trim=duration={duration:g},"
          "setpts=PTS-STARTPTS,format=yuv420p")
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(src)]
    if has_audio:
        af = f"[0:a]apad,atrim=duration={duration:g},asetpts=PTS-STARTPTS[a]"
        cmd += ["-filter_complex", f"[0:v]{vf}[v];{af}", "-map", "[v]", "-map", "[a]"]
    else:
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-filter_complex",
                f"[0:v]{vf}[v]", "-map", "[v]", "-map", "1:a", "-t", f"{duration:g}"]
    return cmd + ["-c:v", "libx264", "-preset", "medium", "-crf", "16", "-r", str(fps),
                  "-c:a", "aac", "-b:a", "128k", "-shortest", str(out)]


def run(cmd: list) -> None:
    subprocess.run(cmd, check=True)


# ---- generation ---------------------------------------------------------------------------
def keyframe(shot: dict, style: dict, d: Path, image_gen, sleep=time.sleep) -> tuple:
    """Returns (png bytes, generated?). Cached by prompt hash; paced to the image rate limit."""
    prompt = full_prompt(shot, style)
    kdir = d / "keyframes"
    kdir.mkdir(parents=True, exist_ok=True)
    png, tag = kdir / f"{shot['id']}.png", kdir / f"{shot['id']}.sha"
    digest = hashlib.sha256(prompt.encode()).hexdigest()[:16]
    if png.exists() and tag.exists() and tag.read_text() == digest:
        return png.read_bytes(), False
    img = image_gen(prompt, ratio="16:9")[0]
    png.write_bytes(img)
    tag.write_text(digest)
    sleep(KEYFRAME_GAP)
    return img, True


def make_shot(shot: dict, tl: dict, d: Path, image_gen, video_gen, sleep=time.sleep) -> dict:
    """Produce ai/<id>.mp4 for one shot; returns its manifest entry."""
    style = tl["style"]
    kf, _ = keyframe(shot, style, d, image_gen, sleep)
    dur, model = float(shot["duration"]), shot["model"]
    digest = clip_hash(shot["motion_prompt"], model, dur, kf)
    raw = d / "cache" / f"{digest}.mp4"
    cached = raw.exists()
    if not cached:
        charge(d, shot["id"], model, dur, digest)  # before the call: failed calls cost too
        raw.parent.mkdir(parents=True, exist_ok=True)
        raw.write_bytes(video_gen(shot["motion_prompt"], first_frame=kf, duration=dur, model=model))
    out = d / f"{shot['id']}.mp4"
    run(normalise_cmd(raw, out, dur, tl["fps"], probe_has_audio(raw)))
    return {"id": shot["id"], "model": model, "duration": dur, "keyframe_prompt": full_prompt(shot, style),
            "motion_prompt": shot["motion_prompt"], "hash": digest, "cached": cached}


def plan(tl: dict, d: Path, only: str | None = None) -> list:
    shots = [s for s in ai_shots(tl) if only in (None, s["id"])]
    if only and not shots:
        raise SystemExit(f"no AI shot {only!r}; shots: {', '.join(s['id'] for s in ai_shots(tl))}")
    return shots


def run_ai(tl: dict, home: Path | None = None, only: str | None = None, dry_run: bool = False,
           image_gen=None, video_gen=None, sleep=time.sleep) -> list:
    d = ai_dir(home)
    shots = plan(tl, d, only)
    if dry_run:
        led = load_ledger(d)
        cost = sum(s["duration"] for s in shots)
        print(f"ledger file: {d / 'ledger.json'}")
        print(f"dry run: {len(shots)} shot(s), up to {cost:g} s of video; ledger {led['total']:g}/{CAP_SECONDS:g} s")
        for s in shots:
            print(f"  {s['id']}  {s['duration']:g}s  {s['model']}")
        return []
    if image_gen is None:
        from app import image
        image_gen = image.generate
    if video_gen is None:
        from app import video
        video_gen = video.generate
    done = [make_shot(s, tl, d, image_gen, video_gen, sleep) for s in shots]
    update_manifest(done)
    return done


def update_manifest(entries: list) -> None:
    cur = {e["id"]: e for e in json.loads(MANIFEST.read_text())["shots"]} if MANIFEST.exists() else {}
    for e in entries:
        cur[e["id"]] = {k: v for k, v in e.items() if k != "cached"}
    MANIFEST.write_text(json.dumps({"cap_seconds": CAP_SECONDS, "shots": [cur[k] for k in sorted(cur)]},
                                   indent=2) + "\n")
