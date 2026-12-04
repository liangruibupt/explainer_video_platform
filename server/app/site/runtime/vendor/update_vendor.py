"""Re-vendor three.js into runtime/vendor/three/ from an npm install of three (docs/SITE_CONTRACT.md §5).

Copies build/three.module.js + build/three.core.js, the example entry modules below and every
module they import (relative imports are followed), the Basis transcoder for KTX2Loader, and
three's LICENSE. Usage:
    python server/app/site/runtime/vendor/update_vendor.py [path/to/node_modules/three]
Default source: $EVP_TOOLS/site-node/node_modules/three, then $EVP_TOOLS/remotion-base/node_modules/three.
The version must be exactly VERSION.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
from pathlib import Path

VERSION = "0.178.0"
HERE = Path(__file__).resolve().parent
DEST = HERE / "three"
ENTRIES = [
    "examples/jsm/loaders/GLTFLoader.js",
    "examples/jsm/libs/meshopt_decoder.module.js",
    "examples/jsm/loaders/KTX2Loader.js",
    "examples/jsm/environments/RoomEnvironment.js",
    "examples/jsm/postprocessing/EffectComposer.js",
    "examples/jsm/postprocessing/RenderPass.js",
    "examples/jsm/postprocessing/UnrealBloomPass.js",
    "examples/jsm/postprocessing/BokehPass.js",
    "examples/jsm/postprocessing/OutputPass.js",
    "examples/jsm/postprocessing/ShaderPass.js",
    "examples/jsm/renderers/CSS2DRenderer.js",
]
EXTRA = ["build/three.module.js", "build/three.core.js", "LICENSE", "package.json",
         "examples/jsm/libs/basis/basis_transcoder.js", "examples/jsm/libs/basis/basis_transcoder.wasm"]
IMPORT = re.compile(r"""(?:import|export)\s[^'"]*?from\s*['"](\.[^'"]+)['"]|import\s*['"](\.[^'"]+)['"]""")


def source_dir(arg: str | None) -> Path:
    tools = Path(os.environ.get("EVP_TOOLS", Path.home() / ".cache/explainer-video"))
    for c in ([Path(arg)] if arg else [tools / "site-node/node_modules/three",
                                        tools / "remotion-base/node_modules/three"]):
        if (c / "package.json").is_file():
            return c
    raise SystemExit("no three install found; run infra/site/setup.sh or pass a path")


def closure(src: Path) -> list[str]:
    todo, seen = list(ENTRIES), set()
    while todo:
        rel = todo.pop()
        if rel in seen:
            continue
        seen.add(rel)
        text = (src / rel).read_text()
        for m in IMPORT.finditer(text):
            dep = m.group(1) or m.group(2)
            todo.append(os.path.normpath(os.path.join(os.path.dirname(rel), dep)))
    return sorted(seen)


def main(arg: str | None = None) -> None:
    src = source_dir(arg)
    ver = json.loads((src / "package.json").read_text())["version"]
    if ver != VERSION:
        raise SystemExit(f"three {ver} at {src}, need {VERSION}")
    files = sorted(set(closure(src)) | set(EXTRA))
    if DEST.exists():
        shutil.rmtree(DEST)
    for rel in files:
        (DEST / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src / rel, DEST / rel)
    pkg = json.loads((DEST / "package.json").read_text())
    (DEST / "package.json").write_text(json.dumps({k: pkg[k] for k in ("name", "version", "license", "homepage")} | {"type": "module"},
                                                  indent=1) + "\n")
    (DEST / "VENDORED.md").write_text(
        f"three.js {VERSION} (MIT, see LICENSE), copied from the npm package by update_vendor.py.\n"
        "Only these files are included; do not edit them by hand.\n\n" + "".join(f"- {f}\n" for f in files))
    print(f"vendored {len(files)} files from {src}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
