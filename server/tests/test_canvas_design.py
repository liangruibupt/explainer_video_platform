"""Design sample (docs/CANVAS_AGENTS_CONTRACT.md §7): mocked Opus, real Playwright renders."""
import json
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from app import llm
from app.canvas import design, page

W, H = 640, 360

KIT = r"""function makeKit(T) {
  const S = T.style || {};
  const ty = S.type || {}, sf = S.safe || {}, tr = S.transition || {}, mo = S.motion || {};
  const cl = (x) => Math.max(0, Math.min(1, x));
  const ease = (t, kind) => { t = cl(t); return 1 - Math.pow(1 - t, 3); };
  const font = (kind, weight) => { const H = 360;
    const px = typeof kind === 'number' ? kind : Math.round(H * (ty[kind] || 0.032));
    return `${weight || 500} ${px}px ${T.font}`; };
  const wrap = (ctx, text, maxW) => { const out = [];
    for (const para of String(text).split('\n')) { let line = '';
      for (const tok of para.match(/[A-Za-z0-9_.-]+\s*|\s+|./g) || []) {
        if (line && ctx.measureText(line + tok).width > maxW) { out.push(line.trimEnd()); line = tok.trimStart(); }
        else line += tok; }
      out.push(line.trimEnd()); }
    return out; };
  const safe = (ctx) => { const W = ctx.canvas.width, H = ctx.canvas.height;
    const x0 = W * (sf.margin_x || 0.06), y0 = H * (sf.margin_top || 0.07);
    const x1 = W - x0, y1 = H * (1 - (sf.caption_bottom || 0.16));
    return {x0, y0, x1, y1, w: x1 - x0, h: y1 - y0}; };
  const label = (ctx, text, x, y, o = {}) => { ctx.save(); ctx.font = font(o.size || 'label', o.weight);
    ctx.fillStyle = o.color || T.ink; ctx.globalAlpha *= (o.alpha == null ? 1 : o.alpha);
    ctx.textBaseline = 'top'; ctx.fillText(text, x, y); const w = ctx.measureText(text).width;
    ctx.restore(); return {x, y, w: Math.max(1, w), h: 20}; };
  const panel = (ctx, text, x, y, o = {}) => { ctx.save(); ctx.font = font(o.size || 'label');
    const pad = o.pad || 8, mw = (o.maxW || 400) - 2 * pad;
    const lines = Array.isArray(text) ? text : wrap(ctx, text, mw);
    const w = Math.min(mw, Math.max(...lines.map((l) => ctx.measureText(l).width))) + 2 * pad;
    const lh = Math.round(H0(ctx) * (ty.label || 0.032) * 1.3), h = lines.length * lh + 2 * pad;
    ctx.fillStyle = o.fill || 'rgba(255,255,255,0.08)'; ctx.fillRect(x, y, w, h);
    ctx.fillStyle = o.color || T.ink; ctx.textBaseline = 'top';
    lines.forEach((l, i) => ctx.fillText(l, x + pad, y + pad + i * lh));
    ctx.restore(); return {x, y, w, h}; };
  const H0 = (ctx) => ctx.canvas.height;
  const title = (ctx, text, o = {}) => { const s = safe(ctx); return label(ctx, text, s.x0, s.y0, {size: 'title', weight: 700}); };
  const arrow = (ctx, x1, y1, x2, y2, o = {}) => { const t = o.t == null ? 1 : cl(o.t);
    ctx.save(); ctx.strokeStyle = o.color || T.accent; ctx.lineWidth = o.width || 3; ctx.beginPath();
    ctx.moveTo(x1, y1); ctx.lineTo(x1 + (x2 - x1) * t, y1 + (y2 - y1) * t); ctx.stroke(); ctx.restore(); };
  const reveal = (f, at, dur) => ease((f - at) / Math.max(1, dur));
  const beat = (word) => { const b = (T.sceneBeats || []).find((x) => x.word === word); return b ? b.frame : null; };
  const beatAt = (word, fb) => { const b = beat(word); return b == null ? fb : b - (mo.beat_lead_frames || 0); };
  const enter = (f) => cl(f / (tr.in_frames || 12));
  const exit = (f, n) => cl((n - 1 - f) / (tr.out_frames || 10));
  const rand = (seed) => { let a = seed >>> 0; return () => { a |= 0; a = a + 0x6D2B79F5 | 0;
    let t = Math.imul(a ^ a >>> 15, 1 | a); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
    return ((t ^ t >>> 14) >>> 0) / 4294967296; }; };
  const tokenChip = (ctx, x, y, s, o = {}) => { ctx.save(); ctx.globalAlpha *= (o.alpha == null ? 1 : o.alpha);
    ctx.fillStyle = T.accent2; ctx.fillRect(x, y, s, s * 0.6); ctx.restore(); };
  return {title, panel, label, arrow, ease, reveal, beat, beatAt, enter, exit, rand, wrap, font, safe, tokenChip};
}"""

