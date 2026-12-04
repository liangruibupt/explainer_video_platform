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
// Per-primitive budget allocation instead of one global ratio: a uniform ratio squeezed small
// separate pieces (a gun mantlet, hatches, hooks) to a handful of triangles or nothing, and the
// sloppy / Permissive fallback that then reached the budget collapsed across UV seams on every
// primitive (texture streaks). Now:
//  1. every primitive gets a minimum share (MIN_SHARE of the budget, at most its own count), the
//     rest of the budget goes to the large primitives in proportion to what they have above it;
//  2. each primitive is simplified to its share with seams kept (meshopt keeps attribute seams
//     unless Permissive; UV and normals also weigh in the error);
//  3. only a primitive that cannot reach its share that way gets a Permissive pass;
//  4. anything still over the budget is taken from the primitives that have the most
//     triangles above their minimum, so the total never exceeds the budget.
export const MIN_SHARE = 0.004; // of the budget, per primitive (120 triangles at 30k)
export const MIN_SHARE_TRIS = 24;

/** Triangle targets per item {n, k (instances), fixed}: sum(t * k) <= budget, t <= n. */
export function allocate(items, budget) {
  const fixed = items.filter((it) => it.fixed).reduce((s, it) => s + it.n * it.k, 0);
  const free = items.filter((it) => !it.fixed);
  let avail = Math.max(0, budget - fixed);
  let floor = Math.max(MIN_SHARE_TRIS, Math.floor(MIN_SHARE * budget));
  const floorSum = (f) => free.reduce((s, it) => s + Math.min(it.n, f) * it.k, 0);
  while (floor > 1 && floorSum(floor) > avail) floor = Math.floor(floor * 0.8);
  const t = new Map();
  for (const it of free) t.set(it, Math.min(it.n, floor));
  let rest = avail - floorSum(floor);
  // water-fill the rest in proportion to what each primitive has above its floor
  let open = free.filter((it) => it.n > t.get(it));
  for (let round = 0; round < 8 && rest > 0 && open.length; round++) {
    const want = open.reduce((s, it) => s + (it.n - t.get(it)) * it.k, 0);
    if (want <= rest) { for (const it of open) t.set(it, it.n); rest -= want; break; }
    const r = rest / want;
    let used = 0;
    for (const it of open) {
      const add = Math.floor((it.n - t.get(it)) * r);
      t.set(it, t.get(it) + add);
      used += add * it.k;
    }
    rest -= used;
    open = open.filter((it) => it.n > t.get(it));
    if (used === 0) break;
  }
  return t;
}

function readPrim(prim) {
  const idx = prim.getIndices(), pos = prim.getAttribute("POSITION");
  const n = idx.getCount();
  const indices = new Uint32Array(n);
  for (let i = 0; i < n; i++) indices[i] = idx.getScalar(i);
  const vc = pos.getCount(), p = new Float32Array(vc * 3), el = [0, 0, 0, 0];
  for (let i = 0; i < vc; i++) { pos.getElement(i, el); p[i * 3] = el[0]; p[i * 3 + 1] = el[1]; p[i * 3 + 2] = el[2]; }
  // UV and normal deviation count in the error, so collapses that smear the texture cost more
  const uv = prim.getAttribute("TEXCOORD_0"), nrm = prim.getAttribute("NORMAL");
  const weights = [];
  const srcs = [];
  if (uv && uv.getElementSize() === 2) { srcs.push(uv); weights.push(1, 1); }
  if (nrm && nrm.getElementSize() === 3) { srcs.push(nrm); weights.push(0.25, 0.25, 0.25); }
  const stride = weights.length;
  const attrs = new Float32Array(Math.max(1, vc * stride));
  for (let i = 0; i < vc; i++) {
    let o = i * stride;
    for (const a of srcs) { a.getElement(i, el); for (let c = 0; c < a.getElementSize(); c++) attrs[o++] = el[c]; }
  }
  // UV seams: vertices that share a position with another vertex of different UV. Tagged 2
  // (protect) so a Permissive pass may still collapse across normal seams (hard edges, which
  // stall hard-surface models) but not tear the texture apart along UV chart borders.
  const protect = new Uint8Array(vc);
  if (uv) {
    const seen = new Map(), u = [0, 0];
    for (let i = 0; i < vc; i++) {
      const key = `${p[i * 3]},${p[i * 3 + 1]},${p[i * 3 + 2]}`;
      uv.getElement(i, u);
      const j = seen.get(key);
      if (j === undefined) { seen.set(key, i); continue; }
      const v = [0, 0];
      uv.getElement(j, v);
      if (Math.abs(u[0] - v[0]) > 1e-6 || Math.abs(u[1] - v[1]) > 1e-6) { protect[i] = 2; protect[j] = 2; }
    }
  }
  return { indices, p, attrs, stride, weights, vc, protect };
}

