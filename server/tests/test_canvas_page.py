"""Shared core of the Canvas agent pipeline (docs/CANVAS_AGENTS_CONTRACT.md §4)."""
from app.canvas import page

KIT = ("function makeKit(T){ return { title(ctx,t,W,H){ ctx.fillStyle=T.accent;"
       " ctx.font=`700 ${H*0.08}px ${T.font}`; ctx.fillText(t,W*0.1,H*0.3); } }; }")
OK = ("function draw(ctx, f, n, W, H, T){ T.k.title(ctx,'x'+T.sceneBeats.length,W,H);"
      " ctx.fillStyle=T.ink; ctx.fillRect(0,H*0.5,W*(f+1)/n,20); }")
BAD = "function draw(ctx, f, n, W, H, T){ throw new Error('boom'); }"
SCENES = [{"id": "a", "title": "A"}, {"id": "b", "title": "B"}, {"id": "c", "title": "C"}]


def test_check_js():
    assert page.check_js(OK) == []
    assert page.check_js(KIT, "kit") == []
    assert "must define function draw(ctx, f, n, W, H, T)" in page.check_js("function f(){}")
    assert any("Math.random" in x for x in page.check_js(
        "function draw(ctx, f, n, W, H, T){ return Math.random(); }"))
    # a banned word inside a string or comment is fine
    assert page.check_js("function draw(ctx, f, n, W, H, T){ // Date\n const s = 'Date'; }") == []
    assert any(x.startswith("syntax error") for x in page.check_js(
        "function draw(ctx, f, n, W, H, T){ if( }"))


def test_build_page_placeholders_in_code_are_kept():
    code = "function draw(ctx, f, n, W, H, T){ const s = '__W__ __SCENES__'; }"
    html = page.build_page(SCENES[:1], [10], {"a": code}, 64, 36)
    assert "'__W__ __SCENES__'" in html
    assert "const W = 64, H = 36" in html


def test_render_stills_errors_and_fallback(tmp_path):
    beats = [{"scene": "a", "word": "w", "cue": "", "frame": 3, "t": 0.1}]
    html = page.build_page(SCENES, [20, 20, 20], {"a": OK, "b": BAD}, 320, 180,
                           kit_js=KIT, beats=beats)
    p = page.write_page(tmp_path, html)
    paths, errors = page.render_stills(p, [5, 25, 45], tmp_path / "st", 320, 180)
    assert [x.name for x in paths] == ["f_00005.png", "f_00025.png", "f_00045.png"]
    assert {e["scene"] for e in errors} == {"b", "c"}
    sheet = page.contact_sheet(paths, cols=3, cell_w=160, labels=["a", "b", "c"])
    assert sheet[:2] == b"\xff\xd8"


def test_scene_starts_and_beats():
    assert page.scene_starts([3, 4, 5]) == [0, 3, 7]
    assert page.beats_by_scene([{"scene": "a", "word": "w", "frame": 2.0}]) == {
        "a": [{"word": "w", "cue": "", "frame": 2}]}


def test_contact_sheet_labels_draw_chinese():
    """Chinese labels must be real glyphs, not identical 'missing glyph' boxes."""
    import pytest
    from PIL import Image, ImageDraw
    if not page.cjk_font_path():
        pytest.skip("no CJK font installed")
    font = page.label_font(20)

    def ink(text):
        im = Image.new("L", (80, 30), 0)
        ImageDraw.Draw(im).text((2, 2), text, fill=255, font=font)
        return im.tobytes()
    assert ink("预填") != ink("解码")
    assert any(ink("预"))
