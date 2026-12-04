"""Canvas style presets (docs/CANVAS_PRESETS.md).

A preset is a proven look for the design step (design.make_design): palette, type scale,
transition and motion rules, background and motif notes, a short prompt in our own words and
optional kit helpers. Each one lives in presets/<id>.json and has our own preview image in
presets/previews/<id>.jpg (made by server/tests/live/test_canvas_presets_live.py).

list_presets()          -> [{id, name, summary, best_for, preview}] for a picker
get_preset(id)          -> the full preset dict (KeyError on an unknown id)
validate(preset)        -> [problems] (schema, hex colours, design.py clamps, fonts, kit_extras
                           through page.check_js, prompt length); [] = ok
pick(topic, scenes)     -> preset id for style_preset="auto" (keyword / best_for heuristic)
seed_style(preset)      -> a style.json dict (design.normalize_style) seeded from the preset
design_note(preset)     -> the text the design step puts into its prompt for this preset
kit_extras_js(preset)   -> kit_extras wrapped as a standalone `function makeKit(T)` (tests / probe)
has_kit(id) / load_kit(id) -> the cached design kit presets/<id>/{style.json, kit.js}
                           (written by build_kits.py; load_kit raises KeyError without one)

Writes nothing.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

from .. import design, page

DIR = Path(__file__).resolve().parent
PREVIEWS = DIR / "previews"

REQUIRED = ("id", "name", "summary", "best_for", "layout_hints", "source", "theme", "type",
            "transition", "motion", "background", "motifs", "do", "dont", "prompt")
SOURCE_KEYS = ("repo", "item", "author", "license", "derived")
THEME_KEYS = ("bg", "ink", "dim", "accent", "accent2", "font")
LAYOUTS = ("title", "diagram", "compare", "steps", "chart", "quote", "end")
EASES = ("linear", "easeOutCubic", "easeInOutCubic", "easeOutQuart", "easeOutExpo",
         "easeOutBack", "easeInOutSine", "steps")
MAX_PROMPT = 1200
MAX_EXTRAS = 6000
GENERIC_FONTS = {"serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui"}
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,30}$")
FUNC_RE = re.compile(r"^[ \t]*function\s+([A-Za-z_$][\w$]*)\s*\(", re.M)

AUTO = "auto"
DEFAULT_ID = "dark-keynote"


# ---- loading ---------------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _load_all() -> dict:
    out = {}
    for p in sorted(DIR.glob("*.json")):
        obj = json.loads(p.read_text())
        out[obj["id"]] = obj
    return out


def ids() -> list[str]:
    return list(_load_all())


def get_preset(pid: str) -> dict:
    """Full preset dict (a copy). KeyError on an unknown id."""
    return json.loads(json.dumps(_load_all()[pid]))


def preview_path(pid: str) -> Path:
    return PREVIEWS / f"{pid}.jpg"


def list_presets() -> list[dict]:
    """Picker rows: id, name, summary, best_for, preview (absolute path, or None when the
    preview has not been made yet)."""
    rows = []
    for pid, p in _load_all().items():
        pv = preview_path(pid)
        rows.append({"id": pid, "name": p["name"], "summary": p["summary"],
                     "best_for": list(p["best_for"]), "preview": str(pv) if pv.exists() else None})
    return rows


# ---- validation ------------------------------------------------------------------------------

def extras_names(src: str) -> list[str]:
    """Top-level function names declared in a kit_extras source."""
    return FUNC_RE.findall(src or "")


def kit_extras_js(preset: dict) -> str:
    """kit_extras as a standalone kit: `function makeKit(T) { <extras> return {names}; }`."""
    src = preset.get("kit_extras") or ""
    names = extras_names(src)
    return "function makeKit(T) {\n" + src + "\n  return { " + ", ".join(names) + " };\n}"


@lru_cache(maxsize=1)
def installed_fonts() -> frozenset | None:
    """Font family names fontconfig knows (lower case), or None without fc-list."""
    fc = shutil.which("fc-list")
    if not fc:
        return None
    try:
        out = subprocess.run([fc, ":", "family"], capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    names = set()
    for line in out.splitlines():
        for n in line.split(","):
            n = n.strip().replace("\\-", "-")
            if n:
                names.add(n.lower())
    return frozenset(names)


def font_families(css: str) -> list[str]:
    return [x.strip().strip('"').strip("'") for x in str(css).split(",") if x.strip()]


def _hex(v) -> bool:
    return isinstance(v, str) and bool(design.HEX.match(v.strip()))


def _in(v, lo, hi) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi


def validate(preset: dict) -> list[str]:
    """Problems of one preset ([] = ok): required keys, id format, source fields, hex colours,
    installed fonts with a CJK face, type / transition / motion inside design.CLAMP, known
    ease, layout hints, prompt length, kit_extras through page.check_js(kind='kit') when
    wrapped as makeKit (and kit_extras_demo through check_js as a draw() body)."""
    bad = []
    if not isinstance(preset, dict):
        return ["preset is not an object"]
    for k in REQUIRED:
        if k not in preset:
            bad.append(f"missing key {k}")
    if bad:
        return bad
    if not ID_RE.match(str(preset["id"])):
        bad.append(f"bad id {preset['id']!r}")
    for k in ("name", "summary", "background", "motifs", "prompt"):
        if not isinstance(preset[k], str) or not preset[k].strip():
            bad.append(f"{k} must be a non-empty string")
    for k in ("best_for", "do", "dont", "layout_hints"):
        v = preset[k]
        if not isinstance(v, list) or not v or not all(isinstance(x, str) and x for x in v):
            bad.append(f"{k} must be a non-empty list of strings")
    for x in preset["layout_hints"] if isinstance(preset["layout_hints"], list) else []:
        if x not in LAYOUTS:
            bad.append(f"layout hint {x!r} not in {LAYOUTS}")
    src = preset["source"] if isinstance(preset["source"], dict) else {}
    for k in SOURCE_KEYS:
        if not str(src.get(k) or "").strip():
            bad.append(f"source.{k} missing")
    if src.get("item") and not str(src["item"]).startswith("https://"):
        bad.append("source.item must be an https URL")
    th = preset["theme"] if isinstance(preset["theme"], dict) else {}
    for k in THEME_KEYS[:-1]:
        if not _hex(th.get(k)):
            bad.append(f"theme.{k} is not a hex colour: {th.get(k)!r}")
    font = str(th.get("font") or "")
    if not font or len(font) > 200:
        bad.append("theme.font missing or longer than 200 chars")
    fams = font_families(font)
    if not any(re.search(r"CJK", f) for f in fams):
        bad.append("theme.font has no CJK face (Noto Sans/Serif CJK SC)")
    if fams and fams[-1].lower() not in GENERIC_FONTS:
        bad.append("theme.font must end with a generic family (serif / sans-serif / monospace)")
    have = installed_fonts()
    if have is not None:
        for f in fams:
            if f.lower() not in GENERIC_FONTS and f.lower() not in have:
                bad.append(f"font {f!r} is not installed (fc-list)")
    for grp in ("type", "transition", "motion"):
        g = preset[grp] if isinstance(preset[grp], dict) else {}
        for k, (lo, hi) in design.CLAMP[grp].items():
            if not _in(g.get(k), lo, hi):
                bad.append(f"{grp}.{k}={g.get(k)!r} outside design.CLAMP [{lo}, {hi}]")
            elif (grp, k) in design.INT_FIELDS and not isinstance(g.get(k), int):
                bad.append(f"{grp}.{k} must be an integer")
    tr = preset["transition"] if isinstance(preset["transition"], dict) else {}
    for k in ("enter", "exit", "rule"):
        if not isinstance(tr.get(k), str) or not tr.get(k):
            bad.append(f"transition.{k} must be a string")
    mo = preset["motion"] if isinstance(preset["motion"], dict) else {}
    if mo.get("ease") not in EASES:
        bad.append(f"motion.ease {mo.get('ease')!r} not in {EASES}")
    if len(preset["prompt"]) > MAX_PROMPT:
        bad.append(f"prompt is {len(preset['prompt'])} chars (limit {MAX_PROMPT})")
    extras = preset.get("kit_extras") or ""
    if extras:
        if len(extras) > MAX_EXTRAS:
            bad.append(f"kit_extras is {len(extras)} chars (limit {MAX_EXTRAS})")
        if not extras_names(extras):
            bad.append("kit_extras declares no top-level function")
        bad += [f"kit_extras: {p}" for p in page.check_js(kit_extras_js(preset), "kit")]
        demo = preset.get("kit_extras_demo") or ""
        if demo:
            bad += [f"kit_extras_demo: {p}" for p in
                    page.check_js(demo_draw(preset), "draw")]
    return bad


def demo_draw(preset: dict, title: str = "示例标题 Sample") -> str:
    """A draw() that paints one settled frame of the preset: its background helpers and
    motifs (kit_extras_demo, with k = T.k), a title and a label in the theme font."""
    demo = preset.get("kit_extras_demo") or ""
    ty = preset.get("type") or {}
    t = json.dumps(title, ensure_ascii=False)
    return ("function draw(ctx, f, n, W, H, T) {\n  const k = T.k || {};\n"
            f"  {demo}\n"
            "  ctx.save(); ctx.fillStyle = T.ink; ctx.textBaseline = 'top';\n"
            f"  ctx.font = `700 ${{Math.round(H * {ty.get('title', 0.06)})}}px ${{T.font}}`;\n"
            f"  ctx.fillText({t}, W * 0.06, H * 0.08);\n"
            "  ctx.fillStyle = T.accent;\n"
            f"  ctx.font = `500 ${{Math.round(H * {ty.get('label', 0.032)})}}px ${{T.font}}`;\n"
            "  ctx.fillText('重点 accent', W * 0.06, H * 0.3);\n"
            "  ctx.fillStyle = T.accent2; ctx.fillText('对比 accent2', W * 0.36, H * 0.3);\n"
            "  ctx.fillStyle = T.dim; ctx.fillText('次要信息 dim', W * 0.66, H * 0.3);\n"
            "  ctx.restore();\n}")


# ---- use by the design step -------------------------------------------------------------------

def seed_style(preset: dict) -> dict:
    """style.json seeded from the preset (design.normalize_style keeps it inside the clamps);
    motifs/kit_api stay for the design step to fill."""
    raw = {"theme": preset["theme"], "type": preset["type"],
           "transition": preset["transition"],
           "motion": {k: v for k, v in preset["motion"].items()
                      if k in ("reveal_by", "ease", "beat_lead_frames", "rhythm")},
           "notes": f"画风预置 {preset['id']}（{preset['name']}）：{preset['summary']}"}
    return design.normalize_style(raw)


def design_note(preset: dict) -> str:
    """The preset as one prompt block for the design step (English instructions, the preset's
    own fields verbatim). Priority: below human review notes, above the model's own taste."""
    th = preset["theme"]
    lines = [
        f"## STYLE PRESET \"{preset['id']}\" ({preset['name']}) -- follow it",
        "Use this look for the whole video. Human review notes override it; otherwise it "
        "overrides your own taste. Use exactly these theme colours, font, type scale, "
        "transition and motion values in style.json.",
        "theme: " + json.dumps(th, ensure_ascii=False),
        "type: " + json.dumps(preset["type"]),
        "transition: " + json.dumps(preset["transition"], ensure_ascii=False),
        "motion: " + json.dumps(preset["motion"], ensure_ascii=False),
        "background: " + preset["background"],
        "motifs: " + preset["motifs"],
        "do: " + "; ".join(preset["do"]),
        "don't: " + "; ".join(preset["dont"]),
        preset["prompt"],
    ]
    if preset.get("kit_extras"):
        lines.append("Texture / motif helpers of this preset (ideas for your kit: implement "
                     "compactly only the ones the storyboard needs, with your own signatures, and "
                     "do NOT copy long code; keep kit.js short):\n" + extras_summary(preset))
    return "\n".join(lines)


