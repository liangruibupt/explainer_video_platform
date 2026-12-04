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
  try { if (e.mod.setup) e.mod.setup(e.ctx); }
  catch (x) {
    err(e.sec.id, 'setup', x);
    clearGroup(e.ctx.group);
    e.mod = makeFallback(e.sec); e.fallback = true;
    try { e.mod.setup(e.ctx); } catch (y) { err(e.sec.id, 'setup', y); }
  }
}
function clearGroup(g) { while (g.children.length) g.remove(g.children[0]); }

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
      clearGroup(e.ctx.group);
      e.mod = makeFallback(e.sec); e.fallback = true;
      try { e.mod.setup(e.ctx); e.mod.update(e.ctx, p); } catch (y) { err(e.sec.id, 'update', y); }
    }
  }
}
function draw() {
  renderer.info.reset();
  if (bloomPass.enabled || bokeh.enabled) composer.render();
  else { renderer.render(scene, camera); sceneInfo = snap(); }
  labels.render(scene, camera);
}
function render(gp, force = false, hint = null) {
  if (!secs.length) { draw(); return; }
  const { i, p } = hint || locate(gp);
  if (i !== cur) { leave(cur); enter(i); cur = i; }
  else if (force) enter(i);
  frame(i, p, gp);
  draw();
  $('progress').style.width = `${(clamp(gp) * 100).toFixed(3)}%`;
  window.__state = { section: secs[i].sec.id, p, globalP: gp };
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
  addEventListener('scroll', onScroll, { passive: true });
  addEventListener('resize', onResize);
  const hash = location.hash.slice(1);
  const j = secs.findIndex((e) => e.sec.id === hash);
  if (j >= 0) scrollTo(0, (secs[j].start / total) * maxScroll());
  shown = target = scrollGP();
  render(shown, true);
  document.body.classList.add('ready');
  window.__ready = true;
}
boot().catch((e) => { err('__site', 'boot', e); window.__ready = true; document.body.classList.add('ready'); });
