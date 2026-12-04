// GLB tooling for the Cinematic 3D Website generator, part A (docs/SITE_CONTRACT.md 3).
// Called by server/app/site/assets.py; packages come from infra/site/setup.sh
// ($EVP_SITE_NODE, default ~/.cache/explainer-video/site-node).
//
//   node glb_tool.mjs inspect  <in.glb>                         -> JSON on stdout
//   node glb_tool.mjs optimize <in.glb> <web.glb> <preview.glb> '<opts json>'  -> JSON on stdout
//
// optimize: spec-gloss -> metal-rough, orientation (source up / forward -> +Y up, +Z forward),
// uniform scale to a real size, ground at y = 0 and centre in XZ, dedup / prune / weld,
// meshoptimizer simplification to a triangle budget, textures resized to max_texture and
// re-encoded as WebP, unique node names, parts list (named mesh nodes with world bboxes),
// EXT_meshopt_compression. preview.glb is the same geometry without textures and without
// compression (for the clay turntable, whose loader has no meshopt decoder).
import { createRequire } from "node:module";
import { homedir } from "node:os";
import { join } from "node:path";
import { writeFileSync } from "node:fs";

// stdout carries exactly one JSON line; library logging goes to stderr
for (const k of ["log", "info", "warn", "debug"]) console[k] = (...a) => process.stderr.write(a.join(" ") + "\n");

const PREFIX = process.env.EVP_SITE_NODE ||
  join(process.env.EVP_TOOLS || join(homedir(), ".cache", "explainer-video"), "site-node");
const req = createRequire(join(PREFIX, "package.json"));
let core, ext, fn, mo, sharp;
try {
  core = req("@gltf-transform/core");
  ext = req("@gltf-transform/extensions");
  fn = req("@gltf-transform/functions");
  mo = req("meshoptimizer");
} catch (e) {
  process.stderr.write(`site node packages missing in ${PREFIX}: run infra/site/setup.sh (${e.message})\n`);
  process.exit(3);
}
const { NodeIO } = core;
const { ALL_EXTENSIONS, EXTMeshoptCompression } = ext;
const { MeshoptSimplifier, MeshoptEncoder, MeshoptDecoder } = mo;

async function io() {
  await Promise.all([MeshoptSimplifier.ready, MeshoptEncoder.ready, MeshoptDecoder.ready]);
  return new NodeIO().registerExtensions(ALL_EXTENSIONS).registerDependencies({
    "meshopt.decoder": MeshoptDecoder,
    "meshopt.encoder": MeshoptEncoder,
  });
}

function sceneOf(doc) {
  const root = doc.getRoot();
  return root.getDefaultScene() || root.listScenes()[0];
}

function primTris(p) {
  const mode = p.getMode();
  const idx = p.getIndices();
  const n = idx ? idx.getCount() : (p.getAttribute("POSITION")?.getCount() ?? 0);
  if (mode === 4) return Math.floor(n / 3); // TRIANGLES
  if (mode === 5 || mode === 6) return Math.max(0, n - 2); // STRIP / FAN
  return 0;
}

/** Triangles drawn by the scene (each mesh instance counted). */
function sceneTris(doc) {
  let t = 0;
  const sc = sceneOf(doc);
  if (!sc) return 0;
  sc.traverse((n) => {
    const m = n.getMesh();
    if (m) for (const p of m.listPrimitives()) t += primTris(p);
  });
  return t;
}

function bounds(obj) {
  const b = fn.getBounds(obj);
  const ok = b.min.every(Number.isFinite) && b.max.every(Number.isFinite);
  return ok ? [b.min, b.max] : [[0, 0, 0], [0, 0, 0]];
}

const round = (v, d = 4) => Math.round(v * 10 ** d) / 10 ** d;
const r3 = (a) => a.map((v) => round(v));

// ---- orientation -------------------------------------------------------------------------
const AXES = { x: [1, 0, 0], y: [0, 1, 0], z: [0, 0, 1] };
export function axisVec(s) {
  const m = /^([+-]?)([xyz])$/i.exec(String(s ?? "").trim());
  if (!m) throw new Error(`axis must be one of x, y, z with an optional sign, got ${s}`);
  const v = AXES[m[2].toLowerCase()];
  return m[1] === "-" ? v.map((c) => -c) : v.slice();
}
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];