DRAW = r"""function draw(ctx, f, n, W, H, T) {
  const k = T.k; const a = k.enter(f) * k.exit(f, n);
  ctx.globalAlpha = a;
  k.title(ctx, '预填充', {f});
  const t = k.reveal(f, k.beatAt('并行', 20), 20);
  k.panel(ctx, '一次并行处理整段提示词', W * 0.1, H * 0.35, {maxW: W * 0.4, alpha: t});
  k.arrow(ctx, W * 0.55, H * 0.45, W * 0.8, H * 0.45, {t});
  k.tokenChip(ctx, W * 0.82, H * 0.4, H * 0.08, {alpha: t});
}"""

STYLE = {"theme": {"bg": "#101418", "ink": "#eeeeee", "dim": "#888888", "accent": "#ff7744",
                   "accent2": "#66bbdd", "font": "sans-serif"},
         "type": {"title": 0.2, "label": 0.001},          # out of range: must be clamped
         "motifs": [{"name": "token", "helper": "tokenChip", "desc": "一个 token"}],
         "kit_api": [{"name": "tokenChip", "sig": "tokenChip(ctx, x, y, s, opts)", "desc": "token"}],
         "notes": "橙色=Prefill"}


def canned(kit=KIT, draw=DRAW, style=STYLE, scene="prefill"):
    return ("=== SAMPLE ===\n" + json.dumps({"scene": scene, "reason": "信息最多"}, ensure_ascii=False)
            + "\n=== STYLE ===\n```json\n" + json.dumps(style, ensure_ascii=False) + "\n```\n"
            + "=== KIT ===\n" + kit + "\n=== DRAW ===\n```js\n" + draw + "\n```\n")


@dataclass
class Ctx:
    """Test stand-in of workers.WorkContext (§8.0)."""
    d: Path
    scenes: list
    frames: list
    width: int
    height: int
    beats: list
    facts: dict
    style: dict = field(default_factory=dict)
    kit_js: str = ""
    bg_data_url: str = ""
    images: dict = field(default_factory=dict)
    clips: dict = field(default_factory=dict)
    context: str = ""

    def page(self, ids, codes):
        idx = [i for i, s in enumerate(self.scenes) if s["id"] in ids]
        html = page.build_page([self.scenes[i] for i in idx], [self.frames[i] for i in idx], codes,
                               self.width, self.height, kit_js=self.kit_js, style=self.style,
                               beats=self.beats, bg_data_url=self.bg_data_url,
                               images=self.images, clips=self.clips)
        return page.write_page(self.d, html)

    def frames_of(self, sid):
        return self.frames[[s["id"] for s in self.scenes].index(sid)]


def make_ctx(tmp_path):
    scenes = [{"id": "intro", "title": "推理", "narration": "大模型推理分两步。", "visual": "标题"},
              {"id": "prefill", "title": "预填充", "narration": "预填充阶段并行处理整段提示词。",
               "visual": "提示词进入 GPU"},
              {"id": "recap", "title": "总结", "narration": "这就是两阶段。", "visual": "回顾"}]
    beats = [{"scene": "prefill", "word": "并行", "cue": "箭头出现", "frame": 24, "t": 0}]
    return Ctx(tmp_path, scenes, [40, 60, 40], W, H, beats,
               {"summary": "推理分两阶段", "facts": [{"id": "f1", "claim": "Prefill 是计算密集"}]})


def review(issues):
    return json.dumps({"issues": issues, "summary": "ok"}, ensure_ascii=False)


ERR = {"severity": "error", "kind": "overlap", "detail": "frame 30 标签压住箭头", "fix": "下移"}


class Staged:
    """Fake llm.ask for the two design steps. outs: one canned() text per round; STEP 1 takes
    the next one, STEP 2 reuses it (a draw-only round takes the next one itself). Records
    (step, user) per call."""

    def __init__(self, outs):
        self.outs = iter(outs)
        self.cur = None
        self.calls = []

    def __call__(self, system, user, max_tokens=0):
        step = 1 if "This is STEP 1" in user else 2
        if step == 1 or not self.calls or self.calls[-1][0] == 2:
            self.cur = next(self.outs)
        self.calls.append((step, user))
        return self.cur

    def users(self, step):
        return [u for s, u in self.calls if s == step]


