"""Part B: SitePlan (docs/SITE_CONTRACT.md §4). Bedrock and research are mocked."""
import copy
import json

import pytest

from app import llm
from app.canvas import research
from app.site import plan as sp

FACTS = {"searched": True, "error": None, "queries": ["q"], "summary": "Demo subject summary.",
         "angle": "from the outside in", "audience": "general",
         "facts": [{"id": "f1", "claim": "The demo machine is 4.2 m long.",
                    "source_url": "https://a.example", "source_title": "Source A", "published": None},
                   {"id": "f2", "claim": "It entered service in 2005.", "source_url": None,
                    "source_title": None, "published": None}]}

ASSET = {"id": "demo-a", "name": "Demo machine",
         "bbox_m": [[-2.1, 0, -1.0], [2.1, 1.8, 1.0]],
         "parts": [{"name": "turret", "node": "n1", "center_m": [0, 1.5, 0],
                    "bbox_m": [[-1, 1.2, -0.8], [1, 1.8, 0.8]]},
                   {"name": "wheel_front", "node": "n2", "center_m": [1.6, 0.4, 0.9]}]}
ASSET_B = {"id": "demo-b", "name": "Second machine", "bbox_m": [[-1, 0, -1], [1, 2, 1]], "parts": []}


def cam(p0=(8, 2, 9), p1=(-6, 1.6, 7)):
    return {"keys": [{"p": 0.0, "pos": list(p0), "target": [0, 1, 0], "fov": 35},
                     {"p": 1.0, "pos": list(p1), "target": [0, 1.2, 0], "fov": 30}],
            "ease": "easeInOutCubic"}


def section(sid, kind, **kw):
    s = {"id": sid, "kind": kind, "heading": "标题", "body": "一段简短的文案。", "facts": [],
         "assets": ["demo-a"], "camera": cam(), "hotspots": [], "specs": [], "mood": "studio"}
    s.update(kw)
    return s


def good_plan():
    return {"title": "演示站点", "subtitle": "副标题", "language": "zh", "site_type": "showcase",
            "scene": {"world": "studio", "scale_m": 20, "procedural": [{"kind": "grid"}]},
            "sections": [
                section("intro", "hero"),
                section("parts", "parts", hotspots=[{"asset": "demo-a", "part": "turret",
                                                     "label": "顶部", "text": "顶部结构", "at": 0.4}]),
                section("specs", "specs", facts=["f1"],
                        specs=[{"k": "长度", "v": "4.2 m", "fact": "f1"}, {"k": "年代", "v": "约 20 年"}]),
                section("end", "outro")],
            "facts": [{"id": "f1", "claim": "x"}, {"id": "f2", "claim": "y"}]}


# ------------------------------------------------------------ validate_plan

def test_good_plan_passes():
    assert sp.validate_plan(good_plan(), [ASSET]) == []
    assert sp.validate_plan(good_plan(), [ASSET], facts=FACTS) == []


def test_section_count_and_kind_enum():
    p = good_plan()
    p["sections"] = p["sections"][:3]
    p["sections"][1]["kind"] = "banner"
    probs = sp.validate_plan(p, [ASSET])
    assert any("节数 3" in x for x in probs)
    assert any("kind 'banner'" in x for x in probs)
    assert any("最后一节应该是 outro" in x for x in probs)
    p = good_plan()
    p["sections"] = [copy.deepcopy(p["sections"][1]) for _ in range(11)]
    assert any("节数 11" in x for x in sp.validate_plan(p, [ASSET]))


def test_site_type_and_scene():
    p = good_plan()
    p["site_type"] = "auto"
    p["scene"] = {"world": "moon", "scale_m": -1, "procedural": [{}]}
    probs = sp.validate_plan(p, [ASSET])
    assert any("site_type 'auto'" in x for x in probs)
    assert any("scene.world" in x for x in probs)
    assert any("scale_m" in x for x in probs)
    assert any("procedural[0]" in x for x in probs)


def test_camera_key_inside_bbox_is_caught():
    p = good_plan()
    p["sections"][0]["camera"] = cam(p0=(0.5, 1.0, 0.2))           # inside the box
    probs = sp.validate_plan(p, [ASSET])
    assert any("相机在 p=0.00 进入模型 demo-a" in x for x in probs)


