#!/usr/bin/env bash
# Install the Node packages of the Cinematic 3D Website generator into a stable prefix
# ($EVP_TOOLS/site-node, default ~/.cache/explainer-video/site-node). Exact versions from
# every infra/site/packages*.txt. Idempotent; run once per machine (and after a list changes).
# Usage: infra/site/setup.sh
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
TOOLS="${EVP_TOOLS:-$HOME/.cache/explainer-video}"
PREFIX="${EVP_SITE_NODE:-$TOOLS/site-node}"
mkdir -p "$PREFIX"
if [ ! -f "$PREFIX/package.json" ]; then
  printf '{\n "name": "evp-site-node",\n "private": true,\n "type": "module"\n}\n' > "$PREFIX/package.json"
fi
mapfile -t PKGS < <(cat "$HERE"/packages*.txt | sed 's/#.*//' | tr -s ' \t' '\n' | grep -v '^$' | sort -u)
echo "installing into $PREFIX: ${PKGS[*]}"
cd "$PREFIX"
npm install --no-audit --no-fund --save-exact "${PKGS[@]}"
node -e '
const fs = require("fs");
for (const p of process.argv.slice(1)) {
  const name = p.replace(/@[^@]+$/, "");
  const v = JSON.parse(fs.readFileSync("node_modules/" + name + "/package.json")).version;
  console.log(name, v);
}' "${PKGS[@]}"