/** Quaternion that maps source up -> +Y and source forward -> +Z. */
export function orientQuat(up, forward) {
  const U = axisVec(up);
  const F = axisVec(forward);
  if (Math.abs(U[0] * F[0] + U[1] * F[1] + U[2] * F[2]) > 1e-6) throw new Error(`up ${up} and forward ${forward} must be perpendicular`);
  const R = cross(U, F); // source right -> +X
  // rotation matrix rows R, U, F (row-major m[r][c])
  const m = [R, U, F];
  const tr = m[0][0] + m[1][1] + m[2][2];
  let x, y, z, w;
  if (tr > 0) {
    const s = Math.sqrt(tr + 1) * 2;
    w = 0.25 * s; x = (m[2][1] - m[1][2]) / s; y = (m[0][2] - m[2][0]) / s; z = (m[1][0] - m[0][1]) / s;
  } else if (m[0][0] > m[1][1] && m[0][0] > m[2][2]) {
    const s = Math.sqrt(1 + m[0][0] - m[1][1] - m[2][2]) * 2;
    w = (m[2][1] - m[1][2]) / s; x = 0.25 * s; y = (m[0][1] + m[1][0]) / s; z = (m[0][2] + m[2][0]) / s;
  } else if (m[1][1] > m[2][2]) {
    const s = Math.sqrt(1 + m[1][1] - m[0][0] - m[2][2]) * 2;
    w = (m[0][2] - m[2][0]) / s; x = (m[0][1] + m[1][0]) / s; y = 0.25 * s; z = (m[1][2] + m[2][1]) / s;
  } else {
    const s = Math.sqrt(1 + m[2][2] - m[0][0] - m[1][1]) * 2;
    w = (m[1][0] - m[0][1]) / s; x = (m[0][2] + m[2][0]) / s; y = (m[1][2] + m[2][1]) / s; z = 0.25 * s;
  }
  return [x, y, z, w];
}

/** Put every scene root under one node "asset_root" carrying orientation, scale and offset. */
function normalise(doc, opts) {
  const sc = sceneOf(doc);
  const wrap = doc.createNode("asset_root");
  for (const c of sc.listChildren()) {
    sc.removeChild(c);
    wrap.addChild(c);
  }
  sc.addChild(wrap);
  wrap.setRotation(orientQuat(opts.up || "y", opts.forward || "+z"));
  let [min, max] = bounds(sc);
  const size = max.map((v, i) => v - min[i]);
  let scale = 1;
  const rs = opts.real_size_m;
  if (rs && Number(rs.value) > 0) {
    const axis = String(rs.axis || "length");
    const ref = { length: size[2], width: size[0], height: size[1], diameter: Math.max(size[0], size[2]) }[axis];
    if (ref === undefined) throw new Error(`real_size_m.axis must be length|width|height|diameter, got ${axis}`);
    if (!(ref > 0)) throw new Error(`model has zero extent along ${axis}`);
    scale = Number(rs.value) / ref;
  }
  wrap.setScale([scale, scale, scale]);
  [min, max] = bounds(sc);
  const c = [(min[0] + max[0]) / 2, min[1], (min[2] + max[2]) / 2];
  wrap.setTranslation([-c[0], -c[1], -c[2]]);
  return { scale, source_size: size };
}

// ---- parts ---------------------------------------------------------------------------------
const GENERIC = [
  /^[\s_.\-\d]*$/,
  /^(object|mesh|node|group|primitive|geometry|geom|polysurface|poly|material|mat|scene|model|part|obj|root|rootnode|asset_root|sketchfab_model|gltf_scenerootnode|cube|sphere|cylinder|plane|box|shape|default|defaultmaterial|untitled|unnamed|null|empty)[\s_.\-]*[\d_.\-]*$/i,
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i,
  /default/i,
  /\.(obj|fbx|3ds|max|blend|dae|stl|ply)\b/i,
];
// exporter suffixes that carry no meaning ("Object_7_mesh", "Hull.001", "wheel_geo")
const SUFFIX = /([\s_.\-]+(mesh|geo|geom|geometry|shape|primitive|prim|node|grp|group|lod\d*)?[\s_.\-]*\d*)+$/i;
export const generic = (s) => {
  const t = String(s ?? "").trim();
  return !t || GENERIC.some((re) => re.test(t) || re.test(t.replace(SUFFIX, "")));
};

function parentOf(doc, node) {
  for (const n of doc.getRoot().listNodes()) if (n.listChildren().includes(node)) return n;
  return null;
}

function uniqueNames(doc) {
  const seen = new Map();
  let i = 0;
  for (const n of doc.getRoot().listNodes()) {
    let name = n.getName();
    if (!name) {
      if (!n.getMesh()) continue;
      name = `mesh_${i++}`;
    }
    const k = seen.get(name) || 0;
    seen.set(name, k + 1);
    n.setName(k ? `${name}_${k + 1}` : name);
  }
}