def test_normalize_style_fills_and_clamps():
    st = design.normalize_style({"theme": {"accent": "red", "ink": "#abcdef"},
                                 "type": {"title": 0.5, "small": "x"},
                                 "safe": {"caption_bottom": 0.01},
                                 "transition": {"in_frames": 999},
                                 "motifs": [{"name": "gpu", "helper": "gpuIcon"}]})
    assert st["theme"]["accent"] == page.DEFAULT_THEME["accent"] and st["theme"]["ink"] == "#abcdef"
    assert st["type"] == {"title": 0.09, "subtitle": 0.042, "label": 0.032, "small": 0.026}
    assert st["safe"]["caption_bottom"] == 0.14 and st["transition"]["in_frames"] == 30
    names = [a["name"] for a in st["kit_api"]]
    assert set(design.REQUIRED) <= set(names) and "gpuIcon" in names
    assert set(st) == set(design.DEFAULT_STYLE)


def test_parse_sections_reports_missing():
    r = design.parse_sections(canned())
    assert r["sample"]["scene"] == "prefill" and r["kit_js"].startswith("function makeKit(")
    assert r["sample_code"].startswith("function draw(") and r["problems"] == []
    r = design.parse_sections("=== STYLE ===\n{bad\n=== KIT ===\nfunction makeKit(T){return {}}")
    assert any("SAMPLE" in p for p in r["problems"]) and any("DRAW" in p for p in r["problems"])
    assert any("not valid JSON" in p for p in r["problems"])


def test_make_design_writes_files_real_render(tmp_path, monkeypatch):
    shots = []
    fake = Staged([canned()])
    monkeypatch.setattr(llm, "ask", fake)
    monkeypatch.setattr(llm, "ask_images",
                        lambda s, u, imgs, max_tokens=0, long_side=960: shots.append(imgs) or review([]))
    ctx = make_ctx(tmp_path)
    logs = []
    dz = design.make_design(ctx, log=logs.append)
    assert dz.sample_id == "prefill" and dz.rounds == 1 and dz.issues == []
    dd = tmp_path / "design"
    st = json.loads((dd / "style.json").read_text())
    assert st["type"]["title"] == 0.09 and st["type"]["label"] == 0.026
    assert (dd / "kit.js").read_text() == KIT
    assert (tmp_path / "scenes_code" / "prefill.js").read_text() == DRAW
    sample = json.loads((dd / "sample.json").read_text())
    assert sample["scene"] == "prefill" and sample["reason"] == "信息最多" and sample["rounds"] == 1
    # 5 progress stills + the beat still (24 + 8 = 32), all real PNGs
    pngs = sorted(dd.glob("sample_*.png"))
    assert [p.name for p in pngs] == [f"sample_{x:05d}.png" for x in
                                      design.still_frames(60, [{"frame": 24}])]
    assert len(pngs) == 6 and pngs[0].read_bytes()[:4] == b"\x89PNG"
    assert (dd / "sample_sheet.jpg").read_bytes()[:2] == b"\xff\xd8"
    assert len(shots) == 1 and len(shots[0]) == 6
    assert ctx.kit_js == KIT and ctx.style == st
    # two calls: style + kit, then the sample draw() against the frozen kit
    assert [s for s, _ in fake.calls] == [1, 2]
    u1, u2 = fake.users(1)[0], fake.users(2)[0]
    assert "预填充阶段并行处理整段提示词" in u1 and "Prefill 是计算密集" in u1
    assert "FINAL: do not change it" in u2 and KIT in u2 and 'sample scene "prefill"' in u2
    assert "FINAL" not in u1


def test_probe_catches_missing_helper(tmp_path):
    broken = KIT.replace("beatAt, enter", "enter")  # kit forgets beatAt
    st = design.normalize_style(STYLE)
    probs = design.probe_kit(tmp_path, broken, st, W, H)
    assert probs and "beatAt" in probs[0] and "missing" in probs[0]
    # a kit_api name with no function is caught too
    st2 = design.normalize_style(dict(STYLE, kit_api=[{"name": "gpuIcon", "sig": "", "desc": ""}]))
    assert "gpuIcon" in design.probe_kit(tmp_path, KIT, st2, W, H)[0]
    assert design.probe_kit(tmp_path, KIT, st, W, H) == []


def test_probe_catches_bad_behaviour(tmp_path):
    st = design.normalize_style(STYLE)
    bad = KIT.replace("const enter = (f) => cl(f / (tr.in_frames || 12));",
                      "const enter = (f) => 1;")
    probs = design.probe_kit(tmp_path, bad, st, W, H)
    assert probs and "enter(0)" in probs[0]
    assert "does not load" in design.probe_kit(tmp_path, "function makeKit(T){ throw new Error('x') }",
                                               st, W, H)[0]


