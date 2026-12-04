// Site runtime entry (docs/SITE_CONTRACT.md §5): loads assets, builds the shared scene, runs its own
// scroll controller and calls the section modules. window.__seek(globalP) renders one frame
// synchronously for stills and recording; the frame depends only on the progress, never on history.
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js';
import { KTX2Loader } from 'three/addons/loaders/KTX2Loader.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { BokehPass } from 'three/addons/postprocessing/BokehPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { CSS2DRenderer, CSS2DObject } from 'three/addons/renderers/CSS2DRenderer.js';
import { makeKit, makeStage, clamp, PROCEDURAL_KINDS } from './kit.js';
import { makeFallback } from './fallback.js';

const $ = (id) => document.getElementById(id);
const readJSON = (id, d) => { try { return JSON.parse($(id).textContent); } catch (e) { return d; } };
const THEME = readJSON('site-theme', {}) || {};
const PLAN = readJSON('site-plan', {}) || {};
const MODS = readJSON('site-sections', {}) || {};
const ASSETS = readJSON('site-assets', []) || [];
const SECTIONS = PLAN.sections || [];
const CAPTURE = new URLSearchParams(location.search).has('capture');
// Ambient motion (idle spin, rotors, hover): fn(t) registered with kit.ambient and a section's
// optional export ambient(ctx, t). Live: a runtime loop feeds wall-clock seconds. Capture mode,
// any __seek call, and prefers-reduced-motion: t = globalP x totalSeconds (2 s per length unit),
// so a frame depends only on the progress.
const AMBIENT_SEC_PER_UNIT = 2;
const REDUCED = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
let ambientLive = !CAPTURE && !REDUCED;

window.__errors = [];
window.__ready = false;
const seenErr = new Set();
function err(section, phase, e) {
  const msg = String((e && (e.stack || e.message)) || e).split('\n').slice(0, 3).join(' | ');
  const k = `${section}|${phase}|${msg}`;
  if (seenErr.has(k)) return;
  seenErr.add(k);
  window.__errors.push({ section, phase, error: msg });
  console.warn(`[site] ${section} ${phase}: ${msg}`);
}

// ---------------------------------------------------------------- theme -> CSS
function applyTheme() {
  const r = document.documentElement.style;
  const pal = THEME.palette || {};
  for (const k of ['bg', 'ink', 'dim', 'accent', 'accent2']) if (pal[k]) r.setProperty(`--${k}`, pal[k]);
  const f = THEME.font || {};
  if (f.head) r.setProperty('--font-head', f.head);
  if (f.body) r.setProperty('--font-body', f.body);
  const t = THEME.type || {};
  for (const k of ['h1', 'h2', 'body', 'label']) if (t[k]) r.setProperty(`--t-${k}`, `${t[k]}rem`);
  const post = THEME.post || {};
  $('vignette').style.opacity = String(clamp(Number(post.vignette) || 0));
  $('grain').style.opacity = String(clamp(Number(post.grain) || 0) * 0.6);
  document.body.classList.add(`layout-${['left', 'right', 'center'].includes(THEME.layout) ? THEME.layout : 'left'}`);
  document.documentElement.lang = PLAN.language || 'zh';
  const zh = String(PLAN.language || 'zh').startsWith('zh');
  $('foot').innerHTML = `<a href="credits.html">${zh ? '模型署名与许可' : 'Credits'}</a>`;
}
applyTheme();
if (CAPTURE) document.body.classList.add('capture');

// ---------------------------------------------------------------- renderer, scene, post
const S = Math.max(1, Number((PLAN.scene && PLAN.scene.scale_m) || 20));
const renderer = new THREE.WebGLRenderer({ canvas: $('gl'), antialias: true, preserveDrawingBuffer: CAPTURE,
                                           powerPreference: 'high-performance' });
renderer.setPixelRatio(CAPTURE ? 1 : Math.min(window.devicePixelRatio || 1, 2));
renderer.setSize(innerWidth, innerHeight, false);
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.info.autoReset = false;

const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(35, innerWidth / innerHeight, 0.05, S * 40);
camera.position.set(S * 0.4, S * 0.15, S * 0.45);