/** Name candidates of every mesh node, read before dedup() merges look-alike materials. */
function labelCandidates(doc) {
  const out = new Map();
  for (const n of doc.getRoot().listNodes()) {
    const mesh = n.getMesh();
    if (!mesh) continue;
    const p = parentOf(doc, n);
    out.set(n, [
      p && p.listChildren().length === 1 ? p.getName() : "",
      mesh.getName(),
      ...mesh.listPrimitives().map((q) => q.getMaterial()?.getName() || ""),
    ]);
  }
  return out;
}

function extractParts(doc, labels, limit = 30) {
  const sc = sceneOf(doc);
  const [tmin, tmax] = bounds(sc);
  const tvol = Math.max(1e-12, (tmax[0] - tmin[0]) * (tmax[1] - tmin[1]) * (tmax[2] - tmin[2]));
  const out = [];
  const used = new Map();
  sc.traverse((n) => {
    const mesh = n.getMesh();
    let meshNodes = 0;
    n.traverse((c) => { if (c.getMesh()) meshNodes++; });
    const name = n.getName();
    const group = !mesh && meshNodes >= 2 && !generic(name);
    if (!mesh && !group) return;
    const [mn, mx] = bounds(n);
    const vol = (mx[0] - mn[0]) * (mx[1] - mn[1]) * (mx[2] - mn[2]);
    if (group && vol > 0.9 * tvol) return; // a wrapper around (almost) the whole model
    let label = name;
    if (mesh && generic(label)) {
      label = (labels.get(n) || []).find((s) => !generic(s)) || name;
    }
    const k = used.get(label) || 0;
    used.set(label, k + 1);
    let tris = 0;
    n.traverse((c) => { const m = c.getMesh(); if (m) for (const q of m.listPrimitives()) tris += primTris(q); });
    out.push({
      name: k ? `${label} ${k + 1}` : label,
      node: name,
      center_m: r3(mn.map((v, i) => (v + mx[i]) / 2)),
      bbox_m: [r3(mn), r3(mx)],
      size_m: r3(mx.map((v, i) => v - mn[i])),
      triangles: tris,
      _vol: vol,
    });
  });
  // most significant first: meaningful names, then size
  out.sort((a, b) => (generic(a.name) - generic(b.name)) || (b._vol - a._vol));
  return out.slice(0, limit).map(({ _vol, ...p }) => p);
}

// ---- simplification ------------------------------------------------------------------------
async function simplifyTo(doc, budget) {
  let tris = sceneTris(doc);
  if (!(budget > 0) || tris <= budget) return { tris, passes: 0 };
  let ratio = budget / tris;
  let error = 0.002;
  let passes = 0;
  // simplify() works per primitive; small parts stop early on error, so tighten and retry
  while (tris > budget * 1.1 && passes < 9) {
    await doc.transform(fn.simplify({ simplifier: MeshoptSimplifier, ratio, error, lockBorder: false }));
    passes++;
    tris = sceneTris(doc);
    ratio = Math.max(0.01, (ratio * budget) / Math.max(tris, 1));
    error = Math.min(1.0, error * 3);   // late passes accept a coarser shape to reach the budget
  }
  if (tris > budget) {
    // Topology-preserving simplification stalls on UV / normal seams (a textured model cut into
    // many charts): measured 124k -> 94k for a 30k budget. A sloppy pass per primitive (ignores
    // seams and topology) reaches the budget; it is meant for support models seen from afar.
    sloppyTo(doc, budget / tris);
    passes++;
    tris = sceneTris(doc);
  }
  return { tris, passes };
}

function sloppyTo(doc, ratio) {
  for (const mesh of doc.getRoot().listMeshes()) {
    for (const prim of mesh.listPrimitives()) {
      const idx = prim.getIndices(), pos = prim.getAttribute("POSITION");
      if (!idx || !pos || prim.getMode() !== 4) continue;
      const n = idx.getCount();
      const target = Math.max(3, Math.floor((n * ratio) / 3) * 3);
      if (target >= n) continue;
      const indices = new Uint32Array(n);
      for (let i = 0; i < n; i++) indices[i] = idx.getScalar(i);
      const vc = pos.getCount(), p = new Float32Array(vc * 3), el = [0, 0, 0];
      for (let i = 0; i < vc; i++) { pos.getElement(i, el); p[i * 3] = el[0]; p[i * 3 + 1] = el[1]; p[i * 3 + 2] = el[2]; }
      // Permissive: may collapse across attribute seams (keeps the shape; textures stretch a
      // little at the seams); Prune drops small disconnected bits.
      const [out, ] = MeshoptSimplifier.simplify(indices, p, 3, target, 0.05, ["Permissive", "Prune"]);
      if (out.length >= 3) idx.setArray(vc > 65535 ? out : new Uint16Array(out));
    }
  }
}