def test_rewrite_round_on_errors_and_better_round_kept(tmp_path, monkeypatch):
    fake = Staged([canned(), canned(draw=DRAW.replace("'预填充'", "'预填充 v2'"))])
    monkeypatch.setattr(llm, "ask", fake)
    # round 1: one error; round 2: two errors -> round 1 is kept
    reviews = iter([review([ERR]), review([ERR, dict(ERR, kind="clipped")])])
    vis_users = []
    monkeypatch.setattr(llm, "ask_images",
                        lambda s, u, imgs, max_tokens=0, long_side=960: vis_users.append(u) or next(reviews))
    dz = design.make_design(make_ctx(tmp_path))
    assert dz.rounds == 2 and "v2" not in dz.sample_code and len(dz.issues) == 1
    # a visual error with a sound kit: round 2 rewrites only the draw() (3 calls in total)
    assert [s for s, _ in fake.calls] == [1, 2, 2]
    u = fake.users(2)[1]
    assert "标签压住箭头" in u and "FINAL: do not change it" in u and "'预填充'" in u
    assert "REWRITE" in vis_users[1]
    sample = json.loads((tmp_path / "design" / "sample.json").read_text())
    assert sample["kept_round"] == 1 and sample["rounds"] == 2
    assert "v2" not in (tmp_path / "scenes_code" / "prefill.js").read_text()


def test_rewrite_after_broken_kit_keeps_fixed_round(tmp_path, monkeypatch):
    broken = KIT.replace("beatAt, enter", "enter")
    fake = Staged([canned(kit=broken), canned()])
    monkeypatch.setattr(llm, "ask", fake)
    monkeypatch.setattr(llm, "ask_images", lambda *a, **k: review([]))
    dz = design.make_design(make_ctx(tmp_path))
    assert dz.rounds == 1 and dz.kit_js == KIT and dz.issues == []
    # the probe catches the kit before any draw(): STEP 1 is redone with the probe's problem,
    # then a single STEP 2 (no draw() written against the broken kit)
    assert [s for s, _ in fake.calls] == [1, 1, 2]
    assert "beatAt" in fake.users(1)[1] and "This is STEP 1" in fake.users(1)[1]


def test_kit_broken_in_round_1_redoes_step_1_in_round_2(tmp_path, monkeypatch):
    broken = KIT.replace("beatAt, enter", "enter")
    fake = Staged([canned(kit=broken), canned(kit=broken), canned()])
    monkeypatch.setattr(llm, "ask", fake)
    monkeypatch.setattr(llm, "ask_images", lambda *a, **k: review([]))
    dz = design.make_design(make_ctx(tmp_path))
    # round 1: two kit attempts fail the probe, no draw(); round 2: one more kit, then draw()
    assert [s for s, _ in fake.calls] == [1, 1, 1, 2] and dz.rounds == 2 and dz.kit_js == KIT


def test_kit_that_does_not_parse_skips_step_2(tmp_path, monkeypatch):
    fake = Staged([canned(kit="function makeKit(T) { return {"), canned()])
    monkeypatch.setattr(llm, "ask", fake)
    monkeypatch.setattr(llm, "ask_images", lambda *a, **k: review([]))
    dz = design.make_design(make_ctx(tmp_path))
    assert [s for s, _ in fake.calls] == [1, 1, 2] and dz.kit_js == KIT


def test_cut_off_retries_shorter_once(tmp_path, monkeypatch):
    seen = []

    def ask(system, user, max_tokens=0):
        seen.append((user.endswith(design.TERSE), max_tokens))
        if len(seen) == 1:
            raise llm.CutOff(f"model output was cut off at {max_tokens} tokens", "x" * 99)
        return canned()
    monkeypatch.setattr(llm, "ask", ask)
    monkeypatch.setattr(llm, "ask_images", lambda *a, **k: review([]))
    logs = []
    dz = design.make_design(make_ctx(tmp_path), log=logs.append)
    assert dz.sample_id == "prefill" and dz.issues == []
    assert seen == [(False, design.STEP_TOKENS), (True, design.STEP_TOKENS),
                    (False, design.STEP_TOKENS)]
    assert any("step 1 cut off" in x and "99 chars" in x for x in logs)
    # a second cut-off in a row is a real failure
    monkeypatch.setattr(llm, "ask", lambda *a, **k: (_ for _ in ()).throw(
        llm.CutOff("model output was cut off at 1 tokens")))
    with pytest.raises(ValueError, match="cut off"):
        design.make_design(make_ctx(tmp_path))


