"""Design sample, theme.json schema and style presets of the 3D website generator
(SITE_CONTRACT §6). Bedrock is mocked; part C's page.py is the FakePage stand-in."""
import json

import pytest

from app.site import design as D
from app.site import presets as PR
from app.site import workers as W
from test_site_workers import ASSET, FACTS, FakePage, fake_page, mk_plan, mod  # noqa: F401


def design_reply(sid, theme=None, src=None, reason="冷峻的展厅感"):
    theme = theme if theme is not None else {
        "palette": {"bg": "#101010", "ink": "#fafafa", "dim": "#888888", "accent": "#ffaa00",
                    "accent2": "#33aaff"},
        "moods": {"calm": {"fog": None}, "bright": {"light": {"key_intensity": 4}}},
        "mood_default": "calm", "layout": "right", "notes": "示例"}
    src = src if src is not None else mod(sid, "sample")
    return f"=== THEME ===\n{json.dumps(theme)}\n=== REASON ===\n{reason}\n=== SECTION ===\n```js\n{src}\n```\n"


@pytest.fixture
def sd(tmp_path, fake_page):  # noqa: F811
    return W.SiteContext(d=tmp_path, plan=mk_plan(), theme={}, assets=[ASSET], facts=FACTS)


class Fake:
    def __init__(self, replies, reviews):
        self.replies, self.reviews = list(replies), list(reviews)
        self.asks, self.looks = [], []

    def ask(self, system, user, max_tokens=8000, effort=None):
        self.asks.append({"system": system, "user": user})
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    def ask_images(self, system, user, images, max_tokens=2000, long_side=960, effort=None):
        self.looks.append({"user": user, "n": len(images)})
        return self.reviews.pop(0)


@pytest.fixture
def fake_llm(monkeypatch):
    def make(replies, reviews=()):
        f = Fake(replies, reviews)
        monkeypatch.setattr("app.llm.ask", f.ask)
        monkeypatch.setattr("app.llm.ask_images", f.ask_images)
        return f
    return make


OK = json.dumps({"issues": [], "summary": "干净"})
BAD = json.dumps({"issues": [{"severity": "error", "kind": "camera_clip", "detail": "p=0.75 相机进入模型",
                              "fix": "拉远"}, {"severity": "warn", "kind": "nonsense", "detail": "x"}],
                  "summary": "有问题"})


# ---------------------------------------------------------------- theme schema

def test_normalize_theme_defaults_clamps_and_plan_moods():
    t, probs = D.normalize_theme({"type": {"h1": 99, "body": "x"}, "post": {"bloom": True, "dof": {"aperture": 3},
                                  "grain": -1}, "layout": "top", "palette": {"accent": "orange"}},
                                 None, ["a", "b"])
    assert t["type"]["h1"] == 7.0 and t["type"]["body"] == D.TYPE_CLAMP["body"][2]
    # dof without a focus distance stays off (kit schema: null or {focus, aperture})
    assert t["post"] == {"bloom": 0.3, "dof": None, "grain": 0.0, "vignette": 0.3}
    assert t["layout"] == "left" and t["palette"]["accent"] == D.DEFAULT_THEME["palette"]["accent"]
    assert set(t["moods"]) == {"default", "a", "b"} and t["mood_default"] == "default"
    assert any("'a' used by the plan" in p for p in probs) and any("orange" in p for p in probs)
    for m in t["moods"].values():
        assert set(D.MOOD_KEYS) <= set(m)


def test_normalize_theme_preset_base_and_model_moods():
    pre = PR.get_preset("night-neon")
    raw = {"moods": {"intro": {"sky": "stars", "fog": None, "light": {"key": "#zz0000"}},
                     "close": {"ground": "#123456"}}, "mood_default": "intro"}
    t, probs = D.normalize_theme(raw, pre, ["intro", "close"])
    assert t["preset"] == "night-neon" and "best_for" not in t and "source" not in t
    assert t["palette"] == pre["palette"] and t["post"]["bloom"] == pre["post"]["bloom"]
    assert list(t["moods"]) == ["intro", "close"]
    # "stars" is no colour / sky form of the kit -> bg; fog null stays off
    assert t["moods"]["intro"]["sky"] == "bg" and t["moods"]["intro"]["fog"] is None
    # flat light form converted; the bad colour reset
    assert t["moods"]["intro"]["light"]["key"]["color"] == "#ffffff"
    assert t["moods"]["close"]["ground"]["color"] == "#123456"
    assert len(probs) == 2 and any("stars" in p for p in probs) and any("zz0000" in p for p in probs)
    # no model moods -> the preset's moods, plan moods copied from its default
    t2, _ = D.normalize_theme({}, pre, ["x"])
    assert set(t2["moods"]) == set(pre["moods"]) | {"x"}
    # the round trip of a written theme is stable
    t3, p3 = D.normalize_theme(t, None, ["intro", "close"])
    assert t3 == t and p3 == []