const composer = new EffectComposer(renderer);
const renderPass = new RenderPass(scene, camera);
const bokeh = new BokehPass(scene, camera, { focus: 10, aperture: 0.002, maxblur: 0.008 });
const bloomPass = new UnrealBloomPass(new THREE.Vector2(innerWidth, innerHeight), 0.6, 0.4, 0.85);
bokeh.enabled = false;
bloomPass.enabled = false;
composer.addPass(renderPass);
composer.addPass(bokeh);
composer.addPass(bloomPass);
composer.addPass(new OutputPass());
let sceneInfo = null;
const snap = () => ({ calls: renderer.info.render.calls, triangles: renderer.info.render.triangles,
                      points: renderer.info.render.points, lines: renderer.info.render.lines });
const rpRender = renderPass.render.bind(renderPass);
renderPass.render = (...a) => { renderer.info.reset(); rpRender(...a); sceneInfo = snap(); };

const labels = new CSS2DRenderer({ element: $('labels') });
labels.setSize(innerWidth, innerHeight);

const stage = makeStage({ THREE, scene, camera, renderer, theme: THEME, plan: PLAN,
                          post: { bloom: bloomPass, bokeh } });
stage.RoomEnvironment = RoomEnvironment;
stage.CSS2DObject = CSS2DObject;
// owner '__world' runs in every section; a section id runs only while that section is shown
stage.ambientFns = [];
stage.addAmbient = (owner, fn) => {
  if (typeof fn !== 'function') throw new Error('ambient(fn): fn must be a function of t (seconds)');
  const h = { owner, fn, on: true };
  stage.ambientFns.push(h);
  return { remove() { h.on = false; const k = stage.ambientFns.indexOf(h); if (k >= 0) stage.ambientFns.splice(k, 1); } };
};
// kit.ambient(fn) returns an unregister FUNCTION (the documented kit API); it also carries .remove()
// so code written against the handle form keeps working.
function bindAmbient(kit, owner) {
  kit.ambient = (fn) => {
    const h = stage.addAmbient(owner, fn);
    const un = () => h.remove();
    un.remove = un;
    return un;
  };
}

// ---------------------------------------------------------------- assets
const assets = {};
async function loadAssets() {
  const ktx2 = new KTX2Loader().setTranscoderPath('./runtime/vendor/three/examples/jsm/libs/basis/').detectSupport(renderer);
  const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder).setKTX2Loader(ktx2);
  // plan.scene.placements = [{asset, pos, rot_y (degrees), scale?}] (the plan's only placement format)
  const place = {};
  for (const pl of (PLAN.scene && PLAN.scene.placements) || []) if (pl && pl.asset) place[pl.asset] = pl;
  await Promise.all(ASSETS.map(async (a) => {
    const root = new THREE.Group();
    root.name = a.id;
    try {
      if (!a.url) throw new Error('no web.glb for this asset');
      const gltf = await loader.loadAsync(a.url);
      root.add(gltf.scene);
    } catch (e) {
      err(a.id, 'asset', e);
      const bb = (a.meta && a.meta.bbox_m) || [[-0.5, 0, -0.5], [0.5, 1, 0.5]];
      const sz = bb[1].map((v, i) => Math.max(v - bb[0][i], 0.01));
      const box = new THREE.Mesh(new THREE.BoxGeometry(...sz), new THREE.MeshStandardMaterial({ color: 0x777777, wireframe: true }));
      box.position.set(...bb[0].map((v, i) => v + sz[i] / 2));
      root.add(box);
    }
    const pl = place[a.id] || {};
    if (pl.pos) root.position.set(...pl.pos);
    if (pl.rot_y) root.rotation.y = (Number(pl.rot_y) * Math.PI) / 180;
    if (pl.scale) root.scale.setScalar(pl.scale);
    root.traverse((o) => {
      o.userData.__rest = { pos: o.position.clone(), quat: o.quaternion.clone(), scale: o.scale.clone(), vis: o.visible };
      if (o.isMesh) { o.castShadow = true; o.receiveShadow = true; }
    });
    root.visible = false;
    scene.add(root);
    assets[a.id] = { root, meta: a.meta || {} };
  }));
  ktx2.dispose();
}

