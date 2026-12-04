// Scene kit shared by every section (docs/SITE_CONTRACT.md §5.1).
//
// makeStage(...) is called once by site.js and holds the shared scene state (lights, environment,
// fog, ground, background, post passes). makeKit(ctx) is called once per section; it returns the
// helpers a section uses. Every helper only depends on its arguments and the scroll progress p:
// the same p always renders the same frame. No randomness, clocks or network in here.
//
// Mood specs come from theme.moods[name] = {light, env, fog, ground, sky}. Accepted forms:
//   light : preset name ("studio" | "soft" | "dramatic" | "low-sun" | "night" | "flat" | "top")
//           or {preset?, key?, fill?, rim?, ambient?, hemi?, shadows?, exposure?}
//           where key/fill/rim = {color, intensity, dir: [x, y, z]}, ambient = {color, intensity},
//           hemi = {sky, ground, intensity}. Colors may be CSS colors or palette tokens
//           ("bg", "ink", "dim", "accent", "accent2").
//   env   : "room" | "gradient" | "none" or {kind, intensity, top, horizon, bottom}
//   fog   : null | number (exp2 density) | {color?, near, far} | {color?, density}
//   ground: "none" | "plane" | "shadow" | "disc" | "grid" | "terrain"
//           or {kind, color?, size?, roughness?, metalness?, opacity?, line?, step?, ...terrain opts}
//   sky   : color | palette token | {top, horizon?, bottom} | "env" | "transparent"

const PRESETS = {
  studio: { key: { color: '#fff4e8', intensity: 2.6, dir: [0.6, 0.9, 0.55] },
            fill: { color: '#dfe8ff', intensity: 0.6, dir: [-0.8, 0.4, 0.35] },
            rim: { color: '#ffffff', intensity: 1.6, dir: [-0.3, 0.6, -0.9] },
            hemi: { sky: '#ffffff', ground: '#404040', intensity: 0.35 } },
  soft: { key: { color: '#ffffff', intensity: 1.4, dir: [0.4, 1.0, 0.6] },
          fill: { color: '#ffffff', intensity: 0.9, dir: [-0.7, 0.6, 0.4] },
          hemi: { sky: '#ffffff', ground: '#8a8a8a', intensity: 0.8 } },
  dramatic: { key: { color: '#ffffff', intensity: 3.2, dir: [1.0, 0.5, 0.2] },
              fill: { color: '#ffffff', intensity: 0.15, dir: [-1, 0.3, 0.4] },
              rim: { color: 'accent', intensity: 2.5, dir: [-0.4, 0.5, -1.0] },
              hemi: { sky: '#ffffff', ground: '#000000', intensity: 0.08 } },
  'low-sun': { key: { color: '#ffb070', intensity: 3.0, dir: [0.9, 0.25, 0.3] },
               rim: { color: '#ffd9a8', intensity: 1.0, dir: [-0.6, 0.3, -0.8] },
               hemi: { sky: '#9ab8ff', ground: '#5a4030', intensity: 0.5 } },
  night: { key: { color: '#9bb4ff', intensity: 0.5, dir: [0.4, 0.9, 0.3] },
           rim: { color: 'accent', intensity: 1.2, dir: [-0.5, 0.4, -0.9] },
           hemi: { sky: '#3050a0', ground: '#000000', intensity: 0.15 } },
  flat: { key: { color: '#ffffff', intensity: 0.8, dir: [0.3, 1, 0.4] },
          hemi: { sky: '#ffffff', ground: '#b0b0b0', intensity: 1.2 }, shadows: false },
  top: { key: { color: '#ffffff', intensity: 2.5, dir: [0.05, 1, 0.1] },
         hemi: { sky: '#ffffff', ground: '#202020', intensity: 0.3 } },
};
const GROUND_MIN_ROUGHNESS = 0.55;
const DEFAULT_MOOD = { light: 'studio', env: 'room', fog: null, ground: 'disc', sky: 'bg' };

const EASES = {
  linear: (t) => t,
  easeInQuad: (t) => t * t,
  easeOutQuad: (t) => 1 - (1 - t) * (1 - t),
  easeInOutQuad: (t) => (t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2),
  easeInCubic: (t) => t * t * t,
  easeOutCubic: (t) => 1 - Math.pow(1 - t, 3),
  easeInOutCubic: (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2),
  easeOutQuart: (t) => 1 - Math.pow(1 - t, 4),
  easeInOutQuart: (t) => (t < 0.5 ? 8 * t * t * t * t : 1 - Math.pow(-2 * t + 2, 4) / 2),
  easeInOutSine: (t) => -(Math.cos(Math.PI * t) - 1) / 2,
  easeOutExpo: (t) => (t >= 1 ? 1 : 1 - Math.pow(2, -10 * t)),
  smoothstep: (t) => t * t * (3 - 2 * t),
};

export const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
export const lerp = (a, b, t) => a + (b - a) * t;

export function ease(name, t) {
  const f = EASES[name] || EASES.easeInOutCubic;
  return f(clamp(t));
}

