"""Fonds d'écran procéduraux haute fluidité des pages internes ``arcanum://``.

Architecture hybride haute fréquence (60-240 Hz) :
- Les textures multi-couches détaillées (rideaux magnétiques FBM anisotropes, crêtes
  alpines enneigées avec carte de normales, bras spiraux galactiques à domain-warping,
  couloirs de poussière interstellaire Beer-Lambert, nébuleuses H-II et champs stellaires)
  sont synthétisées à 100 % procéduralement par shaders GLSL hors-écran au chargement
  (avec générateur FBM JavaScript de secours si WebGL est désactivé).
- L'animation temps réel, l'éclairage dynamique (rebond lumineux sur la neige et la brume,
  reflets d'eau ondulés par Fresnel, rotation galactique différentielle multi-couches,
  scintillement stellaire et parallaxe caméra amortie) s'exécutent sur un canevas 2D
  direct sans lecture GPU->CPU par trame, garantissant un framerate verrouillé au VSync.
- Les utilisateurs ayant demandé une réduction des animations (``prefers-reduced-motion``)
  voient une image statique.
"""

from __future__ import annotations

import html
import re
from collections.abc import Sequence

WALLPAPER_MODES: tuple[tuple[str, str], ...] = (
    ("none", "Aucun"),
    ("aurora", "Aurores boréales"),
    ("galaxy", "Galaxie"),
    ("gradient", "Couleurs dynamiques animées"),
    ("image", "Image personnalisée"),
    ("video", "Vidéo en boucle"),
)
VALID_WALLPAPER_MODES = frozenset(mode for mode, _ in WALLPAPER_MODES)

_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def safe_color(value: str, default: str) -> str:
    """Retourne ``value`` s'il s'agit d'un hexadécimal ``#RRGGBB`` valide, sinon ``default``."""
    return value if isinstance(value, str) and _COLOR_RE.match(value) else default


_BASE_CSS = """
<style>
#arc-wp { position: fixed; inset: 0; z-index: -1; overflow: hidden; background: #03050c;
  contain: strict; pointer-events: none; }
#arc-wp canvas, #arc-wp video, #arc-wp .wp-img { position: absolute; inset: 0; width: 100%; height: 100%;
  display: block; transform: translateZ(0); }
#arc-wp video, #arc-wp .wp-img { object-fit: cover; }
#arc-wp .wp-dim { position: absolute; inset: 0; background: rgba(2, 4, 12, __DIM__); pointer-events: none; }
#arc-wp .wp-vignette { position: absolute; inset: 0; pointer-events: none;
  background: radial-gradient(ellipse at 50% 45%, rgba(0,0,0,0) 48%, rgba(1,3,10,0.56) 100%); }
</style>
"""

_GRADIENT_CSS = """
<style>
#arc-wp .wp-grad { position: absolute; inset: 0; background: #050711; overflow: hidden; }
#arc-wp .wp-grad::before { content: ""; position: absolute; inset: -25%;
  background:
    radial-gradient(circle at 24% 28%, __A__55 0%, transparent 52%),
    radial-gradient(circle at 76% 36%, __B__4d 0%, transparent 54%),
    radial-gradient(circle at 48% 78%, __C__52 0%, transparent 56%);
  will-change: transform; animation: arcMeshSpin 34s linear infinite; }
#arc-wp .wp-grad i { position: absolute; width: 76vmax; height: 76vmax; border-radius: 50%;
  opacity: 0.72; mix-blend-mode: screen; will-change: transform; }
#arc-wp .wp-grad .b1 { left: -20vmax; top: -22vmax;
  background: radial-gradient(circle, __A__cc 0%, __A__44 36%, transparent 70%);
  animation: arcDrift1 24s cubic-bezier(0.45, 0.05, 0.55, 0.95) infinite; }
#arc-wp .wp-grad .b2 { right: -24vmax; top: 4vmax;
  background: radial-gradient(circle, __B__bf 0%, __B__3d 38%, transparent 70%);
  animation: arcDrift2 29s cubic-bezier(0.45, 0.05, 0.55, 0.95) infinite; }
#arc-wp .wp-grad .b3 { left: 12vmax; bottom: -30vmax;
  background: radial-gradient(circle, __C__c4 0%, __C__3f 37%, transparent 70%);
  animation: arcDrift3 33s cubic-bezier(0.45, 0.05, 0.55, 0.95) infinite; }
@keyframes arcMeshSpin { 0% { transform: rotate(0deg) scale(1.08); } 50% { transform: rotate(180deg) scale(1.16); } 100% { transform: rotate(360deg) scale(1.08); } }
@keyframes arcDrift1 { 0%,100% { transform: translate3d(0,0,0) scale(1); } 50% { transform: translate3d(18vmax,11vmax,0) scale(1.22); } }
@keyframes arcDrift2 { 0%,100% { transform: translate3d(0,0,0) scale(1.08); } 50% { transform: translate3d(-19vmax,9vmax,0) scale(0.92); } }
@keyframes arcDrift3 { 0%,100% { transform: translate3d(0,0,0) scale(1); } 50% { transform: translate3d(13vmax,-15vmax,0) scale(1.25); } }
@media (prefers-reduced-motion: reduce) {
  #arc-wp .wp-grad, #arc-wp .wp-grad::before, #arc-wp .wp-grad i { animation: none !important; }
}
</style>
"""