function resetAssets(visibleIds) {
  for (const [id, a] of Object.entries(assets)) {
    a.root.visible = visibleIds.includes(id);
    a.root.traverse((o) => {
      const r = o.userData.__rest;
      if (r) {
        o.position.copy(r.pos); o.quaternion.copy(r.quat); o.scale.copy(r.scale);
        if (o !== a.root) o.visible = r.vis;
      }
      if (o.userData.__hl) {
        const m = o.material;
        o.material = o.userData.__orig;
        for (const x of Array.isArray(m) ? m : [m]) x.dispose();
        delete o.userData.__hl;
      }
    });
  }
}

// ---------------------------------------------------------------- sections
const dom = { heading: $('heading'), body: $('body'), aside: $('aside'), kicker: $('kicker'), panel: $('copy') };
const world = new THREE.Group();
world.name = '__world';
scene.add(world);
const worldKit = makeKit({ THREE, scene, camera, renderer, theme: THEME, plan: PLAN, stage, assets, dom,
                           group: world, section: { id: '__world', assets: [] } });
bindAmbient(worldKit, '__world');
const worldProc = [];

const secs = [];   // {sec, mod, ctx, start, len, fallback}
let total = 0;
async function loadSections() {
  for (const sec of SECTIONS) {
    const len = Math.max(0.3, Number(sec.length) || 1.6);
    const group = new THREE.Group();
    group.name = `section:${sec.id}`;
    group.visible = false;
    scene.add(group);
    const ctx = { THREE, scene, camera, renderer, theme: THEME, plan: PLAN, section: sec, assets, dom, group, stage, world };
    ctx.kit = makeKit(ctx);
    bindAmbient(ctx.kit, sec.id);
    watchHotspots(ctx);
    let mod = null;
    if (MODS[sec.id]) {
      try {
        mod = (await import(new URL(MODS[sec.id], document.baseURI).href)).default;
        if (!mod || typeof mod.update !== 'function') throw new Error('module has no default export with update(ctx, p)');
      } catch (e) { err(sec.id, 'load', e); mod = null; }
    }
    const entry = { sec, mod: mod || makeFallback(sec), ctx, start: total, len, fallback: !mod };
    total += len;
    secs.push(entry);
  }
  for (const e of secs) runSetup(e);
}
function runSetup(e) {
  let ret;
  try { if (e.mod.setup) ret = e.mod.setup(e.ctx); }
  catch (x) {
    err(e.sec.id, 'setup', x);
    toFallback(e);
    try { ret = e.mod.setup(e.ctx); } catch (y) { err(e.sec.id, 'setup', y); }
  }
  bindPlanHotspots(e, ret);
}
function toFallback(e) {
  clearGroup(e.ctx.group);
  e.ctx.__hs.made.length = 0;
  e.ctx.__hs.claims.clear();
  stage.ambientFns = stage.ambientFns.filter((h) => h.owner !== e.sec.id);
  e.mod = makeFallback(e.sec); e.fallback = true;
}
function clearGroup(g) { while (g.children.length) g.remove(g.children[0]); }