def test_camera_margin_counts():
    p = good_plan()
    p["sections"][0]["camera"] = cam(p0=(2.3, 1.0, 0.0), p1=(9, 2, 0))  # 0.2 m from the box face
    assert any("进入模型 demo-a" in x for x in sp.validate_plan(p, [ASSET]))
    p["sections"][0]["camera"] = cam(p0=(2.5, 1.0, 0.0), p1=(9, 2, 0))  # 0.4 m: clear
    assert sp.validate_plan(p, [ASSET]) == []


def test_camera_path_through_bbox_between_clear_keys():
    p = good_plan()
    p["sections"][0]["camera"] = cam(p0=(8, 1, 0), p1=(-8, 1, 0))  # both keys clear, line crosses
    probs = sp.validate_plan(p, [ASSET])
    assert any("进入模型 demo-a" in x and "p=0.00" not in x for x in probs)


def test_placement_moves_the_box():
    p = good_plan()
    p["scene"]["placements"] = [{"asset": "demo-a", "pos": [10, 0, 0], "rot_y": 90}]
    # (0.5,1,0.2) is now clear; (10, 1, 1.5) is inside the rotated box (x half-width 1, z 2.1)
    p["sections"][0]["camera"] = cam(p0=(0.5, 1.0, 0.2), p1=(0.5, 1.0, 6))
    assert sp.validate_plan(p, [ASSET]) == []
    p["sections"][0]["camera"] = cam(p0=(10, 1, 1.5), p1=(10, 1, 9))
    assert any("进入模型 demo-a" in x for x in sp.validate_plan(p, [ASSET]))


def test_overlapping_placements():
    p = good_plan()
    p["sections"][1]["assets"] = ["demo-a", "demo-b"]
    assert any("重叠" in x for x in sp.validate_plan(p, [ASSET, ASSET_B]))
    p["scene"]["placements"] = [{"asset": "demo-b", "pos": [5, 0, 0], "rot_y": 0}]
    assert sp.validate_plan(p, [ASSET, ASSET_B]) == []


def test_camera_keys_shape():
    p = good_plan()
    c = p["sections"][0]["camera"]
    c["keys"][0]["p"] = 0.3
    c["keys"][1]["fov"] = 120
    c["keys"][1]["target"] = [50, 1, 0]
    c["ease"] = "bouncy"
    probs = sp.validate_plan(p, [ASSET])
    assert any("第一个 p 必须是 0" in x for x in probs)
    assert any("fov" in x for x in probs)
    assert any("场景范围" in x for x in probs)
    assert any("camera.ease" in x for x in probs)
    p["sections"][0]["camera"]["keys"] = c["keys"][:1]
    assert any("至少要 2 个" in x for x in sp.validate_plan(p, [ASSET]))


def test_hotspot_part_and_asset():
    p = good_plan()
    p["sections"][1]["hotspots"] = [
        {"asset": "demo-a", "part": "chimney", "label": "x", "text": "y", "at": 0.5},
        {"asset": "nope", "part": "turret", "label": "x", "text": "y", "at": 0.5},
        {"asset": "demo-a", "part": "turret", "label": "", "text": "字" * 41, "at": 2}]
    probs = sp.validate_plan(p, [ASSET])
    assert any("part 'chimney'" in x for x in probs)
    assert any("asset 'nope' 不存在" in x for x in probs)
    assert any("缺少 label" in x for x in probs)
    assert any("text 超长（41 > 40" in x for x in probs)
    assert any("at 必须" in x for x in probs)
    p = good_plan()
    p["sections"][1]["assets"] = []
    assert any("不在本节的 assets" in x for x in sp.validate_plan(p, [ASSET]))


def test_fact_ids_from_plan_or_facts():
    p = good_plan()
    p["sections"][2]["facts"] = ["f1", "f9"]
    p["sections"][2]["specs"][0]["fact"] = "f8"
    probs = sp.validate_plan(p, [ASSET])
    assert any("fact 'f9' 不存在" in x for x in probs)
    assert any("fact 'f8' 不存在" in x for x in probs)
    p = good_plan()
    p["sections"][2]["facts"] = ["f2"]
    p["sections"][2]["specs"] = []
    assert sp.validate_plan(p, [ASSET], facts={"facts": [{"id": "f1"}]}) != []