def extras_summary(preset: dict) -> str:
    """One line per kit_extras helper: `name(args) -- its comment`."""
    out, last = [], ""
    for line in (preset.get("kit_extras") or "").splitlines():
        s = line.strip()
        m = re.match(r"function\s+([A-Za-z_$][\w$]*)\s*\(([^)]*)\)", s)
        if m and m.group(1) != "rng":
            out.append(f"- {m.group(1)}({m.group(2)}) -- {last}")
        last = ((last + " " if last else "") + s[2:].strip()) if s.startswith("//") else ""
    return "\n".join(out)


# ---- auto pick -------------------------------------------------------------------------------

# best_for tag -> keywords in topic / storyboard text (lower case, Chinese and English)
TAG_WORDS = {
    "history": ["历史", "朝代", "古代", "王朝", "dynasty", "history", "ancient", "皇帝", "年间",
                "秦朝", "汉朝", "唐朝", "宋朝", "元朝", "明朝", "清朝", "三国", "春秋", "战国",
                "长安", "古人", "帝国", "文明"],
    "culture": ["文化", "诗", "书法", "传统", "节日", "非遗", "culture", "poem", "festival"],
    "map": ["地图", "丝绸之路", "路线", "疆域", "迁徙", "map", "route", "silk road"],
    "engineering": ["工程", "结构", "架构", "机械", "电路", "设计图", "engine", "circuit",
                    "architecture", "mechanic", "bridge", "芯片"],
    "hardware": ["gpu", "cpu", "芯片", "硬件", "服务器", "显存", "chip", "hardware"],
    "ai": ["ai", "大模型", "llm", "模型", "神经网络", "transformer", "agent", "推理", "token"],
    "tech": ["技术", "软件", "云", "api", "数据库", "kubernetes", "代码", "tech", "cloud", "系统"],
    "product": ["产品", "发布", "功能", "上线", "product", "launch", "feature", "app"],
    "math": ["数学", "公式", "定理", "证明", "函数", "概率", "几何", "math", "theorem", "equation",
             "积分", "导数", "矩阵"],
    "science": ["物理", "化学", "生物", "科学", "实验", "细胞", "physics", "biology", "science",
                "宇宙", "量子"],
    "education": ["入门", "教学", "课程", "讲解", "原理", "为什么", "how", "what is", "什么是"],
    "data": ["数据", "增长", "统计", "图表", "排名", "占比", "data", "chart", "market", "%"],
    "timeline": ["时间线", "发展史", "演进", "年表", "历程", "timeline", "evolution", "history of"],
    "business": ["商业", "公司", "财报", "市场", "投资", "经济", "business", "finance", "economy"],
    "story": ["故事", "人物", "传记", "story", "biography"],
    "games": ["游戏", "像素", "复古", "game", "retro", "8-bit", "pixel"],
    "kids": ["儿童", "小朋友", "孩子", "kids", "children"],
    "opinion": ["观点", "评论", "社论", "思考", "opinion", "essay", "宣言"],
    "process": ["流程", "步骤", "怎么做", "如何", "steps", "process", "workflow"],
}


