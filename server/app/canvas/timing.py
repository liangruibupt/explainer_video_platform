"""Word timings from Polly speech marks, so the keyword frames (beats.json) do not wait for
Whisper (docs/CANVAS_MODES_CONTRACT.md, fast-mode time budget).

One extra Polly call per scene (OutputFormat=json, SpeechMarkTypes=['word']) with the same
SSML, voice and language as narrate.py, run in parallel with the narration itself. The marks
are mapped onto the script's own characters exactly like captions.py maps Whisper's times, and
offset by each scene's start + LEAD from durations.json, so the rows have the words.json
format ([{scene, text, start, end}], seconds) and storyboard.compute_beats can use them.
Whisper captions (captions.py) stay the caption source.

speech_marks(text, voice=..., lang=..., region=...) -> [{time, type, start, end, value}]
scene_marks(scenes, voice, ...)                     -> [[marks of scene 0], ...] (parallel)
words_from_marks(scenes, marks, frames, fps, lead)  -> words.json-format rows

Writes nothing; the pipeline writes the rows to words_marks.json.
"""
from __future__ import annotations

import importlib.util
import json
import re
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[3] / "skills" / "explainer-video-pipeline" / "scripts"
PUNCT = re.compile(r'[\s，。、！？；：,.!?;:“”"\'（）()…—-]')  # same set as captions.py


@lru_cache(maxsize=1)
def _narrate():
    """narrate.py as a module (its CLI only runs under __main__): to_ssml, load_lexicon, LEAD."""
    spec = importlib.util.spec_from_file_location("evp_narrate_timing", SCRIPTS / "narrate.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def lead_ms() -> int:
    return int(_narrate().LEAD)


def speech_marks(text: str, *, voice: str = "Zhiyu", lang: str = "cmn-CN",
                 region: str = "us-east-1", lex: dict | None = None, client=None) -> list[dict]:
    """Polly word speech marks of one narration (same SSML as narrate.synth)."""
    nar = _narrate()
    if client is None:
        import boto3
        client = boto3.client("polly", region_name=region)
    r = client.synthesize_speech(
        Engine="neural", VoiceId=voice, LanguageCode=lang, OutputFormat="json",
        SpeechMarkTypes=["word"], Text=nar.to_ssml(text, lex or nar.load_lexicon()),
        TextType="ssml")
    raw = r["AudioStream"].read().decode("utf-8", errors="replace")
    out = []
    for line in raw.splitlines():
        line = line.strip()
        if line:
            m = json.loads(line)
            if m.get("type") == "word":
                out.append(m)
    return out


def scene_marks(scenes: list[dict], voice: str = "Zhiyu", *, lang: str = "cmn-CN",
                region: str = "us-east-1", max_parallel: int = 8) -> list[list[dict]]:
    """speech_marks of every scene's narration, in parallel (one boto3 client, thread-safe)."""
    import boto3
    client = boto3.client("polly", region_name=region)
    lex = _narrate().load_lexicon()
    with ThreadPoolExecutor(max_workers=max(1, min(max_parallel, len(scenes) or 1))) as ex:
        return list(ex.map(lambda s: speech_marks(s["narration"], voice=voice, lang=lang,
                                                  lex=lex, client=client), scenes))


def scene_words(marks: list[dict], scene: dict, base: float) -> list[dict]:
    """words.json rows of one scene: the marks' per-character times (a mark lasts until the
    next one starts; the last one 0.3 s) mapped proportionally onto the script's characters,
    plus `base` seconds. Punctuation stays on the preceding character, as in captions.py."""
    heard = []
    for k, m in enumerate(marks):
        t0 = float(m.get("time") or 0) / 1000
        t1 = float(marks[k + 1].get("time") or 0) / 1000 if k + 1 < len(marks) else t0 + 0.3
        chars = [c for c in str(m.get("value") or "") if not PUNCT.match(c)] or [""]
        step = max(t1 - t0, 0.0) / len(chars)
        for i, c in enumerate(chars):
            heard.append((c, t0 + i * step, t0 + (i + 1) * step))
    heard = heard or [("", 0.0, 0.5)]
    text = str(scene.get("narration") or "")
    chars = [c for c in text if not PUNCT.match(c)]
    out = []
    for k, c in enumerate(chars):
        j = min(len(heard) - 1, k * len(heard) // max(len(chars), 1))
        out.append({"scene": scene["id"], "text": c, "start": round(base + heard[j][1], 3),
                    "end": round(base + heard[j][2], 3)})
    k = -1
    for c in text:
        if PUNCT.match(c):
            if k >= 0 and not c.isspace():
                out[k]["text"] += c
        else:
            k += 1
    return out


def words_from_marks(scenes: list[dict], marks: list[list[dict]], frames: list[int],
                     fps: int = 30, lead: int | None = None) -> list[dict]:
    """All scenes' rows; scene i starts at sum(frames[:i]) / fps + lead (ms) like captions.py."""
    lead = lead_ms() if lead is None else lead
    out, start = [], 0.0
    for s, m, n in zip(scenes, marks, frames):
        out += scene_words(m, s, start + lead / 1000)
        start += int(n) / fps
    return out
