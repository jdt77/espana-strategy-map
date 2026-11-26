// Number formatting and colour helpers.
const nf0 = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 0 });
const nf1 = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 1, minimumFractionDigits: 1 });

export const isNum = (v) => typeof v === "number" && Number.isFinite(v);

export function fmtInt(v) {
  return isNum(v) ? nf0.format(Math.round(v)) : "—";
}

export function fmtShort(v, digits = 1) {
  if (!isNum(v)) return "—";
  const a = Math.abs(v);
  if (a >= 1e12) return (v / 1e12).toFixed(digits) + "T";
  if (a >= 1e9) return (v / 1e9).toFixed(a >= 1e11 ? 0 : digits) + "bn";
  if (a >= 1e6) return (v / 1e6).toFixed(a >= 1e8 ? 0 : digits) + "M";
  if (a >= 1e4) return (v / 1e3).toFixed(0) + "k";
  if (a >= 1e3) return (v / 1e3).toFixed(digits) + "k";
  return nf0.format(Math.round(v));
}

export const fmtEur = (v) => (isNum(v) ? "€" + nf0.format(Math.round(v)) : "—");
export const fmtEurShort = (v) => (isNum(v) ? "€" + fmtShort(v) : "—");
export const fmtPct = (v, d = 1) => (isNum(v) ? (v * 100).toFixed(d) + "%" : "—");
export const fmtPctSigned = (v, d = 1) => (isNum(v) ? (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v * 100).toFixed(d) + "%" : "—");
export const fmtYears = (v) => (isNum(v) ? nf1.format(v) + " yrs" : "—");
export const fmtFloat = (v, d = 1) => (isNum(v) ? v.toFixed(d) : "—");
export const fmtKm2 = (v) => (isNum(v) ? nf0.format(v) + " km²" : "—");

export function fmtLens(lens, v) {
  if (!isNum(v)) return "no data";
  switch (lens.format) {
    case "pct": return fmtPct(v);
    case "pct_signed": return fmtPctSigned(v);
    case "eur": return fmtEur(v);
    case "years": return fmtYears(v);
    case "float": return fmtFloat(v, 1);
    case "int": return lens.id === "elevation" ? fmtInt(v) + " m" : fmtInt(v);
    default: return String(v);
  }
}

export function fmtYield(key, v) {
  return key === "gold" ? fmtEurShort(v) : fmtShort(v);
}

export function ordinal(n) {
  if (!isNum(n)) return "—";
  const s = ["th", "st", "nd", "rd"];
  const v = n % 100;
  return n + (s[(v - 20) % 10] || s[v] || s[0]);
}

export function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

export function norm(s) {
  return String(s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
}

// --- colour ---------------------------------------------------------------------------------------------------
export function hexToRgb(h) {
  const s = h.replace("#", "");
  return [parseInt(s.slice(0, 2), 16), parseInt(s.slice(2, 4), 16), parseInt(s.slice(4, 6), 16)];
}

export const rgbStr = (c, a = 1) => (a >= 1 ? `rgb(${c[0] | 0},${c[1] | 0},${c[2] | 0})` : `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${a})`);

export function mix(a, b, t) {
  return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];
}

export function shade(c, f) {
  // f > 0 lightens towards white, f < 0 darkens towards black
  return f >= 0 ? mix(c, [255, 255, 255], f) : mix(c, [0, 0, 0], -f);
}

export function rampColor(ramp, t) {
  t = Math.max(0, Math.min(1, t));
  const n = ramp.length - 1;
  const i = Math.min(n - 1, Math.floor(t * n));
  return mix(ramp[i], ramp[i + 1], t * n - i);
}

// Map a lens value to [0, 1] along its domain.
export function lensT(lens, v) {
  const [lo, hi] = lens.domain;
  if (lens.scale === "log") {
    const a = Math.log(Math.max(lo, 1e-9));
    const b = Math.log(Math.max(hi, lo * 1.0001));
    return (Math.log(Math.max(v, 1e-9)) - a) / (b - a);
  }
  if (lens.scale === "diverging") return 0.5 + v / (2 * Math.max(Math.abs(lo), Math.abs(hi)));
  return (v - lo) / (hi - lo || 1);
}