// Deterministic PRNG (mulberry32). rand(seed) -> function returning [0, 1).
export function rand(seed = 1) {
  let a = (typeof seed === 'string' ? hashStr(seed) : Math.floor(seed)) >>> 0;
  const r = () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  r.range = (lo, hi) => lo + (hi - lo) * r();
  r.pick = (arr) => arr[Math.floor(r() * arr.length) % arr.length];
  return r;
}

function hashStr(s) {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619);
  return h >>> 0;
}

// 2D value noise + fBm, seeded; used by terrain.
function noise2(seed) {
  const h = (x, y) => {
    let n = (Math.imul(x, 374761393) + Math.imul(y, 668265263) + Math.imul(seed, 2147483647)) | 0;
    n = Math.imul(n ^ (n >>> 13), 1274126177);
    return ((n ^ (n >>> 16)) >>> 0) / 4294967296;
  };
  const sm = (t) => t * t * (3 - 2 * t);
  const v = (x, y) => {
    const xi = Math.floor(x), yi = Math.floor(y), xf = sm(x - xi), yf = sm(y - yi);
    return lerp(lerp(h(xi, yi), h(xi + 1, yi), xf), lerp(h(xi, yi + 1), h(xi + 1, yi + 1), xf), yf);
  };
  return (x, y, oct = 5) => {
    let s = 0, amp = 0.5, f = 1, norm = 0;
    for (let i = 0; i < oct; i++) { s += amp * v(x * f, y * f); norm += amp; amp *= 0.5; f *= 2.03; }
    return s / norm;
  };
}

function isObj(x) { return x && typeof x === 'object' && !Array.isArray(x); }
function keyOf(x) { return JSON.stringify(x === undefined ? null : x); }

// ---------------------------------------------------------------------------------------------
// Stage: shared scene state, created once by site.js.
export function makeStage({ THREE, scene, camera, renderer, theme, plan, post }) {
  const pal = Object.assign({ bg: '#101010', ink: '#f2f2f2', dim: '#909090', accent: '#e0603f',
                              accent2: '#7fb0c8' }, (theme && theme.palette) || {});
  const S = Math.max(1, Number((plan && plan.scene && plan.scene.scale_m) || 20));
  let _pmrem = null;
  const pmrem = () => (_pmrem = _pmrem || new THREE.PMREMGenerator(renderer));
  const root = new THREE.Group();
  root.name = '__stage';
  scene.add(root);
  const color = (c, fallback = '#ffffff') => {
    const v = c == null ? fallback : (pal[c] || c);
    try { return new THREE.Color(v); } catch (e) { return new THREE.Color(fallback); }
  };
  return { THREE, scene, camera, renderer, theme: theme || {}, plan: plan || {}, pal, S, pmrem, root,
           color, post: post || {}, cache: {}, current: {}, envCache: {}, globalP: 0, procedural: {} };
}

