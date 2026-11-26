// A 2D camera: world point (x, y) at the centre of the viewport, `scale` screen px per world unit.
export class Camera {
  constructor(worldW, worldH) {
    this.worldW = worldW;
    this.worldH = worldH;
    this.x = worldW / 2;
    this.y = worldH / 2;
    this.scale = 0.15;
    this.vw = 1;
    this.vh = 1;
    this.minScale = 0.05;
    this.maxScale = 4;
    this.anim = null;
  }

  resize(w, h) {
    this.vw = w;
    this.vh = h;
    this.minScale = Math.min(w / this.worldW, h / this.worldH) * 0.85;
    this.clamp();
  }

  fitScale(x0, y0, x1, y1, pad = 40, insets = { left: 0, right: 0, top: 0, bottom: 0 }) {
    const w = this.vw - insets.left - insets.right - 2 * pad;
    const h = this.vh - insets.top - insets.bottom - 2 * pad;
    return Math.min(w / Math.max(1, x1 - x0), h / Math.max(1, y1 - y0));
  }

  // Centre (x0..x1, y0..y1) in the free part of the viewport.
  frame(x0, y0, x1, y1, opts = {}) {
    const insets = { left: 0, right: 0, top: 0, bottom: 0, ...(opts.insets || {}) };
    const s = Math.min(this.maxScale, Math.max(this.minScale, opts.scale ?? this.fitScale(x0, y0, x1, y1, opts.pad ?? 40, insets)));
    const cxs = (insets.left - insets.right) / 2;
    const cys = (insets.top - insets.bottom) / 2;
    const x = (x0 + x1) / 2 - cxs / s;
    const y = (y0 + y1) / 2 - cys / s;
    if (opts.animate) this.flyTo(x, y, s, opts.duration ?? 600);
    else {
      this.anim = null;
      this.x = x;
      this.y = y;
      this.scale = s;
      this.clamp();
    }
  }

  flyTo(x, y, scale, ms = 600) {
    this.anim = { x0: this.x, y0: this.y, s0: this.scale, x, y, s: Math.min(this.maxScale, Math.max(this.minScale, scale)), t0: performance.now(), ms };
  }

  step(now) {
    const a = this.anim;
    if (!a) return false;
    let t = Math.min(1, (now - a.t0) / a.ms);
    t = t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
    // interpolate scale in log space so zooms feel even
    const ls = Math.log(a.s0) + (Math.log(a.s) - Math.log(a.s0)) * t;
    this.scale = Math.exp(ls);
    this.x = a.x0 + (a.x - a.x0) * t;
    this.y = a.y0 + (a.y - a.y0) * t;
    if (t >= 1) this.anim = null;
    this.clamp();
    return true;
  }

  toScreen(x, y) {
    return [(x - this.x) * this.scale + this.vw / 2, (y - this.y) * this.scale + this.vh / 2];
  }

  toWorld(sx, sy) {
    return [(sx - this.vw / 2) / this.scale + this.x, (sy - this.vh / 2) / this.scale + this.y];
  }

  zoomAt(sx, sy, factor) {
    this.anim = null;
    const [wx, wy] = this.toWorld(sx, sy);
    this.scale = Math.min(this.maxScale, Math.max(this.minScale, this.scale * factor));
    this.x = wx - (sx - this.vw / 2) / this.scale;
    this.y = wy - (sy - this.vh / 2) / this.scale;
    this.clamp();
  }

  pan(dx, dy) {
    this.anim = null;
    this.x -= dx / this.scale;
    this.y -= dy / this.scale;
    this.clamp();
  }

  clamp() {
    this.scale = Math.min(this.maxScale, Math.max(this.minScale, this.scale));
    const hw = this.vw / 2 / this.scale;
    const hh = this.vh / 2 / this.scale;
    const mx = Math.max(0, hw - this.worldW * 0.35);
    const my = Math.max(0, hh - this.worldH * 0.35);
    this.x = Math.min(this.worldW + mx - hw * 0.2, Math.max(-mx + hw * 0.2, this.x));
    this.y = Math.min(this.worldH + my - hh * 0.2, Math.max(-my + hh * 0.2, this.y));
  }

  viewRect(margin = 0) {
    const hw = this.vw / 2 / this.scale + margin;
    const hh = this.vh / 2 / this.scale + margin;
    return [this.x - hw, this.y - hh, this.x + hw, this.y + hh];
  }
}