def test_numbers_need_facts_or_approx():
    p = good_plan()
    p["sections"][0]["body"] = "它长 4.2 米。"
    p["sections"][2]["specs"].append({"k": "重量", "v": "50 吨"})
    probs = sp.validate_plan(p, [ASSET])
    assert any("节 intro: body 有数字" in x for x in probs)
    assert any("specs[2]: 数值没有 fact" in x for x in probs)
    p = good_plan()
    p["sections"][0]["body"] = "它长约 4 米。"
    assert sp.validate_plan(p, [ASSET]) == []


def test_copy_lengths():
    p = good_plan()
    p["title"] = "长" * 41
    p["sections"][0]["heading"] = "长" * 31
    p["sections"][0]["body"] = "长" * 121
    p["sections"][2]["specs"][0]["v"] = "4.2" + "长" * 30
    probs = sp.validate_plan(p, [ASSET])
    for frag in ("title 超长", "heading 超长", "body 超长（121 > 120", "v 超长"):
        assert any(frag in x for x in probs), frag


def test_unknown_asset_and_dup_id_and_mood():
    p = good_plan()
    p["sections"][1]["id"] = "intro"
    p["sections"][3]["assets"] = ["ghost"]
    p["sections"][3]["mood"] = "neon"
    probs = sp.validate_plan(p, [ASSET], moods=["studio"])
    assert any("id 重复" in x for x in probs)
    assert any("asset 'ghost'" in x for x in probs)
    assert any("mood 'neon'" in x for x in probs)


def test_no_assets_plan_passes():
    p = good_plan()
    p["site_type"] = "story"
    for s in p["sections"]:
        s["assets"], s["hotspots"] = [], []
        s["camera"] = cam(p0=(0, 1, 0.5), p1=(0, 1.2, 3))  # would be inside demo-a: no models
    assert sp.validate_plan(p, []) == []


# ------------------------------------------------------------ write_plan

@pytest.fixture
def fake_ask(monkeypatch):
    calls, replies = [], []

    def ask(system, user, max_tokens=8000, **kw):
        calls.append({"system": system, "user": user, **kw})
        r = replies.pop(0) if replies else good_plan()
        return r if isinstance(r, str) else "```json\n" + json.dumps(r, ensure_ascii=False) + "\n```"
    monkeypatch.setattr(llm, "ask", ask)
    return calls, replies


@pytest.mark.parametrize("st", ["showcase", "story", "place", "brand"])
def test_type_guidance_in_prompt(fake_ask, st):
    calls, replies = fake_ask
    raw = good_plan()
    raw["site_type"] = "brand" if st != "brand" else "story"   # requested type wins
    replies.append(raw)
    plan = sp.write_plan("任意主题", "", [ASSET], FACTS, sections=4, site_type=st)
    assert plan["site_type"] == st
    sysp = calls[0]["system"]
    assert sp.TYPE_GUIDE[st] in sysp
    for other in sp.SITE_TYPES:
        if other != st:
            assert sp.TYPE_GUIDE[other] not in sysp
    for k in sp.KINDS:
        assert k in sysp


def test_auto_lets_model_choose(fake_ask):
    calls, replies = fake_ask
    raw = good_plan()
    raw["site_type"] = "place"
    replies.append(raw)
    plan = sp.write_plan("任意主题", "", [ASSET], FACTS, sections=4, site_type="auto")
    assert plan["site_type"] == "place"
    assert all(g in calls[0]["system"] for g in sp.TYPE_GUIDE.values())
    assert "showcase|story|place|brand" in calls[0]["system"]


def test_auto_invalid_type_falls_back(fake_ask):
    _, replies = fake_ask
    raw = good_plan()
    raw["site_type"] = "magazine"
    for s in raw["sections"]:
        s["assets"], s["hotspots"] = [], []
    replies.append(raw)
    assert sp.write_plan("t", "", [], FACTS, sections=4)["site_type"] == "story"