def test_preset_seeds_style_and_reaches_prompt_below_feedback(tmp_path, monkeypatch):
    preset = {"name": "chalk", "label": "黑板粉笔", "theme": {"bg": "#203020", "accent": "#ffee88"},
              "type": {"title": 0.3}, "transition": {"in_frames": 18}}
    style = {k: v for k, v in STYLE.items() if k != "theme"}   # model gives no theme
    style["type"] = {"label": 0.04}
    fake = Staged([canned(style=style)])
    monkeypatch.setattr(llm, "ask", fake)
    monkeypatch.setattr(llm, "ask_images", lambda *a, **k: review([]))
    design.make_design(make_ctx(tmp_path), preset=preset)
    st = json.loads((tmp_path / "design" / "style.json").read_text())
    assert st["theme"]["bg"] == "#203020" and st["theme"]["accent"] == "#ffee88"
    assert st["type"]["title"] == 0.09 and st["type"]["label"] == 0.04   # clamped / model wins
    assert st["transition"]["in_frames"] == 18
    assert json.loads((tmp_path / "design" / "sample.json").read_text())["preset"] == "chalk"
    u = fake.users(1)[0]
    assert "## Style preset" in u and "黑板粉笔" in u
    fake2 = Staged([canned()])
    monkeypatch.setattr(llm, "ask", fake2)
    design.make_design(make_ctx(tmp_path), feedback=["更亮"], preset=preset)
    u = fake2.users(1)[0]
    assert u.index("HUMAN REVIEW NOTES") < u.index("## Style preset")


def test_both_rounds_broken_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(llm, "ask", lambda *a, **k: canned(draw="function draw(ctx){ }"))
    monkeypatch.setattr(llm, "ask_images", lambda *a, **k: review([]))
    with pytest.raises(ValueError, match="design failed"):
        design.make_design(make_ctx(tmp_path))


def test_feedback_reaches_prompt_with_previous_version(tmp_path, monkeypatch):
    users = []
    monkeypatch.setattr(llm, "ask", lambda s, u, max_tokens=0: users.append(u) or canned(scene="intro"))
    # (both steps return the same canned text; STEP 1 is users[-2], STEP 2 users[-1])
    monkeypatch.setattr(llm, "ask_images", lambda *a, **k: review([]))
    ctx = make_ctx(tmp_path)
    design.make_design(ctx)                       # first version: model picked intro
    design.make_design(ctx, feedback=["标题再大一点，换成蓝色强调色"])
    u = users[-1]
    assert u.startswith("## HUMAN REVIEW NOTES -- HIGHEST PRIORITY")
    assert "标题再大一点" in u and "previous version" in u and "Keep the sample scene \"intro\"" in u
    sample = json.loads((tmp_path / "design" / "sample.json").read_text())
    assert sample["feedback"] == ["标题再大一点，换成蓝色强调色"]
    design.make_design(ctx, feedback=["再加一条"])  # notes accumulate across revisions
    assert json.loads((tmp_path / "design" / "sample.json").read_text())["feedback"] == [
        "标题再大一点，换成蓝色强调色", "再加一条"]


def test_unknown_sample_falls_back_and_kit_unused_is_error(tmp_path, monkeypatch):
    plain = "function draw(ctx, f, n, W, H, T) { ctx.fillStyle = T.ink; ctx.fillRect(0, 0, f, 10); }"
    fake = Staged([canned(scene="nope", draw=plain), canned(scene="nope")])
    monkeypatch.setattr(llm, "ask", fake)
    monkeypatch.setattr(llm, "ask_images", lambda *a, **k: review([]))
    dz = design.make_design(make_ctx(tmp_path))
    assert dz.sample_id == "prefill" and dz.rounds == 2 and "T.k" in dz.sample_code
    assert [s for s, _ in fake.calls] == [1, 2, 2]  # a draw() that ignores the kit: draw-only redo


def test_design_system_has_contract():
    s = design.design_system()
    for name in design.REQUIRED:
        assert name + "(" in s
    assert "function draw(ctx, f, n, W, H, T)" in s and "=== DRAW ===" in s
    assert "__API__" not in s and "__DRAW_RULES__" not in s


# ---- modes contract §3: cached kit, kit stage, preset fixes, estimates -----------------------

from app.canvas import presets  # noqa: E402