def _text(topic: str, scenes: list[dict] | None) -> str:
    parts = [topic or ""]
    for s in scenes or []:
        parts += [str(s.get(k) or "") for k in ("title", "narration", "visual")]
    return " ".join(parts).lower()


def _hits(text: str, word: str) -> int:
    """Occurrences of word in text; latin words match on word boundaries only."""
    if re.fullmatch(r"[a-z0-9 .\-]+", word):
        return len(re.findall(r"(?<![a-z0-9])" + re.escape(word) + r"(?![a-z0-9])", text))
    return text.count(word)


def tag_hits(text: str) -> dict:
    """{tag: hit count} of every TAG_WORDS tag in a lower-case text."""
    return {tag: sum(_hits(text, w) for w in words) for tag, words in TAG_WORDS.items()}


def score(preset: dict, hits: dict) -> float:
    """How well a preset fits: each matched best_for tag adds min(3, hits), weighted by its
    position (first tag = strongest)."""
    return sum((1.0 / (1 + 0.5 * i)) * min(3, hits.get(tag, 0))
               for i, tag in enumerate(preset["best_for"]))


def pick(topic: str, scenes: list[dict] | None = None) -> str:
    """Preset id for style_preset="auto": the best best_for keyword match over the topic
    (counted twice) and the storyboard text; DEFAULT_ID when nothing matches. Deterministic
    (ties -> file order). The wiring step may replace this with an Opus choice."""
    t = (topic or "").lower()
    hits = tag_hits(t + " " + t + " " + _text("", scenes))
    allp = _load_all()
    best, best_sc = DEFAULT_ID, 0.0
    order = ([DEFAULT_ID] if DEFAULT_ID in allp else []) + [x for x in allp if x != DEFAULT_ID]
    for pid in order:  # ties -> the default first, then file order
        p = allp[pid]
        sc = score(p, hits)
        if sc > best_sc + 1e-9:
            best, best_sc = pid, sc
    return best