# Utilitaires communs : synthèse procédurale GLSL hors-écran en 1 passe, anti-rebond, bruit FBM JS
_BAKE_HELPER_JS = r"""
const arcReduced = !!(window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches);

function debounce(fn, ms) {
  let id;
  return () => { clearTimeout(id); id = setTimeout(fn, ms); };
}

function bakeProceduralGLSL(w, h, fragSrc, uniforms) {
  try {
    const glCv = document.createElement('canvas');
    glCv.width = w; glCv.height = h;
    const gl = glCv.getContext('webgl2', { alpha: true, premultipliedAlpha: false, preserveDrawingBuffer: true })
            || glCv.getContext('webgl',  { alpha: true, premultipliedAlpha: false, preserveDrawingBuffer: true });
    if (!gl) return null;
    const vs = gl.createShader(gl.VERTEX_SHADER);
    gl.shaderSource(vs, 'attribute vec2 aPos; void main(){ gl_Position = vec4(aPos, 0.0, 1.0); }');
    gl.compileShader(vs);
    const fs = gl.createShader(gl.FRAGMENT_SHADER);
    gl.shaderSource(fs, fragSrc);
    gl.compileShader(fs);
    if (!gl.getShaderParameter(vs, gl.COMPILE_STATUS) || !gl.getShaderParameter(fs, gl.COMPILE_STATUS)) return null;
    const prog = gl.createProgram();
    gl.attachShader(prog, vs); gl.attachShader(prog, fs);
    gl.bindAttribLocation(prog, 0, 'aPos');
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) return null;
    gl.useProgram(prog);
    const buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
    gl.viewport(0, 0, w, h);
    const uRes = gl.getUniformLocation(prog, 'uRes');
    if (uRes) gl.uniform2f(uRes, w, h);
    if (uniforms) {
      for (const [k, v] of Object.entries(uniforms)) {
        const loc = gl.getUniformLocation(prog, k);
        if (loc !== null) gl.uniform1f(loc, v);
      }
    }
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    const out = document.createElement('canvas');
    out.width = w; out.height = h;
    out.getContext('2d').drawImage(glCv, 0, 0);
    const ext = gl.getExtension('WEBGL_lose_context');
    if (ext) ext.loseContext();
    return out;
  } catch (_e) {
    return null;
  }
}

// Bruit FBM 2D déterministe rapide côté JS (pour crêtes et repli sans WebGL)
function hash2(x, y) {
  const n = Math.sin(x * 127.1 + y * 311.7) * 43758.5453123;
  return n - Math.floor(n);
}
function noise2(x, y) {
  const ix = Math.floor(x), iy = Math.floor(y);
  const fx = x - ix, fy = y - iy;
  const ux = fx * fx * (3 - 2 * fx), uy = fy * fy * (3 - 2 * fy);
  const a = hash2(ix, iy), b = hash2(ix + 1, iy);
  const c = hash2(ix, iy + 1), d = hash2(ix + 1, iy + 1);
  return (a + (b - a) * ux) + ((c + (d - c) * ux) - (a + (b - a) * ux)) * uy;
}
function fbm2(x, y, oct = 5) {
  let v = 0, amp = 0.5, f = 1;
  for (let i = 0; i < oct; i++) { v += amp * noise2(x * f, y * f); f *= 2.03; amp *= 0.5; }
  return v;
}
function ridgeFbm(x, seed) {
  let v = 0, amp = 0.52, f = 1;
  for (let i = 0; i < 6; i++) {
    const n = 1 - Math.abs(noise2(x * f + seed, seed * 1.37) * 2 - 1);
    v += n * n * amp; f *= 2.12; amp *= 0.48;
  }
  return v;
}
"""