def test_prompt_has_assets_parts_and_facts(fake_ask):
    calls, _ = fake_ask
    sp.write_plan("主题", "用户的要求 XYZ", [ASSET], FACTS, sections=4, site_type="showcase")
    u = calls[0]["user"]
    assert "用户的要求 XYZ" in u
    assert "'demo-a'" in u and "turret @ [0.0, 1.5, 0.0]" in u and "wheel_front" in u
    assert "f1: The demo machine is 4.2 m long. (source: Source A)" in u
    assert "f2: It entered service in 2005. (source: model knowledge)" in u
    assert "bbox_m" in u


def test_prompt_without_assets(fake_ask):
    calls, replies = fake_ask
    raw = good_plan()
    for s in raw["sections"]:
        s["assets"], s["hotspots"] = [], []
    replies.append(raw)
    plan = sp.write_plan("主题", "", [], FACTS, sections=4, site_type="story")
    assert "Models: none" in calls[0]["user"]
    assert all(s["assets"] == [] for s in plan["sections"])


def test_normalise_drops_unknown_refs_and_keeps_cited_facts(fake_ask):
    _, replies = fake_ask
    raw = good_plan()
    raw["sections"][0]["facts"] = ["f2", "f99"]
    raw["sections"][0]["assets"] = ["demo-a", "ghost"]
    raw["sections"][0]["id"] = "Intro Shot!"
    replies.append(raw)
    plan = sp.write_plan("t", "", [ASSET], FACTS, sections=4, site_type="showcase")
    s0 = plan["sections"][0]
    assert s0["id"] == "intro-shot" and s0["facts"] == ["f2"] and s0["assets"] == ["demo-a"]
    assert [f["id"] for f in plan["facts"]] == ["f1", "f2"]   # research order
    assert plan["facts"][0]["source_url"] == "https://a.example"
    assert plan["language"] == "zh"
    assert "problems" not in plan
    assert sp.validate_plan(plan, [ASSET]) == []


def test_repair_round_sends_problems(fake_ask):
    calls, replies = fake_ask
    bad = good_plan()
    bad["sections"][1]["hotspots"][0]["part"] = "chimney"
    replies += [bad, good_plan()]
    logs = []
    plan = sp.write_plan("t", "", [ASSET], FACTS, sections=4, site_type="showcase", log=logs.append)
    assert len(calls) == 2
    assert "part 'chimney'" in calls[1]["user"] and "Problems:" in calls[1]["user"]
    assert plan["sections"][1]["hotspots"][0]["part"] == "turret"
    assert "problems" not in plan
    assert any("after repair 0 problems" in x for x in logs)


def test_last_resort_cut_and_push_out(fake_ask):
    calls, replies = fake_ask
    bad = good_plan()
    bad["sections"][0]["body"] = "长" * 130
    bad["sections"][0]["camera"] = cam(p0=(0.5, 1.0, 0.2), p1=(0.5, 1.0, 9))
    replies += [bad, bad]
    plan = sp.write_plan("t", "", [ASSET], FACTS, sections=4, site_type="showcase")
    assert len(calls) == 2
    assert len(plan["sections"][0]["body"]) == sp.BODY_MAX
    pos = plan["sections"][0]["camera"]["keys"][0]["pos"]
    box = sp.scene_boxes(plan, [ASSET])["demo-a"]
    assert not sp._inside(pos, box, sp.CLIP_MARGIN)
    assert "problems" not in plan, plan.get("problems")


def test_remaining_problems_are_recorded(fake_ask):
    _, replies = fake_ask
    bad = good_plan()
    bad["sections"][1]["hotspots"][0]["part"] = "chimney"
    replies += [bad, bad]
    plan = sp.write_plan("t", "", [ASSET], FACTS, sections=4, site_type="showcase")
    assert any("chimney" in x for x in plan["problems"])


def test_repair_off(fake_ask):
    calls, replies = fake_ask
    bad = good_plan()
    bad["sections"][1]["hotspots"][0]["part"] = "chimney"
    replies.append(bad)
    sp.write_plan("t", "", [ASSET], FACTS, sections=4, site_type="showcase", repair=False)
    assert len(calls) == 1