// ---- commands --------------------------------------------------------------------------------
async function inspectCmd([inp]) {
  const doc = await (await io()).read(inp);
  const [min, max] = bounds(sceneOf(doc));
  const root = doc.getRoot();
  return {
    triangles: sceneTris(doc),
    bbox: [r3(min), r3(max)],
    nodes: root.listNodes().length,
    meshes: root.listMeshes().length,
    materials: root.listMaterials().length,
    textures: root.listTextures().map((t) => ({ mime: t.getMimeType(), size: t.getSize() })),
    extensions: root.listExtensionsUsed().map((e) => e.extensionName),
    node_names: root.listNodes().map((n) => n.getName()),
  };
}

async function optimizeCmd([inp, webOut, previewOut, optsJson]) {
  const opts = JSON.parse(optsJson || "{}");
  const budget = Number(opts.budget_tris ?? 150000);
  const maxTex = Number(opts.max_texture ?? 2048);
  const rw = await io();
  const doc = await rw.read(inp);
  const rawTris = sceneTris(doc);
  const used = doc.getRoot().listExtensionsUsed().map((e) => e.extensionName);
  if (used.includes("KHR_materials_pbrSpecularGlossiness")) await doc.transform(fn.metalRough());
  // drop scenes other than the default one, then everything they referenced
  const keep = sceneOf(doc);
  for (const s of doc.getRoot().listScenes()) if (s !== keep) s.dispose();
  doc.getRoot().setDefaultScene(keep);
  const labels = labelCandidates(doc);
  const norm = normalise(doc, opts);
  await doc.transform(fn.dedup(), fn.prune(), fn.weld());
  const simp = await simplifyTo(doc, budget);
  await doc.transform(fn.prune());
  uniqueNames(doc);
  // textures: resize to maxTex (longest edge) and re-encode WebP
  let textures = doc.getRoot().listTextures().length ? "webp" : "none";
  if (textures !== "none") {
    sharp = req("sharp");
    await doc.transform(fn.textureCompress({ encoder: sharp, targetFormat: "webp", resize: [maxTex, maxTex], quality: 85 }));
  }
  const [min, max] = bounds(sceneOf(doc));
  const parts = extractParts(doc, labels, Number(opts.max_parts ?? 30));
  const webTris = sceneTris(doc);
  // preview: untextured, uncompressed copy for the clay turntable
  const prev = fn.cloneDocument(doc);
  for (const m of prev.getRoot().listMaterials()) {
    m.setBaseColorTexture(null).setNormalTexture(null).setOcclusionTexture(null)
      .setEmissiveTexture(null).setMetallicRoughnessTexture(null);
  }
  for (const e of prev.getRoot().listExtensionsUsed()) if (/^KHR_materials_/.test(e.extensionName)) e.dispose();
  await prev.transform(fn.prune());
  writeFileSync(previewOut, await rw.writeBinary(prev));
  // web: reorder + quantize + EXT_meshopt_compression
  await doc.transform(fn.meshopt({ encoder: MeshoptEncoder, level: "medium" }));
  if (!doc.getRoot().listExtensionsUsed().some((e) => e.extensionName === "EXT_meshopt_compression")) {
    doc.createExtension(EXTMeshoptCompression).setRequired(true).setEncoderOptions({ method: EXTMeshoptCompression.EncoderMethod.QUANTIZE });
  }
  writeFileSync(webOut, await rw.writeBinary(doc));
  return {
    raw_triangles: rawTris,
    web_triangles: webTris,
    simplify_passes: simp.passes,
    scale: round(norm.scale, 6),
    source_size: r3(norm.source_size),
    bbox_m: [r3(min), r3(max)],
    parts,
    textures,
    texture_count: doc.getRoot().listTextures().length,
    meshopt: true,
    draco: false,
  };
}

const COMMANDS = { inspect: inspectCmd, optimize: optimizeCmd };

const [cmd, ...args] = process.argv.slice(2);
if (!COMMANDS[cmd]) {
  process.stderr.write("usage: glb_tool.mjs inspect <in.glb> | optimize <in.glb> <web.glb> <preview.glb> '<opts json>'\n");
  process.exit(1);
}
COMMANDS[cmd](args).then(
  (r) => { process.stdout.write(JSON.stringify(r) + "\n"); process.exit(0); },
  (e) => { process.stderr.write(`${e?.stack ?? e}\n`); process.exit(1); },
);
