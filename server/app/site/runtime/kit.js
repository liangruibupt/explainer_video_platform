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
  // A colour `dl` lighter in sRGB lightness, as '#rrggbb'. THREE.Color.offsetHSL works in the
  // linear working space, where +0.06 turns a near-black palette bg into a mid grey; default
  // ground / terrain / skyline colours are derived from bg with this instead.
  const _hsl = {};
  function lift(c, dl) {
    const x = (c && c.isColor ? c : st.color(c)).clone();
    x.getHSL(_hsl, THREE.SRGBColorSpace);
    x.setHSL(_hsl.h, _hsl.s, clamp(_hsl.l + dl), THREE.SRGBColorSpace);
    return '#' + x.getHexString();
  }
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
    const std = () => new THREE.MeshStandardMaterial({ color: st.color(spec.color, lift('bg', 0.04)),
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
    const c1 = st.color(o.color, lift('bg', 0.06));
    const c2 = st.color(o.color2 || o.peak, lift(c1, 0.18));
    const tmp = new THREE.Color();
    // analytic height of the heightfield at local (x, z); drive() follows it
    const heightAt = (x, z) => {
      const m = ease('smoothstep', (Math.hypot(x, z) - flat) / Math.max(flat, 1e-3));
      const n = nz(x * sc + 17.3, z * sc - 4.1);
      const y = (n - 0.35) * hgt * m * (o.ridged ? 2 * Math.abs(n - 0.5) + 0.5 : 1);
      // sunk a little: the flat centre must never be coplanar with the mood's ground plane
      // (z-fighting shows as blocky patches)
      return Math.max(y, o.floor ?? -hgt) - sink;
    };
    for (let i = 0; i < pos.count; i++) {
      const x = pos.getX(i), z = pos.getZ(i);
      const m = ease('smoothstep', (Math.hypot(x, z) - flat) / Math.max(flat, 1e-3));
      const n = nz(x * sc + 17.3, z * sc - 4.1);
      pos.setY(i, heightAt(x, z));
      tmp.copy(c1).lerp(c2, clamp(n * m * 1.4));
      cols[i * 3] = tmp.r; cols[i * 3 + 1] = tmp.g; cols[i * 3 + 2] = tmp.b;
    }
    geo.setAttribute('color', new THREE.BufferAttribute(cols, 3));
    geo.computeVertexNormals();
    const mat = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: o.roughness ?? 0.95,
                                                 metalness: 0, flatShading: !!o.faceted, wireframe: !!o.wire,
                                                 polygonOffset: true, polygonOffsetFactor: 2, polygonOffsetUnits: 4 });
    // rim fade (o.fade = [from, to] as fractions of the half size, false = off): the lit surface
    // blends into the fog colour (else the palette bg) before the heightfield ends, so a terrain
    // wider than the mood's fog reach never shows as a lit light band with a hard edge
    const fade = o.fade === false ? null : (Array.isArray(o.fade) ? o.fade : [0.35, 0.95]);
    if (fade) {
      mat.userData.fade = { from: fade[0], to: fade[1] };
      // Everything is baked into the shader (and so into the program key): the fade range and the
      // end colour without fog (the palette bg). With fog the rim ends in fogColor, which three
      // uploads itself. (A custom uniform or the emissive uniform as the end colour rendered
      // wrong colours here, so no extra uniform is used.)
      const f = (x) => Number(x).toFixed(4);
      const bgc = st.color('bg');
      const glsl = `smoothstep(${f(fade[0])}, ${f(fade[1])}, length(tP) / ${f(size / 2)})`;
      const noFog = `vec3(${f(bgc.r)}, ${f(bgc.g)}, ${f(bgc.b)})`;
      mat.onBeforeCompile = (sh) => {
        sh.vertexShader = sh.vertexShader.replace('#include <common>', '#include <common>\nvarying vec2 tP;')
          .replace('#include <begin_vertex>', '#include <begin_vertex>\ntP = position.xz;');
        sh.fragmentShader = sh.fragmentShader.replace('#include <common>', '#include <common>\nvarying vec2 tP;')
          .replace('#include <fog_fragment>', `#ifdef USE_FOG\n vec3 tEnd = fogColor;\n#else\n vec3 tEnd = ${noFog};\n#endif\n`
            + `gl_FragColor.rgb = mix(gl_FragColor.rgb, tEnd, ${glsl});\n#include <fog_fragment>`);
      };
      mat.customProgramCacheKey = () => 'terrain-fade:' + glsl + noFog;
    }
    const mesh = new THREE.Mesh(geo, mat);
    mesh.name = 'terrain';
    mesh.receiveShadow = true;
    // the heightfield is a grid of triangles: interpolate the mesh vertices bilinearly so a
    // vehicle sits on what is drawn, not on the finer analytic surface
    const cell = size / res;
    const vtx = (ix, iz) => pos.getY(clamp(iz, 0, res) * (res + 1) + clamp(ix, 0, res));
    mesh.userData.heightAt = (x, z) => {
      if (Math.abs(x) > size / 2 || Math.abs(z) > size / 2) return null;
      const u = (x + size / 2) / cell, v = (z + size / 2) / cell;
      const ix = Math.min(Math.floor(u), res - 1), iz = Math.min(Math.floor(v), res - 1);
      const fx = u - ix, fz = v - iz;
      return lerp(lerp(vtx(ix, iz), vtx(ix + 1, iz), fx), lerp(vtx(ix, iz + 1), vtx(ix + 1, iz + 1), fx), fz);
    };
    st.terrains = (st.terrains || []).filter((t) => t.parent);
    st.terrains.push(mesh);
    return { object: mesh, heightAt: mesh.userData.heightAt, set() {} };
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
    const mat = new THREE.MeshStandardMaterial({ color: st.color(o.color, lift('bg', 0.05)),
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

  // ----- motion (contract: models move, not only the camera). Every helper sets its objects from
  // the rest pose and its own arguments, so the same inputs always give the same frame.
  //
  // asset.meta.movable = [{name, node: "mv_<name>", kind: spin|yaw|pitch|roll, axis (model space),
  // pivot_m, parent, quality}] -- a movable part is its own node whose origin is the pivot.
  const DEG = Math.PI / 180;
  function isVisible(o) {
    for (let x = o; x; x = x.parent) if (!x.visible) return false;
    return true;
  }
  // Height of the visible ground at world (x, z): the highest visible terrain there, else 0.
  function groundAt(x, z) {
    let best = null;
    for (const m of st.terrains || []) {
      if (!m.parent || !isVisible(m) || !m.userData.heightAt) continue;
      m.updateMatrixWorld(true);
      const l = m.worldToLocal(new THREE.Vector3(x, 0, z));
      const h = m.userData.heightAt(l.x, l.z);
      if (h == null) continue;
      const w = m.localToWorld(new THREE.Vector3(l.x, h, l.z)).y;
      if (best == null || w > best) best = w;
    }
    return best == null ? 0 : best;
  }
  function movableOf(assetId) {
    const a = assetOf(assetId);
    return Array.isArray(a.meta.movable) ? a.meta.movable.filter((m) => m && m.quality !== 'rough') : [];
  }
  function restLocal(o) {
    const r = o.userData.__rest;
    return new THREE.Matrix4().compose(r ? r.pos : o.position, r ? r.quat : o.quaternion, r ? r.scale : o.scale);
  }
  // node's rest matrix relative to the asset root (model space)
  function restInModel(node, root) {
    const m = new THREE.Matrix4();
    for (let x = node; x && x !== root; x = x.parent) m.premultiply(restLocal(x));
    return m;
  }
  function mvInfo(assetId, spec) {
    const a = assetOf(assetId);
    a.__mv = a.__mv || {};
    if (a.__mv[spec.name] !== undefined) return a.__mv[spec.name];
    const node = a.root.getObjectByName(spec.node || `mv_${spec.name}`) || null;
    if (!node) { a.__mv[spec.name] = null; return null; }
    if (!node.userData.__rest) {
      node.userData.__rest = { pos: node.position.clone(), quat: node.quaternion.clone(), scale: node.scale.clone(), vis: node.visible };
    }
    const M = restInModel(node, a.root);
    const P = restInModel(node.parent, a.root);
    const q = new THREE.Quaternion();
    M.decompose(new THREE.Vector3(), q, new THREE.Vector3());
    const axisM = new THREE.Vector3(...(spec.axis || (spec.kind === 'yaw' || spec.kind === 'spin' ? [0, 1, 0] : [1, 0, 0])));
    if (axisM.lengthSq() < 1e-9) axisM.set(0, 1, 0);
    axisM.normalize();
    const axisL = axisM.clone().applyQuaternion(q.clone().invert()).normalize();
    const pivot = spec.pivot_m ? new THREE.Vector3(...spec.pivot_m) : new THREE.Vector3().setFromMatrixPosition(M);
    // size of the part in its own frame (spin radius, barrel length)
    const box = new THREE.Box3();
    node.updateMatrixWorld(true);
    const inv = node.matrixWorld.clone().invert();
    node.traverse((o) => {
      if (!o.isMesh || !o.geometry) return;
      if (!o.geometry.boundingBox) o.geometry.computeBoundingBox();
      box.union(o.geometry.boundingBox.clone().applyMatrix4(new THREE.Matrix4().multiplyMatrices(inv, o.matrixWorld)));
    });
    const info = { spec, node, M, P, Pinv: P.clone().invert(), axisM, axisL, pivot, box, angle: 0 };
    a.__mv[spec.name] = info;
    return info;
  }
  function ancestorIsNode(info, parentInfo) {
    for (let x = info.node.parent; x; x = x.parent) if (x === parentInfo.node) return true;
    return false;
  }
  // model-space rotation of every movable ancestor that is not already a scene-graph ancestor
  function ancestorMatrix(assetId, info, depth = 0) {
    const m = new THREE.Matrix4();
    const par = info.spec.parent;
    if (!par || depth > 6) return m;
    const ps = movableOf(assetId).find((x) => x.name === par);
    const pi = ps && mvInfo(assetId, ps);
    if (!pi || ancestorIsNode(info, pi)) return m;
    const rot = new THREE.Matrix4().makeTranslation(pi.pivot.x, pi.pivot.y, pi.pivot.z)
      .multiply(new THREE.Matrix4().makeRotationAxis(pi.axisM, pi.angle))
      .multiply(new THREE.Matrix4().makeTranslation(-pi.pivot.x, -pi.pivot.y, -pi.pivot.z));
    return ancestorMatrix(assetId, pi, depth + 1).multiply(rot);
  }
  function applyMv(assetId, info) {
    const local = info.Pinv.clone().multiply(ancestorMatrix(assetId, info)).multiply(info.M)
      .multiply(new THREE.Matrix4().makeRotationAxis(info.axisL, info.angle));
    local.decompose(info.node.position, info.node.quaternion, info.node.scale);
    info.node.updateMatrixWorld(true);
  }
  function setMv(assetId, name, angle) {
    const spec = movableOf(assetId).find((x) => x.name === name || x.node === name);
    const info = spec && mvInfo(assetId, spec);
    if (!info) return false;
    info.angle = angle;
    applyMv(assetId, info);
    // children that are not scene-graph descendants follow by hand
    for (const s of movableOf(assetId)) {
      if (s.parent !== spec.name) continue;
      const ci = mvInfo(assetId, s);
      if (ci && !ancestorIsNode(ci, info)) applyMv(assetId, ci);
    }
    return true;
  }
  // Rotate movable part `name` by `turns` full turns about its axis. Returns false when the model
  // has no such movable part (fused geometry): use rotorDisc for rotors then.
  function spinPart(assetId, name, turns) {
    return setMv(assetId, name, (Number(turns) || 0) * Math.PI * 2);
  }
  // Point the movable yaw part (turret, head) and pitch part (gun, arm) in degrees, from rest.
  // Missing angles mean 0. No-op (returns false) when the model has no such parts.
  function aim(assetId, { yaw = 0, pitch = 0 } = {}) {
    const mv = movableOf(assetId);
    const y = mv.find((x) => x.kind === 'yaw');
    const pt = mv.find((x) => x.kind === 'pitch' && (!y || x.parent === y.name)) || mv.find((x) => x.kind === 'pitch');
    let ok = false;
    if (y) ok = setMv(assetId, y.name, (Number(yaw) || 0) * DEG) || ok;
    if (pt) ok = setMv(assetId, pt.name, (Number(pitch) || 0) * DEG) || ok;
    return ok;
  }

  // path = [{p, pos: [x, y, z], yaw? (deg)}]; position along a Catmull-Rom through the keys,
  // linear in p between keys; yaw from the keys, else from the direction of travel (+Z forward).
  function pathEval(path, p) {
    const ks = [...(path || [])].filter((k) => k && Array.isArray(k.pos)).sort((a, b) => (a.p ?? 0) - (b.p ?? 0));
    if (!ks.length) return null;
    const pp = clamp(p, ks[0].p ?? 0, ks[ks.length - 1].p ?? 1);
    let i = 0;
    while (i < ks.length - 2 && pp > (ks[i + 1].p ?? 1)) i++;
    const a = ks[i], b = ks[Math.min(i + 1, ks.length - 1)];
    const pa = a.p ?? 0, pb = b.p ?? 1;
    const t = ks.length === 1 || pb <= pa ? 0 : clamp((pp - pa) / (pb - pa));
    const P = (k) => k.pos;
    const p0 = P(ks[Math.max(i - 1, 0)]), p1 = P(a), p2 = P(b), p3 = P(ks[Math.min(i + 2, ks.length - 1)]);
    const pos = new THREE.Vector3(...[0, 1, 2].map((j) => (ks.length >= 3
      ? catmull(p0[j] ?? 0, p1[j] ?? 0, p2[j] ?? 0, p3[j] ?? 0, t) : lerp(p1[j] ?? 0, p2[j] ?? 0, t))));
    let yaw = null;
    if (a.yaw != null && (b.yaw != null || a === b)) {
      const ya = Number(a.yaw), yb = Number(b.yaw ?? a.yaw);
      const d = ((((yb - ya) % 360) + 540) % 360) - 180;   // shortest turn
      yaw = ya + d * t;
    }
    return { pos, yaw };
  }
  function pathSample(path, p) {
    const e = pathEval(path, p);
    if (!e) return null;
    const h = 0.004;
    const a = pathEval(path, p - h).pos, b = pathEval(path, p + h).pos;
    const dir = b.clone().sub(a);
    const flat = Math.hypot(dir.x, dir.z);
    if (e.yaw == null) {
      e.yaw = flat > 1e-6 ? Math.atan2(dir.x, dir.z) / DEG : 0;
      if (flat <= 1e-6) {   // standing still: keep the heading of the nearest moving stretch
        for (let k = 1; k <= 20 && flat <= 1e-6; k++) {
          for (const q of [p - k * 0.02, p + k * 0.02]) {
            const u = pathEval(path, q - h).pos, v = pathEval(path, q + h).pos;
            if (Math.hypot(v.x - u.x, v.z - u.z) > 1e-6) { e.yaw = Math.atan2(v.x - u.x, v.z - u.z) / DEG; k = 99; break; }
          }
        }
      }
    }
    e.climb = Math.atan2(dir.y, Math.max(flat, 1e-6));
    return e;
  }
  const _odo = {};
  // distance travelled along the path from its start to p (sampled, cached per path)
  function odometer(path, p) {
    const k = keyOf(path);
    let tab = _odo[k];
    if (!tab) {
      tab = [0];
      let prev = pathEval(path, 0).pos;
      for (let i = 1; i <= 128; i++) {
        const cur = pathEval(path, i / 128).pos;
        tab.push(tab[i - 1] + cur.distanceTo(prev));
        prev = cur;
      }
      _odo[k] = tab;
    }
    const u = clamp(p) * 128, i = Math.min(Math.floor(u), 127);
    return lerp(tab[i], tab[i + 1], u - i);
  }
  function modelSize(a) {
    const bb = a.meta.bbox_m;
    if (bb) return new THREE.Vector3(bb[1][0] - bb[0][0], bb[1][1] - bb[0][1], bb[1][2] - bb[0][2]).multiplyScalar(a.root.scale.x);
    return new THREE.Box3().setFromObject(a.root).getSize(new THREE.Vector3());
  }
  function spinRadius(info) {
    const s = info.box.getSize(new THREE.Vector3());
    const ax = info.axisL;
    // the two extents across the axis; the larger one is the wheel diameter
    const dims = [s.x, s.y, s.z].map((v, i) => ({ v, w: Math.abs([ax.x, ax.y, ax.z][i]) })).sort((x, y) => x.w - y.w);
    return Math.max(1e-3, Math.max(dims[0].v, dims[1].v) / 2);
  }
  // Drive an asset along a ground path. terrain: follow the visible ground and tilt to it;
  // bob: body bounce in model heights; dust: kick up dust behind it while moving.
  // Movable spin parts (wheels, tracks' sprockets) roll with the distance travelled.
  function drive(assetId, path, p, { terrain = true, bob = 0.02, dust: kick = true } = {}) {
    const a = assetOf(assetId);
    const e = pathSample(path, p);
    if (!e) return null;
    const size = modelSize(a);
    const yawR = e.yaw * DEG;
    let y = e.pos.y, pitch = 0, roll = 0;
    if (terrain) {
      const fx = Math.sin(yawR), fz = Math.cos(yawR);
      const L = Math.max(size.z, 0.1) * 0.45, W = Math.max(size.x, 0.1) * 0.45;
      const hF = groundAt(e.pos.x + fx * L, e.pos.z + fz * L), hB = groundAt(e.pos.x - fx * L, e.pos.z - fz * L);
      const hR = groundAt(e.pos.x - fz * W, e.pos.z + fx * W), hL = groundAt(e.pos.x + fz * W, e.pos.z - fx * W);
      const hC = groundAt(e.pos.x, e.pos.z);
      y = Math.max(hC, (hF + hB + hL + hR) / 4) + e.pos.y;
      pitch = -Math.atan2(hF - hB, 2 * L);
      roll = Math.atan2(hL - hR, 2 * W);
    }
    const dist = odometer(path, p);
    const len = Math.max(size.z, size.x, 0.5);
    if (bob) y += Math.sin((dist / len) * Math.PI * 4) * bob * size.y * Math.min(1, dist / (len * 0.25));
    a.root.position.set(e.pos.x, y, e.pos.z);
    a.root.rotation.set(pitch, yawR, roll, 'YXZ');
    a.root.updateMatrixWorld(true);
    let turned = 0;
    for (const s of movableOf(assetId)) {
      if (s.kind !== 'spin') continue;
      const info = mvInfo(assetId, s);
      if (!info || Math.abs(info.axisM.y) > 0.5) continue;   // rotors / radar dishes are not wheels
      const r = spinRadius(info) * a.root.scale.x;
      // wheel axes point sideways; roll forward (sign so +Z travel turns the tread forward)
      const sgn = info.axisM.x >= 0 ? 1 : -1;
      setMv(assetId, s.name, sgn * dist / r);
      turned++;
    }
    const speed = Math.abs(odometer(path, Math.min(1, p + 0.01)) - odometer(path, Math.max(0, p - 0.01))) / 0.02;
    if (kick) {   // trail opposite the direction of travel (also right for reversing)
      const u = pathEval(path, p - 0.004).pos, v = pathEval(path, p + 0.004).pos;
      const head = Math.hypot(v.x - u.x, v.z - u.z) > 1e-6 ? Math.atan2(v.x - u.x, v.z - u.z) / DEG : e.yaw;
      dust(assetId, clamp(speed / (len * 3)), dist, head);
    }
    return { pos: a.root.position.clone(), yaw: e.yaw, distance: dist, wheels: turned };
  }
  // Fly an asset along a path: banks into turns (bank = strength), pitches with climb, and
  // hovers (bob in model heights) where it is slow. Movable spin parts (rotors, props) turn.
  function fly(assetId, path, p, { hover = 0.15, bank = 1, spin = 30 } = {}) {
    const a = assetOf(assetId);
    const e = pathSample(path, p);
    if (!e) return null;
    const size = modelSize(a);
    const h = 0.01;
    const ya = pathSample(path, p - h).yaw, yb = pathSample(path, p + h).yaw;
    const turn = ((((yb - ya) % 360) + 540) % 360) - 180;     // deg per 0.02 p
    const len = Math.max(size.z, size.x, 0.5);
    const speed = odometer(path, Math.min(1, p + h)) - odometer(path, Math.max(0, p - h));
    const rollR = clamp(-turn * 0.06 * bank, -0.65, 0.65) * clamp(speed / (len * 0.2));
    const slow = 1 - clamp(speed / (len * 0.3));
    const y = e.pos.y + Math.sin(p * Math.PI * 6) * hover * size.y * (0.25 + 0.75 * slow);
    a.root.position.set(e.pos.x, y, e.pos.z);
    a.root.rotation.set(-e.climb * clamp(speed / (len * 0.1)), e.yaw * DEG, rollR, 'YXZ');
    a.root.updateMatrixWorld(true);
    for (const s of movableOf(assetId)) if (s.kind === 'spin') spinPart(assetId, s.name, p * spin);
    return { pos: a.root.position.clone(), yaw: e.yaw, bank: rollR / DEG };
  }

  // --- section-local effect objects, made once per (asset, part) and placed every call
  const _fx = {};
  function fxObject(key, make) {
    if (!_fx[key] || !_fx[key].parent) { _fx[key] = make(); group.add(_fx[key]); }
    return _fx[key];
  }
  // place a section-local object at a pose given in the asset's (or one of its nodes') frame
  function placeIn(obj, frameObj, localMatrix) {
    group.updateMatrixWorld(true);
    frameObj.updateMatrixWorld(true);
    obj.matrixAutoUpdate = false;
    obj.matrix.copy(group.matrixWorld).invert().multiply(frameObj.matrixWorld).multiply(localMatrix);
    obj.matrixWorldNeedsUpdate = true;
  }
  // rest box of a part in model space: movable node, named node, or the vision part's bbox
  function partBoxModel(assetId, part) {
    const a = assetOf(assetId);
    const spec = movableOf(assetId).find((x) => x.name === part || x.node === part);
    const info = spec && mvInfo(assetId, spec);
    if (info && !info.box.isEmpty()) return { box: info.box.clone().applyMatrix4(info.M), info };
    const { node, meta } = partNode(assetId, part);
    if (meta && meta.bbox_m) return { box: new THREE.Box3(new THREE.Vector3(...meta.bbox_m[0]), new THREE.Vector3(...meta.bbox_m[1])), info: null };
    if (node) {
      const box = new THREE.Box3();
      const M = restInModel(node, a.root);
      node.updateMatrixWorld(true);
      const inv = node.matrixWorld.clone().invert();
      node.traverse((o) => {
        if (!o.isMesh || !o.geometry) return;
        if (!o.geometry.boundingBox) o.geometry.computeBoundingBox();
        box.union(o.geometry.boundingBox.clone().applyMatrix4(new THREE.Matrix4().multiplyMatrices(inv, o.matrixWorld)));
      });
      if (!box.isEmpty()) return { box: box.applyMatrix4(M), info: null };
    }
    throw new Error(`unknown part ${part} of ${assetId}`);
  }
  // Rotor disc texture (white, the material colour tints it): a radial gradient with a clear hub,
  // a very faint film and a faint rim, plus `blades` low-alpha motion-blur wedges (sharp leading
  // edge, fading tail). The mesh turns with t, so the wedges sweep round.
  const _discTex = {};
  function discTexture(blades = 3) {
    const n = Math.max(2, Math.min(4, Math.round(Number(blades) || 3)));
    if (_discTex[n]) return _discTex[n];
    const cv = document.createElement('canvas');
    cv.width = cv.height = 256;
    const g = cv.getContext('2d');
    const img = g.createImageData(256, 256);
    const sweep = Math.PI * 2 / n * 0.45;          // angular length of each blur tail
    for (let yy = 0; yy < 256; yy++) for (let xx = 0; xx < 256; xx++) {
      const dx = (xx - 127.5) / 127.5, dy = (yy - 127.5) / 127.5;
      const r = Math.hypot(dx, dy);
      let v = 0;
      if (r < 1) {
        const hub = clamp((r - 0.12) / 0.18);                    // transparent hub
        const edge = clamp((1 - r) * 20);                        // soft outer edge
        const film = 0.12 + 0.16 * r;                            // faint disc, a little denser outward
        const rim = Math.exp(-(((r - 0.93) / 0.04) ** 2)) * 0.3;  // faint rim at the tips
        // phase behind the nearest blade's leading edge, 0..2pi/n
        const th = (Math.atan2(dy, dx) + Math.PI * 4) % (Math.PI * 2 / n);
        const streak = th < sweep ? Math.pow(1 - th / sweep, 2.2) * 0.5 * (0.4 + 0.6 * r) : 0;
        v = hub * edge * Math.min(1, film + rim + streak);
      }
      const i = (yy * 256 + xx) * 4;
      img.data[i] = img.data[i + 1] = img.data[i + 2] = 255;
      img.data[i + 3] = Math.round(255 * clamp(v));
    }
    g.putImageData(img, 0, 0);
    _discTex[n] = new THREE.CanvasTexture(cv);
    return _discTex[n];
  }
  // Fake rotor: a faint motion-blurred disc over the part's bbox, turning at rpm at time t
  // (seconds). For rotors fused with the body (no movable part). opts: color (default the theme
  // ink/dim mix, darkened so it stays under the bloom threshold), opacity (capped at 0.2 so the disc
  // never reads as a solid plate), scale, axis, blades (2..4 blur streaks).
  function rotorDisc(assetId, partName, { rpm = 300, t = 0, color, opacity = 0.15, scale = 1.05, axis, blades = 3 } = {}) {
    const a = assetOf(assetId);
    const { box, info } = partBoxModel(assetId, partName);
    const c = box.getCenter(new THREE.Vector3()), s = box.getSize(new THREE.Vector3());
    let ax = axis ? new THREE.Vector3(...axis) : info ? info.axisM.clone() : null;
    if (!ax) {   // the thinnest extent of the part is the disc normal
      const d = [s.x, s.y, s.z];
      const k = d.indexOf(Math.min(...d));
      ax = new THREE.Vector3(k === 0 ? 1 : 0, k === 1 ? 1 : 0, k === 2 ? 1 : 0);
    }
    ax.normalize();
    const across = [s.x, s.y, s.z].map((v, i) => v * Math.sqrt(Math.max(0, 1 - [ax.x, ax.y, ax.z][i] ** 2)));
    const radius = Math.max(...across) / 2 * scale;
    const tint = color != null ? st.color(color) : st.color('dim').lerp(st.color('ink'), 0.25);
    const hsl = {};
    tint.getHSL(hsl);
    if (hsl.l > 0.55) tint.setHSL(hsl.h, hsl.s, 0.55);     // well under the bloom threshold
    const op = clamp(Number(opacity) || 0, 0, 0.2);
    const disc = fxObject(`rotor:${assetId}:${partName}`, () => {
      const m = new THREE.Mesh(new THREE.CircleGeometry(1, 64),
        new THREE.MeshBasicMaterial({ transparent: true, depthWrite: false, side: THREE.DoubleSide, toneMapped: true }));
      m.name = '__rotorDisc';
      m.renderOrder = 2;
      return m;
    });
    const tex = discTexture(blades);
    if (disc.material.map !== tex) { disc.material.map = tex; disc.material.needsUpdate = true; }
    disc.material.color.copy(tint);
    disc.material.opacity = op;
    disc.material.depthWrite = false;
    const angle = ((Number(rpm) || 0) / 60) * (Number(t) || 0) * Math.PI * 2;
    const q = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 0, 1), ax)
      .multiply(new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 0, 1), angle));
    const L = new THREE.Matrix4().compose(c, q, new THREE.Vector3(radius, radius, radius));
    placeIn(disc, a.root, L);
    disc.visible = isVisible(a.root);
    return disc;
  }
  // Dust kicked up behind an asset at its base; amount 0..1; phase (e.g. the distance travelled)
  // moves the puffs. Deterministic in its inputs.
  function dust(assetId, amount = 1, phase, heading) {
    const a = assetOf(assetId);
    const N = 160;
    const pts = fxObject(`dust:${assetId}`, () => {
      const geo = new THREE.BufferGeometry();
      geo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(N * 3), 3));
      const mat = new THREE.PointsMaterial({ map: sprite(), color: st.color('#b8a58a'), transparent: true,
                                             opacity: 0, depthWrite: false, sizeAttenuation: true });
      const o = new THREE.Points(geo, mat);
      o.name = '__dust';
      o.frustumCulled = false;
      return o;
    });
    const size = modelSize(a);
    const hd = Number.isFinite(Number(heading)) ? Number(heading) * DEG : a.root.rotation.y;
    // extent along / across the travel direction in the model's frame
    const rel = hd - a.root.rotation.y;
    const len = Math.max(Math.abs(Math.cos(rel)) * size.z + Math.abs(Math.sin(rel)) * size.x, 0.5);
    const wid = Math.max(Math.abs(Math.sin(rel)) * size.z + Math.abs(Math.cos(rel)) * size.x, 0.5);
    const ph = Number.isFinite(Number(phase)) ? Number(phase) : 0;
    const r = rand(`${assetId}:dust`);
    const arr = pts.geometry.attributes.position.array;
    const amt = clamp(amount);
    for (let i = 0; i < N; i++) {
      const sx = r() - 0.5, sp = r(), sh = r();
      const life = (((ph / len) * 1.5 + sp) % 1 + 1) % 1;      // 0 new .. 1 old
      // in model space: behind the rear (-Z), spreading and rising with age
      arr[i * 3] = sx * wid * (0.8 + life * 1.6);
      arr[i * 3 + 1] = (0.05 + life * 0.5 * sh) * size.y;
      arr[i * 3 + 2] = -len * 0.45 - life * len * 1.2;
    }
    pts.geometry.attributes.position.needsUpdate = true;
    pts.material.size = Math.max(size.y, 0.3) * 0.5;
    pts.material.opacity = 0.45 * amt;
    pts.visible = amt > 0.01 && isVisible(a.root);
    // follow the heading and position, not the tilt; base on the ground, not the bobbing body
    const base = a.root.position.clone();
    const gy = groundAt(base.x, base.z);
    if (Math.abs(base.y - gy) < size.y * 0.5) base.y = gy;
    const m = new THREE.Matrix4().makeRotationY(hd).setPosition(base);
    group.updateMatrixWorld(true);
    pts.matrixAutoUpdate = false;
    pts.matrix.copy(group.matrixWorld).invert().multiply(m);
    pts.matrixWorldNeedsUpdate = true;
    return pts;
  }
  // Muzzle flash at the far end of a part (barrel), peaking at p = at for ~0.04 of the section.
  // Follows the part when it is movable (aimed). Returns the flash intensity 0..1.
  function muzzleFlash(assetId, partName, p, at = 0.5, { dur = 0.04, color = '#ffc070', size = 1 } = {}) {
    const a = assetOf(assetId);
    const { box, info } = partBoxModel(assetId, partName);
    const s = box.getSize(new THREE.Vector3()), c = box.getCenter(new THREE.Vector3());
    const d = [s.x, s.y, s.z];
    const k = d.indexOf(Math.max(...d));
    // the end of the longest extent that is farther from the model's centre
    const bb = a.meta.bbox_m;
    const centre = bb ? new THREE.Vector3(...[0, 1, 2].map((j) => (bb[0][j] + bb[1][j]) / 2)) : new THREE.Vector3();
    const tip = c.clone();
    const sgn = (c.getComponent(k) - centre.getComponent(k)) >= 0 ? 1 : -1;
    tip.setComponent(k, c.getComponent(k) + sgn * d[k] / 2);
    let frame = a.root, local = tip;
    if (info) { frame = info.node; local = tip.clone().applyMatrix4(info.M.clone().invert()); }
    const x = (p - at) / Math.max(dur, 1e-3);
    const I = x < 0 ? clamp(1 + x * 4) * (x > -0.25 ? 1 : 0) : Math.exp(-x * 3) * (x < 1.5 ? 1 : 0);
    const thick = Math.max(Math.min(...d.filter((_, j) => j !== k)), 0.05);
    const fl = fxObject(`flash:${assetId}:${partName}`, () => {
      const g = new THREE.Group();
      g.name = '__muzzleFlash';
      const spr = new THREE.Sprite(new THREE.SpriteMaterial({ map: sprite(), color: st.color(color), transparent: true,
                                                              blending: THREE.AdditiveBlending, depthWrite: false }));
      const light = new THREE.PointLight(st.color(color), 0, 0, 2);
      g.add(spr, light);
      return g;
    });
    const [spr, light] = fl.children;
    const sc = thick * 6 * size * (0.6 + 0.4 * I);
    const L = new THREE.Matrix4().setPosition(local);
    placeIn(fl, frame, L);
    // undo the frame's scale on the sprite
    const ws = new THREE.Vector3();
    frame.matrixWorld.decompose(new THREE.Vector3(), new THREE.Quaternion(), ws);
    spr.scale.setScalar(sc * a.root.scale.x / Math.max(ws.x, 1e-6));
    spr.material.opacity = I;
    light.intensity = I * 40 * thick * thick * 100;
    light.distance = thick * 60;
    fl.visible = I > 0.01 && isVisible(a.root);
    return I;
  }
  // Register fn(t) (t in seconds) for idle motion; the runtime's ambient loop calls it (live page;
  // in capture mode t comes from the scroll position). Call it in setup; the same function source
  // registered again by this section replaces the earlier one. Returns an unregister function.
  // The runtime (site.js) owns the loop: it rebinds kit.ambient per section to stage.addAmbient. This
  // fallback delegates to the same registry when it exists, so there is one ambient implementation.
  function ambient(fn) {
    if (typeof fn !== 'function') return () => {};
    const sid = (ctx.section && ctx.section.id) || '__world';
    if (typeof st.addAmbient === 'function') { const h = st.addAmbient(sid, fn); return () => h.remove(); }
    return () => {};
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
    drive, fly, spinPart, aim, rotorDisc, dust, muzzleFlash, ambient, groundAt,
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