def test_facts_none_calls_research(fake_ask, monkeypatch):
    seen = {}

    def fake_research(topic, brief, language, log=None, **kw):
        seen.update(topic=topic, brief=brief, language=language)
        return FACTS
    monkeypatch.setattr(research, "research", fake_research)
    plan = sp.write_plan("一个主题", "b", [ASSET], None, sections=4, language="English",
                         site_type="showcase")
    assert seen == {"topic": "一个主题", "brief": "b", "language": "English"}
    assert plan["language"] == "en"
    assert {f["id"] for f in plan["facts"]} == {"f1"}


def test_moods_constraint_in_prompt(fake_ask):
    calls, _ = fake_ask
    sp.write_plan("t", "", [ASSET], FACTS, sections=4, site_type="showcase", moods=["studio", "night"])
    assert "Use only these mood names: studio, night." in calls[0]["system"]


def test_effort_passed(fake_ask):
    calls, _ = fake_ask
    sp.write_plan("t", "", [ASSET], FACTS, sections=4, site_type="showcase", effort="low")
    assert calls[0]["effort"] == "low"


def test_prompts_are_topic_neutral():
    """No test-case content in the module (contract §11)."""
    src = open(sp.__file__, encoding="utf-8").read().lower()
    for word in ("tank", "坦克", "ztz", "z-10", "直升机", "photosynth", "光合", "咖啡", "coffee",
                 "military", "装备"):
        assert word not in src, word


# ------------------------------------------------------------ section.motion (motion A)

def two_model_plan(motion):
    p = good_plan()
    p["scene"]["placements"] = [{"asset": "demo-a", "pos": [0, 0, 0], "rot_y": 0},
                                {"asset": "demo-b", "pos": [8, 0, 0], "rot_y": 0}]
    p["sections"][1]["assets"] = ["demo-a", "demo-b"]
    p["sections"][1]["camera"] = cam((4, 3, 14), (-4, 3, 14))
    p["sections"][1]["motion"] = motion
    return p


def test_motion_valid_drive_fly_aim():
    drive = {"asset": "demo-a", "kind": "drive",
             "path": [{"p": 0, "pos": [-8, 0, -6], "yaw": 90}, {"p": 0.6, "pos": [0, 0, -6]},
                      {"p": 1, "pos": [4, 0, -6]}]}
    assert sp.validate_plan(two_model_plan(drive), [ASSET, ASSET_B]) == []
    fly = {"asset": "demo-a", "kind": "fly", "path": [{"p": 0, "pos": [-10, 6, 0]}, {"p": 1, "pos": [10, 6, 0]}]}
    assert sp.validate_plan(two_model_plan(fly), [ASSET, ASSET_B]) == []   # passes over demo-b
    aim = {"asset": "demo-a", "kind": "aim", "yaw": 40, "pitch": -5}
    assert sp.validate_plan(two_model_plan(aim), [ASSET_MV, ASSET_B]) == []


# A model with a usable yaw part (aim works) and one whose only yaw part was rejected as rough.
ASSET_MV = dict(ASSET, movable=[{"name": "turret", "kind": "yaw", "quality": "ok"},
                                {"name": "gun", "kind": "pitch", "parent": "turret", "quality": "ok"}])
ASSET_ROUGH = dict(ASSET, movable=[{"name": "turret", "kind": "yaw", "quality": "rough"},
                                   {"name": "gun", "kind": "pitch", "quality": "rough"},
                                   {"name": "wheel", "kind": "spin", "quality": "ok"}])


def test_can_aim():
    assert sp.can_aim(ASSET_MV)
    assert not sp.can_aim(ASSET) and not sp.can_aim(ASSET_ROUGH) and not sp.can_aim(None)


