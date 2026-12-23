"""CLI: cd server && python -m app.film plan | render <chapter> | assemble | overlay | audio | ai"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

from app.film import ai_shots
from app.film import assemble as asm
from app.film import timeline
from app.remotion.render import BASE, link_base

JS = Path(__file__).parent / "js"
NODE22 = Path("/opt/node22/bin")


def render_cmd(chapter: str, out: Path, concurrency: int) -> list:
    comp = chapter.capitalize()  # ch1 -> Ch1
    return [str(BASE / "node_modules" / ".bin" / "remotion"), "render", "src/index.ts", comp,
            str(out), f"--concurrency={concurrency}", "--log=error"]


def render(chapter: str) -> Path:
    tl = timeline.load()
    if chapter not in timeline.code_chapters(tl):
        raise SystemExit(f"{chapter} is not a code chapter (code chapters: "
                         f"{', '.join(timeline.code_chapters(tl))})")
    out = timeline.film_home() / "renders" / f"{chapter}.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)
    link_base(JS)
    env = dict(os.environ)
    if NODE22.is_dir():  # system Node can be too old on the VMs
        env["PATH"] = f"{NODE22}{os.pathsep}{env['PATH']}"
    conc = int(os.environ.get("EVP_REMOTION_CONCURRENCY", "2"))
    subprocess.run(render_cmd(chapter, out, conc), cwd=JS, env=env, check=True)
    return out


def overlay_cmd(out: Path, concurrency: int) -> list:
    """Chapter 6 particle field (galaxy scene) rendered on black, for a screen blend."""
    return [str(BASE / "node_modules" / ".bin" / "remotion"), "render", "src/index.ts", "ParticleOverlay",
            str(out), f"--concurrency={concurrency}", "--log=error",
            '--props={"scene":"galaxy","seed":6}']


def render_overlay() -> Path:
    out = timeline.film_home() / "renders" / "ch6_overlay.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)
    link_base(JS)
    env = dict(os.environ)
    if NODE22.is_dir():
        env["PATH"] = f"{NODE22}{os.pathsep}{env['PATH']}"
    subprocess.run(overlay_cmd(out, int(os.environ.get("EVP_REMOTION_CONCURRENCY", "2"))),
                   cwd=JS, env=env, check=True)
    return out


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.film")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan")
    sub.add_parser("assemble")
    sub.add_parser("overlay")
    sub.add_parser("audio").add_argument("--track")
    ai = sub.add_parser("ai")
    ai.add_argument("--shot")
    ai.add_argument("--dry-run", action="store_true")
    sub.add_parser("render").add_argument("chapter")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "plan":
            print(timeline.format_plan(timeline.load()))
        elif args.cmd == "render":
            print(render(args.chapter))
        elif args.cmd == "overlay":
            print(render_overlay())
        elif args.cmd == "audio":
            from app.film import audio
            r = audio.build(timeline.load(), timeline.film_home(), args.track)
            for c in r["cuts"]:
                print(f"{c['kind']:<15} {c['id']:<10} {c['before']:>7.3f} -> {c['after']:>7.3f}")
            print(f"{r['mix']}  {r['seconds']:.2f} s  {r['lufs']:.1f} LUFS  clips mixed: {r['clips'] or 'none'}")
        elif args.cmd == "ai":
            ai_shots.run_ai(timeline.load(), only=args.shot, dry_run=args.dry_run)
        else:
            print(asm.assemble(timeline.load(), timeline.film_home()))
    except ai_shots.CapExceeded as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    except timeline.TimelineError as e:
        print(f"invalid timeline: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