def test_pick_sample_skips_hero_outro_and_ends():
    plan = mk_plan(5)  # kinds hero, feature, parts(+hotspot, asset), specs, outro
    assert D.pick_sample(plan) == "s2"
    plan["sections"][3]["specs"] = [{"k": "a", "v": "1"}] * 5
    assert D.pick_sample(plan) == "s3"
    two = {"sections": [{"id": "a", "kind": "hero"}, {"id": "b", "kind": "feature", "body": "x"}]}
    assert D.pick_sample(two) == "b"
    only = {"sections": [{"id": "a", "kind": "hero"}, {"id": "b", "kind": "outro"}]}
    assert D.pick_sample(only) == "a"
    with pytest.raises(ValueError):
        D.pick_sample({"sections": []})


def test_parse_design_variants():
    r = D.parse_design(design_reply("s2"))
    assert r["problems"] == [] and r["reason"] == "冷峻的展厅感"
    assert r["sample_src"].startswith("export default") and "```" not in r["sample_src"]
    r = D.parse_design("here you go\n" + mod("s2"))
    assert r["sample_src"].startswith("export default") and "THEME" in r["problems"][0]
    r = D.parse_design("=== THEME ===\n{bad json\n=== SECTION ===\n" + mod("s2"))
    assert any("not valid JSON" in p for p in r["problems"])
    assert D.parse_design("")["problems"]


def test_parse_issues_coerces():
    issues, summary = D.parse_issues(BAD)
    assert [(i["kind"], i["severity"]) for i in issues] == [("camera_clip", "error"), ("other", "warn")]
    with pytest.raises(ValueError):
        D.parse_issues('{"x": 1}')


# ---------------------------------------------------------------- make_design

def test_make_design_one_clean_round_writes_everything(sd, fake_page, fake_llm):  # noqa: F811
    f = fake_llm([design_reply("s2")], [OK])
    pre = PR.get_preset("studio-white")
    res = D.make_design(sd, preset=pre)
    assert res["sample_id"] == "s2" and res["rounds"] == 1 and res["issues"] == []
    assert res["theme"]["layout"] == "right" and res["theme"]["preset"] == "studio-white"
    assert set(res["theme"]["moods"]) == {"calm", "bright"}
    assert sd.theme == res["theme"]
    d = sd.d
    assert json.loads((d / "theme.json").read_text()) == res["theme"]
    assert (d / "sections" / "s2.js").read_text() == res["sample_src"]
    s = json.loads((d / "design" / "sample.json").read_text())
    assert s["section"] == "s2" and s["preset"] == "studio-white" and s["kept_round"] == 1
    assert len(list((d / "design").glob("sample_[0-9].png"))) == len(D.STILL_PS)
    assert (d / "design" / "sample_sheet.jpg").stat().st_size > 0
    u = f.asks[0]["user"]
    for want in ("Moods the plan uses", "calm", "bright", "## The sample section: s2", "Style preset",
                 pre["prompt"][:40], "示例模型", "Site type showcase"):
        assert want in u, want
    assert "export default" in f.asks[0]["system"]
    assert f.looks[0]["n"] == len(D.STILL_PS) and "p=0.05" in f.looks[0]["user"]
    shots = fake_page.renders[-1]["shots"]
    assert shots == [("s2", p) for p in D.STILL_PS]
    assert fake_page.builds[-1]["theme"]["layout"] == "right"


def test_make_design_second_round_on_errors_keeps_better(sd, fake_page, fake_llm):  # noqa: F811
    f = fake_llm([design_reply("s2"), design_reply("s2", src=mod("s2", "v2"))], [BAD, OK])
    res = D.make_design(sd)
    assert res["rounds"] == 2 and res["kept_round"] == 2 and "/* v2 */" in res["sample_src"]
    u2 = f.asks[1]["user"]
    assert "Previous version" in u2 and "camera_clip" in u2 and "/* sample */" in u2
    assert "This is a REWRITE" in f.looks[1]["user"]
    hist = json.loads((sd.d / "design" / "sample.json").read_text())["history"]
    assert [h["errors"] for h in hist] == [1, 0]


def test_make_design_keeps_round_one_when_round_two_is_worse(sd, fake_page, fake_llm):  # noqa: F811
    worse = json.dumps({"issues": [{"severity": "error", "kind": "empty", "detail": "a"},
                                   {"severity": "error", "kind": "overlap", "detail": "b"}]})
    fake_llm([design_reply("s2"), design_reply("s2", src=mod("s2", "v2"))], [BAD, worse])
    res = D.make_design(sd)
    assert res["kept_round"] == 1 and "/* sample */" in res["sample_src"]