def test_helper_names_split_and_drop():
    assert design.helper_names("chip/gpuBlock") == ["chip", "gpuBlock"]
    assert design.helper_names("a, b c") == ["a", "b", "c"]
    assert design.helper_names("T.k.bar(ctx, x, y)") == ["bar"]
    assert design.helper_names("数据块 / 9bad / ok") == ["ok"]
    st = design.normalize_style({"motifs": [{"name": "两种芯片", "helper": "cpuChip/gpuChip",
                                             "desc": "芯片"},
                                            {"name": "坏", "helper": "不是名字"},
                                            {"name": "token", "helper": "tokenChip"}],
                                 "kit_api": [{"name": "a, b", "sig": "x"}]})
    assert [m["helper"] for m in st["motifs"]] == ["cpuChip", "gpuChip", "tokenChip"]
    assert st["motifs"][2]["name"] == "token"
    names = [a["name"] for a in st["kit_api"]]
    assert {"a", "b", "cpuChip", "gpuChip", "tokenChip"} <= set(names)
    assert not [n for n in names if not design.IDENT.match(n)]


def test_preset_prompt_uses_design_note_without_copy_instruction(tmp_path):
    p = presets.get_preset("dark-keynote")
    ctx = make_ctx(tmp_path)
    u = design.design_user(ctx, ["更亮"], preset=p)
    assert 'STYLE PRESET "dark-keynote"' in u and p["prompt"] in u
    assert u.index("HUMAN REVIEW NOTES") < u.index("STYLE PRESET")
    # kit_extras are merged by code: the prompt lists them as ready T.k helpers, not as ideas
    assert design.EXTRAS_HEAD not in u and "ADDED TO THE KIT BY CODE" in u
    assert "bgGrid(" in u and "vignette(" in u


def test_merge_extras_real_probe_and_preset_wins(tmp_path):
    p = presets.get_preset("dark-keynote")
    clash = KIT.replace("tokenChip};", "tokenChip, vignette: () => 'model'};")
    merged = design.merge_extras(clash, p)
    assert design.MERGE_MARK in merged and page.check_js(merged, "kit") == []
    assert design.merge_extras(merged, p) == merged                     # idempotent
    assert design.unmerge_extras(merged) == clash.rstrip()
    assert design.merge_extras(KIT, {"id": "x"}) == KIT                 # no extras: unchanged
    st = design.finish_style(STYLE, None, p)
    assert st["preset"] == "dark-keynote"
    api = {a["name"]: a for a in st["kit_api"]}
    assert api["bgGrid"]["sig"].startswith("bgGrid(ctx, W, H, step")
    assert "rng" not in api
    # the probe sees every required function, the motif and the merged helpers on T.k
    assert design.kit_checks(make_ctx(tmp_path), merged, st) == []
    # a draw() that calls the preset helpers renders; vignette is the preset's, not the model's
    draw = r"""function draw(ctx, f, n, W, H, T) {
  const k = T.k; k.bgGrid(ctx, W, H, 20, {}); k.vignette(ctx, W, H, 0.5);
  if (typeof k.vignette(ctx, W, H, 0.5) === 'string') throw new Error('model vignette won');
  k.title(ctx, '标题', {f}); }"""
    ctx = make_ctx(tmp_path)
    ctx.kit_js, ctx.style = merged, st
    pg = ctx.page(["prefill"], {"prefill": draw})
    paths, errors = page.render_stills(pg, [5, 30], tmp_path / "st", W, H, prefix="m")
    assert errors == [] and len(paths) == 2


def test_make_kit_only_step_1_and_retries(tmp_path, monkeypatch):
    p = presets.get_preset("dark-keynote")
    broken = KIT.replace("beatAt, enter", "enter")
    fake = Staged([canned(kit=broken), canned()])
    monkeypatch.setattr(llm, "ask", fake)
    monkeypatch.setattr(llm, "ask_images", lambda *a, **k: pytest.fail("no vision review"))
    logs = []
    style, kit = design.make_kit(make_ctx(tmp_path), p, log=logs.append)
    assert [s for s, _ in fake.calls] == [1, 1]                         # no sample draw()
    assert "beatAt" in fake.users(1)[1]
    assert style["preset"] == "dark-keynote" and style["theme"]["bg"] == p["theme"]["bg"]  # pinned
    assert style["type"]["subtitle"] == p["type"]["subtitle"]           # seeded by the preset
    assert kit.startswith("function __modelKit(T)") and design.MERGE_MARK in kit
    assert "bgGrid" in {a["name"] for a in style["kit_api"]}
    assert not (tmp_path / "design").exists()                           # writes no design files
    monkeypatch.setattr(llm, "ask", Staged([canned(kit=broken), canned(kit=broken)]))
    with pytest.raises(ValueError, match="kit failed"):
        design.make_kit(make_ctx(tmp_path), p)


def _cached(tmp_path, monkeypatch, preset=None):
    monkeypatch.setattr(llm, "ask", Staged([canned()]))
    return design.make_kit(make_ctx(tmp_path / "kit"), preset)