// ---------------------------------------------------------------- plan hotspots
// Every hotspot in the plan shows by itself: the runtime fades it in around its `at` and out
// before the next one (planAlpha). A section module that made a kit.hotspot with the plan
// hotspot's label (or part) keeps its anchor, but the runtime drives the opacity; a plan hotspot
// the section never made gets a runtime handle on its part. A section takes a hotspot over with
// ctx.claimHotspot(id | label | part | index), or by returning its handles from setup (an array
// or {hotspots: [...]}); claimed hotspots are left entirely to the section. Extra kit.hotspot
// handles that match no plan hotspot are the section's own.
const HS_WIN = 0.12;
function watchHotspots(ctx) {
  const st = { made: [], claims: new Set(), plan: [] };
  ctx.__hs = st;
  const make = ctx.kit.hotspot;
  ctx.kit.hotspot = (part, label, text) => {
    const h = make(part, label, text);
    st.made.push({ h, part, label: String(label || '').trim() });
    return h;
  };
  st.make = make;
  ctx.claimHotspot = (key) => { st.claims.add(key); return true; };
}
const hsKeys = (h, j) => [h.id, h.label, h.part, j].filter((k) => k !== undefined && k !== null && k !== '');
const partOf = (p) => (typeof p === 'string' ? p : p && typeof p === 'object' && !p.isVector3 && !Array.isArray(p) ? p.part : null);
function bindPlanHotspots(e, ret) {
  const st = e.ctx.__hs;
  const plan = (e.sec.hotspots || []).map((h, j) => ({ h, j, at: clamp(Number(h.at ?? 0.5)) }))
    .sort((a, b) => a.at - b.at);
  const returned = Array.isArray(ret) ? ret : ret && Array.isArray(ret.hotspots) ? ret.hotspots : [];
  const retSet = new Set(returned.filter(Boolean));
  const used = new Set();
  st.plan = [];
  plan.forEach((x, k) => {
    const { h, j } = x;
    const label = String(h.label || '').trim();
    const claimed = hsKeys(h, j).some((key) => st.claims.has(key));
    let m = st.made.find((q) => !used.has(q) && label && q.label === label)
      || st.made.find((q) => !used.has(q) && h.part && partOf(q.part) === h.part && (!label || !q.label));
    if (m) used.add(m);
    if (claimed || (m && retSet.has(m.h))) return;
    const next = plan[k + 1];
    let handle = m ? m.h : null;
    if (!handle) {
      try { handle = st.make(h.asset ? { asset: h.asset, part: h.part } : h.part, h.label, h.text); }
      catch (x2) { err(e.sec.id, 'hotspot', x2); return; }
    }
    st.plan.push({ handle, at: x.at, next: next ? next.at : null, own: !m });
  });
}
function planAlpha(at, next, p) {
  // in: at-0.12 → at-0.04 (full at `at`); out: before the next one fades in, at most at+0.12
  const fin = ease01((p - (at - HS_WIN)) / 0.08);
  let o = at + HS_WIN;
  if (next != null) o = Math.min(o, next - 0.1);
  o = Math.max(o, at + 0.02);
  const fout = ease01((p - o) / 0.06);
  return fin * (1 - fout);
}
const ease01 = (t) => { t = clamp(t); return t * t * (3 - 2 * t); };
function showPlanHotspots(e, p) {
  for (const s of e.ctx.__hs.plan) {
    try { s.handle.show(planAlpha(s.at, s.next, p)); } catch (x) { err(e.sec.id, 'hotspot', x); }
  }
}

// ---------------------------------------------------------------- per-frame
let cur = -1;
function locate(gp) {
  const u = clamp(gp) * total;
  let i = 0;
  while (i < secs.length - 1 && u >= secs[i].start + secs[i].len) i++;
  return { i, p: clamp((u - secs[i].start) / secs[i].len) };
}
function autoFrame(e, p) {
  const ids = (e.sec.assets || []).filter((id) => assets[id]);
  let c = new THREE.Vector3(0, S * 0.05, 0), r = S * 0.45;
  if (ids.length) {
    const box = new THREE.Box3();
    for (const id of ids) box.expandByObject(assets[id].root);
    if (!box.isEmpty()) { c = box.getCenter(new THREE.Vector3()); r = box.getSize(new THREE.Vector3()).length() * 1.15; }
  }
  const a = 0.75 + (p - 0.5) * 0.7;
  camera.position.set(c.x + Math.sin(a) * r, c.y + r * 0.28, c.z + Math.cos(a) * r);
  if (camera.fov !== 35) { camera.fov = 35; camera.updateProjectionMatrix(); }
  camera.lookAt(c);
}
function enter(i) {
  const e = secs[i];
  resetAssets(e.sec.assets || []);
  for (const s of secs) s.ctx.group.visible = s === e;
  camera.fov = 35; camera.near = 0.05; camera.far = S * 40; camera.updateProjectionMatrix();
  e.ctx.kit.mood(e.sec.mood);
  const post = THEME.post || {};
  const b = typeof post.bloom === 'object' ? post.bloom : { strength: Number(post.bloom) || 0 };
  e.ctx.kit.bloom(b.strength || 0, b.radius, b.threshold);
  const d = typeof post.dof === 'object' && post.dof ? post.dof : null;
  e.ctx.kit.dof(d ? d.focus : 0, d ? d.aperture : 0);
  document.body.className = document.body.className.replace(/\bkind-\S+/g, '').trim() + ` kind-${e.sec.kind || 'feature'}`;
  dom.kicker.textContent = e.sec.kind === 'hero' ? (PLAN.subtitle || '') : String(i + 1).padStart(2, '0') + ' / ' + String(secs.length).padStart(2, '0');
  dom.heading.textContent = e.sec.heading || (e.sec.kind === 'hero' ? PLAN.title : '') || '';
  dom.body.textContent = e.sec.body || '';
  dom.aside.innerHTML = '';
  for (const k of ['kicker', 'heading', 'body', 'aside']) { dom[k].style.opacity = ''; dom[k].style.transform = ''; }
  [...$('dots').children].forEach((a, j) => a.classList.toggle('on', j === i));
}
function leave(i) {
  const e = secs[i];
  if (!e) return;
  try { if (e.mod.teardown) e.mod.teardown(e.ctx); } catch (x) { err(e.sec.id, 'teardown', x); }
  e.ctx.group.visible = false;
}
function frame(i, p, gp) {
  const e = secs[i];
  const cam = e.sec.camera || {};
  if (cam.keys && cam.keys.length) e.ctx.kit.camPath(cam.keys, p, cam.ease);
  else autoFrame(e, p);
  for (const h of worldProc) h.set(gp * total * 8);
  try { e.mod.update(e.ctx, p); }
  catch (x) {
    err(e.sec.id, 'update', x);
    if (!e.fallback) {
      toFallback(e);
      try { bindPlanHotspots(e, e.mod.setup(e.ctx)); e.mod.update(e.ctx, p); } catch (y) { err(e.sec.id, 'update', y); }
    }
  }
  showPlanHotspots(e, p);
  runAmbient(e, ambientTime(gp));
}