def test_make_design_code_error_skips_vision_then_fixes(sd, fake_page, fake_llm):  # noqa: F811
    f = fake_llm([design_reply("s2", src=mod("s2", "THROW")), design_reply("s2")], [OK])
    res = D.make_design(sd)
    assert res["kept_round"] == 2 and len(f.looks) == 1
    assert "TypeError" in f.asks[1]["user"]


def test_make_design_static_check_and_perf(sd, fake_page, fake_llm):  # noqa: F811
    f = fake_llm([design_reply("s2", src="export default {}; Math.random()"),
                  design_reply("s2", src=mod("s2", "HEAVY"))], [OK])
    res = D.make_design(sd)
    assert any(i["kind"] == "perf" and "500000" in i["detail"] for i in res["issues"])
    assert "banned API" in f.asks[1]["user"]


def test_make_design_fails_when_no_round_renders(sd, fake_page, fake_llm):  # noqa: F811
    fake_llm([design_reply("s2", src="nothing"), "garbage"])
    with pytest.raises(ValueError, match="design failed"):
        D.make_design(sd)
    assert not (sd.d / "theme.json").exists()


def test_make_design_cutoff_retries_shorter(sd, fake_page, fake_llm):  # noqa: F811
    f = fake_llm([ValueError("model output was cut off at 32000 tokens"), design_reply("s2")], [OK])
    res = D.make_design(sd)
    assert res["rounds"] == 1 and "LENGTH LIMIT" in f.asks[1]["user"]


def test_make_design_feedback_rewrites_previous(sd, fake_page, fake_llm):  # noqa: F811
    fake_llm([design_reply("s2")], [OK])
    D.make_design(sd)
    sd.plan["sections"][3]["specs"] = [{"k": "a", "v": "1"}] * 9   # would now pick s3
    f = fake_llm([design_reply("s2", src=mod("s2", "fb"))], [OK])
    res = D.make_design(sd, feedback="背景再暗一点")
    assert res["sample_id"] == "s2"                                  # sample kept
    u = f.asks[0]["user"]
    assert u.startswith("## HUMAN NOTES") and "背景再暗一点" in u and "Previous version" in u
    f = fake_llm([design_reply("s2")], [OK])
    D.make_design(sd, feedback=["标注更大"])
    s = json.loads((sd.d / "design" / "sample.json").read_text())
    assert s["feedback"] == ["背景再暗一点", "标注更大"]
    assert "背景再暗一点" in f.asks[0]["user"]


def test_make_design_vision_failure_is_not_fatal(sd, fake_page, monkeypatch):  # noqa: F811
    monkeypatch.setattr("app.llm.ask", lambda *a, **k: design_reply("s2"))

    def boom(*a, **k):
        raise RuntimeError("throttled")
    monkeypatch.setattr("app.llm.ask_images", boom)
    logs = []
    res = D.make_design(sd, log=logs.append)
    assert res["rounds"] == 1 and any("vision review failed" in m for m in logs)


# ---------------------------------------------------------------- presets

def test_presets_cover_contract_set_and_validate():
    ids = {p["id"] for p in PR.list_presets()}
    assert {"dark-showroom", "studio-white", "golden-hour", "blueprint", "night-neon",
            "minimal-editorial"} <= ids
    covered = set()
    for pid in ids:
        p = PR.get_preset(pid)
        assert PR.validate(p) == [], pid
        covered |= set(p["best_for"]) & set(PR.SITE_TYPES)
        assert p["source"]["item"].startswith("https://")
    assert covered == set(PR.SITE_TYPES)


def test_preset_validate_catches_problems():
    p = PR.get_preset("blueprint")
    p["palette"]["bg"] = "blue"
    p["mood_default"] = "nope"
    p["source"]["author"] = ""
    bad = PR.validate(p)
    assert any("palette.bg" in b for b in bad) and any("mood_default" in b for b in bad)
    assert any("source.author" in b for b in bad)
    assert PR.validate({"id": "x"})[0].startswith("missing")


def test_preset_pick_and_resolve():
    assert PR.pick({"site_type": "showcase"}) == "dark-showroom"
    assert PR.pick({"site_type": "brand"}) == "night-neon"
    assert PR.pick({"site_type": "auto", "scene": {"world": "studio"}}) == "studio-white"
    assert PR.pick({}) == PR.DEFAULT_ID
    assert PR.resolve(None) is None and PR.resolve("none") is None
    assert PR.resolve("auto", {"site_type": "place"})["id"] == "golden-hour"
    a = PR.resolve("blueprint")
    a["palette"]["bg"] = "#000000"
    assert PR.get_preset("blueprint")["palette"]["bg"] != "#000000"   # copies
    with pytest.raises(KeyError):
        PR.get_preset("missing")