function runSimplify(d, target, flags, lock = null) {
  const t = Math.max(3, Math.floor(target / 3) * 3);
  if (!d.stride) return MeshoptSimplifier.simplifyWithAttributes(d.indices, d.p, 3, new Float32Array(d.vc), 1, [], lock, t, 1, flags)[0];
  return MeshoptSimplifier.simplifyWithAttributes(d.indices, d.p, 3, d.attrs, d.stride, d.weights, lock, t, 1, flags)[0];
}

/** Seams kept; Permissive with UV seams protected; plain Permissive only as the last step. */
function simplifyPrim(d, t, stat) {
  let out = runSimplify(d, t * 3, []);
  if (out.length / 3 <= t * 1.02) return out;
  stat.permissive++;
  out = runSimplify(d, t * 3, ["Permissive"], d.protect);
  if (out.length / 3 <= t * 1.02) return out;
  stat.unprotected++;
  return runSimplify(d, t * 3, ["Permissive"]);
}

async function simplifyTo(doc, budget) {
  let tris = sceneTris(doc);
  if (!(budget > 0) || tris <= budget) return { tris, passes: 0, permissive: 0, unprotected: 0, sloppy: 0 };
  // unique primitives with their instance counts
  const inst = new Map();
  sceneOf(doc).traverse((n) => { const m = n.getMesh(); if (m) inst.set(m, (inst.get(m) || 0) + 1); });
  const items = [];
  for (const [mesh, k] of inst) {
    for (const prim of mesh.listPrimitives()) {
      const n = primTris(prim);
      const ok = prim.getMode() === 4 && prim.getIndices() && prim.getAttribute("POSITION") && n > 0;
      items.push({ prim, n, k, fixed: !ok });
    }
  }
  let targets = allocate(items, budget);
  const data = new Map();
  const result = new Map(); // item -> simplified Uint32Array indices
  const stat = { permissive: 0, unprotected: 0, sloppy: 0 };
  let passes = 1;
  for (const it of items) {
    if (it.fixed) continue;
    const t = targets.get(it);
    if (t >= it.n) continue;
    const d = readPrim(it.prim);
    data.set(it, d);
    result.set(it, simplifyPrim(d, t, stat));
  }
  const cur = (it) => (result.has(it) ? result.get(it).length / 3 : it.n);
  const total = () => items.reduce((s, it) => s + cur(it) * it.k, 0);
  // over budget: take the excess from the primitives with the most triangles above the minimum
  const floor = Math.max(MIN_SHARE_TRIS, Math.floor(MIN_SHARE * budget));
  for (let round = 0; round < 6 && total() > budget; round++) {
    passes++;
    const over = total() - budget;
    const cands = items.filter((it) => !it.fixed && cur(it) > floor);
    const spare = cands.reduce((s, it) => s + (cur(it) - floor) * it.k, 0);
    if (!spare) break;
    for (const it of cands) {
      const cut = Math.ceil(((cur(it) - floor) * over) / spare) + 1;
      const t = Math.max(floor, cur(it) - cut);
      if (!data.has(it)) data.set(it, readPrim(it.prim));
      const d = data.get(it);
      const out = simplifyPrim(d, t, stat);
      if (out.length < cur(it) * 3) result.set(it, out);
    }
  }
  if (total() > budget) { // last resort, never exceed: sloppy on the largest primitives
    passes++;
    const big = items.filter((it) => !it.fixed).sort((a, b) => cur(b) * b.k - cur(a) * a.k);
    for (const it of big) {
      const over = total() - budget;
      if (over <= 0) break;
      const d = data.get(it) || readPrim(it.prim);
      const t = Math.max(1, cur(it) - Math.ceil(over / it.k));
      const [out] = MeshoptSimplifier.simplifySloppy(d.indices, d.p, 3, null, t * 3, 1);
      if (out.length < cur(it) * 3) { result.set(it, out); stat.sloppy++; }
    }
  }
  for (const [it, out] of result) {
    if (out.length < 3) { it.prim.dispose(); continue; } // only when the budget leaves it nothing
    const idx = it.prim.getIndices();
    const arr = it.prim.getAttribute("POSITION").getCount() > 65535 ? out : new Uint16Array(out);
    // a shared accessor would change other primitives too
    const acc = doc.createAccessor().setType("SCALAR").setArray(arr);
    if (idx.getBuffer()) acc.setBuffer(idx.getBuffer());
    it.prim.setIndices(acc);
    fn.compactPrimitive(it.prim);
  }
  tris = sceneTris(doc);
  return { tris, passes, ...stat };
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
    simplify_fallbacks: { permissive: simp.permissive, unprotected: simp.unprotected, sloppy: simp.sloppy },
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

// ---- movable parts -------------------------------------------------------------------------
// split: move the triangles of each region into its own node mv_<name> whose origin is the
// pivot (docs/SITE_CONTRACT.md, movable parts). Regions are in model space (the scene's world
// space: metres, +Y up, +Z forward). Each triangle goes to the FIRST region containing its
// centroid, so callers list nested parts (a gun on a turret) before their parents.
//   region: {name, kind: spin|yaw|pitch|roll, parent: name|null, min, max,
//            mirror_x (test |x|), cyl: {axis: 0|1|2, c: [a, b], r} (distance from a line)}
// The pivot and axis come from the selected geometry: spin = bbox centre about its thinnest
// extent; yaw = base centre (xz centre, min y) about +Y; pitch / roll = the end of the long
// horizontal extent nearest the parent pivot (or the model centre), about the horizontal axis
// across it (pitch) or along it (roll).
function mat3Of(m) { // column-major 4x4 -> row-major 3x3
  return [[m[0], m[4], m[8]], [m[1], m[5], m[9]], [m[2], m[6], m[10]]];
}
function inv3T(a) { // inverse transpose of a row-major 3x3
  const [[a0, a1, a2], [b0, b1, b2], [c0, c1, c2]] = a;
  const A = b1 * c2 - b2 * c1, B = -(b0 * c2 - b2 * c0), C = b0 * c1 - b1 * c0;
  const det = a0 * A + a1 * B + a2 * C || 1e-12;
  const inv = [
    [A, -(a1 * c2 - a2 * c1), a1 * b2 - a2 * b1],
    [B, a0 * c2 - a2 * c0, -(a0 * b2 - a2 * b0)],
    [C, -(a0 * c1 - a1 * c0), a0 * b1 - a1 * b0],
  ].map((r) => r.map((v) => v / det));
  return [0, 1, 2].map((i) => [0, 1, 2].map((j) => inv[j][i]));
}
const mul3 = (m, v) => [0, 1, 2].map((i) => m[i][0] * v[0] + m[i][1] * v[1] + m[i][2] * v[2]);
const norm3 = (v) => { const l = Math.hypot(...v) || 1; return v.map((x) => x / l); };
const xform = (M, v) => [0, 1, 2].map((i) => M[i] * v[0] + M[i + 4] * v[1] + M[i + 8] * v[2] + M[i + 12]);

export function inRegion(r, p, pad = 0) {
  const q = r.mirror_x ? [Math.abs(p[0]), p[1], p[2]] : p;
  for (let i = 0; i < 3; i++) if (q[i] < r.min[i] - pad || q[i] > r.max[i] + pad) return false;
  if (r.cyl) {
    const o = [0, 1, 2].filter((i) => i !== r.cyl.axis);
    if (Math.hypot(q[o[0]] - r.cyl.c[0], q[o[1]] - r.cyl.c[1]) > r.cyl.r + pad) return false;
  }
  return true;
}

export function pivotOf(region, bb, ref) {
  const kind = region.kind;
  const c = bb[0].map((v, i) => (v + bb[1][i]) / 2);
  const ext = bb[1].map((v, i) => v - bb[0][i]);
  if (kind === "yaw") return { pivot: [c[0], bb[0][1], c[2]], axis: [0, 1, 0] };
  if (kind === "spin" && region.cyl) { // the region's own axis line (wheel axle, rotor mast)
    const a = region.cyl.axis, o = [0, 1, 2].filter((i) => i !== a);
    const pivot = c.slice();
    pivot[o[0]] = region.cyl.c[0];
    pivot[o[1]] = region.cyl.c[1];
    if (region.mirror_x && a === 0) pivot[0] = 0;
    return { pivot, axis: [0, 1, 2].map((k) => (k === a ? 1 : 0)) };
  }
  if (kind === "spin") {
    const i = ext.indexOf(Math.min(...ext));
    return { pivot: c, axis: [0, 1, 2].map((k) => (k === i ? 1 : 0)) };
  }
  const L = ext[0] > ext[2] ? 0 : 2; // long horizontal axis
  const end = Math.abs(bb[0][L] - ref[L]) <= Math.abs(bb[1][L] - ref[L]) ? bb[0][L] : bb[1][L];
  const pivot = c.slice();
  pivot[L] = end;
  const along = [0, 1, 2].map((k) => (k === L ? 1 : 0));
  const across = L === 0 ? [0, 0, 1] : [1, 0, 0];
  return { pivot, axis: kind === "roll" ? along : across };
}

async function splitCmd([inp, out, regionsJson]) {
  const regions = JSON.parse(regionsJson || "[]");
  const rw = await io();
  const doc = await rw.read(inp);
  await doc.transform(fn.dequantize());
  const sc = sceneOf(doc);
  const [smin, smax] = bounds(sc);
  const centre = smin.map((v, i) => (v + smax[i]) / 2);
  // mesh users, to clone meshes shared by several nodes before editing their indices
  const users = new Map();
  sc.traverse((n) => { const m = n.getMesh(); if (m) users.set(m, (users.get(m) || 0) + 1); });
  const sel = regions.map(() => []); // [{prim, M, tris: [i0, i1, i2, ...]}]
  const stat = regions.map(() => ({ triangles: 0, crossing: 0, min: [Infinity, Infinity, Infinity], max: [-Infinity, -Infinity, -Infinity] }));
  const meshNodes = [];
  sc.traverse((n) => { if (n.getMesh() && !n.getSkin() && !n.getExtension("EXT_mesh_gpu_instancing")) meshNodes.push(n); });
  for (const n of meshNodes) {
    let mesh = n.getMesh();
    const M = n.getWorldMatrix();
    let cloned = false;
    for (let pi = 0; pi < mesh.listPrimitives().length; pi++) {
      let prim = mesh.listPrimitives()[pi];
      const idx = prim.getIndices(), pos = prim.getAttribute("POSITION");
      if (prim.getMode() !== 4 || !pos || prim.listTargets().length) continue;
      const vc = pos.getCount();
      const W = new Float32Array(vc * 3), el = [0, 0, 0];
      for (let i = 0; i < vc; i++) { pos.getElement(i, el); const w = xform(M, el); W[i * 3] = w[0]; W[i * 3 + 1] = w[1]; W[i * 3 + 2] = w[2]; }
      const ix = idx ? Array.from({ length: idx.getCount() }, (_, i) => idx.getScalar(i)) : Array.from({ length: vc }, (_, i) => i);
      const keep = [];
      const got = regions.map(() => []);
      for (let t = 0; t + 2 < ix.length; t += 3) {
        const v = [ix[t], ix[t + 1], ix[t + 2]];
        const cen = [0, 1, 2].map((k) => (W[v[0] * 3 + k] + W[v[1] * 3 + k] + W[v[2] * 3 + k]) / 3);
        const r = regions.findIndex((g) => inRegion(g, cen));
        if (r < 0) { keep.push(...v); continue; }
        got[r].push(...v);
        const s = stat[r];
        s.triangles++;
        const pad = 0.02 * Math.max(...regions[r].max.map((x, i) => x - regions[r].min[i]));
        // crossing: a vertex outside the part's full (unshrunk) box
        const ob = regions[r].outer ? { ...regions[r], min: regions[r].outer[0], max: regions[r].outer[1] } : regions[r];
        const cross = v.some((i) => !inRegion(ob, [W[i * 3], W[i * 3 + 1], W[i * 3 + 2]], pad));
        if (cross) s.crossing++;
        for (const i of v) for (let k = 0; k < 3; k++) { s.min[k] = Math.min(s.min[k], W[i * 3 + k]); s.max[k] = Math.max(s.max[k], W[i * 3 + k]); }
        if (!cross) { // pivots come from the triangles fully inside the region
          s.inner = s.inner || [[Infinity, Infinity, Infinity], [-Infinity, -Infinity, -Infinity]];
          for (const i of v) for (let k = 0; k < 3; k++) { s.inner[0][k] = Math.min(s.inner[0][k], W[i * 3 + k]); s.inner[1][k] = Math.max(s.inner[1][k], W[i * 3 + k]); }
        }
      }
      if (keep.length === ix.length) continue;
      if (!cloned && users.get(mesh) > 1) {
        users.set(mesh, users.get(mesh) - 1);
        mesh = mesh.clone();
        n.setMesh(mesh);
        cloned = true;
        prim = mesh.listPrimitives()[pi];
      }
      got.forEach((tris, r) => { if (tris.length) sel[r].push({ prim, M, tris }); });
      if (!keep.length) { mesh.removePrimitive(prim); pi--; continue; }
      const big = vc > 65535;
      const acc = doc.createAccessor().setType("SCALAR").setArray(big ? new Uint32Array(keep) : new Uint16Array(keep));
      prim.setIndices(acc);
    }
  }
  // pivots (parents first, so a child knows its parent's pivot)
  const byName = new Map(regions.map((r, i) => [r.name, i]));
  const piv = new Array(regions.length);
  const order = [];
  const visit = (i, seen = new Set()) => {
    if (piv[i] !== undefined || seen.has(i)) return;
    seen.add(i);
    const p = byName.get(regions[i].parent);
    if (p !== undefined) visit(p, seen);
    const s = stat[i];
    if (!s.triangles) { piv[i] = null; return; }
    const ref = p !== undefined && piv[p] ? piv[p].pivot : centre;
    piv[i] = pivotOf(regions[i], s.inner || [s.min, s.max], ref);
    order.push(i);
  };
  regions.forEach((_, i) => visit(i));
  const parentNode = sc.listChildren().length === 1 ? sc.listChildren()[0] : null;
  const nodes = new Map();
  const outParts = [];
  for (const i of order) {
    const r = regions[i], { pivot, axis } = piv[i];
    const mesh = doc.createMesh(`mv_${r.name}`);
    for (const { prim, M, tris } of sel[i]) {
      const used = [...new Set(tris)].sort((a, b) => a - b);
      const remap = new Map(used.map((v, k) => [v, k]));
      const np = doc.createPrimitive().setMode(4).setMaterial(prim.getMaterial());
      const R = mat3Of(M), N = inv3T(R);
      for (const sem of prim.listSemantics()) {
        const a = prim.getAttribute(sem);
        const size = a.getElementSize();
        const arr = new Float32Array(used.length * size);
        const e = new Array(size).fill(0);
        used.forEach((v, k) => {
          a.getElement(v, e);
          let o = e;
          if (sem === "POSITION") o = xform(M, e).map((x, j) => x - pivot[j]);
          else if (sem === "NORMAL") o = norm3(mul3(N, e));
          else if (sem === "TANGENT") o = [...norm3(mul3(R, e)), e[3]];
          for (let j = 0; j < size; j++) arr[k * size + j] = o[j];
        });
        const na = doc.createAccessor().setType(a.getType()).setArray(arr)
          .setNormalized(sem.startsWith("COLOR") ? a.getNormalized() : false);
        np.setAttribute(sem, na);
      }
      const ni = tris.map((v) => remap.get(v));
      np.setIndices(doc.createAccessor().setType("SCALAR").setArray(used.length > 65535 ? new Uint32Array(ni) : new Uint16Array(ni)));
      mesh.addPrimitive(np);
    }
    // the mesh sits on a child node: quantisation may rewrite that child's transform, while
    // mv_<name> keeps its origin at the pivot
    const node = doc.createNode(`mv_${r.name}`).addChild(doc.createNode(`mv_${r.name}_mesh`).setMesh(mesh));
    const p = byName.get(r.parent);
    const pn = p !== undefined ? nodes.get(p) : null;
    if (pn) {
      node.setTranslation(pivot.map((v, j) => v - piv[p].pivot[j]));
      pn.addChild(node);
    } else if (parentNode && parentNode.getMatrix().every((v, j) => Math.abs(v - (j % 5 === 0 ? 1 : 0)) < 1e-9)) {
      node.setTranslation(pivot);
      parentNode.addChild(node);
    } else {
      node.setTranslation(pivot);
      sc.addChild(node);
    }
    nodes.set(i, node);
    const s = stat[i];
    outParts.push({ name: r.name, node: `mv_${r.name}`, kind: r.kind, axis, pivot_m: r3(pivot),
      parent: pn ? r.parent : null, triangles: s.triangles, crossing: s.crossing,
      crossing_ratio: round(s.crossing / Math.max(1, s.triangles), 3), bbox_m: [r3(s.min), r3(s.max)] });
  }
  for (let i = 0; i < regions.length; i++) if (!piv[i]) outParts.push({ name: regions[i].name, node: null, triangles: 0, crossing: 0, crossing_ratio: 0 });
  await doc.transform(fn.prune());
  for (const m of doc.getRoot().listMeshes()) for (const q of m.listPrimitives()) fn.compactPrimitive(q);
  await doc.transform(fn.prune(), fn.meshopt({ encoder: MeshoptEncoder, level: "medium" }));
  writeFileSync(out, await rw.writeBinary(doc));
  return { triangles: sceneTris(doc), parts: outParts };
}

const COMMANDS = { inspect: inspectCmd, optimize: optimizeCmd, split: splitCmd };

const [cmd, ...args] = process.argv.slice(2);
if (!COMMANDS[cmd]) {
  process.stderr.write("usage: glb_tool.mjs inspect <in.glb> | optimize <in.glb> <web.glb> <preview.glb> '<opts json>' | split <web.unsplit.glb> <web.glb> '<regions json>'\n");
  process.exit(1);
}
COMMANDS[cmd](args).then(
  (r) => { process.stdout.write(JSON.stringify(r) + "\n"); process.exit(0); },
  (e) => { process.stderr.write(`${e?.stack ?? e}\n`); process.exit(1); },
);