_AURORA_JS = (
    "(() => {\n"
    + _BAKE_HELPER_JS
    + r"""
const cv = document.getElementById('arc-cv');
if (!cv) return;
const ctx = cv.getContext('2d', { alpha: false });

// Shader GLSL procédural synthétisant les draperies magnétiques anisotropes et le spectre O/N2+
const AURORA_FRAG = `
precision highp float;
uniform vec2 uRes;
uniform float uVariant;

float hash21(vec2 p) {
  p = fract(p * vec2(234.34, 435.345));
  p += dot(p, p + 34.23);
  return fract(p.x * p.y);
}
float vnoise(vec2 p) {
  vec2 i = floor(p), f = fract(p);
  vec2 u = f * f * (3.0 - 2.0 * f);
  return mix(mix(hash21(i), hash21(i + vec2(1.0, 0.0)), u.x),
             mix(hash21(i + vec2(0.0, 1.0)), hash21(i + vec2(1.0, 1.0)), u.x), u.y);
}
float fbm(vec2 p) {
  float v = 0.0, a = 0.5;
  for (int i = 0; i < 6; i++) { v += a * vnoise(p); p *= 2.04; a *= 0.5; }
  return v;
}
// Périodique en X (répétition horizontale sans couture sur 2*PI)
float periodicRay(float u, float freq, float seed) {
  float ang = u * 6.2831853;
  vec2 circle = vec2(cos(ang), sin(ang)) * freq + seed;
  return fbm(circle);
}
void main() {
  vec2 uv = gl_FragCoord.xy / uRes;
  // uv.y = 0 en bas du rideau (frange intense), uv.y = 1 au sommet (couronne diffuse)
  float h = uv.y;
  float r1 = periodicRay(uv.x, 3.2 + uVariant * 0.9, uVariant * 7.3);
  float r2 = periodicRay(uv.x + (r1 - 0.5) * 0.06, 11.0 + uVariant * 3.0, uVariant * 13.1 + h * 0.45);
  float fineRays = periodicRay(uv.x, 34.0 + uVariant * 8.0, uVariant * 29.7 + h * 0.25);

  float striations = mix(0.45, 1.0, pow(r2, 1.55)) * (0.62 + 0.58 * pow(fineRays, 1.8));
  float curtainMask = smoothstep(0.18, 0.85, r1) * striations;

  // Profil vertical : bord inférieur net très lumineux + longue queue exponentielle vers la haute atmosphère
  float lowerEdge = smoothstep(0.01, 0.11, h);
  float verticalDecay = exp(-max(0.0, h - 0.09) * (3.1 + r1 * 1.4)) * (1.0 - smoothstep(0.86, 1.0, h));
  float intensity = curtainMask * lowerEdge * verticalDecay;

  // Spectre d'émission selon l'altitude et la variante : N2+ magenta en bas, O 557.7nm émeraude, O 630nm pourpre en haut
  vec3 lowN2 = mix(vec3(0.96, 0.24, 0.76), vec3(0.65, 0.30, 1.0), uVariant * 0.5);
  vec3 coreO = uVariant < 0.5 ? vec3(0.12, 1.0, 0.56) : (uVariant < 1.5 ? vec3(0.08, 0.90, 0.82) : vec3(0.32, 0.96, 0.64));
  vec3 highCorona = uVariant < 1.5 ? vec3(0.48, 0.16, 0.78) : vec3(0.76, 0.18, 0.58);

  float fringe = exp(-pow((h - 0.085) * 19.0, 2.0)) * smoothstep(0.42, 0.88, striations);
  vec3 col = mix(coreO, highCorona, smoothstep(0.24, 0.84, h));
  col = mix(col, lowN2, clamp(fringe * (0.52 + 0.25 * uVariant), 0.0, 0.82));
  col *= intensity * 1.75;

  float alpha = clamp(intensity * 1.35, 0.0, 1.0);
  gl_FragColor = vec4(col, alpha);
}
`;

function marchAuroraFallbackSheet(variant) {
  const w = 768, h = 360;
  const c = document.createElement('canvas'); c.width = w; c.height = h;
  const g = c.getContext('2d');
  for (let x = 0; x < w; x++) {
    const u = x / w, ang = u * Math.PI * 2;
    const n1 = fbm2(Math.cos(ang) * 2.5 + variant * 5, Math.sin(ang) * 2.5 + variant * 3, 4);
    const n2 = fbm2(Math.cos(ang) * 14 + variant * 9, Math.sin(ang) * 14, 3);
    const str = Math.max(0, (n1 - 0.22) * 1.45) * (0.5 + 0.8 * n2);
    if (str < 0.02) continue;
    const gr = g.createLinearGradient(0, h, 0, 0);
    const cCore = variant === 0 ? '42,255,152' : (variant === 1 ? '32,226,216' : '110,245,175');
    gr.addColorStop(0.00, 'rgba(235,65,190,0)');
    gr.addColorStop(0.07, `rgba(235,72,195,${Math.min(0.85, str * 0.65)})`);
    gr.addColorStop(0.16, `rgba(${cCore},${Math.min(1, str * 1.05)})`);
    gr.addColorStop(0.52, `rgba(${cCore},${Math.min(0.5, str * 0.42)})`);
    gr.addColorStop(0.86, `rgba(128,45,195,${Math.min(0.26, str * 0.22)})`);
    gr.addColorStop(1.00, 'rgba(128,45,195,0)');
    g.fillStyle = gr;
    g.fillRect(x, 0, 1, h);
  }
  return c;
}

const auroraSheets = [0, 1, 2].map(v =>
  bakeProceduralGLSL(1024, 420, AURORA_FRAG, { uVariant: v }) || marchAuroraFallbackSheet(v)
);

let W = 0, H = 0, waterY = 0;
const skyBase = document.createElement('canvas');
const mtnDark = document.createElement('canvas');
const mtnLit = document.createElement('canvas');
let stars = [];

function buildScene() {
  W = cv.width = Math.max(320, window.innerWidth);
  H = cv.height = Math.max(240, window.innerHeight);
  waterY = Math.floor(H * 0.80);

  skyBase.width = mtnDark.width = mtnLit.width = W;
  skyBase.height = mtnDark.height = mtnLit.height = H;

  // 1. Ciel nocturne boréal profond + diffusion Rayleigh à l'horizon
  const sc = skyBase.getContext('2d');
  const sg = sc.createLinearGradient(0, 0, 0, waterY);
  sg.addColorStop(0.00, '#01030a');
  sg.addColorStop(0.42, '#040c1d');
  sg.addColorStop(0.78, '#081b31');
  sg.addColorStop(1.00, '#0d2b3e');
  sc.fillStyle = sg;
  sc.fillRect(0, 0, W, H);

  // Halo atmosphérique lunaire doux sur la droite
  const mg = sc.createRadialGradient(W * 0.78, waterY * 0.76, 0, W * 0.78, waterY * 0.76, W * 0.42);
  mg.addColorStop(0, 'rgba(72, 138, 195, 0.20)');
  mg.addColorStop(0.5, 'rgba(32, 82, 130, 0.07)');
  mg.addColorStop(1, 'rgba(0, 0, 0, 0)');
  sc.fillStyle = mg;
  sc.fillRect(0, 0, W, waterY);

  // Étoiles procédurales (fond fixe + étoiles brillantes scintillantes en temps réel)
  stars = [];
  const totalStars = Math.min(420, Math.floor((W * waterY) / 3400));
  for (let i = 0; i < totalStars; i++) {
    const x = hash2(i * 1.7, 3.1) * W;
    const y = Math.pow(hash2(i * 2.9, 7.4), 1.25) * waterY * 0.88;
    const temp = hash2(i * 5.3, 1.9);
    const col = temp < 0.28 ? '255,224,188' : (temp < 0.72 ? '235,244,255' : '178,210,255');
    const mag = hash2(i * 8.1, 4.7);
    if (mag > 0.74) {
      stars.push({ x, y, r: 0.9 + (mag - 0.74) * 3.8, col, sp: 1.4 + mag * 3.4, ph: i * 2.3 });
    } else {
      sc.fillStyle = `rgba(${col},${0.18 + mag * 0.55})`;
      sc.fillRect(x, y, mag > 0.45 ? 1.2 : 0.85, mag > 0.45 ? 1.2 : 0.85);
    }
  }

  // 2. Chaîne alpine procédurale à 3 plans : roche sombre + manteau neigeux éclairé par normales
  const dc = mtnDark.getContext('2d');
  const lc = mtnLit.getContext('2d');
  dc.clearRect(0, 0, W, H);
  lc.clearRect(0, 0, W, H);

  const ranges = [
    { seed: 3.7, scale: 3.1, amp: H * 0.175, base: waterY + 4, rock: '#071320', snowCol: [130, 255, 205], haze: 0.42 },
    { seed: 9.4, scale: 4.6, amp: H * 0.125, base: waterY + 6, rock: '#040b15', snowCol: [105, 245, 190], haze: 0.22 },
    { seed: 17.2, scale: 6.8, amp: H * 0.072, base: waterY + 8, rock: '#02050b', snowCol: [75, 215, 175], haze: 0.08 },
  ];

  for (const rg of ranges) {
    const heights = new Float32Array(W + 1);
    for (let x = 0; x <= W; x++) {
      const u = (x / W) * rg.scale;
      heights[x] = rg.base - ridgeFbm(u, rg.seed) * rg.amp;
    }
    dc.fillStyle = rg.rock;
    dc.beginPath(); dc.moveTo(0, waterY + 8);
    for (let x = 0; x <= W; x += 2) dc.lineTo(x, heights[x]);
    dc.lineTo(W, waterY + 8); dc.closePath(); dc.fill();

    // Calcul procédural des versants enneigés et de leur exposition lumineuse (normales 2D)
    for (let x = 1; x < W; x += 2) {
      const topY = heights[x];
      const elev = (rg.base - topY) / rg.amp;
      if (elev < 0.26) continue;
      const slope = (heights[Math.min(W, x + 3)] - heights[Math.max(0, x - 3)]) / 6;
      const normalLight = Math.max(0.15, Math.min(1.0, 0.58 - slope * 0.42));
      const snowLen = Math.max(3, (elev - 0.22) * rg.amp * (0.36 + 0.28 * noise2(x * 0.05, rg.seed)));
      const sg2 = lc.createLinearGradient(0, topY, 0, topY + snowLen);
      const aTop = Math.min(0.92, normalLight * (0.45 + elev * 0.48));
      sg2.addColorStop(0, `rgba(${rg.snowCol[0]},${rg.snowCol[1]},${rg.snowCol[2]},${aTop})`);
      sg2.addColorStop(1, `rgba(${rg.snowCol[0]},${rg.snowCol[1]},${rg.snowCol[2]},0)`);
      lc.fillStyle = sg2;
      lc.fillRect(x, topY, 2.2, snowLen);
    }
  }
}

const ribbons = [
  { sheet: 0, yFrac: 0.44, hFrac: 0.44, ampFrac: 0.055, drift: 0.020, waveSpd: 0.38, freq: 2.1, alpha: 0.92, persp: 0.24 },
  { sheet: 1, yFrac: 0.51, hFrac: 0.37, ampFrac: 0.068, drift: -0.027, waveSpd: 0.48, freq: 2.9, alpha: 0.78, persp: 0.32 },
  { sheet: 2, yFrac: 0.38, hFrac: 0.34, ampFrac: 0.045, drift: 0.014, waveSpd: 0.29, freq: 1.6, alpha: 0.65, persp: 0.18 },
];

const sceneBuf = document.createElement('canvas');
let sctx = null;
let mx = 0, my = 0, tx = 0, ty = 0;
window.addEventListener('pointermove', (e) => {
  tx = (e.clientX / Math.max(1, W) - 0.5) * 2;
  ty = (e.clientY / Math.max(1, H) - 0.5) * 2;
}, { passive: true });

function syncBuffers() {
  buildScene();
  sceneBuf.width = W;
  sceneBuf.height = waterY;
  sctx = sceneBuf.getContext('2d', { alpha: false });
}
syncBuffers();
window.addEventListener('resize', debounce(syncBuffers, 150), { passive: true });

let rafId = 0, lastTs = performance.now(), tAcc = 0;
function frame(now) {
  if (document.hidden) { rafId = 0; return; }
  const dt = Math.min(0.05, Math.max(0.001, (now - lastTs) / 1000));
  lastTs = now;
  tAcc += dt;
  const t = tAcc;

  const damp = 1 - Math.exp(-5 * dt);
  mx += (tx - mx) * damp;
  my += (ty - my) * damp;

  // 1. Ciel + étoiles scintillantes dans le tampon supérieur (au-dessus du lac)
  sctx.globalCompositeOperation = 'source-over';
  sctx.drawImage(skyBase, 0, 0, W, waterY, 0, 0, W, waterY);

  for (let i = 0; i < stars.length; i++) {
    const st = stars[i];
    const tw = 0.58 + 0.42 * Math.sin(t * st.sp + st.ph);
    sctx.fillStyle = `rgba(${st.col},${tw * 0.92})`;
    const sx = st.x + mx * 6, sy = st.y + my * 4;
    sctx.beginPath();
    sctx.arc(sx, sy, st.r * (0.85 + tw * 0.25), 0, Math.PI * 2);
    sctx.fill();
  }

  // 2. Draperies d'aurores boréales animées par tranches verticales déformées en perspective 3D
  sctx.globalCompositeOperation = 'lighter';
  const STRIP_W = 24;
  const cols = Math.ceil(W / STRIP_W);
  let totalRadiance = 0;

  for (let rIdx = 0; rIdx < ribbons.length; rIdx++) {
    const rb = ribbons[rIdx];
    const sheet = auroraSheets[rb.sheet];
    const sw = sheet.width, sh = sheet.height;
    const pulse = 0.80 + 0.20 * Math.sin(t * 0.31 + rIdx * 2.1);

    for (let c = 0; c < cols; c++) {
      const dx = c * STRIP_W;
      const u = dx / W;
      const uShift = ((u + t * rb.drift + mx * 0.025 * (rIdx + 1)) % 1 + 1) % 1;
      const sx = Math.min(sw - STRIP_W, Math.floor(uShift * (sw - STRIP_W)));

      // Ondulation serpentine multi-fréquence imitant le pliage des lignes de champ magnétique
      const fold = Math.sin(u * Math.PI * 2 * rb.freq + t * rb.waveSpd) * 0.62
                 + Math.sin(u * Math.PI * 2 * (rb.freq * 2.1) - t * rb.waveSpd * 1.35 + rIdx) * 0.28
                 + Math.cos(u * 13.0 + t * 0.65) * 0.10;
      const arch = Math.sin(u * Math.PI) * rb.persp * H * 0.22;
      const curtainH = H * rb.hFrac * (0.82 + 0.24 * Math.sin(u * 4.5 - t * 0.27 + rIdx * 1.7));
      const bottomY = waterY * (rb.yFrac + 0.34) - arch + fold * H * rb.ampFrac + my * 10;

      const localGlow = rb.alpha * pulse * (0.70 + 0.30 * Math.sin(u * 7.5 + t * 0.55 + rIdx * 2.4));
      totalRadiance += localGlow;
      sctx.globalAlpha = Math.min(1, localGlow);
      sctx.drawImage(sheet, sx, 0, STRIP_W, sh, dx, bottomY - curtainH, STRIP_W + 1, curtainH);
    }
  }
  sctx.globalAlpha = 1;

  // 3. Diffusion atmosphérique dynamique (airglow) modulée par l'intensité instantanée de l'aurore
  const avgGlow = Math.min(1.2, totalRadiance / Math.max(1, cols * ribbons.length));
  const hazeGrad = sctx.createLinearGradient(0, waterY * 0.25, 0, waterY);
  hazeGrad.addColorStop(0, 'rgba(20, 185, 130, 0)');
  hazeGrad.addColorStop(0.65, `rgba(24, 195, 145, ${(0.07 * avgGlow).toFixed(3)})`);
  hazeGrad.addColorStop(1, `rgba(42, 215, 165, ${(0.15 * avgGlow).toFixed(3)})`);
  sctx.fillStyle = hazeGrad;
  sctx.fillRect(0, waterY * 0.25, W, waterY * 0.75);

  // 4. Montagnes sombres + manteau neigeux éclairé dynamiquement par l'aurore
  sctx.globalCompositeOperation = 'source-over';
  sctx.drawImage(mtnDark, Math.round(mx * -8), 0);
  sctx.globalCompositeOperation = 'screen';
  sctx.globalAlpha = Math.min(0.95, 0.28 + avgGlow * 0.58);
  sctx.drawImage(mtnLit, Math.round(mx * -8), 0);
  sctx.globalAlpha = 1;

  // Copie de la scène céleste vers le canevas principal
  ctx.globalCompositeOperation = 'source-over';
  ctx.drawImage(sceneBuf, 0, 0);

  // 5. Fjord arctique : reflet en temps réel par bandes horizontales ondulées + atténuation de Fresnel
  const waterH = H - waterY;
  const abyssGrad = ctx.createLinearGradient(0, waterY, 0, H);
  abyssGrad.addColorStop(0, '#04131e');
  abyssGrad.addColorStop(1, '#01050b');
  ctx.fillStyle = abyssGrad;
  ctx.fillRect(0, waterY, W, waterH);

  const ROW_H = 6;
  for (let wy = 0; wy < waterH; wy += ROW_H) {
    const v = wy / Math.max(1, waterH);
    const srcY = Math.max(0, Math.min(waterY - ROW_H - 1, Math.floor(waterY - 1 - wy * 1.65)));
    const ripple = Math.sin(wy * 0.34 - t * 2.8 + Math.sin(wy * 0.11 + t * 1.3) * 2.2) * (1.5 + v * 14.0);
    const fresnel = (0.68 - 0.52 * Math.pow(v, 0.65)) * (0.90 + 0.10 * Math.sin(wy * 0.5 - t * 3.4));
    ctx.globalAlpha = Math.max(0.05, fresnel);
    ctx.drawImage(sceneBuf, 0, srcY, W, ROW_H, ripple, waterY + wy, W, ROW_H);
  }
  ctx.globalAlpha = 1;

  // Ligne de rivage brumeuse
  const shore = ctx.createLinearGradient(0, waterY - 4, 0, waterY + 14);
  shore.addColorStop(0, 'rgba(3, 10, 18, 0)');
  shore.addColorStop(0.35, 'rgba(4, 14, 24, 0.72)');
  shore.addColorStop(1, 'rgba(3, 10, 18, 0)');
  ctx.fillStyle = shore;
  ctx.fillRect(0, waterY - 4, W, 18);

  if (!arcReduced) rafId = requestAnimationFrame(frame);
}

document.addEventListener('visibilitychange', () => {
  if (!document.hidden && !rafId && !arcReduced) {
    lastTs = performance.now();
    rafId = requestAnimationFrame(frame);
  }
});
if (arcReduced) frame(performance.now());
else rafId = requestAnimationFrame(frame);
})();
"""
)

