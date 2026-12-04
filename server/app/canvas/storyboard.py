"""Part B of the Canvas agent pipeline (docs/CANVAS_AGENTS_CONTRACT.md §6): the storyboard
with keyword beats, facts ids and a layout hint, and the beat → frame mapping.

write_storyboard() writes nothing: it returns the scenes (the pipeline saves scenes.json).
compute_beats() writes nothing: it returns the beats.json rows.
"""
from __future__ import annotations

import logging
import re

from app import llm

_log = logging.getLogger(__name__)

LAYOUTS = ("title", "diagram", "compare", "steps", "chart", "quote", "end")
SFX_KINDS = ("whoosh", "pop", "rise", "thud", "hiss")
MAX_BEATS = 4

# Same character class as skills/explainer-video-pipeline/scripts/captions.py PUNCT: words.json
# holds only the narration characters outside this class (punctuation glued to the previous
# character). A test keeps the two in sync.
PUNCT = re.compile(r'[\s，。、！？；：,.!?;:“”"\'（）()…—-]')

STORYBOARD_SYSTEM = llm.STORYBOARD_SYSTEM + """

Each scene item ALSO has these fields:
 "layout_hint": one of "title" | "diagram" | "compare" | "steps" | "chart" | "quote" | "end"
   (the first scene is "title", the recap is "end"; pick the layout that fits the visual),
 "beats": [{"word": "...", "cue": "..."}],
 "facts": ["f1", ...]
Beats: 1-4 per scene, in narration order. "word" is a key word or short phrase copied
character for character from THAT scene's narration (an exact substring: same characters,
same spelling, no added or removed punctuation; Chinese 2-6 characters, English 1-3 words).
At that word something appears or changes on screen. "cue" says exactly what appears or
changes (e.g. "左侧亮起 GPU 方块，箭头指向它"), and the cues must match "visual".
"facts": the ids of the research facts this scene relies on; [] when it uses none.
Numbers: state a number, date, price or statistic only when it is in the research facts
given below or is common knowledge; otherwise describe it without a number.
Narration is written to be SPOKEN by a text-to-speech voice: short sentences, plain words,
no lists, no brackets, no slashes or symbols that cannot be read aloud. One idea per scene."""

FACTS_NOTE = """

Research (use it as the factual basis; cite fact ids in each scene's "facts"):
Summary: {summary}
Suggested angle: {angle}
Audience: {audience}
Facts:
{facts}"""


def _facts_block(facts: dict | None) -> tuple[str, set]:
    """(prompt text, known fact ids) from a facts.json object."""
    if not facts:
        return "", set()
    rows, ids = [], set()
    for f in facts.get("facts") or []:
        if not isinstance(f, dict) or not f.get("id") or not f.get("claim"):
            continue
        fid = str(f["id"])
        ids.add(fid)
        src = f.get("source_title") or f.get("source_url") or "model knowledge"
        rows.append(f"- {fid}: {f['claim']} (source: {src})")
    if not rows and not facts.get("summary"):
        return "", ids
    return FACTS_NOTE.format(summary=facts.get("summary") or "-",
                             angle=facts.get("angle") or "-",
                             audience=facts.get("audience") or "-",
                             facts="\n".join(rows) or "- (none)"), ids


def build_prompt(topic: str, language: str, seconds: int, *, brief: str = "",
                 facts: dict | None = None, illustrations: int = 0, clips: int = 0,
                 music_ai: bool = False) -> tuple[str, set]:
    """(user message, known fact ids). Same base text as llm.storyboard plus the research."""
    user = (f"Topic: {topic}\nNarration language: {language}\n"
            f"Target total length: about {seconds} seconds.")
    if brief:
        user += ("\n\nBrief from the user (follow it; it overrides the default scene count "
                 "and must be used for facts):\n" + brief)
    block, ids = _facts_block(facts)
    user += block
    if illustrations:
        user += llm.ILLUSTRATION_NOTE.format(n=illustrations)
    if clips:
        user += llm.CLIP_NOTE.format(n=clips)
    if music_ai:
        user += llm.MUSIC_NOTE
    return user, ids


def _base_scenes(scenes: list, illustrations: int, clips: int) -> list[tuple[dict, dict]]:
    """[(normalised scene, raw scene)]. Mirrors llm.storyboard's normalisation (id, title,
    narration, visual, sfx, illustration, clip and their caps); a test checks the two agree."""
    out = []
    for i, s in enumerate(scenes):
        if not isinstance(s, dict) or not s.get("narration"):
            continue
        sid = re.sub(r"[^a-z0-9_]", "_", str(s.get("id") or f"scene_{i}").lower())[:40]
        sc = {"id": sid or f"scene_{i}", "title": str(s.get("title", ""))[:80],
              "narration": str(s["narration"]), "visual": str(s.get("visual", "")),
              "sfx": [e for e in s.get("sfx", []) or [] if isinstance(e, dict)
                      and e.get("kind") in SFX_KINDS][:2]}
        ill = s.get("illustration")
        if illustrations and isinstance(ill, dict) and str(ill.get("prompt", "")).strip():
            sc["illustration"] = {
                "prompt": str(ill["prompt"])[:600],
                "place": ill.get("place") if ill.get("place") in ("background", "left", "right")
                else "background"}
        clip = s.get("clip")
        if (clips and isinstance(clip, dict) and str(clip.get("prompt", "")).strip()
                and "illustration" not in sc and i > 0):
            sc["clip"] = {"prompt": str(clip["prompt"])[:600], "place": "background"}
        out.append((sc, s))
    for key, cap in (("illustration", illustrations), ("clip", clips)):
        if cap:  # never more than asked for, first ones win
            seen = 0
            for sc, _ in out:
                if key in sc:
                    seen += 1
                    if seen > cap:
                        del sc[key]
    return out


