"""Global review (docs/CANVAS_AGENTS_CONTRACT.md §8.2). The vision call is mocked; stills are
really rendered through page.render_stills (Chromium)."""
import json
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from app import llm
from app.canvas import page, review


@dataclass
class Ctx:  # stand-in for workers.WorkContext (§8.0) until part D lands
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
        html = page.build_page([self.scenes[i] for i in idx], [self.frames[i] for i in idx],
                               codes, self.width, self.height, kit_js=self.kit_js,
                               style=self.style, beats=self.beats, bg_data_url=self.bg_data_url,
                               images=self.images, clips=self.clips)
        return page.write_page(self.d, html)

    def frames_of(self, sid):
        return self.frames[[s["id"] for s in self.scenes].index(sid)]


SCENES = [{"id": s, "title": s.upper(), "narration": f"{s} 的旁白", "visual": f"{s} 的画面"}
          for s in ("intro", "how", "why", "recap")]
FRAMES = [40, 60, 50, 40]
STYLE = {"theme": {"bg": "#101418", "ink": "#eeeeee", "accent": "#e0603f"},
         "safe": {"caption_bottom": 0.16}, "transition": {"rule": "每段从空白背景开始"}}


def _code(color):
    return ("function draw(ctx, f, n, W, H, T){ ctx.globalAlpha = Math.min(1, f/12);"
            f" ctx.fillStyle = '{color}'; ctx.fillRect(W*0.1, H*0.2, W*0.8*(f+1)/n, H*0.4); }}")


CODES = {"intro": _code("#e0603f"), "how": _code("#7fb0c8"), "why": _code("#e0c040"),
         "recap": _code("#80c080")}
GOOD = json.dumps({"issues": [
    {"scene": "why", "severity": "error", "kind": "caption_zone", "detail": "字压到字幕区", "fix": "上移"},
    {"scene": "how@0.95", "severity": "minor", "kind": "Cut-Off", "detail": "右侧裁切", "fix": "缩小"},
    {"scene": "ghost", "severity": "error", "kind": "overlap", "detail": "x", "fix": "y"}],
    "summary": "整体统一"}, ensure_ascii=False)


def _ctx(tmp_path, **kw):
    beats = [{"scene": "how", "word": "how", "cue": "柱子长高", "frame": 20, "t": 1.0}]
    return Ctx(tmp_path, SCENES, FRAMES, 320, 180, beats, {}, style=STYLE, **kw)


def test_plan_stills_boundaries_between_groups():
    st = review.plan_stills(SCENES, FRAMES, [[0, 1], [2, 3]])
    assert [s["label"] for s in st] == [
        "intro@0.50", "intro@0.95", "how@0.50", "how@0.95", "how@end",
        "why@f14", "why@0.50", "why@0.95", "recap@0.50", "recap@0.95"]
    by = {s["label"]: s for s in st}
    assert by["how@end"]["frame"] == 40 + 59 and by["how@end"]["boundary"] == "g1→g2"
    assert by["why@f14"]["frame"] == 100 + 14 and by["why@f14"]["boundary"] == "g1→g2"
    assert by["intro@0.95"]["boundary"] == ""
    assert [s["frame"] for s in st] == sorted(s["frame"] for s in st)


def test_plan_stills_sample_scene_is_its_own_owner():
    # scene 0 is the design sample (not in any group): boundary sample→g1 and g1→g2
    st = review.plan_stills(SCENES, FRAMES, [[1, 2], [3]])
    lab = {s["label"]: s["boundary"] for s in st if s["boundary"]}
    assert lab == {"intro@end": "sample→g1", "how@f14": "sample→g1",
                   "why@end": "g1→g2", "recap@f14": "g1→g2"}


def test_parse_review_robust():
    ids = ["a", "b"]
    obj, err = review.parse_review("Here you go:\n```json\n" + json.dumps(
        {"issues": [{"scene": "a@0.50", "severity": "ERROR", "kind": "text overlap",
                     "detail": "d", "fix": "f"}], "summary": "s"}) + "\n```\nthanks", ids)
    assert err == "" and obj["issues"] == [{"scene": "a", "severity": "error",
                                            "kind": "wrong_content", "detail": "d", "fix": "f"}]
    obj, _ = review.parse_review('[{"scene":"b","severity":"warn","kind":"truncated"}]', ids)
    assert obj["issues"][0]["kind"] == "clipped" and obj["summary"] == ""
    obj, _ = review.parse_review('{"issues": []}', ids)
    assert obj == {"issues": [], "summary": ""}
    assert review.parse_review("no json {here", ids)[0] is None
    assert review.parse_review('{"issues": "none"}', ids)[0] is None


