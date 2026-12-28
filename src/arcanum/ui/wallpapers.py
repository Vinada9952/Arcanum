"""Fonds d'écran animés des pages internes ``arcanum://`` (HTML/CSS/Canvas, sans dépendance).

Modes : aurores boréales, galaxie spirale en rotation, dégradé de couleurs dynamiques,
image personnalisée et vidéo en boucle.
"""

from __future__ import annotations

import html
import re
from collections.abc import Sequence

WALLPAPER_MODES: tuple[tuple[str, str], ...] = (
    ("none", "Aucun (couleur du thème)"),
    ("aurora", "Aurores boréales réalistes"),
    ("galaxy", "Galaxie spirale en rotation"),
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
#arc-wp { position: fixed; inset: 0; z-index: -1; overflow: hidden; background: #05070f; }
#arc-wp canvas, #arc-wp video, #arc-wp .wp-img { position: absolute; inset: 0; width: 100%; height: 100%; }
#arc-wp video, #arc-wp .wp-img { object-fit: cover; }
#arc-wp .wp-dim { position: absolute; inset: 0; background: rgba(0, 0, 0, __DIM__); pointer-events: none; }
#arc-wp .wp-vignette { position: absolute; inset: 0; pointer-events: none;
  background: radial-gradient(ellipse at center, rgba(0,0,0,0) 55%, rgba(0,0,0,0.45) 100%); }
.hero, .hints, .stats-row { text-shadow: 0 2px 16px rgba(0, 0, 0, 0.65); }
</style>
"""

_GRADIENT_CSS = """
<style>
#arc-wp .wp-grad { position: absolute; inset: 0;
  background: linear-gradient(120deg, __A__, __B__, __C__, __A__);
  background-size: 320% 320%; animation: arcShift 22s ease-in-out infinite; }
#arc-wp .wp-grad i { position: absolute; width: 58vmax; height: 58vmax; border-radius: 50%;
  filter: blur(90px); opacity: 0.55; will-change: transform; }
