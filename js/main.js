import { makeGrid } from "./hex.js";
import { Camera } from "./camera.js";
import { prepare, TileLayer, drawLabels, drawResources, layoutBanners, paintBanners, outlineCells, renderOverview } from "./render.js";
import {
  renderTopbar, showTooltip, hideTooltip, cellTooltip, cityTooltip, resourceTooltip, cityPanel, provincePanel,
  communityPanel, nationPanel, resourcePanel, initLenses, togglePicker, renderLegend, initSearch, initPedia, initHelp,
  Minimap, toast, initResourcePicker,
} from "./ui.js";
import { hexToRgb, rgbStr } from "./format.js";

const $ = (id) => document.getElementById(id);
const isMobile = () => matchMedia("(max-width: 700px)").matches;

async function loadJSON(name) {
  const r = await fetch(`data/${name}.json`);
  if (!r.ok) throw new Error(`data/${name}.json: HTTP ${r.status}`);
  return r.json();
}

async function main() {
  const [world, cities, nation, lenses, resources, sources, provinces, communities] = await Promise.all(
    ["world", "cities", "nation", "lenses", "resources", "sources", "provinces", "communities"].map(loadJSON));
  const grid = makeGrid(world);
  const P = prepare(world, grid);
  const D = {
    world, grid, P, cities, nation, lenses, resources, sources, provinces, communities,
    cityById: new Map(cities.map((c) => [c.id, c])),
    provById: new Map(provinces.map((p) => [p.id, p])),
    ccaaById: new Map(communities.map((c) => [c.id, c])),
    lensById: new Map(lenses.lenses.map((l) => [l.id, l])),
    resTypes: new Map(resources.types.map((t) => [t.id, t])),
  };
  const provIndex = new Map(world.provinces.map((p, k) => [p.id, k]));
  const ccaaIndex = new Map(world.communities.map((c, k) => [c.id, k]));

  const canvas = $("map");
  const ctx = canvas.getContext("2d");
  const cam = new Camera(world.width, world.height);
  const layer = new TileLayer(world, grid, P);
  let dpr = 1;
  const state = { lens: null, showRes: true, resFilter: new Set(), sel: null, hoverCell: -1, hoverCity: null, hoverRes: null, hoverValue: null };
  let hits = [];
  let dirty = true;

  // ---- Spanish extent for framing
  let sx0 = Infinity, sy0 = Infinity, sx1 = -Infinity, sy1 = -Infinity;
  for (let i = 0; i < grid.n; i++) {
    if (!P.isSpain[i]) continue;
    sx0 = Math.min(sx0, grid.cx[i]); sx1 = Math.max(sx1, grid.cx[i]);
    sy0 = Math.min(sy0, grid.cy[i]); sy1 = Math.max(sy1, grid.cy[i]);
  }
  const panelInset = () => (!$("city-panel").hidden && !isMobile() ? { right: 400 } : {});
  const frameSpain = (animate) => cam.frame(sx0, sy0, sx1, sy1, { pad: 30, insets: { top: 44, bottom: isMobile() ? 70 : 60, ...panelInset() }, animate });

  // ---- sizing
  function resize() {
    dpr = Math.min(2, window.devicePixelRatio || 1);
    const w = canvas.clientWidth, h = canvas.clientHeight;
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
    cam.resize(w, h);
    dirty = true;
  }
  new ResizeObserver(resize).observe(canvas);
  resize();

  // ---- UI
  renderTopbar(D, (key) => select({ kind: "nation", yieldKey: key }));
  const lensUi = initLenses(D, (id) => setLens(id));
  const pedia = initPedia(D);
  const help = initHelp();
  const search = initSearch(D, (r) => {
    if (r.kind === "city") select({ kind: "city", id: r.id }, true);
    else if (r.kind === "prov") select({ kind: "prov", id: r.id }, true);
    else if (r.kind === "ccaa") select({ kind: "ccaa", id: r.id }, true);
    else select({ kind: "res", idx: r.id }, true);
  });
  const overview = renderOverview(world, grid, P, 220);
  const minimap = new Minimap($("minimap"), overview, world, (x, y) => { cam.flyTo(x, y, cam.scale, 250); dirty = true; });
  const mmWrap = $("minimap-wrap");
  const mmBtn = $("btn-minimap");
  const setMinimap = (on) => { mmWrap.hidden = !on; mmBtn.setAttribute("aria-pressed", String(on)); mmBtn.textContent = on ? "▾" : "🗺"; mmBtn.title = on ? "Hide the minimap (M)" : "Show the minimap (M)"; dirty = true; };
  setMinimap(!isMobile());
  mmBtn.addEventListener("click", () => setMinimap(mmWrap.hidden));
  $("btn-help").textContent = "?";
  $("btn-help").addEventListener("click", () => help.open());
  $("btn-pedia").innerHTML = "📜 <span>Almanac</span>";
  $("btn-pedia").addEventListener("click", () => pedia.open());
  $("btn-share").innerHTML = "🔗 <span>Share</span>";
  $("btn-share").addEventListener("click", () => toggleShare());
  const resPicker = initResourcePicker(D, state, () => { syncUi(); dirty = true; scheduleHash(); });
  $("btn-res").addEventListener("click", () => { togglePicker(false); resPicker.toggle(); });
  $("btn-lenses").addEventListener("click", () => resPicker.toggle(false));

  function setLens(id) {
    const lens = id ? D.lensById.get(id) : null;
    state.lens = lens || null;
    layer.setLens(state.lens);
    renderLegend(D, state.lens, null);
    syncUi();
    scheduleHash();
    dirty = true;
  }

  function syncUi() {
    lensUi.sync(state.lens ? state.lens.id : null, state.showRes);
  }

  // ---- selection & panels
  const panel = $("city-panel");
  const cellSets = new Map();
  function cellsOf(kind, id) {
    const key = kind + ":" + id;
    if (cellSets.has(key)) return cellSets.get(key);
    const set = new Set();
    if (kind === "city") for (const c of D.cityById.get(id).footprint) set.add(c);
    else if (kind === "prov") { const k = provIndex.get(id); for (let i = 0; i < grid.n; i++) if (P.isSpain[i] && P.prov[i] === k) set.add(i); }
    else if (kind === "ccaa") { const k = ccaaIndex.get(id); for (let i = 0; i < grid.n; i++) if (P.isSpain[i] && P.ccaa[i] === k) set.add(i); }
    cellSets.set(key, set);
    return set;
  }

  function bboxOf(set) {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const i of set) { x0 = Math.min(x0, grid.cx[i]); x1 = Math.max(x1, grid.cx[i]); y0 = Math.min(y0, grid.cy[i]); y1 = Math.max(y1, grid.cy[i]); }
    return [x0 - grid.R, y0 - grid.R, x1 + grid.R, y1 + grid.R];
  }

  function select(sel, fly = false) {
    state.sel = sel;
    if (!sel) {
      panel.hidden = true;
      scheduleHash();
      dirty = true;
      return;
    }
    let html = "";
    if (sel.kind === "city") html = cityPanel(D, D.cityById.get(sel.id));
    else if (sel.kind === "prov") html = provincePanel(D, D.provById.get(sel.id));
    else if (sel.kind === "ccaa") html = communityPanel(D, D.ccaaById.get(sel.id));
    else if (sel.kind === "nation") html = nationPanel(D, sel.yieldKey);
    else if (sel.kind === "res") html = resourcePanel(D, D.resources.items[sel.idx]);
    panel.innerHTML = html;
    panel.hidden = false;
    panel.scrollTop = 0;
    if (fly) {
      const insets = { top: 50, bottom: 70, ...(isMobile() ? { bottom: innerHeight * 0.5 } : { right: 400 }) };
      if (sel.kind === "city") {
        const c = D.cityById.get(sel.id);
        cam.frame(c.x - 300, c.y - 220, c.x + 300, c.y + 220, { insets, animate: true, scale: Math.max(cam.scale, 0.75) });
      } else if (sel.kind === "prov" || sel.kind === "ccaa") {
        const [x0, y0, x1, y1] = bboxOf(cellsOf(sel.kind, sel.id));
        cam.frame(x0, y0, x1, y1, { insets, animate: true, pad: 30 });
      } else if (sel.kind === "res") {
        const it = D.resources.items[sel.idx];
        cam.frame(it.x - 250, it.y - 180, it.x + 250, it.y + 180, { insets, animate: true, scale: Math.max(cam.scale, 0.8) });
      }
    }
    scheduleHash();
    dirty = true;
  }

  panel.addEventListener("click", (e) => {
    const t = e.target.closest("[data-city],[data-prov],[data-ccaa],[data-pedia],[data-close],[data-yield]");
    if (!t) return;
    e.preventDefault();
    if (t.dataset.close !== undefined) select(null);
    else if (t.dataset.city) select({ kind: "city", id: t.dataset.city }, true);
    else if (t.dataset.prov) select({ kind: "prov", id: t.dataset.prov }, true);
    else if (t.dataset.ccaa) select({ kind: "ccaa", id: t.dataset.ccaa }, true);
    else if (t.dataset.yield) select({ kind: "nation", yieldKey: t.dataset.yield });
    else if (t.dataset.pedia) pedia.open(t.dataset.pedia);
  });
  $("legend").addEventListener("click", (e) => {
    const t = e.target.closest("[data-pedia]");
    if (t) pedia.open("lenses", "lens-" + t.dataset.pedia.split(":")[1]);
  });
  document.body.addEventListener("click", (e) => {
    const t = e.target.closest("#pedia [data-ccaa]");
    if (t) { pedia.close(); select({ kind: "ccaa", id: t.dataset.ccaa }, true); }
  });

  // ---- drawing
  function frame(now) {
    requestAnimationFrame(frame);
    const animating = cam.step(now);
    if (!dirty && !animating) return;
    dirty = false;
    const missing = layer.draw(ctx, cam, dpr);
    if (missing) dirty = true;
    // selection highlight
    const sel = state.sel;
    if (sel && (sel.kind === "city" || sel.kind === "prov" || sel.kind === "ccaa")) {
      const set = cellsOf(sel.kind, sel.id);
      const cc = sel.kind === "ccaa" ? D.ccaaById.get(sel.id) : sel.kind === "prov" ? D.ccaaById.get(D.provById.get(sel.id).ccaa) : D.ccaaById.get(D.cityById.get(sel.id).ccaa);
      outlineCells(ctx, grid, set, cam, dpr, { stroke: "#fff6d8", width: 2.2, glow: rgbStr(hexToRgb(cc.color), 0.55), glowWidth: 8, fill: sel.kind === "city" ? "rgba(255,240,200,0.10)" : "rgba(255,240,200,0.05)" });
    }
    if (state.hoverCell >= 0 && !state.hoverCity && !state.hoverRes) {
      outlineCells(ctx, grid, new Set([state.hoverCell]), cam, dpr, { stroke: "rgba(255,255,255,0.9)", width: 1.6 });
    }
    const selCity = sel && sel.kind === "city" ? D.cityById.get(sel.id) : null;
    const banners = layoutBanners(ctx, cam, cities, world, P, { selected: selCity });
    drawLabels(ctx, cam, world, P, dpr, { lens: state.lens, avoid: banners.map((b) => b.box) });
    const resHits = drawResources(ctx, cam, resources, dpr, { show: state.showRes, typeById: D.resTypes, lens: state.lens, filter: state.resFilter.size ? state.resFilter : null });
    if (sel && sel.kind === "res") {  // ring around the selected resource
      const it = resources.items[sel.idx];
      const [x, y] = cam.toScreen(it.x, it.y);
      ctx.save();
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.strokeStyle = "#f2d16b";
      ctx.lineWidth = 2.5;
      ctx.shadowColor = "rgba(242,209,107,0.8)";
      ctx.shadowBlur = 8;
      ctx.beginPath();
      ctx.arc(x, y, 17, 0, Math.PI * 2);
      ctx.stroke();
      ctx.restore();
    }
    const cityHits = paintBanners(ctx, banners, dpr, { yields: nation.yields, selected: selCity, hover: state.hoverCity });
    hits = [...cityHits, ...resHits];
    if (!mmWrap.hidden) minimap.draw(cam);
    if (animating || cam.anim) scheduleHash();
  }
  requestAnimationFrame(frame);

  // ---- input
  const pointers = new Map();
  let drag = null;
  let pinch = null;
  let lastClick = 0;

  function hitTest(x, y) {
    for (let k = hits.length - 1; k >= 0; k--) {
      const h = hits[k];
      if (h.kind === "city" && x >= h.x0 && x <= h.x1 && y >= h.y0 && y <= h.y1) return h;
    }
    for (const h of hits) if (h.kind === "resource" && (x - h.x) ** 2 + (y - h.y) ** 2 <= h.r * h.r) return h;
    return null;
  }

  function hover(x, y, clientX, clientY) {
    const h = hitTest(x, y);
    const [wx, wy] = cam.toWorld(x, y);
    const cell = grid.cellAt(wx, wy);
    const prevCity = state.hoverCity, prevRes = state.hoverRes, prevCell = state.hoverCell;
    state.hoverCity = h && h.kind === "city" ? h.city : null;
    state.hoverRes = h && h.kind === "resource" ? h.item : null;
    state.hoverCell = cell;
    if (state.hoverCity) showTooltip(cityTooltip(D, state.hoverCity), clientX, clientY);
    else if (state.hoverRes) showTooltip(resourceTooltip(D, state.hoverRes), clientX, clientY);
    else if (cell >= 0) showTooltip(cellTooltip(D, cell, state.lens), clientX, clientY);
    else hideTooltip();
    canvas.style.cursor = h ? "pointer" : drag ? "grabbing" : "default";
    if (state.lens) {
      const v = cell >= 0 && P.isSpain[cell] ? state.lens.values[cell] : null;
      if (v !== state.hoverValue) { state.hoverValue = v; renderLegend(D, state.lens, v); }
    }
    if (prevCity !== state.hoverCity || prevRes !== state.hoverRes || prevCell !== cell) dirty = true;
  }

  function click(x, y) {
    const h = hitTest(x, y);
    if (h && h.kind === "city") return select({ kind: "city", id: h.city.id });
    if (h && h.kind === "resource") return select({ kind: "res", idx: resources.items.indexOf(h.item) });
    const [wx, wy] = cam.toWorld(x, y);
    const cell = grid.cellAt(wx, wy);
    if (cell < 0 || !P.isSpain[cell]) return select(null);
    const prov = world.provinces[P.prov[cell]];
    const ccaa = world.communities[P.ccaa[cell]];
    const sel = state.sel;
    if (sel && sel.kind === "prov" && sel.id === prov.id && D.ccaaById.get(ccaa.id).provinces.length > 1) select({ kind: "ccaa", id: ccaa.id });
    else select({ kind: "prov", id: prov.id });
  }

  canvas.addEventListener("pointerdown", (e) => {
    canvas.setPointerCapture(e.pointerId);
    pointers.set(e.pointerId, [e.offsetX, e.offsetY]);
    togglePicker(false);
    resPicker.toggle(false);
    closeShare();
    if (pointers.size === 1) drag = { x: e.offsetX, y: e.offsetY, x0: e.offsetX, y0: e.offsetY, moved: false, t: performance.now() };
    else if (pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      pinch = { d: Math.hypot(a[0] - b[0], a[1] - b[1]), cx: (a[0] + b[0]) / 2, cy: (a[1] + b[1]) / 2 };
      drag = null;
    }
  });
  canvas.addEventListener("pointermove", (e) => {
    if (pointers.has(e.pointerId)) pointers.set(e.pointerId, [e.offsetX, e.offsetY]);
    if (pinch && pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      const d = Math.hypot(a[0] - b[0], a[1] - b[1]);
      const cx = (a[0] + b[0]) / 2, cy = (a[1] + b[1]) / 2;
      cam.pan(cx - pinch.cx, cy - pinch.cy);
      cam.zoomAt(cx, cy, d / pinch.d);
      pinch = { d, cx, cy };
      dirty = true;
      return;
    }
    if (drag) {
      const dx = e.offsetX - drag.x, dy = e.offsetY - drag.y;
      if (!drag.moved && Math.hypot(e.offsetX - drag.x0, e.offsetY - drag.y0) > 4) drag.moved = true;
      if (drag.moved) {
        cam.pan(dx, dy);
        drag.x = e.offsetX;
        drag.y = e.offsetY;
        hideTooltip();
        canvas.style.cursor = "grabbing";
        dirty = true;
      }
      return;
    }
    if (e.pointerType === "mouse") hover(e.offsetX, e.offsetY, e.clientX, e.clientY);
  });
  const end = (e) => {
    pointers.delete(e.pointerId);
    if (pinch && pointers.size < 2) { pinch = null; scheduleHash(); return; }
    if (drag && !drag.moved && e.type === "pointerup") {
      const now = performance.now();
      if (now - lastClick < 300) {
        const [wx, wy] = cam.toWorld(e.offsetX, e.offsetY);
        const s2 = Math.min(cam.maxScale, cam.scale * 2);
        cam.flyTo(wx - (e.offsetX - cam.vw / 2) / s2, wy - (e.offsetY - cam.vh / 2) / s2, s2, 260);
        dirty = true;
      } else click(e.offsetX, e.offsetY);
      lastClick = now;
      if (e.pointerType !== "mouse") hover(e.offsetX, e.offsetY, e.clientX, e.clientY);
    }
    drag = null;
    canvas.style.cursor = "default";
    scheduleHash();
  };
  canvas.addEventListener("pointerup", end);
  canvas.addEventListener("pointercancel", end);
  canvas.addEventListener("pointerleave", () => { if (!drag) { hideTooltip(); state.hoverCell = -1; state.hoverCity = null; state.hoverRes = null; dirty = true; } });
  canvas.addEventListener("wheel", (e) => {
    e.preventDefault();
    const f = Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0018));
    cam.zoomAt(e.offsetX, e.offsetY, f);
    hideTooltip();
    dirty = true;
    scheduleHash();
  }, { passive: false });

  window.addEventListener("keydown", (e) => {
    const typing = e.target.matches("input, textarea");
    if ((e.key === "k" && (e.ctrlKey || e.metaKey)) || (e.key === "/" && !typing)) { e.preventDefault(); search.focus(); return; }
    if (typing) return;
    if (e.key === "Escape") {
      if (pedia.isOpen()) pedia.close();
      else if (help.isOpen()) help.close();
      else if (!$("lens-picker").hidden) togglePicker(false);
      else if (!$("res-picker").hidden) resPicker.toggle(false);
      else if (!$("share-pop").hidden) closeShare();
      else select(null);
      return;
    }
    if (pedia.isOpen() || help.isOpen()) return;
    const step = 120;
    switch (e.key) {
      case "ArrowLeft": cam.pan(step, 0); break;
      case "ArrowRight": cam.pan(-step, 0); break;
      case "ArrowUp": cam.pan(0, step); break;
      case "ArrowDown": cam.pan(0, -step); break;
      case "+": case "=": cam.flyTo(cam.x, cam.y, cam.scale * 1.6, 200); break;
      case "-": case "_": cam.flyTo(cam.x, cam.y, cam.scale / 1.6, 200); break;
      case "0": frameSpain(true); break;
      case "l": case "L": togglePicker(); break;
      case "r": case "R": state.showRes = !state.showRes; syncUi(); resPicker.refresh(); break;
      case "m": case "M": setMinimap(mmWrap.hidden); break;
      case "?": help.open(); break;
      default:
        if (/^[1-6]$/.test(e.key)) {
          const quick = [null, "density", "growth", "income", "unemployment", "age"];
          setLens(quick[+e.key - 1]);
        }
        return;
    }
    dirty = true;
    scheduleHash();
  });

  // ---- share
  const sharePop = $("share-pop");
  function toggleShare() {
    if (!sharePop.hidden) return closeShare();
    sharePop.innerHTML = `<button class="btn" data-act="copy">🔗 Copy link to this view</button><button class="btn" data-act="png">🖼️ Download image</button>`;
    sharePop.hidden = false;
    $("btn-share").setAttribute("aria-expanded", "true");
  }
  function closeShare() { sharePop.hidden = true; $("btn-share").setAttribute("aria-expanded", "false"); }
  sharePop.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-act]");
    if (!b) return;
    writeHash();
    if (b.dataset.act === "copy") {
      try { await navigator.clipboard.writeText(location.href); toast("Link copied"); } catch { toast(location.href); }
    } else {
      canvas.toBlob((blob) => {
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = "espana-strategy-map.png";
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 2000);
      });
    }
    closeShare();
  });

  // ---- URL hash: #@x,y,zoom&lens=id&city=id
  let hashTimer = 0;
  function scheduleHash() { clearTimeout(hashTimer); hashTimer = setTimeout(writeHash, 400); }
  function writeHash() {
    const parts = [`@${Math.round(cam.x)},${Math.round(cam.y)},${cam.scale.toFixed(3)}`];
    if (state.lens) parts.push("lens=" + state.lens.id);
    const s = state.sel;
    if (s) {
      if (s.kind === "city") parts.push("city=" + s.id);
      else if (s.kind === "prov") parts.push("prov=" + s.id);
      else if (s.kind === "ccaa") parts.push("ccaa=" + s.id);
    }
    if (!state.showRes) parts.push("res=0");
    else if (state.resFilter.size) parts.push("res=" + [...state.resFilter].join(","));
    history.replaceState(null, "", "#" + parts.join("&"));
  }
  function readHash() {
    const h = decodeURIComponent(location.hash.slice(1));
    if (!h) return false;
    let framed = false;
    for (const part of h.split("&")) {
      if (part.startsWith("@")) {
        const [x, y, s] = part.slice(1).split(",").map(Number);
        if ([x, y, s].every(Number.isFinite)) { cam.x = x; cam.y = y; cam.scale = s; cam.clamp(); framed = true; }
      } else {
        const [k, v] = part.split("=");
        if (k === "lens" && D.lensById.has(v)) setLens(v);
        else if (k === "city" && D.cityById.has(v)) select({ kind: "city", id: v });
        else if (k === "prov" && D.provById.has(v)) select({ kind: "prov", id: v });
        else if (k === "ccaa" && D.ccaaById.has(v)) select({ kind: "ccaa", id: v });
        else if (k === "res" && v === "0") state.showRes = false;
        else if (k === "res") for (const t of v.split(",")) if (D.resTypes.has(t)) state.resFilter.add(t);
      }
    }
    return framed;
  }

  if (!readHash()) frameSpain(false);
  syncUi();
  renderLegend(D, state.lens, null);
  $("loading").hidden = true;
  dirty = true;
  window.esciv = { D, cam, layer, state, select, setLens };
}

main().catch((err) => {
  console.error(err);
  const el = $("loading");
  el.hidden = false;
  el.textContent = "Could not load the map data: " + err.message + ". Serve this folder over HTTP (e.g. python3 -m http.server).";
});