@pytest.mark.parametrize("asset", [ASSET, ASSET_ROUGH])
def test_aim_without_movable_parts_is_a_problem_with_replacement(asset):
    aim = {"asset": "demo-a", "kind": "aim", "yaw": 40, "pitch": -5}
    p = two_model_plan(aim)
    p["scene"]["placements"][0]["rot_y"] = 30
    probs = sp.validate_plan(p, [asset, ASSET_B])
    hit = [x for x in probs if "motion.kind=aim" in x]
    assert len(hit) == 1 and "没有可动的 yaw/pitch 部件" in hit[0] and '"kind": "drive"' in hit[0], probs
    alt = sp.aim_fallback(aim, p)
    assert alt == {"asset": "demo-a", "kind": "drive",
                   "path": [{"p": 0.0, "pos": [0.0, 0.0, 0.0], "yaw": 30.0},
                            {"p": 1.0, "pos": [0.0, 0.0, 0.0], "yaw": 70.0}]}
    # the deterministic repair applies it and the plan then validates
    assert sp.fix_aim(p, [asset, ASSET_B]) == 1
    assert p["sections"][1]["motion"] == alt
    assert sp.validate_plan(p, [asset, ASSET_B]) == []
    # the same aim on a model with a yaw part is left alone
    q = two_model_plan(dict(aim))
    assert sp.fix_aim(q, [ASSET_MV, ASSET_B]) == 0 and q["sections"][1]["motion"]["kind"] == "aim"


def test_aim_fallback_defaults_and_clamps():
    p = good_plan()
    small = sp.aim_fallback({"asset": "demo-a", "kind": "aim", "pitch": 10}, p)
    assert [k["yaw"] for k in small["path"]] == [0.0, sp.AIM_FALLBACK_YAW]
    big = sp.aim_fallback({"asset": "demo-a", "kind": "aim", "yaw": -170,
                           "path": [{"p": 0, "pos": [1, 0, 2], "yaw": 10}]}, p)
    assert big["path"][0]["pos"] == [1.0, 0.0, 2.0]
    assert [k["yaw"] for k in big["path"]] == [10.0, 10.0 - sp.AIM_FALLBACK_MAX]
    air = sp.aim_fallback({"asset": "demo-a", "kind": "aim", "yaw": 30,
                           "path": [{"p": 0, "pos": [0, 5, 0]}]}, p)
    assert air["kind"] == "fly"


def test_write_plan_repairs_aim(fake_ask):
    calls, replies = fake_ask
    bad = good_plan()
    bad["sections"][1]["motion"] = {"asset": "demo-a", "kind": "aim", "yaw": 35}
    replies += [bad, copy.deepcopy(bad)]          # the repair round does not fix it
    plan = sp.write_plan("t", "", [ASSET], FACTS, sections=4, site_type="showcase")
    assert len(calls) == 2 and "motion.kind=aim" in calls[1]["user"]
    m = plan["sections"][1]["motion"]
    assert m["kind"] == "drive" and [k["yaw"] for k in m["path"]] == [0.0, 35.0]
    assert "problems" not in plan
    # prompt tells the planner which models can aim
    assert "aim: not possible (no yaw/pitch part)" in calls[0]["user"]
    assert 'Use "aim" ONLY for a model' in calls[0]["system"]


def test_write_plan_keeps_aim_with_movable_parts(fake_ask):
    calls, replies = fake_ask
    ok = good_plan()
    ok["sections"][1]["motion"] = {"asset": "demo-a", "kind": "aim", "yaw": 35, "pitch": 5}
    replies.append(ok)
    plan = sp.write_plan("t", "", [ASSET_MV], FACTS, sections=4, site_type="showcase")
    assert len(calls) == 1 and plan["sections"][1]["motion"]["kind"] == "aim"
    assert "movable parts: turret (yaw), gun (pitch)" in calls[0]["user"]
    assert "aim: not possible" not in calls[0]["user"]