def kit_dir(pid: str) -> Path:
    """presets/<id>/: the cached design kit of a preset (style.json, kit.js, sample.js)."""
    if not ID_RE.match(str(pid)):
        raise KeyError(pid)
    return DIR / pid


def has_kit(pid: str) -> bool:
    """True when presets/<id>/style.json and kit.js exist (build_kits.py wrote them)."""
    try:
        d = kit_dir(pid)
    except KeyError:
        return False
    return (d / "style.json").is_file() and (d / "kit.js").is_file()


def load_kit(pid: str) -> tuple[dict, str]:
    """(style, kit_js) cached for a preset: style.json is already design.normalize_style'd and
    carries "preset": id; kit.js is a full `function makeKit(T)` with REQUIRED_API, the motif
    helpers and the preset's kit_extras. KeyError when the preset has no cached kit."""
    if not has_kit(pid):
        raise KeyError(f"no cached kit for preset {pid!r}")
    d = kit_dir(pid)
    style, kit = json.loads((d / "style.json").read_text()), (d / "kit.js").read_text()
    preset = _load_all().get(pid)
    if preset:  # the one code path of every consumer: design.finish_style + merge_extras
        style = design.finish_style(style, style, preset)  # (both idempotent: pinned preset
        kit = design.merge_extras(kit, preset)             #  values, extras merged once)
    return style, kit


def resolve(style_preset: str | None, topic: str, scenes: list[dict] | None = None) -> str | None:
    """JobIn.style_preset -> preset id: None/'' -> None (no preset), 'auto' -> pick(), a known
    id -> itself; unknown ids raise KeyError."""
    if not style_preset:
        return None
    if style_preset == AUTO:
        return pick(topic, scenes)
    get_preset(style_preset)
    return style_preset