// ---------------------------------------------------------------------------------------------
export function makeKit(ctx) {
  const { THREE } = ctx;
  const st = ctx.stage;
  const scene = ctx.scene;
  const camera = ctx.camera;
  const theme = ctx.theme || {};
  const S = st.S;
  const group = ctx.group || scene;   // section-local objects
  const _v = new THREE.Vector3();

  function moodSpec(m) {
    const moods = theme.moods || {};
    if (isObj(m)) return Object.assign({}, DEFAULT_MOOD, m);
    if (typeof m === 'string' && moods[m]) return Object.assign({}, DEFAULT_MOOD, moods[m]);
    const d = theme.mood_default && moods[theme.mood_default];
    return Object.assign({}, DEFAULT_MOOD, d || {});
  }
  // A helper takes a mood name, a full mood spec, or directly its own field's spec.
  function field(m, name, ownKeys) {
    if (isObj(m) && !(name in m) && ownKeys.some((k) => k in m)) return m;
    return moodSpec(m)[name];
  }

  // ----- camera
  function camPath(keys, p, easeName = 'easeInOutCubic') {
    if (!keys || !keys.length) return null;
    const ks = [...keys].sort((a, b) => (a.p ?? 0) - (b.p ?? 0));
    let i = 0;
    while (i < ks.length - 2 && p > (ks[i + 1].p ?? 1)) i++;
    const a = ks[i], b = ks[Math.min(i + 1, ks.length - 1)];
    const pa = a.p ?? 0, pb = b.p ?? 1;
    const t = ks.length === 1 || pb <= pa ? (p >= pb ? 1 : 0) : ease(easeName, (p - pa) / (pb - pa));
    const vec = (k, f) => new THREE.Vector3(...(k[f] || [0, 0, 0]));
    let pos;
    if (ks.length >= 3) {
      const p0 = vec(ks[Math.max(i - 1, 0)], 'pos'), p1 = vec(a, 'pos'), p2 = vec(b, 'pos');
      const p3 = vec(ks[Math.min(i + 2, ks.length - 1)], 'pos');
      pos = new THREE.Vector3(catmull(p0.x, p1.x, p2.x, p3.x, t), catmull(p0.y, p1.y, p2.y, p3.y, t),
                              catmull(p0.z, p1.z, p2.z, p3.z, t));
    } else {
      pos = vec(a, 'pos').lerp(vec(b, 'pos'), t);
    }
    const target = vec(a, 'target').lerp(vec(b, 'target'), t);
    const fov = lerp(a.fov ?? camera.fov, b.fov ?? a.fov ?? camera.fov, t);
    camera.position.copy(pos);
    if (Math.abs(camera.fov - fov) > 1e-6) { camera.fov = fov; camera.updateProjectionMatrix(); }
    lookAt(target);
    return { pos, target, fov };
  }
  function catmull(p0, p1, p2, p3, t) {
    const t2 = t * t, t3 = t2 * t;
    return 0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2 + (-p0 + 3 * p1 - 3 * p2 + p3) * t3);
  }
  function lookAt(target) {
    const t = Array.isArray(target) ? new THREE.Vector3(...target) : target;
    camera.lookAt(t);
    camera.userData.target = t.clone();
    camera.updateMatrixWorld();
    return t;
  }
  function reveal(p, at = 0, dur = 0.12) {
    return dur <= 0 ? (p >= at ? 1 : 0) : ease('smoothstep', (p - at) / dur);
  }

  // ----- lights
  function lightRig(mood) {
    let spec = field(mood, 'light', ['key', 'fill', 'rim', 'hemi', 'ambient', 'preset']);
    if (typeof spec === 'string' || spec == null) spec = { preset: spec || 'studio' };
    const own = spec.key || spec.fill || spec.rim || spec.hemi || spec.ambient;
    const base = PRESETS[spec.preset] || (own ? {} : PRESETS.studio);
    const L = Object.assign({}, base, spec);
    const k = keyOf(L);
    if (st.current.light === k) return st.cache.rig;
    st.current.light = k;
    if (st.cache.rig) { st.root.remove(st.cache.rig); disposeTree(st.cache.rig); }
    const rig = new THREE.Group();
    rig.name = '__lights';
    const shadows = L.shadows !== false;
    const dirLight = (d, cast) => {
      const l = new THREE.DirectionalLight(st.color(d.color), d.intensity ?? 1);
      const dir = new THREE.Vector3(...(d.dir || [0.5, 1, 0.5])).normalize();
      l.position.copy(dir.multiplyScalar(S * 1.5));
      l.target.position.set(0, 0, 0);
      rig.add(l, l.target);
      if (cast && shadows) {
        l.castShadow = true;
        const m = L.shadow_map || 2048;
        l.shadow.mapSize.set(m, m);
        const r = S * 0.75;
        Object.assign(l.shadow.camera, { left: -r, right: r, top: r, bottom: -r, near: 0.1, far: S * 4 });
        l.shadow.bias = -0.0004;
        l.shadow.normalBias = 0.02;
        l.shadow.radius = 3;
      }
      return l;
    };
    if (L.key) dirLight(L.key, true);
    if (L.fill) dirLight(L.fill, false);
    if (L.rim) dirLight(L.rim, false);
    if (L.hemi) rig.add(new THREE.HemisphereLight(st.color(L.hemi.sky), st.color(L.hemi.ground, '#000000'),
                                                  L.hemi.intensity ?? 0.5));
    if (L.ambient) rig.add(new THREE.AmbientLight(st.color(L.ambient.color), L.ambient.intensity ?? 0.2));
    st.renderer.toneMappingExposure = L.exposure ?? 1;
    st.root.add(rig);
    st.cache.rig = rig;
    return rig;
  }

  // ----- environment map (image-based lighting) and background
  function gradientScene(top, horizon, bottom) {
    const s = new THREE.Scene();
    const mat = new THREE.ShaderMaterial({
      side: THREE.BackSide, depthWrite: false,
      uniforms: { top: { value: st.color(top, '#8fb4ff') }, hor: { value: st.color(horizon || top, '#ffffff') },
                  bot: { value: st.color(bottom, '#202020') } },
      vertexShader: 'varying vec3 vP; void main(){ vP = normalize(position); gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }',
      fragmentShader: 'uniform vec3 top; uniform vec3 hor; uniform vec3 bot; varying vec3 vP; void main(){ float y = vP.y; vec3 c = y > 0.0 ? mix(hor, top, pow(y, 0.6)) : mix(hor, bot, pow(-y, 0.5)); gl_FragColor = vec4(c, 1.0); }',
    });
    s.add(new THREE.Mesh(new THREE.SphereGeometry(10, 32, 16), mat));
    return s;
  }
  function envMap(mood) {
    let spec = field(mood, 'env', ['kind', 'intensity']);
    if (typeof spec === 'string' || spec == null) spec = { kind: spec || 'none' };
    const k = keyOf(spec);
    if (st.current.env === k) return scene.environment;
    st.current.env = k;
    let tex = null;
    if (spec.kind && spec.kind !== 'none') {
      if (!st.envCache[k]) {
        let src;
        if (spec.kind === 'gradient' || spec.kind === 'sky') {
          src = gradientScene(spec.top || 'accent2', spec.horizon || '#ffffff', spec.bottom || 'bg');
        } else {
          src = new st.RoomEnvironment();
        }
        st.envCache[k] = st.pmrem().fromScene(src, spec.blur ?? 0.04).texture;
        disposeTree(src);
      }
      tex = st.envCache[k];
    }
    scene.environment = tex;
    scene.environmentIntensity = spec.intensity ?? (spec.kind === 'room' ? 0.6 : 1);
    return tex;
  }
  function sky(mood) {
    const spec = field(mood, 'sky', ['top', 'bottom']);
    const k = keyOf(spec);
    if (st.current.sky === k) return;
    st.current.sky = k;
    if (st.cache.skyTex) { st.cache.skyTex.dispose(); st.cache.skyTex = null; }
    scene.backgroundBlurriness = 0;
    if (spec === 'transparent') { scene.background = null; return; }
    if (spec === 'env') { scene.background = scene.environment; scene.backgroundBlurriness = 0.5; return; }
    if (isObj(spec)) {
      const cv = document.createElement('canvas');
      cv.width = 4; cv.height = 512;
      const g = cv.getContext('2d');
      const gr = g.createLinearGradient(0, 0, 0, 512);
      gr.addColorStop(0, '#' + st.color(spec.top, '#000000').getHexString());
      if (spec.horizon) gr.addColorStop(0.62, '#' + st.color(spec.horizon).getHexString());
      gr.addColorStop(1, '#' + st.color(spec.bottom || spec.top, '#000000').getHexString());
      g.fillStyle = gr; g.fillRect(0, 0, 4, 512);
      const t = new THREE.CanvasTexture(cv);
      t.colorSpace = THREE.SRGBColorSpace;
      st.cache.skyTex = t;
      scene.background = t;
      return;
    }
    scene.background = st.color(spec == null ? 'bg' : spec, st.pal.bg);
  }

  // ----- fog
  function fog(mood) {
    const spec = typeof mood === 'number' ? mood : field(mood, 'fog', ['near', 'far', 'density']);
    const k = keyOf(spec);
    if (st.current.fog === k) return scene.fog;
    st.current.fog = k;
    if (spec == null || spec === false || spec === 'none') { scene.fog = null; return null; }
    const bgc = scene.background && scene.background.isColor ? '#' + scene.background.getHexString() : st.pal.bg;
    if (typeof spec === 'number') scene.fog = new THREE.FogExp2(st.color(bgc), spec);
    else if (spec.density != null) scene.fog = new THREE.FogExp2(st.color(spec.color, bgc), spec.density);
    else scene.fog = new THREE.Fog(st.color(spec.color, bgc), spec.near ?? S * 0.8, spec.far ?? S * 4);
    return scene.fog;
  }

  // ----- ground
  function radialAlpha(inner = 0.25) {
    const cv = document.createElement('canvas');
    cv.width = cv.height = 256;
    const g = cv.getContext('2d');
    const gr = g.createRadialGradient(128, 128, 128 * inner, 128, 128, 128);
    gr.addColorStop(0, '#ffffff'); gr.addColorStop(1, '#000000');
    g.fillStyle = gr; g.fillRect(0, 0, 256, 256);
    return new THREE.CanvasTexture(cv);
  }
  function ground(kind) {
    let spec = field(kind, 'ground', ['kind']);
    if (typeof spec === 'string' || spec == null) spec = { kind: spec || 'none' };
    const k = keyOf(spec);
    if (st.current.ground === k) return st.cache.ground;
    st.current.ground = k;
    if (st.cache.ground) { st.root.remove(st.cache.ground); disposeTree(st.cache.ground); st.cache.ground = null; }
    const size = spec.size ?? S * 6;
    const g = new THREE.Group();
    g.name = '__ground';
    const plane = (mat) => {
      const m = new THREE.Mesh(new THREE.PlaneGeometry(size, size), mat);
      m.rotation.x = -Math.PI / 2;
      m.receiveShadow = true;
      g.add(m);
      return m;
    };
    const std = () => new THREE.MeshStandardMaterial({ color: st.color(spec.color, '#' + st.color('bg').clone().offsetHSL(0, 0, 0.04).getHexString()),
                                                       // a glossy infinite floor mirrors the key / rim lights
                                                       // into one huge highlight that bloom blows up: keep it satin
                                                       roughness: Math.max(GROUND_MIN_ROUGHNESS, spec.roughness ?? 0.85),
                                                       metalness: Math.min(0.3, spec.metalness ?? 0) });
    if (spec.kind === 'plane') plane(std());
    else if (spec.kind === 'shadow') plane(new THREE.ShadowMaterial({ opacity: spec.opacity ?? 0.35 }));
    else if (spec.kind === 'disc' || spec.kind === 'grid') {
      const m = std();
      m.alphaMap = radialAlpha(spec.inner ?? 0.2);
      m.transparent = true;
      m.depthWrite = false;
      plane(m);
      if (spec.kind === 'grid') g.add(makeGrid({ size: size * 0.6, step: spec.step ?? S / 20,
                                                color: spec.line || 'dim', opacity: spec.opacity ?? 0.5 }).object);
    } else if (spec.kind === 'terrain') {
      g.add(makeTerrain(Object.assign({ size }, spec)).object);
    }
    st.root.add(g);
    st.cache.ground = g;
    return g;
  }

  // Apply a whole mood (site.js calls this on section enter with section.mood).
  function mood(m) {
    const spec = moodSpec(m);
    lightRig(spec); envMap(spec); sky(spec); fog(spec); ground(spec);
    return spec;
  }

  // ----- post
  function bloom(strength = 0.6, radius, threshold) {
    const pass = st.post.bloom;
    if (!pass) return;
    pass.enabled = strength > 0;
    pass.strength = strength;
    if (radius != null) pass.radius = radius;
    if (threshold != null) pass.threshold = threshold;
  }
  function dof(focusDist, aperture = 0.002, maxblur = 0.008) {
    const pass = st.post.bokeh;
    if (!pass) return;
    pass.enabled = !!focusDist && aperture > 0;
    if (!pass.enabled) return;
    pass.uniforms.focus.value = focusDist;
    pass.uniforms.aperture.value = aperture;
    pass.uniforms.maxblur.value = maxblur;
  }

  // ----- assets and parts
  function assetOf(id) {
    const a = ctx.assets[id];
    if (!a) throw new Error(`unknown asset ${id}`);
    return a;
  }
  function partNode(assetId, part) {
    const a = assetOf(assetId);
    const meta = (a.meta.parts || []).find((x) => x.name === part || x.node === part);
    const name = meta ? (meta.node || meta.name) : part;
    return { node: a.root.getObjectByName(name) || null, meta, a };
  }
  function partWorldPos(assetId, part) {
    const { node, meta, a } = partNode(assetId, part);
    a.root.updateMatrixWorld(true);
    if (node) {
      const box = new THREE.Box3().setFromObject(node);
      if (!box.isEmpty()) return box.getCenter(new THREE.Vector3());
    }
    if (meta && meta.center_m) return a.root.localToWorld(new THREE.Vector3(...meta.center_m));
    throw new Error(`unknown part ${part} of ${assetId}`);
  }
  function bounds(assetId) {
    const a = assetOf(assetId);
    a.root.updateMatrixWorld(true);
    return new THREE.Box3().setFromObject(a.root);
  }
  function meshesOf(node) {
    const out = [];
    if (node) node.traverse((o) => { if (o.isMesh) out.push(o); });
    return out;
  }
  function highlight(assetId, part, alpha = 1) {
    const { node } = partNode(assetId, part);
    const c = st.color('accent');
    for (const m of meshesOf(node)) {
      if (!m.userData.__hl) {
        m.userData.__orig = m.material;
        m.material = Array.isArray(m.material) ? m.material.map((x) => x.clone()) : m.material.clone();
        m.userData.__hl = true;
      }
      for (const mat of Array.isArray(m.material) ? m.material : [m.material]) {
        if (mat.emissive) { mat.emissive.copy(c); mat.emissiveIntensity = 0.9 * clamp(alpha); }
        else if (mat.color) mat.color.copy(m.userData.__orig.color || mat.color).lerp(c, 0.6 * clamp(alpha));
      }
    }
  }
  function explode(assetId, parts, t, distance) {
    const a = assetOf(assetId);
    const list = parts && parts.length ? parts : (a.meta.parts || []).map((x) => x.name);
    const nodes = list.map((part) => partNode(assetId, part).node).filter(Boolean);
    for (const node of nodes) {   // back to rest first, so the result never depends on the last frame
      const rest = node.userData.__rest;
      if (rest) node.position.copy(rest.pos);
    }
    a.root.updateMatrixWorld(true);
    const box = new THREE.Box3().setFromObject(a.root);
    const center = box.getCenter(new THREE.Vector3());
    const size = box.getSize(new THREE.Vector3()).length();
    const d = (distance ?? size * 0.35) * clamp(t);
    const centers = nodes.map((n) => new THREE.Box3().setFromObject(n).getCenter(new THREE.Vector3()));
    nodes.forEach((node, idx) => {
      const pc = centers[idx];
      const dir = pc.sub(center);
      if (dir.y < 0) dir.y = 0;   // never push parts through the floor
      if (dir.lengthSq() < 1e-8) dir.set(0, 1, 0);
      dir.normalize().multiplyScalar(d);
      // world offset -> parent space
      const parent = node.parent;
      const o = parent.worldToLocal(node.getWorldPosition(new THREE.Vector3()).add(dir));
      node.position.copy(o);
      node.updateMatrixWorld(true);
    });
    a.root.updateMatrixWorld(true);
  }

  // ----- hotspots (CSS2D labels)
  function hotspot(part, label, text = '') {
    const el = document.createElement('div');
    el.className = 'hs ' + ((theme.hotspot_style && `hs-${theme.hotspot_style}`) || '');
    el.innerHTML = '<i class="hs-dot"></i><div class="hs-card"><b></b><span></span></div>';
    el.querySelector('b').textContent = label || '';
    el.querySelector('span').textContent = text || '';
    const obj = new st.CSS2DObject(el);
    obj.name = '__hotspot';
    group.add(obj);
    const place = () => {
      let pos;
      if (Array.isArray(part)) pos = new THREE.Vector3(...part);
      else if (part && part.isVector3) pos = part.clone();
      else if (isObj(part)) pos = partWorldPos(part.asset, part.part);
      else {
        const ids = [...(ctx.section.assets || []), ...Object.keys(ctx.assets)];
        const id = ids.find((x) => ctx.assets[x] && (ctx.assets[x].meta.parts || []).some((q) => q.name === part || q.node === part));
        if (!id) throw new Error(`hotspot: no asset has part ${part}`);
        pos = partWorldPos(id, part);
      }
      group.updateMatrixWorld(true);
      obj.position.copy(group.worldToLocal(pos));
    };
    place();
    const h = {
      object: obj, el,
      show(alpha = 1) {
        place();
        const a = clamp(alpha);
        obj.visible = a > 0.01;
        el.style.opacity = String(a);
        el.style.setProperty('--hs-t', String(a));
        return h;
      },
      set(p) { part = p; place(); return h; },
    };
    h.show(0);
    return h;
  }

  // ----- DOM text
  function elOf(el) { return typeof el === 'string' ? (ctx.dom[el] || null) : el; }
  function textIn(el, p, at = 0, dur = 0.12) {
    const e = elOf(el);
    if (!e) return 0;
    const a = reveal(p, at, dur);
    e.style.opacity = String(a);
    e.style.transform = `translateY(${((1 - a) * 18).toFixed(2)}px)`;
    return a;
  }
  function specTable(el, rows, p, at = 0.1, span = 0.5) {
    const e = elOf(el);
    if (!e) return null;
    rows = rows || [];
    const key = keyOf(rows.map((r) => [r.k, r.v, r.fact || '']));
    let tbl = e.querySelector(':scope > table.specs');
    if (!tbl || tbl.dataset.key !== key) {
      if (tbl) tbl.remove();
      tbl = document.createElement('table');
      tbl.className = 'specs';
      tbl.dataset.key = key;
      for (const r of rows) {
        const tr = document.createElement('tr');
        const th = document.createElement('th'); th.textContent = r.k ?? '';
        const td = document.createElement('td'); td.textContent = r.v ?? '';
        if (r.fact) { const s = document.createElement('sup'); s.textContent = r.fact; s.dataset.fact = r.fact; td.appendChild(s); }
        tr.append(th, td);
        tbl.appendChild(tr);
      }
      e.appendChild(tbl);
    }
    const n = Math.max(1, rows.length);
    [...tbl.rows].forEach((tr, i) => {
      const a = reveal(p, at + (span * i) / n, 0.08);
      tr.style.opacity = String(a);
      tr.style.transform = `translateX(${((1 - a) * 14).toFixed(2)}px)`;
    });
    return tbl;
  }

  // ----- procedural elements
  function add(obj, opts) { ((opts && opts.parent) || group).add(obj); return obj; }

  function makeTerrain(o = {}) {
    const size = o.size ?? S * 6, res = Math.min(o.res ?? 160, 320), hgt = o.height ?? S * 0.25;
    const sc = o.scale ?? 4 / size, flat = o.flat ?? S * 0.6, seed = o.seed ?? 1;
    const nz = noise2(seed);
    const sink = o.sink ?? Math.max(0.03, S * 0.004);
    const geo = new THREE.PlaneGeometry(size, size, res, res);
    geo.rotateX(-Math.PI / 2);
    const pos = geo.attributes.position;
    const cols = new Float32Array(pos.count * 3);
    const c1 = st.color(o.color, '#' + st.color('bg').clone().offsetHSL(0, 0, 0.06).getHexString());
    const c2 = st.color(o.color2 || o.peak, '#' + c1.clone().offsetHSL(0, 0, 0.18).getHexString());
    const tmp = new THREE.Color();
    for (let i = 0; i < pos.count; i++) {
      const x = pos.getX(i), z = pos.getZ(i);
      const r = Math.hypot(x, z);
      const m = ease('smoothstep', (r - flat) / Math.max(flat, 1e-3));
      const n = nz(x * sc + 17.3, z * sc - 4.1);
      const y = (n - 0.35) * hgt * m * (o.ridged ? 2 * Math.abs(n - 0.5) + 0.5 : 1);
      // sunk a little: the flat centre must never be coplanar with the mood's ground plane
      // (z-fighting shows as blocky patches)
      pos.setY(i, Math.max(y, o.floor ?? -hgt) - sink);
      tmp.copy(c1).lerp(c2, clamp(n * m * 1.4));
      cols[i * 3] = tmp.r; cols[i * 3 + 1] = tmp.g; cols[i * 3 + 2] = tmp.b;
    }
    geo.setAttribute('color', new THREE.BufferAttribute(cols, 3));
    geo.computeVertexNormals();
    const mat = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: o.roughness ?? 0.95,
                                                 metalness: 0, flatShading: !!o.faceted, wireframe: !!o.wire,
                                                 polygonOffset: true, polygonOffsetFactor: 2, polygonOffsetUnits: 4 });
    const mesh = new THREE.Mesh(geo, mat);
    mesh.name = 'terrain';
    mesh.receiveShadow = true;
    return { object: mesh, set() {} };
  }
  function terrain(o = {}) { const h = makeTerrain(o); add(h.object, o); return h; }

  function makeGrid(o = {}) {
    const size = o.size ?? S * 4, step = o.step ?? S / 20, half = size / 2;
    const n = Math.floor(size / step);
    const c = st.color(o.color || 'dim');
    const verts = [], colors = [];
    const op = o.opacity ?? 0.6;
    const push = (x, z) => {
      verts.push(x, o.y ?? 0.002, z);
      const f = o.fade === false ? 1 : clamp(1 - Math.hypot(x, z) / half);
      colors.push(c.r, c.g, c.b, op * f * f);
    };
    for (let i = 0; i <= n; i++) {
      const v = -half + i * step;
      for (let j = 0; j < n; j++) {   // split lines into segments so the fade follows distance
        const a = -half + j * step, b = a + step;
        push(v, a); push(v, b); push(a, v); push(b, v);
      }
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.Float32BufferAttribute(verts, 3));
    geo.setAttribute('color', new THREE.Float32BufferAttribute(colors, 4));
    const mat = new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, depthWrite: false });
    const lines = new THREE.LineSegments(geo, mat);
    lines.name = 'grid';
    return { object: lines, set() {} };
  }
  function grid(o = {}) { const h = makeGrid(o); add(h.object, o); return h; }

  let _sprite = null;
  function sprite() {
    if (_sprite) return _sprite;
    const cv = document.createElement('canvas');
    cv.width = cv.height = 64;
    const g = cv.getContext('2d');
    const gr = g.createRadialGradient(32, 32, 0, 32, 32, 32);
    gr.addColorStop(0, 'rgba(255,255,255,1)'); gr.addColorStop(0.4, 'rgba(255,255,255,0.5)');
    gr.addColorStop(1, 'rgba(255,255,255,0)');
    g.fillStyle = gr; g.fillRect(0, 0, 64, 64);
    _sprite = new THREE.CanvasTexture(cv);
    return _sprite;
  }
  function particles(o = {}) {
    const n = Math.min(o.count ?? 1500, 20000);
    const a0 = Array.isArray(o.area) ? o.area : [S * 3, S * 1.2, S * 3];
    const area = [0, 1, 2].map((i) => (Number(a0[i]) > 0 ? Number(a0[i]) : [S * 3, S * 1.2, S * 3][i]));
    const r = rand(o.seed ?? 7);
    const base = new Float32Array(n * 3), vel = new Float32Array(n * 3), pos = new Float32Array(n * 3);
    // drift: [x, y, z] (fractions of S per unit t) or one number (mostly upward)
    const num = (v, d) => (Number.isFinite(Number(v)) ? Number(v) : d);
    const dr0 = Array.isArray(o.drift) ? o.drift : (o.drift != null ? [num(o.drift, 0.06) * 0.3, num(o.drift, 0.06), num(o.drift, 0.06) * 0.15] : [0.02, 0.06, 0.01]);
    const dr = [num(dr0[0], 0.02), num(dr0[1], 0.06), num(dr0[2], 0.01)];
    for (let i = 0; i < n; i++) {
      base[i * 3] = (r() - 0.5) * area[0];
      base[i * 3 + 1] = r() * area[1] + (o.y0 ?? 0);
      base[i * 3 + 2] = (r() - 0.5) * area[2];
      vel[i * 3] = (r() - 0.5) * 2 * dr[0] * S;
      vel[i * 3 + 1] = (0.3 + r()) * dr[1] * S;
      vel[i * 3 + 2] = (r() - 0.5) * 2 * dr[2] * S;
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    const mat = new THREE.PointsMaterial({ size: o.size ?? S * 0.01, map: sprite(), color: st.color(o.color || 'accent'),
                                           transparent: true, opacity: o.opacity ?? 0.8, depthWrite: false,
                                           blending: o.additive === false ? THREE.NormalBlending : THREE.AdditiveBlending,
                                           sizeAttenuation: true });
    const pts = new THREE.Points(geo, mat);
    pts.name = 'particles';
    pts.frustumCulled = false;
    const wrap = (v, lo, span) => lo + ((((v - lo) % span) + span) % span);
    const h = {
      object: pts,
      set(t) {
        for (let i = 0; i < n; i++) {
          pos[i * 3] = wrap(base[i * 3] + vel[i * 3] * t, -area[0] / 2, area[0]);
          pos[i * 3 + 1] = wrap(base[i * 3 + 1] + vel[i * 3 + 1] * t, o.y0 ?? 0, area[1]);
          pos[i * 3 + 2] = wrap(base[i * 3 + 2] + vel[i * 3 + 2] * t, -area[2] / 2, area[2]);
        }
        geo.attributes.position.needsUpdate = true;
        return h;
      },
    };
    h.set(0);
    add(pts, o);
    return h;
  }

  function skyline(o = {}) {
    const n = Math.min(o.count ?? 80, 2000);
    const r0 = o.radius ?? S * 3, r1 = r0 + (o.depth ?? S * 1.5);
    const [hmin, hmax] = o.height || [S * 0.3, S * 1.6];
    const gap = o.gap ?? 0;                       // radians left open in front (+z)
    const r = rand(o.seed ?? 11);
    const geo = new THREE.BoxGeometry(1, 1, 1).translate(0, 0.5, 0);
    const mat = new THREE.MeshStandardMaterial({ color: st.color(o.color, '#' + st.color('bg').clone().offsetHSL(0, 0, 0.05).getHexString()),
                                                 roughness: 0.8, metalness: 0.1 });
    const win = st.color(o.windows === false ? '#000000' : (o.window_color || 'accent2'));
    const lit = o.lit ?? 0.35;
    mat.onBeforeCompile = (sh) => {
      sh.uniforms.skWin = { value: win };
      sh.uniforms.skLit = { value: o.windows === false ? 0 : lit };
      sh.uniforms.skFloor = { value: o.floor_m ?? 3.2 };
      sh.vertexShader = sh.vertexShader.replace('#include <common>', '#include <common>\nvarying vec3 skP;')
        .replace('#include <begin_vertex>', '#include <begin_vertex>\nskP = (modelMatrix * instanceMatrix * vec4(transformed, 1.0)).xyz;');
      sh.fragmentShader = sh.fragmentShader.replace('#include <common>',
        '#include <common>\nvarying vec3 skP; uniform vec3 skWin; uniform float skLit; uniform float skFloor;\nfloat skH(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }')
        .replace('#include <emissivemap_fragment>', `#include <emissivemap_fragment>
          { vec3 nn = normalize(cross(dFdx(skP), dFdy(skP)));
            if (abs(nn.y) < 0.5) {
              float u = (abs(nn.x) > 0.5 ? skP.z : skP.x) / (skFloor * 0.8);
              float v = skP.y / skFloor;
              vec2 cell = floor(vec2(u, v));
              vec2 f = fract(vec2(u, v));
              float on = step(1.0 - skLit, skH(cell + floor(skP.xz * 0.05)));
              float m = step(0.25, f.x) * step(f.x, 0.75) * step(0.3, f.y) * step(f.y, 0.75) * step(1.0, skP.y);
              totalEmissiveRadiance += skWin * on * m * 1.6; } }`);
    };
    const inst = new THREE.InstancedMesh(geo, mat, n);
    const m4 = new THREE.Matrix4(), q = new THREE.Quaternion(), sc = new THREE.Vector3(), p = new THREE.Vector3();
    for (let i = 0; i < n; i++) {
      const a = gap / 2 + r() * (Math.PI * 2 - gap) + Math.PI / 2;   // gap centred on +z
      const rad = lerp(r0, r1, r());
      const hgt = lerp(hmin, hmax, Math.pow(r(), 1.6));
      const w = lerp(S * 0.08, S * 0.25, r());
      p.set(Math.cos(a) * rad, 0, Math.sin(a) * rad);
      q.setFromAxisAngle(new THREE.Vector3(0, 1, 0), -a);
      sc.set(w, hgt, lerp(w * 0.6, w * 1.4, r()));
      inst.setMatrixAt(i, m4.compose(p, q, sc));
    }
    inst.castShadow = !!o.shadows;
    inst.receiveShadow = true;
    inst.name = 'skyline';
    add(inst, o);
    return { object: inst, set() {} };
  }

  const procedural = { terrain, grid, particles, skyline };
  function make(spec) {
    const f = procedural[spec && spec.kind];
    if (!f) throw new Error(`unknown procedural kind ${spec && spec.kind}`);
    return f(spec);
  }

  return {
    camPath, lookAt, ease, reveal, lightRig, envMap, fog, ground, sky, mood, bloom, dof,
    hotspot, partWorldPos, highlight, explode, bounds, textIn, specTable, rand, clamp, lerp,
    terrain, grid, particles, skyline, make, S,
  };
}

export const PROCEDURAL_KINDS = ['terrain', 'grid', 'particles', 'skyline'];
export const EASE_NAMES = Object.keys(EASES);
export const MOOD_PRESETS = Object.keys(PRESETS);

export function disposeTree(o) {
  if (!o || !o.traverse) return;
  o.traverse((x) => {
    if (x.geometry) x.geometry.dispose();
    if (x.material) for (const m of Array.isArray(x.material) ? x.material : [x.material]) {
      if (m.alphaMap) m.alphaMap.dispose();
      m.dispose();
    }
  });
}