# ---------------------------------------------------------------- one mood schema (integration)

def test_presets_are_in_the_kit_mood_schema():
    """Every preset's moods and post are in the schema runtime/kit.js reads (design.normalize_mood
    is the converter; normalising an in-schema mood changes nothing)."""
    for p in PR.list_presets():
        pre = PR.get_preset(p["id"])
        assert PR.validate(pre) == [], p["id"]
        for name, m in pre["moods"].items():
            assert D.mood_problems(m) == [], (p["id"], name)
            light = m["light"]
            assert isinstance(light, str) or not any(k.endswith(("_intensity", "_dir")) for k in light)
            assert m["env"]["kind"] in D.ENV_KINDS and m["ground"]["kind"] in D.GROUND_KINDS
        post = pre["post"]
        assert post["dof"] is None or set(post["dof"]) == {"focus", "aperture"}


def test_flat_mood_form_is_converted():
    m = D.normalize_mood({"light": {"key": "#ffeedd", "key_intensity": 3, "key_dir": [1, 2, 3],
                                    "ambient": 0.2},
                          "env": {"kind": "sky", "intensity": 1.2},
                          "ground": {"kind": "reflective", "color": "#101010"},
                          "sky": {"kind": "gradient", "top": "#000000", "bottom": "accent"},
                          "fog": {"color": "bg", "near": 5, "far": 2}})
    assert m["light"]["key"] == {"color": "#ffeedd", "intensity": 3.0, "dir": [1.0, 2.0, 3.0]}
    assert m["light"]["ambient"] == {"color": "#ffffff", "intensity": 0.2}
    assert m["env"]["kind"] == "gradient"
    assert m["ground"]["kind"] == "plane" and m["ground"]["metalness"] == 0.4
    assert m["sky"] == {"top": "#000000", "bottom": "accent"}
    assert m["fog"] == {"color": "bg", "near": 5.0, "far": 6.0}
    assert D.normalize_mood({"light": "dramatic", "sky": "#123"})["light"] == "dramatic"


def _kit_exports():
    import subprocess
    from pathlib import Path
    kit = Path(D.__file__).parent / "runtime" / "kit.js"
    js = (f"import('{kit.as_uri()}').then(m => console.log(JSON.stringify("
          "{eases: m.EASE_NAMES, kinds: m.PROCEDURAL_KINDS, presets: m.MOOD_PRESETS})))")
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=60, check=True)
    return json.loads(out.stdout)


def test_kit_implements_plan_eases_and_light_presets():
    from app.site import plan as P
    ex = _kit_exports()
    assert set(P.EASES) <= set(ex["eases"])
    assert set(D.LIGHT_PRESETS) == set(ex["presets"])
    assert set(P.RUNTIME_PROCEDURAL) == set(ex["kinds"])


def test_kit_particles_accept_a_number_drift_and_terrain_is_sunk():
    """Acceptance found NaN positions from particles({drift: 0.35}) and z-fighting between the
    site terrain's flat centre and the ground plane; both fixed in kit.js."""
    import subprocess
    from pathlib import Path
    kit = Path(D.__file__).parent / "runtime" / "kit.js"
    js = f"""
import('{kit.as_uri()}').then((m) => {{
  const src = require('fs').readFileSync('{kit}', 'utf8');
  console.log(JSON.stringify({{num: src.includes('Array.isArray(o.drift)'), sink: src.includes('- sink'),
                              offset: src.includes('polygonOffset: true')}}));
}});"""
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=60, check=True)
    assert json.loads(out.stdout) == {"num": True, "sink": True, "offset": True}


def test_normalize_theme_raises_type_below_readability_floors():
    # floors at a 16 px root: body >= 17 px, label (spec rows, card titles) >= 15 px
    t, _ = D.normalize_theme({"type": {"body": 0.8, "label": 0.6, "h1": 5, "h2": 2.6}})
    assert t["type"]["body"] * 16 >= 17 and t["type"]["label"] * 16 >= 15
    assert t["type"]["h1"] == 5 and t["type"]["h2"] == 2.6          # in range: untouched
    t, _ = D.normalize_theme({"type": {"body": 1.2, "label": 1.0}})
    assert t["type"]["body"] == 1.2 and t["type"]["label"] == 1.0
    d, _ = D.normalize_theme(None)
    assert d["type"]["body"] * 16 >= 17 and d["type"]["label"] * 16 >= 15