// ---------------------------------------------------------------- ambient time
let liveT0 = null;   // performance.now() of the first live ambient frame
const perfNow = () => (window.performance ? performance.now() : 0);
function ambientTime(gp) {
  if (ambientLive && liveT0 != null) return (perfNow() - liveT0) / 1000;
  return clamp(gp) * total * AMBIENT_SEC_PER_UNIT;
}
function hasAmbient(e) {
  if (e && typeof e.mod.ambient === 'function') return true;
  return stage.ambientFns.some((h) => h.on && (h.owner === '__world' || (e && h.owner === e.sec.id)));
}
function runAmbient(e, t) {
  stage.ambientT = t;
  for (const h of stage.ambientFns.slice()) {
    if (!h.on || (h.owner !== '__world' && h.owner !== e.sec.id)) continue;
    try { h.fn(t); } catch (x) { h.on = false; err(h.owner, 'ambient', x); }
  }
  if (typeof e.mod.ambient === 'function') {
    try { e.mod.ambient(e.ctx, t); } catch (x) { e.mod.ambient = null; err(e.sec.id, 'ambient', x); }
  }
}
// Live loop: re-renders the current scroll position every animation frame while the shown
// section (or the world) has ambient motion. Stops for good on the first __seek (capture,
// recording) and never starts under prefers-reduced-motion.
let ambientRaf = 0;
function ambientTick() {
  ambientRaf = 0;
  if (!ambientLive) return;
  if (liveT0 == null) liveT0 = perfNow();
  const e = secs[cur];
  if (!anim && hasAmbient(e)) render(shown);   // a pending scroll tick renders this frame anyway
  ambientRaf = requestAnimationFrame(ambientTick);
}
function startAmbient() {
  if (ambientLive && !ambientRaf) ambientRaf = requestAnimationFrame(ambientTick);
}
function stopAmbient() {
  ambientLive = false;
  if (ambientRaf) { cancelAnimationFrame(ambientRaf); ambientRaf = 0; }
}
function draw() {
  renderer.info.reset();
  if (bloomPass.enabled || bokeh.enabled) composer.render();
  else { renderer.render(scene, camera); sceneInfo = snap(); }
  labels.render(scene, camera);
  try { layoutHotspots(); } catch (x) { err('__site', 'layout', x); }
}