def test_global_review_mocked_vision_with_real_stills(tmp_path, monkeypatch):
    calls, sheets = [], []
    real_sheet = page.contact_sheet

    def fake_sheet(paths, cols=4, cell_w=480, labels=None):
        sheets.append((len(paths), cols, list(labels or [])))
        return real_sheet(paths, cols, cell_w, labels)

    def fake_ask(system, user, images, max_tokens=2000, long_side=960):
        calls.append((system, user, images, long_side))
        return GOOD

    monkeypatch.setattr(page, "contact_sheet", fake_sheet)
    monkeypatch.setattr(llm, "ask_images", fake_ask)
    log = []
    ctx = _ctx(tmp_path)
    res = review.global_review(ctx, CODES, [[0, 1], [2, 3]], log=log.append)

    # one vision call, the 10 stills fit one image; the full sheet has the expected labels
    assert len(calls) == 1 and len(calls[0][2]) == 1 and calls[0][3] == 1568
    assert sheets[0][2] == [s["label"] for s in res["stills"]] and sheets[0][0] == 10
    assert (tmp_path / "review" / "sheet.jpg").read_bytes()[:2] == b"\xff\xd8"
    assert Image.open(tmp_path / "review" / "sheet.jpg").size == (4 * 480, 3 * (270 + 22))
    # real stills: the 'how' scene is drawn in its own colour, boundary frame faded in
    still = Image.open(tmp_path / "review" / "stills" / "r_00070.png").convert("RGB")
    assert still.getpixel((60, 70)) == (127, 176, 200)
    user = calls[0][1]
    assert "how@end" in user and "why@f14" in user and "BOUNDARY g1→g2" in user
    assert "- how@end | why@f14: owner g1→g2" in user
    assert "- g1: intro, how" in user and "- g2: why, recap" in user
    assert "每段从空白背景开始" in user and "bottom 16%" in user and "「how」→柱子长高" in user
    assert "boundary_jump" in calls[0][0] and "caption_zone" in calls[0][0]
    # issues: ghost scene dropped, label-style scene mapped, kind/severity coerced
    assert res["issues"] == [
        {"scene": "why", "severity": "error", "kind": "caption_zone", "detail": "字压到字幕区", "fix": "上移"},
        {"scene": "how", "severity": "warn", "kind": "clipped", "detail": "右侧裁切", "fix": "缩小"}]
    saved = json.loads((tmp_path / "review" / "global.json").read_text())
    assert saved["summary"] == "整体统一" and saved["rounds"] == 1 and saved["parse_error"] is None
    assert saved["groups"] == [["intro", "how"], ["why", "recap"]]
    assert review.error_counts(saved) == {"why": 1}
    assert review.issues_by_group(saved, SCENES, [[0, 1], [2, 3]]) == {1: [saved["issues"][0]]}
    assert any("1 个错误" in x for x in log)


def test_global_review_malformed_json_retried_once(tmp_path, monkeypatch):
    answers = ["Sure! The issues are: scene why overlaps", GOOD]
    calls = []

    def fake_ask(system, user, images, max_tokens=2000, long_side=960):
        calls.append(user)
        return answers.pop(0)

    monkeypatch.setattr(llm, "ask_images", fake_ask)
    res = review.global_review(_ctx(tmp_path), CODES, [[0, 1], [2, 3]])
    assert len(calls) == 2 and "not valid JSON" in calls[1]
    assert len(res["issues"]) == 2 and res["parse_error"] is None


def test_global_review_unparseable_and_draw_errors(tmp_path, monkeypatch):
    calls = []

    def fake_ask(system, user, images, max_tokens=2000, long_side=960):
        calls.append(user)
        return "not json at all"

    monkeypatch.setattr(llm, "ask_images", fake_ask)
    codes = dict(CODES, why="function draw(ctx, f, n, W, H, T){ throw new Error('boom'); }",
                 recap=None)
    res = review.global_review(_ctx(tmp_path), codes, [[0, 1], [2, 3]])
    assert len(calls) == 2 and res["parse_error"]
    assert {(i["scene"], i["kind"], i["severity"]) for i in res["issues"]} == {
        ("why", "empty", "error"), ("recap", "empty", "error")}
    assert "boom" in [i for i in res["issues"] if i["scene"] == "why"][0]["detail"]
    assert "raised draw() errors" in calls[0] and "recap" in calls[0]


def test_global_review_vision_failure_does_not_raise(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("throttled")

    monkeypatch.setattr(llm, "ask_images", boom)
    res = review.global_review(_ctx(tmp_path), CODES, [[0, 1], [2, 3]])
    assert res["issues"] == [] and "throttled" in res["parse_error"]


def test_many_stills_are_split_over_images(tmp_path, monkeypatch):
    scenes = [{"id": f"s{i}", "title": f"S{i}", "narration": "", "visual": ""} for i in range(8)]
    frames = [40] * 8
    codes = {s["id"]: _code("#e0603f") for s in scenes}
    got = []
    monkeypatch.setattr(llm, "ask_images", lambda s, u, imgs, **k: got.append(imgs) or '{"issues":[]}')
    ctx = Ctx(tmp_path, scenes, frames, 320, 180, [], {})
    groups = [[0, 1], [2, 3, 4], [5, 6, 7]]
    res = review.global_review(ctx, codes, groups)
    n = len(res["stills"])
    assert n == 16 + 4 and len(got[0]) == 2
    assert (tmp_path / "review" / "sheet_1.jpg").exists() and (tmp_path / "review" / "sheet_2.jpg").exists()