def clean_beats(raw, narration: str, sid: str = "", log=None) -> list[dict]:
    """Beats whose word is an exact substring of the narration, in narration order, distinct,
    at most MAX_BEATS. Others are dropped (logged)."""
    found = []
    for b in raw if isinstance(raw, list) else []:
        if not isinstance(b, dict):
            continue
        word = str(b.get("word") or "").strip()
        pos = narration.find(word) if word else -1
        if pos < 0 or not PUNCT.sub("", word):
            _note(log, f"{sid}: beat {word!r} 不在旁白中，已丢弃")
            continue
        if any(w == word for _, w, _ in found):
            continue
        found.append((pos, word, str(b.get("cue") or "")[:200]))
    found.sort(key=lambda x: x[0])
    if len(found) > MAX_BEATS:
        _note(log, f"{sid}: beats 超过 {MAX_BEATS} 个，只保留前 {MAX_BEATS} 个")
    return [{"word": w, "cue": c} for _, w, c in found[:MAX_BEATS]]


def clean_layout(value, i: int, total: int) -> str:
    v = str(value or "").strip().lower()
    if v in LAYOUTS:
        return v
    return "title" if i == 0 else "end" if i == total - 1 and total > 1 else "diagram"


def _note(log, msg: str):
    _log.info(msg)
    if log:
        log(msg)


def write_storyboard(topic, language, seconds, *, brief="", facts: dict | None = None,
                     illustrations=0, clips=0, music_ai=False, meta: dict | None = None,
                     log=None) -> list[dict]:
    """One Opus call. Returns the scenes llm.storyboard returns plus beats, facts and
    layout_hint (§6). meta (a dict), when given, receives "music_style"."""
    user, ids = build_prompt(topic, language, seconds, brief=brief, facts=facts,
                             illustrations=illustrations, clips=clips, music_ai=music_ai)
    text = llm.ask(STORYBOARD_SYSTEM, user, max_tokens=6000)
    scenes, style = llm.parse_storyboard(text)
    if meta is not None:
        meta["music_style"] = llm._music_style(style)
    base = _base_scenes(scenes, illustrations, clips)
    if not base:
        raise ValueError("storyboard came back empty")
    out = []
    for i, (sc, raw) in enumerate(base):
        sc["layout_hint"] = clean_layout(raw.get("layout_hint"), i, len(base))
        sc["beats"] = clean_beats(raw.get("beats"), sc["narration"], sc["id"], log)
        rf = raw.get("facts") if isinstance(raw.get("facts"), list) else []
        sc["facts"] = list(dict.fromkeys(str(x) for x in rf if str(x) in ids))
        out.append(sc)
    return out


def _key(c: str) -> str:
    low = c.lower()
    return low if len(low) == 1 else c


def compute_beats(scenes: list[dict], frames: list[int], words: list[dict], fps=30,
                  log=None) -> list[dict]:
    """beats.json rows [{scene, word, cue, frame, t}] from the scenes' beats and words.json.
    t = global start (s) of the word's first character, frame = frame inside its scene,
    clamped to [0, n-1]. Words not found in the scene's timed characters are dropped (logged)."""
    if len(scenes) != len(frames):
        _note(log, f"beats: {len(scenes)} 个分镜但 durations 有 {len(frames)} 项，按较短的计算")
    by_scene: dict = {}
    for w in words or []:
        by_scene.setdefault(w.get("scene"), []).append(w)
    out, start = [], 0
    for s, n in zip(scenes, frames):
        n = int(n)
        sid = s.get("id")
        chars, times = [], []
        for w in by_scene.get(sid, []):
            for c in PUNCT.sub("", str(w.get("text", ""))):
                chars.append(_key(c))
                times.append(float(w["start"]))
        hay = "".join(chars)
        for b in s.get("beats") or []:
            word = str(b.get("word") or "")
            needle = "".join(_key(c) for c in PUNCT.sub("", word))
            k = hay.find(needle) if needle else -1
            if k < 0:
                _note(log, f"{sid}: beat {word!r} 在 words.json 中找不到，已丢弃")
                continue
            t = times[k]
            frame = max(0, min(max(n - 1, 0), round((t - start / fps) * fps)))
            out.append({"scene": sid, "word": word, "cue": b.get("cue", ""),
                        "frame": frame, "t": round(t, 3)})
        start += n
    return out