def test_cached_kit_skips_step_1(tmp_path, monkeypatch):
    p = presets.get_preset("dark-keynote")
    cached = _cached(tmp_path, monkeypatch, p)
    fake = Staged([canned(kit="SHOULD NOT BE USED")])
    monkeypatch.setattr(llm, "ask", fake)
    monkeypatch.setattr(llm, "ask_images", lambda *a, **k: review([]))
    logs = []
    dz = design.make_design(make_ctx(tmp_path), log=logs.append, preset=p, cached=cached)
    assert [s for s, _ in fake.calls] == [2] and dz.rounds == 1
    assert dz.kit_js == cached[1] and dz.style["preset"] == "dark-keynote"
    assert dz.sample_id == "prefill"                                    # densest middle scene
    assert "bgGrid(" in fake.users(2)[0] and "FINAL: do not change it" in fake.users(2)[0]
    sample = json.loads((tmp_path / "design" / "sample.json").read_text())
    assert sample["cached_kit"] is True and sample["reason"] == "按信息密度自动选择"
    assert set(sample["timings"]) == {"round1", "total"}
    assert "kit" not in sample["timings"]["round1"] and "draw" in sample["timings"]["round1"]
    assert (tmp_path / "design" / "kit.js").read_text() == cached[1]
    assert any("cached style + kit" in x for x in logs)


def test_cached_kit_broken_is_rewritten_in_round_2(tmp_path, monkeypatch):
    style, _ = _cached(tmp_path, monkeypatch)
    broken = KIT.replace("beatAt, enter", "enter")
    fake = Staged([canned()])
    monkeypatch.setattr(llm, "ask", fake)
    monkeypatch.setattr(llm, "ask_images", lambda *a, **k: review([]))
    dz = design.make_design(make_ctx(tmp_path), cached=(style, broken))
    # round 1: the probe fails the cached kit (no draw); round 2: STEP 1 then STEP 2
    assert [s for s, _ in fake.calls] == [1, 2] and dz.rounds == 2 and dz.kit_js == KIT
    assert "beatAt" in fake.users(1)[0] and broken in fake.users(1)[0]


def test_cached_kit_with_human_notes_rewrites_the_kit(tmp_path, monkeypatch):
    cached = _cached(tmp_path, monkeypatch)
    monkeypatch.setattr(llm, "ask_images", lambda *a, **k: review([]))
    monkeypatch.setattr(llm, "ask", Staged([canned()]))
    design.make_design(make_ctx(tmp_path), cached=cached)
    fake = Staged([canned()])
    monkeypatch.setattr(llm, "ask", fake)
    design.make_design(make_ctx(tmp_path), feedback=["背景换成浅色"], cached=cached)
    assert [s for s, _ in fake.calls] == [1, 2] and "背景换成浅色" in fake.users(1)[0]


def test_no_round_2_when_round_1_has_only_warnings(tmp_path, monkeypatch):
    fake = Staged([canned()])
    monkeypatch.setattr(llm, "ask", fake)
    warn = {"severity": "warn", "kind": "empty", "detail": "右侧空", "fix": "放大"}
    monkeypatch.setattr(llm, "ask_images", lambda *a, **k: review([warn, dict(warn, kind="static")]))
    dz = design.make_design(make_ctx(tmp_path))
    assert dz.rounds == 1 and len(dz.issues) == 2 and [s for s, _ in fake.calls] == [1, 2]


# Job 20261204-085949-e20d3c of the 2026-12-04 blind eval: narration, beat words, the real
# durations.json and beats.json frames (Polly Zhiyu + Whisper).
REAL_SCENES = [
    ("title_card", "区块链不是不能改，而是改了会被发现，改起来代价太大。", ["会被发现", "代价太大"]),
    ("hash_fingerprint", "哈希就像数据的数字指纹。区块里的交易会汇总成一个默克尔根，哪怕只改一个字节，"
     "这个根就会变。", ["数字指纹", "默克尔根", "一个字节", "根就会变"]),
    ("chain_link", "每个区块都存着前一个区块的指纹。改动一个区块，后面所有区块都会对不上，只能全部重做。",
     ["前一个区块的指纹", "改动一个区块", "对不上", "全部重做"]),
    ("pow_cost", "在工作量证明中，每重做一个区块，都要消耗真实的算力和电费，而且这些成本收不回来。",
     ["工作量证明", "算力和电费", "收不回来"]),
    ("etc_attack", "不过这并不绝对。2019年1月，以太坊经典遭到百分之五十一攻击，攻击者双花了约一百一十万"
     "美元。", ["并不绝对", "百分之五十一攻击", "一百一十万美元"]),
    ("recap", "数字指纹让改动暴露，链条和算力让篡改代价太大。", ["改动暴露", "代价太大"]),
]
REAL_FRAMES = [186, 309, 295, 265, 313, 182]
REAL_BEAT_FRAMES = [88, 132, 61, 162, 218, 254, 55, 112, 203, 236, 21, 144, 212, 26, 141, 236,
                    45, 128]