// ---------------------------------------------------------------- heading fit
// CSS text-wrap:balance does most of the work; this fallback shrinks h1/h2 (down to 70%) until
// no line holds a single CJK character or a single word.
const CJK = /[\u2E80-\u2FFF\u3040-\u30FF\u3100-\u31FF\u3400-\u4DBF\u4E00-\u9FFF\uF900-\uFAFF\uAC00-\uD7AF]/;
const PUNCT = /[\p{P}\p{S}]/u;
function textUnits(el) {
  // [{node, start, end}] = one per CJK character or per word; punctuation joins the unit before it
  const out = [];
  const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  for (let node = walk.nextNode(); node; node = walk.nextNode()) {
    const s = node.data;
    let word = null;
    for (let i = 0; i < s.length;) {
      const ch = String.fromCodePoint(s.codePointAt(i));
      const j = i + ch.length;
      if (/\s/.test(ch)) word = null;
      else if (PUNCT.test(ch) && out.length) { out[out.length - 1].end = out[out.length - 1].node === node ? j : out[out.length - 1].end; word = null; }
      else if (CJK.test(ch)) { out.push({ node, start: i, end: j }); word = null; }
      else if (word) word.end = j;
      else { word = { node, start: i, end: j }; out.push(word); }
      i = j;
    }
  }
  return out;
}
function lineCounts(el) {
  const us = textUnits(el);
  if (us.length < 2) return [];
  const fs = parseFloat(getComputedStyle(el).fontSize) || 16;
  const r = document.createRange();
  const tops = [];
  for (const u of us) {
    r.setStart(u.node, u.start); r.setEnd(u.node, u.end);
    const rc = [...r.getClientRects()].find((q) => q.width > 0);
    if (rc) tops.push(rc.top);
  }
  tops.sort((a, b) => a - b);
  const lines = [];
  for (const t of tops) {
    if (lines.length && t - lines[lines.length - 1].top < fs * 0.5) lines[lines.length - 1].n++;
    else lines.push({ top: t, n: 1 });
  }
  return lines.map((l) => l.n);
}
const orphans = (el) => { const c = lineCounts(el); return c.length > 1 ? c.filter((n) => n === 1).length : 0; };
function fitHeading(el) {
  const text = el.textContent || '';
  const key = `${text}|${innerWidth}x${innerHeight}|${document.body.className}`;
  if (el.__fitKey === key) return;
  el.__fitKey = key;
  el.style.fontSize = '';
  if (!text.trim() || el.getClientRects().length === 0) return;
  let bad = orphans(el);
  if (!bad) return;
  const base = parseFloat(getComputedStyle(el).fontSize);
  let best = { s: 1, bad };
  for (let s = 0.95; s >= 0.7 - 1e-6; s -= 0.05) {
    el.style.fontSize = `${(base * s).toFixed(2)}px`;
    bad = orphans(el);
    if (bad < best.bad) best = { s, bad };
    if (!bad) break;
  }
  el.style.fontSize = best.s === 1 ? '' : `${(base * best.s).toFixed(2)}px`;
}
function fitHeadings(force = false) {
  for (const el of $('copy').querySelectorAll('h1,h2')) {
    if (force) el.__fitKey = null;
    try { fitHeading(el); } catch (x) { err('__site', 'heading', x); }
  }
}
if (document.fonts && document.fonts.addEventListener) {
  document.fonts.addEventListener('loadingdone', () => fitHeadings(true));
}

// ---------------------------------------------------------------- hotspot cards
// Each visible card stays inside the viewport and off the copy column (and off cards placed
// before it); it flips to the other side of its anchor when that fits better.
const CARD_M = 12;
function visibleRect(el) {
  if (!el) return null;
  const cs = getComputedStyle(el);
  if (cs.display === 'none' || cs.visibility === 'hidden' || Number(cs.opacity) < 0.02) return null;
  const r = el.getBoundingClientRect();
  return r.width > 0 && r.height > 0 ? r : null;
}
function copyRect() {
  let u = null;
  for (const k of ['kicker', 'heading', 'body', 'aside']) {
    const el = dom[k];
    if (!el || !(el.textContent || '').trim() && !el.children.length) continue;
    const r = visibleRect(el);
    if (!r) continue;
    u = u ? { left: Math.min(u.left, r.left), top: Math.min(u.top, r.top), right: Math.max(u.right, r.right),
              bottom: Math.max(u.bottom, r.bottom) } : { left: r.left, top: r.top, right: r.right, bottom: r.bottom };
  }
  if (!u) return null;
  return { left: u.left - CARD_M, top: u.top - CARD_M, right: u.right + CARD_M, bottom: u.bottom + CARD_M };
}
const overlap = (a, b) => Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left)) *
                          Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top));