def test_motion_path_into_other_model_and_out_of_scene():
    hit = {"asset": "demo-a", "kind": "drive", "path": [{"p": 0, "pos": [-6, 0, 0]}, {"p": 1, "pos": [12, 0, 0]}]}
    probs = sp.validate_plan(two_model_plan(hit), [ASSET, ASSET_B])
    assert any("撞进模型 demo-b" in x for x in probs), probs
    near = {"asset": "demo-a", "kind": "drive", "path": [{"p": 0, "pos": [-6, 0, 0]}, {"p": 1, "pos": [5.2, 0, 0]}]}
    assert any("撞进模型 demo-b" in x for x in sp.validate_plan(two_model_plan(near), [ASSET, ASSET_B]))  # margin
    out = {"asset": "demo-a", "kind": "drive", "path": [{"p": 0, "pos": [0, 0, -6]}, {"p": 1, "pos": [0, 0, -19.5]}]}
    assert any("超出场景范围" in x for x in sp.validate_plan(two_model_plan(out), [ASSET, ASSET_B]))
    high = {"asset": "demo-a", "kind": "fly", "path": [{"p": 0, "pos": [0, 10, -6]}, {"p": 1, "pos": [0, 19, -6]}]}
    assert any("超出场景范围" in x for x in sp.validate_plan(two_model_plan(high), [ASSET, ASSET_B]))


def test_motion_shape_problems():
    bad = {"asset": "demo-b", "kind": "warp", "yaw": "left",
           "path": [{"p": 0.2, "pos": [0, 0, -6]}, {"p": 0.1, "pos": [1, 0]}, {"p": 1, "pos": [2, 0, -6], "yaw": "x"}]}
    p = good_plan()
    p["sections"][1]["motion"] = bad
    probs = sp.validate_plan(p, [ASSET, ASSET_B])
    for want in ("motion.asset 'demo-b' 不在本节的 assets 里", "motion.kind 'warp'", "motion.yaw 必须是数字",
                 "motion.path[1].pos", "motion.path[2].yaw"):
        assert any(want in x for x in probs), (want, probs)
    p["sections"][1]["motion"] = {"asset": "demo-a", "kind": "drive"}
    assert any("需要 path" in x for x in sp.validate_plan(p, [ASSET]))
    p["sections"][1]["motion"] = {"asset": "demo-a", "kind": "drive",
                                  "path": [{"p": 0.2, "pos": [0, 0, -6]}, {"p": 0.1, "pos": [1, 0, -6]}]}
    probs = sp.validate_plan(p, [ASSET])
    assert any("p 必须递增" in x for x in probs) and any("第一个 p 必须是 0" in x for x in probs)
    p["sections"][1]["motion"] = {"asset": "demo-a", "kind": "fly",
                                  "path": [{"p": 0, "pos": [0, 0, -6]}, {"p": 0.5, "pos": [0, 0, -8]}, {"p": 1, "pos": [0, 5, -6]}]}
    assert any("y 必须大于 0" in x for x in sp.validate_plan(p, [ASSET]))
    p["sections"][1]["motion"] = "drive"
    assert any("motion 必须是对象" in x for x in sp.validate_plan(p, [ASSET]))


def test_motion_kept_by_normalise_and_in_prompt(fake_ask):
    calls, replies = fake_ask
    raw = good_plan()
    raw["sections"][0]["motion"] = {"asset": "demo-a", "kind": "Drive", "junk": 1,
                                    "path": [{"p": 1, "pos": [4, 0, -6]}, {"p": 0, "pos": [-4, 0, -6], "yaw": "90"},
                                             {"p": 0.5}]}
    raw["sections"][1]["motion"] = {"asset": "ghost", "kind": "drive"}
    replies.append(raw)
    mv_asset = dict(ASSET, movable=[{"name": "turret", "kind": "yaw", "quality": "ok"},
                                    {"name": "flap", "kind": "pitch", "quality": "rough"}])
    plan = sp.write_plan("t", "", [mv_asset], FACTS, sections=4, site_type="showcase")
    m = plan["sections"][0]["motion"]
    assert m == {"asset": "demo-a", "kind": "drive",
                 "path": [{"p": 0.0, "pos": [-4.0, 0.0, -6.0], "yaw": 90.0}, {"p": 1.0, "pos": [4.0, 0.0, -6.0]}]}
    assert "motion" not in plan["sections"][1]
    assert sp.validate_plan(plan, [mv_asset]) == []
    sysp, u = calls[0]["system"], calls[0]["user"]
    assert '"motion"' in sysp and "drive|fly|aim|idle" in sysp and "the models move" in sysp
    assert "movable parts: turret (yaw)" in u and "flap" not in u