def real_scenes():
    return [{"id": i, "title": i, "narration": t, "visual": "示意图",
             "beats": [{"word": w, "cue": f"{w} 出现"} for w in ws]} for i, t, ws in REAL_SCENES]


def test_estimate_frames_and_beats_close_to_real():
    scenes = real_scenes()
    est = design.estimate_frames(scenes)
    err = design.estimate_error(est, REAL_FRAMES)
    assert err["scenes"] == 6 and err["mean_rel"] < 0.08 and err["max_frames"] <= 45
    assert abs(err["total_est"] - err["total_real"]) / err["total_real"] < 0.08
    # a scene = narrate.py LEAD + speech + TAIL
    assert est[0] == round((450 + design.speech_seconds(scenes[0]["narration"]) * 1000 + 850)
                           / 1000 * 30)
    beats = design.estimate_beats(scenes, est)
    assert [b["word"] for b in beats] == [w for _, _, ws in REAL_SCENES for w in ws]
    assert set(beats[0]) == {"scene", "word", "cue", "frame", "t"}
    off = [abs(b["frame"] - r) for b, r in zip(beats, REAL_BEAT_FRAMES)]
    assert sum(off) / len(off) < 15 and max(off) < 45
    # frames inside the scene, rising within a scene, t global
    assert all(0 <= b["frame"] < n for b in beats for s, n in zip(scenes, est) if b["scene"] == s["id"])
    assert beats[2]["t"] == round((est[0] + beats[2]["frame"]) / 30, 3)
    # latin acronyms are spelled, a beat word missing from the narration is dropped
    assert design.speech_seconds("TCP") > design.speech_seconds("Prefill")
    odd = [{"id": "a", "narration": "客户端发 SYN。", "beats": [{"word": "syn"}, {"word": "不在"}]}]
    assert [b["word"] for b in design.estimate_beats(odd, [90])] == ["syn"]


def test_same_sample_code_runs_on_estimated_and_real_frames(tmp_path):
    """Contract §3: the sample draw() times itself with f / n and T.k.beatAt, so the code
    written against estimated frames renders without draw() errors on the real ones."""
    scenes = real_scenes()
    sid = "hash_fingerprint"
    draw = r"""function draw(ctx, f, n, W, H, T) {
  const k = T.k; const a = k.enter(f) * k.exit(f, n);
  if (!(n > 0)) throw new Error('bad n');
  ctx.save(); ctx.globalAlpha = a;
  k.title(ctx, '哈希指纹', {f});
  const words = ['数字指纹', '默克尔根', '一个字节', '根就会变'];
  words.forEach((w, i) => {
    const at = k.beatAt(w, Math.round(n * (0.15 + 0.2 * i)));
    if (at == null || at < -20 || at > n) throw new Error('beat ' + w + ' at ' + at + ' of ' + n);
    const t = k.reveal(f, at, 15);
    k.panel(ctx, w, W * (0.08 + 0.22 * i), H * 0.4, {maxW: W * 0.2, alpha: t});
  });
  k.tokenChip(ctx, W * 0.8, H * 0.2, H * 0.06, {alpha: a});
  ctx.restore(); }"""
    st = design.normalize_style(STYLE)
    est = design.estimate_frames(scenes)
    runs = {"estimated": (est, design.estimate_beats(scenes, est)),
            "real": (REAL_FRAMES, [dict(b, frame=r) for b, r in
                                   zip(design.estimate_beats(scenes, REAL_FRAMES), REAL_BEAT_FRAMES)])}
    assert est[1] != REAL_FRAMES[1]
    for name, (frames, beats) in runs.items():
        ctx = Ctx(tmp_path / name, scenes, list(frames), W, H, beats, {}, style=st, kit_js=KIT)
        ctx.d.mkdir()
        n = ctx.frames_of(sid)
        sb = page.beats_by_scene(beats)[sid]
        at = design.still_frames(n, sb) + [0, n - 1]
        pg = ctx.page([sid], {sid: draw})
        paths, errors = page.render_stills(pg, sorted(set(at)), ctx.d / "st", W, H, prefix=name)
        assert errors == [], (name, errors)
        assert len(paths) == len(set(at)) and paths[0].read_bytes()[:4] == b"\x89PNG"