function layoutHotspots() {
  const W = innerWidth, H = innerHeight, m = CARD_M;
  const copy = copyRect();
  const placed = [];
  const clampX = (x, w) => Math.max(m, Math.min(x, W - m - w));
  const clampY = (y, h) => Math.max(m, Math.min(y, H - m - h));
  for (const el of $('labels').querySelectorAll('.hs')) {
    const card = el.querySelector('.hs-card');
    if (!card) continue;
    card.style.left = ''; card.style.top = '';
    card.classList.remove('hs-flip');
    if (el.style.display === 'none' || Number(el.style.opacity || 1) <= 0.01) continue;
    const a = el.getBoundingClientRect();
    const c = card.getBoundingClientRect();
    const w = c.width, h = c.height;
    if (!w || !h) continue;
    const ax = a.left + a.width / 2, ay = a.top + a.height / 2;
    const gap = Math.max(8, c.left - a.right);
    const y0 = clampY(c.top, h);
    const right = clampX(a.right + gap, w), left = clampX(a.left - gap - w, w);
    const cands = [[right, y0, 0], [left, y0, 1]];
    if (copy) {
      cands.push([clampX(copy.right, w), y0, 2], [clampX(copy.left - w, w), y0, 2]);
      for (const x of [right, left]) cands.push([x, clampY(copy.top - h, h), 3], [x, clampY(copy.bottom, h), 3]);
    }
    let best = null;
    for (const [x, y, rank] of cands) {
      const r = { left: x, top: y, right: x + w, bottom: y + h };
      // distance from the anchor to the card (0 when the card touches its anchor's row)
      const dx = Math.max(0, r.left - ax - gap - a.width, ax - r.right - gap - a.width);
      const dy = Math.max(0, r.top - ay, ay - r.bottom);
      let cost = (copy ? overlap(r, copy) * 20 : 0) + dx * h + dy * w + rank;
      for (const q of placed) cost += overlap(r, q) * 4;
      // never let the card hide its own dot
      if (ax > r.left && ax < r.right && ay > r.top && ay < r.bottom) cost += w * h * 2;
      if (!best || cost < best.cost - 1e-6) best = { x, y, cost, r };
    }
    card.style.left = `${(card.offsetLeft + best.x - c.left).toFixed(1)}px`;
    card.style.top = `${(card.offsetTop + best.y - c.top).toFixed(1)}px`;
    if (best.x + w / 2 < ax) card.classList.add('hs-flip');
    placed.push(best.r);
  }
}

// ---------------------------------------------------------------- camera state
let camState = null;
const _v = new THREE.Vector3();
function snapCamera() {
  camera.updateMatrixWorld();
  camera.matrixWorldInverse.copy(camera.matrixWorld).invert();
  const dir = camera.getWorldDirection(new THREE.Vector3());
  let t = camera.userData.target;
  if (t && t.isVector3) {
    // a section may aim the camera itself: trust the stored target only if the camera looks at it
    _v.copy(t).sub(camera.position);
    const d = _v.length();
    if (d < 1e-6 || _v.normalize().dot(dir) < 0.9999) t = camera.position.clone().addScaledVector(dir, Math.max(d, 1));
  } else {
    t = camera.position.clone().addScaledVector(dir, S * 0.5);
  }
  const r3 = (v) => [v.x, v.y, v.z];
  return { pos: r3(camera.position), target: r3(t), fov: camera.fov, aspect: camera.aspect, near: camera.near,
           far: camera.far, viewMatrix: [...camera.matrixWorldInverse.elements],
           projMatrix: [...camera.projectionMatrix.elements] };
}
function render(gp, force = false, hint = null) {
  if (!secs.length) { draw(); return; }
  const { i, p } = hint || locate(gp);
  if (i !== cur) { leave(cur); enter(i); cur = i; }
  else if (force) enter(i);
  frame(i, p, gp);
  fitHeadings();
  camState = snapCamera();
  draw();
  $('progress').style.width = `${(clamp(gp) * 100).toFixed(3)}%`;
  window.__state = { section: secs[i].sec.id, p, globalP: gp, t: stage.ambientT };
}
function info() {
  const r = renderer.info;
  return Object.assign({}, sceneInfo || snap(), {
    frame_calls: r.render.calls, frame_triangles: r.render.triangles,
    geometries: r.memory.geometries, textures: r.memory.textures, programs: (r.programs || []).length,
    post: (bloomPass.enabled ? ['bloom'] : []).concat(bokeh.enabled ? ['dof'] : []),
  });
}