_GALAXY_JS = (
    "(() => {\n"
    + _BAKE_HELPER_JS
    + r"""
const cv = document.getElementById('arc-cv');
if (!cv) return;
const ctx = cv.getContext('2d', { alpha: false });

// Galaxie spirale photoréaliste vue de biais : une passe GLSL par couche
// uLayer = 0 -> émission (étoiles, bras bleus, régions HII, bulbe, grain)
// uLayer = 1 -> absorption (couloirs de poussière sombres)
const GALAXY_FRAG = `
precision highp float;
uniform vec2 uRes;
uniform float uLayer;

float hash21(vec2 p) {
  p = fract(p * vec2(127.1, 311.7));
  p += dot(p, p + 45.32);
  return fract(p.x * p.y);
}
float vnoise(vec2 p) {
  vec2 i = floor(p), f = fract(p);
  vec2 u = f * f * (3.0 - 2.0 * f);
  return mix(mix(hash21(i), hash21(i + vec2(1.0, 0.0)), u.x),
             mix(hash21(i + vec2(0.0, 1.0)), hash21(i + vec2(1.0, 1.0)), u.x), u.y);
}
float fbm(vec2 p) {
  float v = 0.0, a = 0.5;
  mat2 m = mat2(1.6, 1.2, -1.2, 1.6);
  for (int i = 0; i < 7; i++) { v += a * vnoise(p); p = m * p; a *= 0.5; }
  return v;
}
// Étoile ponctuelle résolue : au plus une par cellule, profil gaussien
float starPoint(vec2 p, float density, float sharp) {
  vec2 id = floor(p), f = fract(p) - 0.5;
  float h = hash21(id + 0.37);
  if (h < 1.0 - density) return 0.0;
  vec2 off = (vec2(hash21(id + 1.7), hash21(id + 5.3)) - 0.5) * 0.6;
  vec2 dv = f - off;
  float b = pow(hash21(id + 9.1), 4.0);
  return b * exp(-dot(dv, dv) * sharp);
}

void main() {
  vec2 s = (gl_FragCoord.xy / uRes) * 2.0 - 1.0;
  const float CI = 0.42;   // cos(inclinaison) : disque vu de biais
  const float PA = -0.55;  // angle de position du disque
  vec2 q = mat2(cos(PA), -sin(PA), sin(PA), cos(PA)) * s;
  vec2 d = vec2(q.x, q.y / CI);      // coordonnées dans le plan du disque
  float r = length(d);
  float ang = atan(d.y, d.x);
  float logR = log(max(r, 0.02));
  float edge = smoothstep(1.0, 0.55, r);
  float diskI = exp(-r * 3.1) * edge;

  // Déformation des bras par bruit multi-échelle (les bras ne sont jamais parfaits)
  float w1 = fbm(d * 2.6 + vec2(3.1, 1.7));
  float w2 = fbm(d * 6.5 - vec2(w1 * 2.2, w1 * 1.4));
  float warp = (w1 - 0.5) * 1.7;

  // Bras logarithmiques : 2 bras principaux (m=2) et un éperon (m=4), entiers donc sans couture
  float phase = 2.0 * ang - 2.25 * logR + warp;
  float arms = pow(0.5 + 0.5 * cos(phase), 2.2);
  float spur = pow(0.5 + 0.5 * cos(3.0 * ang - 3.9 * logR + (w2 - 0.5) * 2.4 + 1.3), 5.0) * 0.35;
  float armM = clamp(arms + spur, 0.0, 1.0);

  if (uLayer < 0.5) {
    // Vieilles étoiles jaunes-blanches du disque
    float oldStar = (0.30 + 0.70 * armM) * diskI;
    vec3 cOld = vec3(1.00, 0.86, 0.66) * oldStar * 0.9;

    // Amas jeunes bleus (formation stellaire) en nœuds le long des bras
    float knots = smoothstep(0.52, 0.78, fbm(d * 20.0 + w1 * 3.0));
    vec3 cBlue = vec3(0.45, 0.66, 1.0) * armM * knots * diskI * 2.4;

    // Régions HII roses (hydrogène ionisé, raie H-alpha)
    float hiiN = fbm(d * 34.0 - w2 * 2.0);
    float hii = smoothstep(0.60, 0.86, hiiN) * armM * diskI;
    vec3 cHii = mix(vec3(1.0, 0.25, 0.50), vec3(1.0, 0.55, 0.70), hiiN) * hii * 1.7;

    // Bulbe central chaud
    float bulge = exp(-r * 8.5) * 1.8 + exp(-r * 3.6) * 0.30;
    vec3 cBulge = vec3(1.0, 0.84, 0.58) * bulge;

    // Étoiles individuelles résolues (deux échelles)
    float st = starPoint(d * 160.0, 0.22, 80.0) + starPoint(d * 380.0, 0.10, 260.0) * 0.8;
    vec3 cStar = vec3(1.0, 0.96, 0.90) * st * diskI * (0.35 + armM) * 2.2;

    vec3 col = cOld + cBlue + cHii + cBulge + cStar;
    // Tonemapping filmique et grain photographique (uniquement là où il y a de la lumière)
    col = 1.0 - exp(-col * 1.35);
    col += (hash21(gl_FragCoord.xy) - 0.5) * 0.012 * step(0.004, dot(col, vec3(0.333)));
    gl_FragColor = vec4(clamp(col, 0.0, 1.0), 1.0);
  } else {
    // Couloirs de poussière : absorption sur le bord intérieur des bras
    float lane = pow(0.5 + 0.5 * cos(phase + 0.62), 5.0);
    float fil = smoothstep(0.42, 0.80, fbm(d * 12.0 + vec2(w2 * 2.5, w1 * 2.0)));
    float absorb = clamp(lane * fil * diskI * 1.9, 0.0, 0.88);
    gl_FragColor = vec4(vec3(0.03, 0.018, 0.012), absorb);
  }
}
`;

const S = window.innerWidth < 1440 ? 1280 : 1536;

function fallbackGlow() {
  const c = document.createElement('canvas'); c.width = c.height = S;
  const g = c.getContext('2d'), R = S / 2;
  const gr = g.createRadialGradient(R, R, 0, R, R, R * 0.5);
  gr.addColorStop(0, 'rgba(255,230,180,1)');
  gr.addColorStop(0.3, 'rgba(255,190,120,0.4)');
  gr.addColorStop(1, 'rgba(0,0,0,0)');
  g.fillStyle = gr; g.fillRect(0, 0, S, S);
  return c;
}

// Calcul hors écran une seule fois (le rendu est ensuite statique, donc très peu coûteux par trame)
const emitCv = bakeProceduralGLSL(S, S, GALAXY_FRAG, { uLayer: 0.0 }) || fallbackGlow();
const dustCv = bakeProceduralGLSL(S, S, GALAXY_FRAG, { uLayer: 1.0 });

function downscale(src, k) {
  const c = document.createElement('canvas');
  c.width = c.height = Math.max(8, S >> k);
  c.getContext('2d').drawImage(src, 0, 0, c.width, c.height);
  return c;
}
// Halo de diffusion : deux échelles de flou obtenues par sous-échantillonnage
const bloomA = downscale(emitCv, 2);
const bloomB = downscale(emitCv, 4);

let W = 0, H = 0, fgStars = [];
const cosmosBg = document.createElement('canvas');

function buildCosmos() {
  W = cv.width = Math.max(320, window.innerWidth);
  H = cv.height = Math.max(240, window.innerHeight);
  cosmosBg.width = W; cosmosBg.height = H;
  const c = cosmosBg.getContext('2d');

  const bg = c.createRadialGradient(W * 0.5, H * 0.5, 0, W * 0.5, H * 0.5, Math.hypot(W, H) * 0.6);
  bg.addColorStop(0, '#0a0e22');
  bg.addColorStop(0.6, '#040716');
  bg.addColorStop(1, '#010207');
  c.fillStyle = bg; c.fillRect(0, 0, W, H);

  // Nébulosité diffuse du champ profond
  [[0.18, 0.25, 0.30, '40,60,130'], [0.82, 0.74, 0.34, '110,40,120'], [0.70, 0.18, 0.22, '24,96,140']]
    .forEach(([x, y, rr, col]) => {
      const g = c.createRadialGradient(W * x, H * y, 0, W * x, H * y, W * rr);
      g.addColorStop(0, `rgba(${col},0.10)`);
      g.addColorStop(1, `rgba(${col},0)`);
      c.fillStyle = g; c.fillRect(0, 0, W, H);
    });

  // Galaxies lointaines : petites ellipses floues, orientées au hasard
  for (let i = 0; i < 26; i++) {
    const x = hash2(i * 4.1, 8.3) * W, y = hash2(i * 6.7, 2.2) * H;
    const rr = 1.5 + hash2(i * 3.3, 5.5) * 5;
    c.save();
    c.translate(x, y);
    c.rotate(hash2(i, 1.9) * Math.PI);
    c.scale(1, 0.45 + hash2(i, 7.7) * 0.4);
    const g = c.createRadialGradient(0, 0, 0, 0, 0, rr * 3);
    g.addColorStop(0, 'rgba(230,220,255,0.35)');
    g.addColorStop(0.4, 'rgba(170,180,255,0.12)');
    g.addColorStop(1, 'rgba(0,0,0,0)');
    c.fillStyle = g;
    c.beginPath(); c.arc(0, 0, rr * 3, 0, Math.PI * 2); c.fill();
    c.restore();
  }

  // Champ d'étoiles : petites étoiles fixes + étoiles brillantes à pointes de diffraction
  fgStars = [];
  const count = Math.min(900, Math.floor((W * H) / 1800));
  for (let i = 0; i < count; i++) {
    const x = hash2(i * 3.1, 1.7) * W, y = hash2(i * 7.3, 4.9) * H;
    const temp = hash2(i * 2.3, 9.1);
    const col = temp < 0.26 ? '255,214,170' : (temp < 0.72 ? '240,246,255' : '170,205,255');
    const mag = hash2(i * 5.9, 2.7);
    if (mag > 0.93) {
      fgStars.push({
        x, y, col,
        r: 0.9 + (mag - 0.93) * 14,
        spike: mag > 0.975,
        depth: 0.4 + (mag - 0.93) * 4,
        sp: 0.6 + mag * 1.2,
        ph: i * 1.9,
      });
    } else {
      c.fillStyle = `rgba(${col},${(0.12 + mag * 0.7).toFixed(3)})`;
      const sz = mag > 0.6 ? 1.3 : 0.8;
      c.fillRect(x, y, sz, sz);
    }
  }
}
buildCosmos();
window.addEventListener('resize', debounce(buildCosmos, 150), { passive: true });

let mx = 0, my = 0, tx = 0, ty = 0;
window.addEventListener('pointermove', (e) => {
  tx = (e.clientX / Math.max(1, W) - 0.5) * 2;
  ty = (e.clientY / Math.max(1, H) - 0.5) * 2;
}, { passive: true });

let rafId = 0, lastTs = performance.now(), tAcc = 0;
function frame(now) {
  if (document.hidden) { rafId = 0; return; }
  const dt = Math.min(0.05, Math.max(0.001, (now - lastTs) / 1000));
  lastTs = now;
  tAcc += dt;
  const t = tAcc;

  const damp = 1 - Math.exp(-3.0 * dt);
  mx += (tx - mx) * damp;
  my += (ty - my) * damp;

  // 1. Fond du champ profond
  ctx.globalCompositeOperation = 'source-over';
  ctx.globalAlpha = 1;
  ctx.drawImage(cosmosBg, 0, 0);

  // 2. Galaxie : émission, halo, puis poussière qui assombrit le disque
  const D = Math.hypot(W, H) * 0.78;
  const cx = W * 0.5 + mx * 10, cy = H * 0.5 + my * 8;

  ctx.save();
  ctx.translate(cx, cy);
  ctx.rotate(t * 0.0012); // rotation quasi imperceptible, comme une image fixe
  ctx.globalCompositeOperation = 'lighter';
  ctx.drawImage(emitCv, -D / 2, -D / 2, D, D);
  ctx.globalAlpha = 0.55;
  ctx.drawImage(bloomA, -D / 2, -D / 2, D, D);
  ctx.globalAlpha = 0.35;
  ctx.drawImage(bloomB, -D / 2, -D / 2, D, D);
  ctx.globalAlpha = 1;
  ctx.globalCompositeOperation = 'source-over';
  if (dustCv) ctx.drawImage(dustCv, -D / 2, -D / 2, D, D);
  ctx.restore();

  // 3. Étoiles de premier plan : légère parallaxe, scintillement discret, pointes de diffraction
  ctx.globalCompositeOperation = 'lighter';
  for (const st of fgStars) {
    const tw = 0.92 + 0.08 * Math.sin(t * st.sp + st.ph);
    const sx = st.x - mx * 12 * st.depth;
    const sy = st.y - my * 9 * st.depth;
    const g = ctx.createRadialGradient(sx, sy, 0, sx, sy, st.r * 4);
    g.addColorStop(0, `rgba(${st.col},${tw.toFixed(3)})`);
    g.addColorStop(0.25, `rgba(${st.col},${(tw * 0.45).toFixed(3)})`);
    g.addColorStop(1, `rgba(${st.col},0)`);
    ctx.fillStyle = g;
    ctx.beginPath(); ctx.arc(sx, sy, st.r * 4, 0, Math.PI * 2); ctx.fill();
    if (st.spike) {
      const len = st.r * (16 + 8 * tw);
      ctx.strokeStyle = `rgba(${st.col},${(tw * 0.35).toFixed(3)})`;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(sx - len, sy); ctx.lineTo(sx + len, sy);
      ctx.moveTo(sx, sy - len); ctx.lineTo(sx, sy + len);
      ctx.stroke();
    }
  }
  ctx.globalCompositeOperation = 'source-over';

  if (!arcReduced) rafId = requestAnimationFrame(frame);
}

document.addEventListener('visibilitychange', () => {
  if (!document.hidden && !rafId && !arcReduced) {
    lastTs = performance.now();
    rafId = requestAnimationFrame(frame);
  }
});
if (arcReduced) frame(performance.now());
else rafId = requestAnimationFrame(frame);
})();
"""
)


