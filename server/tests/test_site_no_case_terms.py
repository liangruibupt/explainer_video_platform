"""The 3D website generator is general (docs/SITE_CONTRACT.md §11): code, prompts and presets
under server/app/site and the two site pages must not mention the acceptance cases (T1 army
equipment, T2 photosynthesis, T3 coffee roastery). Test fixtures are allowed to."""
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SITE = REPO / "server" / "app" / "site"
PAGES = [REPO / "web" / "src" / "pages" / "SitesPage.jsx", REPO / "web" / "src" / "pages" / "SitePage.jsx"]
TERMS = [
    # T1
    r"ZTZ", r"ZTL", r"ZLT", r"\bZ-?10\b", r"直-?10", r"99A", r"42manako", r"Changhe", r"长河",
    r"坦克", r"装甲", r"主战", r"陆军", r"装备", r"武装直升机", r"突击车", r"\btank\b", r"helicopter",
    r"military", r"army",
    # T2
    r"光合", r"叶绿", r"类囊体", r"卡尔文", r"photosynth", r"chloroplast",
    # T3
    r"咖啡", r"烘焙", r"coffee", r"roast",
]


def _files():
    for p in SITE.rglob("*"):
        if not p.is_file() or "__pycache__" in p.parts or "vendor" in p.parts:
            continue
        if p.suffix in (".py", ".js", ".json", ".html", ".md", ".txt"):
            yield p
    yield from PAGES


def test_no_acceptance_case_terms_in_site_code_prompts_presets():
    hits = []
    for p in _files():
        text = p.read_text(errors="ignore")
        for t in TERMS:
            for m in re.finditer(t, text, flags=re.I):
                line = text.count("\n", 0, m.start()) + 1
                hits.append(f"{p.relative_to(REPO)}:{line}: {m.group(0)}")
    assert not hits, "\n".join(hits)


def test_scan_covers_prompts_and_presets():
    names = {p.name for p in _files()}
    assert {"plan.py", "design.py", "workers.py", "review.py", "kit.js", "site.js",
            "dark-showroom.json", "SitesPage.jsx", "SitePage.jsx"} <= names