#arc-wp .wp-grad .b1 { background: __A__; left: -12vmax; top: -14vmax; animation: arcDrift1 26s ease-in-out infinite; }
#arc-wp .wp-grad .b2 { background: __B__; right: -16vmax; top: 12vmax; animation: arcDrift2 31s ease-in-out infinite; }
#arc-wp .wp-grad .b3 { background: __C__; left: 18vmax; bottom: -22vmax; animation: arcDrift3 37s ease-in-out infinite; }
@keyframes arcShift { 0% { background-position: 0% 50%; } 50% { background-position: 100% 50%; } 100% { background-position: 0% 50%; } }
@keyframes arcDrift1 { 0%,100% { transform: translate(0,0) scale(1); } 50% { transform: translate(18vmax,12vmax) scale(1.25); } }
@keyframes arcDrift2 { 0%,100% { transform: translate(0,0) scale(1.1); } 50% { transform: translate(-20vmax,8vmax) scale(0.9); } }
@keyframes arcDrift3 { 0%,100% { transform: translate(0,0) scale(1); } 50% { transform: translate(14vmax,-16vmax) scale(1.3); } }
</style>
"""

_AURORA_JS = r"""
(() => {
  const cv = document.getElementById('arc-cv');
  if (!cv) return;
  const ctx = cv.getContext('2d');
  const aur = document.createElement('canvas');
  const actx = aur.getContext('2d');
  const sky = document.createElement('canvas');
  const mtn = document.createElement('canvas');
  let W = 0, H = 0, LW = 0, LH = 0;

  function makeStrip(r, g, b) {
    const s = document.createElement('canvas'); s.width = 1; s.height = 256;
    const c = s.getContext('2d'); const gr = c.createLinearGradient(0, 0, 0, 256);
    gr.addColorStop(0.00, `rgba(${r},${g},${b},0)`);
    gr.addColorStop(0.55, `rgba(${r},${g},${b},0.35)`);
    gr.addColorStop(0.92, `rgba(${r},${g},${b},1)`);
    gr.addColorStop(1.00, `rgba(${r},${g},${b},0)`);
    c.fillStyle = gr; c.fillRect(0, 0, 1, 256);
    return s;
  }
  const strips = [makeStrip(70, 255, 150), makeStrip(40, 220, 210), makeStrip(150, 100, 255)];
  const layers = [
    { strip: 0, base: 0.50, amp: 0.07, hgt: 0.42, k: 0.9, ph: 0.0, speed: 0.20 },
    { strip: 1, base: 0.56, amp: 0.09, hgt: 0.34, k: 1.3, ph: 2.1, speed: 0.27 },
    { strip: 2, base: 0.46, amp: 0.06, hgt: 0.28, k: 0.7, ph: 4.2, speed: 0.16 },
  ];

  function build() {
    W = cv.width = window.innerWidth; H = cv.height = window.innerHeight;
    LW = aur.width = Math.max(200, Math.floor(W / 4)); LH = aur.height = Math.max(110, Math.floor(H / 4));
    sky.width = mtn.width = W; sky.height = mtn.height = H;
    let c = sky.getContext('2d');
    const g = c.createLinearGradient(0, 0, 0, H);
    g.addColorStop(0, '#01030a'); g.addColorStop(0.55, '#06122a'); g.addColorStop(1, '#0c2a3a');
    c.fillStyle = g; c.fillRect(0, 0, W, H);
    const n = Math.floor(W * H / 5000);
    for (let i = 0; i < n; i++) {
      const x = Math.random() * W, y = Math.random() * H * 0.85;
      const s = Math.random() < 0.06 ? 1.8 : 0.9;
      c.fillStyle = `rgba(255,255,255,${0.25 + Math.random() * 0.75})`; c.fillRect(x, y, s, s);
    }
    c = mtn.getContext('2d'); c.clearRect(0, 0, W, H);
    c.fillStyle = '#02050a'; c.beginPath(); c.moveTo(0, H);
    for (let x = 0; x <= W; x += 6) {
      c.lineTo(x, H * 0.85 + Math.sin(x * 0.004) * H * 0.03 + Math.sin(x * 0.013 + 1.3) * H * 0.015 + Math.sin(x * 0.045) * H * 0.004);
    }
    c.lineTo(W, H); c.closePath(); c.fill();
  }

  function frame(ts) {
    const t = ts / 1000;
    actx.globalCompositeOperation = 'source-over'; actx.clearRect(0, 0, LW, LH);
    actx.globalCompositeOperation = 'lighter';
    for (const L of layers) {
      const strip = strips[L.strip];
      for (let x = 0; x < LW; x++) {
        const u = x / LW;
        const wave = Math.sin(u * 6.0 * L.k + t * L.speed + L.ph) * 0.6
                   + Math.sin(u * 13.0 * L.k - t * L.speed * 1.7) * 0.3
                   + Math.sin(u * 29.0 + t * 0.4) * 0.1;
        const base = LH * (L.base + L.amp * wave);
        const hgt = LH * L.hgt * (0.55 + 0.45 * Math.sin(u * 4.2 + t * 0.21 + L.ph));
        let a = 0.55 + 0.45 * Math.sin(u * 9.0 - t * 0.5 + L.ph * 1.3);
        a *= 0.72 + 0.28 * Math.sin(x * 0.9 + L.ph + t * 0.6);
        a = Math.max(0, a) * 0.55;
        if (hgt < 2 || a <= 0.01) continue;
        actx.globalAlpha = a;
        actx.drawImage(strip, 0, 0, 1, 256, x, base - hgt, 1, hgt * 1.08);
      }
    }
    actx.globalAlpha = 1;
    ctx.globalCompositeOperation = 'source-over'; ctx.drawImage(sky, 0, 0);
    ctx.globalCompositeOperation = 'screen'; ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = 'high';
    ctx.drawImage(aur, 0, 0, W, H);
    ctx.globalCompositeOperation = 'source-over'; ctx.drawImage(mtn, 0, 0);
    requestAnimationFrame(frame);
  }
  build(); window.addEventListener('resize', build); requestAnimationFrame(frame);
})();
"""

_GALAXY_JS = r"""
(() => {
  const cv = document.getElementById('arc-cv');
  if (!cv) return;
  const ctx = cv.getContext('2d');
  const SIZE = 1100;
  const bg = document.createElement('canvas');
  let W = 0, H = 0;
  const rnd = Math.random;
  const gauss = () => (rnd() + rnd() + rnd() + rnd() - 2) / 2;

  function buildGalaxy() {
    const g = document.createElement('canvas'); g.width = g.height = SIZE;
    const c = g.getContext('2d'); const R = SIZE / 2, arms = 4;
    c.globalCompositeOperation = 'lighter';
    let gr = c.createRadialGradient(R, R, 0, R, R, R);
    gr.addColorStop(0, 'rgba(255,236,200,0.55)'); gr.addColorStop(0.10, 'rgba(255,190,120,0.28)');
    gr.addColorStop(0.35, 'rgba(110,130,255,0.10)'); gr.addColorStop(1, 'rgba(40,60,160,0)');
    c.fillStyle = gr; c.fillRect(0, 0, SIZE, SIZE);
    for (let i = 0; i < 260; i++) {
      const r = (0.12 + 0.85 * Math.pow(rnd(), 0.8)) * R;
      const th = (i % arms) * 2 * Math.PI / arms + 3.0 * Math.log(1 + r / (R * 0.10)) + gauss() * 0.35;
      const x = R + Math.cos(th) * r, y = R + Math.sin(th) * r, rad = 18 + rnd() * 46;
      const hue = rnd() < 0.35 ? '255,120,190' : '120,160,255';
      const gg = c.createRadialGradient(x, y, 0, x, y, rad);
      gg.addColorStop(0, `rgba(${hue},0.07)`); gg.addColorStop(1, `rgba(${hue},0)`);
      c.fillStyle = gg; c.fillRect(x - rad, y - rad, rad * 2, rad * 2);
    }
    for (let i = 0; i < 70000; i++) {
      const rr = Math.pow(rnd(), 1.7), r = rr * R * 0.96;
      const bulge = rnd() < 0.18; let x, y;
      if (bulge) { const br = Math.abs(gauss()) * R * 0.20, a = rnd() * Math.PI * 2; x = R + Math.cos(a) * br; y = R + Math.sin(a) * br * 0.9; }
      else {
        const spread = 0.42 * (1 - 0.55 * rr) + 0.05;
        const th = (i % arms) * 2 * Math.PI / arms + 3.0 * Math.log(1 + r / (R * 0.10)) + gauss() * spread * 2.2;
        x = R + Math.cos(th) * r + gauss() * 6; y = R + Math.sin(th) * r + gauss() * 6;
      }
      const d = Math.hypot(x - R, y - R) / R;
      let col = d < 0.2 ? '255,226,170' : (d < 0.5 ? '225,225,255' : '150,185,255');
      if (!bulge && rnd() < 0.04) col = '255,150,200';
      const a = 0.20 + rnd() * 0.7 * (1 - d * 0.55), s = rnd() < 0.03 ? 2.2 : (rnd() < 0.3 ? 1.4 : 0.9);
      c.fillStyle = `rgba(${col},${a})`; c.fillRect(x, y, s, s);
    }
    gr = c.createRadialGradient(R, R, 0, R, R, R * 0.16);
    gr.addColorStop(0, 'rgba(255,248,230,0.95)'); gr.addColorStop(0.35, 'rgba(255,205,140,0.45)'); gr.addColorStop(1, 'rgba(255,170,90,0)');
    c.fillStyle = gr; c.fillRect(0, 0, SIZE, SIZE);
    return g;
  }
  const gal = buildGalaxy();

  function build() {
    W = cv.width = window.innerWidth; H = cv.height = window.innerHeight;
    bg.width = W; bg.height = H; const c = bg.getContext('2d');
    const g = c.createLinearGradient(0, 0, W, H);
    g.addColorStop(0, '#000208'); g.addColorStop(1, '#070a1c'); c.fillStyle = g; c.fillRect(0, 0, W, H);
    for (let i = 0; i < Math.floor(W * H / 2600); i++) {
      c.fillStyle = `rgba(255,255,255,${0.2 + rnd() * 0.8})`; const s = rnd() < 0.05 ? 1.8 : 0.9; c.fillRect(rnd() * W, rnd() * H, s, s);
    }
  }
  function frame(ts) {
    const t = ts / 1000, D = Math.min(W * 0.95, H * 1.9);
    ctx.globalCompositeOperation = 'source-over'; ctx.drawImage(bg, 0, 0);
    ctx.save(); ctx.translate(W / 2, H / 2); ctx.rotate(-0.38); ctx.scale(1, 0.5); ctx.rotate(t * 0.06);
    ctx.globalCompositeOperation = 'lighter'; ctx.drawImage(gal, -D / 2, -D / 2, D, D); ctx.restore();
    requestAnimationFrame(frame);
  }
  build(); window.addEventListener('resize', build); requestAnimationFrame(frame);
})();
"""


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
        body = f'<img class="wp-img" src="{url}" alt="">'
    else:
        body = (
            f'<video class="wp-video" src="{url}" autoplay muted loop playsinline></video>'
            "<script>(()=>{const v=document.querySelector('.wp-video');"
            "if(v){v.muted=true;v.play().catch(()=>{});}})();</script>"
        )

    return f'{css}<div id="arc-wp">{body}<div class="wp-vignette"></div><div class="wp-dim"></div></div>'