def build_wallpaper_html(
    *,
    mode: str,
    colors: Sequence[str] = ("#6366F1", "#EC4899", "#06B6D4"),
    media_url: str = "",
    dim: int = 25,
) -> str:
    """Retourne le bloc HTML (style + calque + script) à insérer juste après ``<body>``."""
    mode = (mode or "none").lower()
    if mode not in VALID_WALLPAPER_MODES:
        mode = "none"
    if mode in ("image", "video") and not media_url:
        mode = "gradient"
    if mode == "none":
        return ""

    padded = [*colors, "#6366F1", "#EC4899", "#06B6D4"][:3]
    col_a, col_b, col_c = (
        safe_color(padded[0], "#6366F1"),
        safe_color(padded[1], "#EC4899"),
        safe_color(padded[2], "#06B6D4"),
    )
    dim_value = max(0, min(80, int(dim))) / 100
    css = _BASE_CSS.replace("__DIM__", f"{dim_value:.2f}")
    url = html.escape(media_url, quote=True)

    if mode == "aurora":
        body = f'<canvas id="arc-cv"></canvas><script>{_AURORA_JS}</script>'
    elif mode == "galaxy":
        body = f'<canvas id="arc-cv"></canvas><script>{_GALAXY_JS}</script>'
    elif mode == "gradient":
        css += _GRADIENT_CSS.replace("__A__", col_a).replace("__B__", col_b).replace("__C__", col_c)
        body = '<div class="wp-grad"><i class="b1"></i><i class="b2"></i><i class="b3"></i></div>'
    elif mode == "image":
        body = f'<img class="wp-img" src="{url}" alt="" decoding="async" fetchpriority="low">'
    else:
        body = (
            f'<video class="wp-video" src="{url}" autoplay muted loop playsinline preload="metadata"></video>'
            "<script>(()=>{const v=document.querySelector('.wp-video');"
            "if(v){v.muted=true;v.play().catch(()=>{});}})();</script>"
        )

    return f'{css}<div id="arc-wp">{body}<div class="wp-vignette"></div><div class="wp-dim"></div></div>'