// ---------------------------------------------------------------- scroll controller
const maxScroll = () => Math.max(1, document.documentElement.scrollHeight - innerHeight);
const scrollGP = () => clamp(scrollY / maxScroll());
let target = 0, shown = 0, anim = 0, expectGP = null;
function tick() {
  anim = 0;
  const d = target - shown;
  shown = Math.abs(d) < 1e-4 ? target : shown + d * 0.16;
  render(shown);
  if (shown !== target) anim = requestAnimationFrame(tick);
}
function onScroll() {
  const g = scrollGP();
  if (expectGP != null && Math.abs(g - expectGP) < 2 / maxScroll()) { expectGP = null; return; }
  expectGP = null;
  target = g;
  if (!anim) anim = requestAnimationFrame(tick);
}
function onResize() {
  renderer.setSize(innerWidth, innerHeight, false);
  composer.setSize(innerWidth, innerHeight);
  labels.setSize(innerWidth, innerHeight);
  camera.aspect = innerWidth / innerHeight;
  camera.updateProjectionMatrix();
  render(shown, true);
}
function seek(gp, hint) {
  if (anim) { cancelAnimationFrame(anim); anim = 0; }
  stopAmbient();
  gp = clamp(Number(gp) || 0);
  target = shown = gp;
  expectGP = gp;
  window.scrollTo(0, gp * maxScroll());
  render(gp, true, hint);
  return Object.assign({ section: window.__state.section, p: window.__state.p, globalP: gp }, info());
}

// ---------------------------------------------------------------- boot
async function boot() {
  await loadAssets();
  // Kinds the kit builds become site-wide elements; any other kind is a note for the section
  // authors (they build it in their section), not an error.
  for (const spec of (PLAN.scene && PLAN.scene.procedural) || []) {
    if (!spec || !PROCEDURAL_KINDS.includes(spec.kind)) continue;
    try { worldProc.push(worldKit.make(spec)); } catch (e) { err('__world', 'procedural', e); }
  }
  await loadSections();
  $('scroll').style.height = `${(total + 1) * 100}vh`;
  const nav = $('dots');
  secs.forEach((e) => {
    const a = document.createElement('a');
    a.href = `#${e.sec.id}`;
    a.title = e.sec.heading || e.sec.id;
    a.addEventListener('click', (ev) => { ev.preventDefault(); scrollTo({ top: ((e.start + 0.02) / total) * maxScroll(), behavior: 'smooth' }); });
    nav.appendChild(a);
  });
  window.__sections = secs.map((e) => ({ id: e.sec.id, kind: e.sec.kind, start: e.start / total, len: e.len / total,
                                         fallback: e.fallback }));
  window.__seek = (gp) => seek(gp);
  window.__seekSection = (id, p) => {
    const j = secs.findIndex((e) => e.sec.id === id);
    if (j < 0) throw new Error(`unknown section ${id}`);
    const pp = clamp(Number(p) || 0);
    return seek((secs[j].start + pp * secs[j].len) / total, { i: j, p: pp });
  };
  window.__info = info;
  // camera of the last rendered frame, after the section's update ran (for evaluation projection)
  window.__cameraState = () => (camState ? JSON.parse(JSON.stringify(camState)) : snapCamera());
  addEventListener('scroll', onScroll, { passive: true });
  addEventListener('resize', onResize);
  const hash = location.hash.slice(1);
  const j = secs.findIndex((e) => e.sec.id === hash);
  if (j >= 0) scrollTo(0, (secs[j].start / total) * maxScroll());
  shown = target = scrollGP();
  render(shown, true);
  document.body.classList.add('ready');
  window.__ambient = () => ({ live: ambientLive, running: !!ambientRaf, reduced: REDUCED, capture: CAPTURE,
                              t: stage.ambientT ?? null, fns: stage.ambientFns.length });
  window.__ready = true;
  startAmbient();
}
boot().catch((e) => { err('__site', 'boot', e); window.__ready = true; document.body.classList.add('ready'); });
