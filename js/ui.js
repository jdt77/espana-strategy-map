// DOM user interface: top bar, tooltip, detail panels, lenses, search, almanac, help, minimap.
import {
  esc, fmtInt, fmtShort, fmtEur, fmtEurShort, fmtPct, fmtPctSigned, fmtYears, fmtFloat, fmtKm2, fmtLens, fmtYield,
  isNum, norm, ordinal, rampColor, hexToRgb, rgbStr, lensT,
} from "./format.js";

const $ = (id) => document.getElementById(id);

// --- top bar ---------------------------------------------------------------------------------------------------
export function renderTopbar(D, onYield) {
  const el = $("yields");
  const n = D.nation.nation;
  el.innerHTML = D.nation.yields
    .map((y) => `<button class="yield" data-y="${y.key}" title="${esc(y.label)}: ${esc(y.description)}">
      <span class="y-dot" style="background:${y.color}"></span><span class="y-emoji">${y.emoji}</span>
      <span class="y-val">${fmtYield(y.key, n.yields[y.key])}</span><span class="y-lbl">${esc(y.label)}</span></button>`)
    .join("") +
    `<span class="yield pop" title="Registered residents, Padrón ${D.nation.year}"><span class="y-emoji">👥</span><span class="y-val">${fmtShort(n.population, 2)}</span><span class="y-lbl">People</span></span>`;
  el.querySelectorAll("button.yield").forEach((b) => b.addEventListener("click", () => onYield(b.dataset.y)));
  $("turn").innerHTML = `<span class="turn-lbl">Turn</span> <b>${D.nation.year}</b> <span class="turn-ad">AD</span>`;
  $("turn").title = `Population: Padrón 1 Jan ${D.nation.year} · Jobs: Census ${D.nation.census_year} · Income: ADRH ${D.nation.adrh_year} · GDP: ${D.nation.gdp_year}`;
}

// --- tooltip ---------------------------------------------------------------------------------------------------
const tip = () => $("tooltip");
export function showTooltip(html, x, y) {
  const t = tip();
  t.innerHTML = html;
  t.hidden = false;
  const r = t.getBoundingClientRect();
  let tx = x + 16, ty = y + 16;
  if (tx + r.width > innerWidth - 8) tx = x - r.width - 16;
  if (ty + r.height > innerHeight - 8) ty = y - r.height - 12;
  t.style.transform = `translate(${Math.max(6, tx)}px, ${Math.max(46, ty)}px)`;
}
export const hideTooltip = () => { tip().hidden = true; };

export function cellTooltip(D, i, lens) {
  const { P, world } = D;
  const w = P.water[i];
  let html = "";
  if (w > 0) {
    const t = world.tables.water[w];
    html += `<div class="tt-title">${esc(t.name)}</div>`;
    if (w === 1 || w === 2) html += `<div class="tt-row">Depth ≈ ${fmtInt(Math.max(0, -P.elev[i]))} m</div>`;
    if (w === 3 && P.muni[i] >= 0) html += `<div class="tt-row">${esc(world.munis[P.muni[i]].name)}</div>`;
    return html;
  }
  if (!P.isSpain[i]) {
    const c = world.countries[P.country[i]];
    html += `<div class="tt-title">${esc(c ? c.name : "Foreign land")}</div><div class="tt-row muted">${esc(world.tables.relief[P.relief[i]].name)} · ${fmtInt(P.elev[i])} m</div>`;
    return html;
  }
  const cov = world.tables.cover[P.cover[i]];
  const rel = world.tables.relief[P.relief[i]];
  const m = P.muni[i] >= 0 ? world.munis[P.muni[i]] : null;
  const pr = P.prov[i] >= 0 ? world.provinces[P.prov[i]] : null;
  const cc = P.ccaa[i] >= 0 ? world.communities[P.ccaa[i]] : null;
  html += `<div class="tt-title"><span class="sw" style="background:${cov.color || "#888"}"></span>${esc(cov.name)}${rel.id ? ` · ${esc(rel.name)}` : ""}</div>`;
  html += `<div class="tt-row muted">${fmtInt(P.elev[i])} m above sea level</div>`;
  const river = P.riverOf.get(i);
  if (river) html += `<div class="tt-row river">〰 River ${esc(river.name)}</div>`;
  if (m) html += `<div class="tt-row">${esc(m.name)}</div>`;
  if (pr) html += `<div class="tt-row muted">${esc(pr.name)}${cc ? " · " + esc(cc.name) : ""}</div>`;
  if (lens) {
    const v = lens.values[i];
    html += `<div class="tt-lens">${lens.emoji} ${esc(lens.name)}: <b>${esc(fmtLens(lens, v))}</b></div>`;
  }
  return html;
}

export function cityTooltip(D, c) {
  const ys = D.nation.yields.map((y) => `<span class="tt-y" style="--yc:${y.color}">${y.emoji} ${fmtYield(y.key, c.yields[y.key])}</span>`).join("");
  return `<div class="tt-title">${esc(c.full)}</div><div class="tt-row">${fmtInt(c.population)} residents${isNum(c.growth) ? ` · <span class="${c.growth < 0 ? "neg" : "pos"}">${fmtPctSigned(c.growth)}</span> since ${c.growth_years[0]}` : ""}</div><div class="tt-yields">${ys}</div><div class="tt-row muted">Click for details</div>`;
}

export function resourceTooltip(D, it) {
  const t = D.resTypes.get(it.type);
  const val = isNum(it.value) ? (t.unit === "MW" ? fmtInt(it.value) + " MW" : t.unit === "passengers/yr" ? fmtShort(it.value) + " passengers" :
    t.unit === "hotel nights/yr" ? fmtShort(it.value) + " hotel nights" : t.unit === "m" ? fmtInt(it.value) + " m" :
    t.unit === "students" ? "" :
    t.unit.startsWith("%") ? it.value + "% of land" : t.unit === "founded" || t.unit === "year inscribed" ? "" : fmtInt(it.value)) : "";
  return `<div class="tt-title">${t.emoji} ${esc(it.name)}</div><div class="tt-row muted">${esc(t.name)}</div>${val ? `<div class="tt-row">${esc(val)}</div>` : ""}${it.detail ? `<div class="tt-row muted">${esc(it.detail)}</div>` : ""}`;
}

// --- panels ----------------------------------------------------------------------------------------------------
function sparkline(series, w = 150, h = 34, color = "#f2d16b") {
  const ys = Object.keys(series).sort();
  if (ys.length < 2) return "";
  const vals = ys.map((y) => series[y]);
  const lo = Math.min(...vals), hi = Math.max(...vals);
  const pts = vals.map((v, k) => `${((k / (vals.length - 1)) * (w - 4) + 2).toFixed(1)},${(h - 3 - ((v - lo) / (hi - lo || 1)) * (h - 8)).toFixed(1)}`);
  return `<svg class="spark" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" aria-hidden="true"><polyline points="${pts.join(" ")}" fill="none" stroke="${color}" stroke-width="2" stroke-linejoin="round"/><circle cx="${pts[pts.length - 1].split(",")[0]}" cy="${pts[pts.length - 1].split(",")[1]}" r="2.6" fill="${color}"/></svg><div class="spark-axis"><span>${ys[0]}</span><span>${ys[ys.length - 1]}</span></div>`;
}

function rankTxt(r, of) {
  return isNum(r) ? `<span class="rank" title="Rank ${r} of ${of}">#${r}</span>` : "";
}

function yieldTiles(D, yields, ranks, of) {
  return `<div class="yield-grid">${D.nation.yields.map((y) => `<div class="ytile" style="--yc:${y.color}" title="${esc(y.description)}">
    <div class="ytile-top"><span class="ytile-emoji">${y.emoji}</span>${rankTxt(ranks?.[y.key], of)}</div>
    <div class="ytile-val">${fmtYield(y.key, yields?.[y.key])}</div><div class="ytile-lbl">${esc(y.label)}</div></div>`).join("")}</div>`;
}

function statRows(rows) {
  return `<dl class="stats">${rows.filter((r) => r).map(([k, v, hint]) => `<div class="stat"${hint ? ` title="${esc(hint)}"` : ""}><dt>${esc(k)}</dt><dd>${v}</dd></div>`).join("")}</dl>`;
}

const SECTION_COLORS = {
  A: "#7fbf3f", B: "#8a6a4a", C: "#d9823b", D: "#e8b84a", E: "#6aa6a0", F: "#c26a3a", G: "#5b8fd6", H: "#6a7fb0",
  I: "#e06c8a", J: "#4fb0e0", K: "#9a7ad6", L: "#b39a6a", M: "#5fa8e0", N: "#8a8a9a", O: "#a0a0b8", P: "#7ac0a0",
  Q: "#e08a6a", R: "#c06cd6", S: "#9aa07a", T: "#7a7a7a", U: "#555",
};

function jobsBar(D, jobs, total) {
  if (!jobs || !total) return "";
  const entries = Object.entries(jobs).filter(([, v]) => v > 0).sort((a, b) => b[1] - a[1]);
  const bar = entries.map(([s, v]) => `<span style="width:${((v / total) * 100).toFixed(2)}%;background:${SECTION_COLORS[s] || "#888"}" title="${esc(D.nation.sections[s])}: ${fmtInt(v)} (${fmtPct(v / total)})"></span>`).join("");
  const top = entries.slice(0, 6).map(([s, v]) => `<li><span class="sw" style="background:${SECTION_COLORS[s]}"></span>${esc(D.nation.sections[s])}<b>${fmtPct(v / total)}</b></li>`).join("");
  return `<h4>Employed residents by sector <span class="muted">· Census ${D.nation.census_year}</span></h4><div class="jobs-bar">${bar}</div><ul class="jobs-top">${top}</ul>`;
}

function epaBar(D, sectors) {
  if (!sectors || !sectors.Total) return "";
  const names = D.nation.epa_sector_names;
  const colors = { Agricultura: "#7fbf3f", Industria: "#d9823b", "Construcción": "#c26a3a", Servicios: "#5b8fd6" };
  const keys = ["Agricultura", "Industria", "Construcción", "Servicios"].filter((k) => sectors[k]);
  const bar = keys.map((k) => `<span style="width:${((sectors[k] / sectors.Total) * 100).toFixed(2)}%;background:${colors[k]}" title="${names[k]}: ${fmtInt(sectors[k])}"></span>`).join("");
  const leg = keys.map((k) => `<li><span class="sw" style="background:${colors[k]}"></span>${names[k]}<b>${fmtPct(sectors[k] / sectors.Total)}</b></li>`).join("");
  return `<h4>Jobs by sector <span class="muted">· EPA, avg ${esc(D.nation.epa_quarters[0])}–${esc(D.nation.epa_quarters.at(-1))}</span></h4><div class="jobs-bar">${bar}</div><ul class="jobs-top cols2">${leg}</ul>`;
}

function head(title, sub, color, badge, extra = "") {
  return `<header class="p-head" style="--cc:${color}"><div class="p-crest" aria-hidden="true"></div><div class="p-titles"><h2>${esc(title)}</h2><div class="p-sub">${sub}</div>${badge ? `<div class="p-badge">${badge}</div>` : ""}</div><button class="icon-btn p-close" data-close aria-label="Close">✕</button>${extra}</header>`;
}

const CAP_LABEL = { national: "★ Capital of Spain", regional: "★ Regional capital", provincial: "◆ Provincial capital" };

export function cityPanel(D, c) {
  const prov = D.provById.get(c.province);
  const cc = D.ccaaById.get(c.ccaa);
  const of = c.ranks.of;
  const peers = (c.peers || []).map((id) => D.cityById.get(id)).filter(Boolean);
  const density = c.area_km2 ? c.population / c.area_km2 : null;
  const where = cc.provinces.length > 1 ? `<a data-prov="${prov.id}">${esc(prov.name)}</a> · <a data-ccaa="${cc.id}">${esc(cc.name)}</a>` : `<a data-ccaa="${cc.id}">${esc(cc.full)}</a>`;
  let html = head(c.name, where, cc.color,
    c.capital === "regional" && c.id === "28079" ? CAP_LABEL.national : CAP_LABEL[c.capital] || "");
  if (c.full !== c.name) html += `<div class="p-full">${esc(c.full)}</div>`;
  html += `<section class="p-hero"><div><div class="big">${fmtInt(c.population)}</div><div class="lbl">residents · Padrón ${D.nation.year} ${rankTxt(c.ranks.population, of)}</div>
    <div class="lbl">${isNum(c.growth) ? `<span class="${c.growth < 0 ? "neg" : "pos"}">${fmtPctSigned(c.growth)}</span> since ${c.growth_years[0]} ${rankTxt(c.ranks.growth, of)}` : ""}</div></div>
    <div class="p-spark">${sparkline(c.pop_series, 150, 34, cc.color)}</div></section>`;
  html += `<section>${yieldTiles(D, c.yields, c.ranks, of)}<div class="muted small">Ranks among the ${of} cities of ${fmtShort(D.nation.city_min_pop)}+ residents.</div></section>`;
  html += `<section>${statRows([
    ["Net income per person", fmtEur(c.income) + " " + rankTxt(c.ranks.income, of), `ADRH ${D.nation.adrh_year}`],
    ["Net income per household", fmtEur(c.income_household), `ADRH ${D.nation.adrh_year}`],
    ["Unemployment", fmtPct(c.unemployment), `Census ${D.nation.census_year}: unemployed ÷ labour force, 16+`],
    ["Higher education", fmtPct(c.degrees), "Adults 25+ whose highest level is higher education"],
    ["Average age", fmtYears(c.age)],
    ["Aged 65+", fmtPct(c.over65)],
    ["Foreign nationals", fmtPct(c.foreign)],
    ["Inequality (Gini)", fmtFloat(c.gini, 1)],
    c.hotel_nights ? ["Hotel nights (2025)", fmtShort(c.hotel_nights), "INE Hotel Occupancy Survey, overnight stays in hotels"] : null,
    ["Municipal area", fmtKm2(c.area_km2)],
    ["Density", isNum(density) ? fmtInt(density) + " / km²" : "—"],
  ])}</section>`;
  html += `<section>${jobsBar(D, c.jobs, c.employed)}</section>`;
  if (peers.length) html += `<section><h4>Similar cities <span class="muted">· size and job mix</span></h4><div class="chips">${peers.map((p) => `<button class="chip" data-city="${p.id}">${esc(p.name)} <span class="muted">${fmtShort(p.population)}</span></button>`).join("")}</div></section>`;
  html += `<footer class="p-foot">INE code ${c.id} · Sources: INE Padrón, Census, ADRH. <a data-pedia="yields">How yields work</a></footer>`;
  return html;
}

export function provincePanel(D, p) {
  const cc = D.ccaaById.get(p.ccaa);
  const of = p.ranks.of;
  const cap = p.capital ? D.cityById.get(p.capital) : null;
  const cities = D.cities.filter((c) => c.province === p.id).slice(0, 8);
  let html = head(p.name, `Province · <a data-ccaa="${cc.id}">${esc(cc.full)}</a>`, cc.color, cap ? `Capital: <a data-city="${cap.id}">${esc(cap.name)}</a>` : "");
  html += `<section class="p-hero"><div><div class="big">${fmtInt(p.population)}</div><div class="lbl">residents ${rankTxt(p.ranks.population, of)}</div>
    <div class="lbl">${isNum(p.growth) ? `<span class="${p.growth < 0 ? "neg" : "pos"}">${fmtPctSigned(p.growth)}</span> since ${p.growth_years[0]}` : ""}</div></div><div class="p-spark">${sparkline(p.pop_series, 150, 34, cc.color)}</div></section>`;
  html += `<section>${yieldTiles(D, p.yields, p.ranks, of)}<div class="muted small">Ranks among Spain's ${of} provinces.</div></section>`;
  html += `<section>${statRows([
    [`GDP ${p.gdp_year || ""}`, fmtEurShort(p.gdp) + " " + rankTxt(p.ranks.gdp, of), "INE Regional Accounts, current prices"],
    ["GDP per person", fmtEur(p.gdp_per_capita) + " " + rankTxt(p.ranks.gdp_per_capita, of)],
    ["Unemployment (EPA)", fmtPct(p.unemployment) + " " + rankTxt(p.ranks.unemployment, of), "Labour Force Survey, average of the last four quarters"],
    ["Net income per person", fmtEur(p.income)],
    ["Density", isNum(p.density) ? fmtInt(p.density) + " / km²" : "—"],
    ["Area", fmtKm2(p.area_km2)],
    ["Municipalities", fmtInt(p.municipalities)],
    ["Average age", fmtYears(p.age)],
    ["Aged 65+", fmtPct(p.over65)],
    ["Foreign nationals", fmtPct(p.foreign)],
    ["Higher education", fmtPct(p.degrees)],
  ])}</section>`;
  html += `<section>${epaBar(D, p.epa_sectors)}</section>`;
  if (cities.length) html += `<section><h4>Largest cities</h4><ol class="list">${cities.map((c) => `<li><a data-city="${c.id}">${esc(c.name)}</a><span>${fmtInt(c.population)}</span></li>`).join("")}</ol></section>`;
  return html;
}

export function communityPanel(D, c) {
  const of = c.ranks.of;
  const cap = c.capital ? D.cityById.get(c.capital) : null;
  const provs = c.provinces.map((id) => D.provById.get(id)).filter(Boolean);
  const cities = D.cities.filter((x) => x.ccaa === c.id).slice(0, 8);
  let html = head(c.full, `Autonomous ${c.id === "18" || c.id === "19" ? "city" : "community"}`, c.color, cap ? `Capital: <a data-city="${cap.id}">${esc(cap.name)}</a>` : "");
  html += `<section class="p-hero"><div><div class="big">${fmtInt(c.population)}</div><div class="lbl">residents ${rankTxt(c.ranks.population, of)}</div>
    <div class="lbl">${isNum(c.growth) ? `<span class="${c.growth < 0 ? "neg" : "pos"}">${fmtPctSigned(c.growth)}</span> since ${c.growth_years[0]}` : ""}</div></div><div class="p-spark">${sparkline(c.pop_series, 150, 34, c.color)}</div></section>`;
  html += `<section>${yieldTiles(D, c.yields, c.ranks, of)}<div class="muted small">Ranks among the ${of} communities and autonomous cities.</div></section>`;
  html += `<section>${statRows([
    [`GDP ${c.gdp_year || ""}`, fmtEurShort(c.gdp) + " " + rankTxt(c.ranks.gdp, of)],
    ["GDP per person", fmtEur(c.gdp_per_capita) + " " + rankTxt(c.ranks.gdp_per_capita, of)],
    ["Unemployment (EPA)", fmtPct(c.unemployment) + " " + rankTxt(c.ranks.unemployment, of)],
    ["Net income per person", fmtEur(c.income)],
    ["Density", isNum(c.density) ? fmtInt(c.density) + " / km²" : "—"],
    ["Area", fmtKm2(c.area_km2)],
    ["Municipalities", fmtInt(c.municipalities)],
    ["Average age", fmtYears(c.age)],
    ["Foreign nationals", fmtPct(c.foreign)],
  ])}</section>`;
  html += `<section>${epaBar(D, c.epa_sectors)}</section>`;
  if (provs.length > 1) html += `<section><h4>Provinces</h4><div class="chips">${provs.map((p) => `<button class="chip" data-prov="${p.id}">${esc(p.name)} <span class="muted">${fmtShort(p.population)}</span></button>`).join("")}</div></section>`;
  if (cities.length) html += `<section><h4>Largest cities</h4><ol class="list">${cities.map((x) => `<li><a data-city="${x.id}">${esc(x.name)}</a><span>${fmtInt(x.population)}</span></li>`).join("")}</ol></section>`;
  return html;
}

export function nationPanel(D, yieldKey) {
  const n = D.nation.nation;
  const y = D.nation.yields.find((v) => v.key === yieldKey) || D.nation.yields[0];
  const top = D.cities.filter((c) => isNum(c.yields[y.key])).sort((a, b) => b.yields[y.key] - a.yields[y.key]).slice(0, 12);
  const perCap = (c) => c.yields[y.key] / c.population;
  const topPc = D.cities.filter((c) => isNum(c.yields[y.key]) && c.population >= 50000).sort((a, b) => perCap(b) - perCap(a)).slice(0, 8);
  const tabs = D.nation.yields.map((v) => `<button class="tab${v.key === y.key ? " on" : ""}" data-yield="${v.key}" style="--yc:${v.color}">${v.emoji} ${esc(v.label)}</button>`).join("");
  let html = head("España", "Kingdom of Spain · national report", "#c9a45c", "");
  html += `<section class="p-hero"><div><div class="big">${fmtInt(n.population)}</div><div class="lbl">residents · Padrón ${D.nation.year}</div><div class="lbl">${isNum(n.growth) ? `<span class="${n.growth < 0 ? "neg" : "pos"}">${fmtPctSigned(n.growth)}</span> since ${n.growth_years[0]}` : ""}</div></div><div class="p-spark">${sparkline(n.pop_series, 150, 34)}</div></section>`;
  html += `<section>${yieldTiles(D, n.yields, null, 0)}</section>`;
  html += `<section>${statRows([
    [`GDP ${D.nation.gdp_year || ""}`, fmtEurShort(n.gdp)],
    ["GDP per person", fmtEur(n.gdp_per_capita)],
    ["Unemployment (EPA)", fmtPct(n.unemployment)],
    ["Net income per person", fmtEur(n.income)],
    ["Municipalities", fmtInt(n.municipalities)],
    ["Average age", fmtYears(n.age)],
    ["Foreign nationals", fmtPct(n.foreign)],
    ["Higher education", fmtPct(n.degrees)],
  ])}</section>`;
  html += `<section><div class="tabs">${tabs}</div><p class="muted small">${esc(y.description)}</p>
    <h4>Top cities</h4><ol class="list">${top.map((c) => `<li><a data-city="${c.id}">${esc(c.name)}</a><span>${fmtYield(y.key, c.yields[y.key])}</span></li>`).join("")}</ol>
    <h4>Most per resident <span class="muted">· cities of 50k+</span></h4><ol class="list">${topPc.map((c) => `<li><a data-city="${c.id}">${esc(c.name)}</a><span>${y.key === "gold" ? fmtEur(perCap(c)) : fmtPct(perCap(c))}</span></li>`).join("")}</ol></section>`;
  html += `<section>${epaBar(D, n.epa_sectors)}</section>`;
  return html;
}

export function resourcePanel(D, it) {
  const t = D.resTypes.get(it.type);
  const prov = it.province ? D.provById.get(it.province) : null;
  const same = D.resources.items.filter((r) => r.type === it.type && isNum(r.value)).sort((a, b) => b.value - a.value);
  const pos = same.indexOf(it);
  let html = head(it.name, `${t.emoji} ${esc(t.name)}${prov ? ` · <a data-prov="${prov.id}">${esc(prov.name)}</a>` : ""}`, t.color, "");
  html += `<section>${resourceTooltip(D, it).replace(/tt-title/g, "hidden")}${it.name_en && it.name_en !== it.name ? `<p class="muted">${esc(it.name_en)}</p>` : ""}
    ${pos >= 0 && !["founded", "year inscribed"].includes(t.unit) ? `<p>${ordinal(pos + 1)} of ${same.length} on this map.</p>` : ""}
    <p class="muted small">${esc(t.description)}</p>${it.wikidata ? `<p><a href="https://www.wikidata.org/wiki/${esc(it.wikidata)}" target="_blank" rel="noopener">Wikidata ${esc(it.wikidata)} ↗</a></p>` : ""}</section>`;
  return html;
}

// --- lenses ----------------------------------------------------------------------------------------------------
const QUICK = ["density", "growth", "income", "unemployment", "age"];

export function initLenses(D, onPick) {
  const dock = $("lens-quick");
  const lensById = D.lensById;
  const quick = [{ id: null, emoji: "🗺️", name: "Terrain" }, ...QUICK.map((id) => lensById.get(id)).filter(Boolean)];
  dock.innerHTML = quick.map((l) => `<button class="lens-btn" data-lens="${l.id ?? ""}" title="${esc(l.name)}" aria-pressed="false"><span class="lb-emoji">${l.emoji}</span><span class="lb-name">${esc(l.name)}</span></button>`).join("");
  dock.querySelectorAll("[data-lens]").forEach((b) => b.addEventListener("click", () => onPick(b.dataset.lens || null)));
  const more = $("btn-lenses");
  more.innerHTML = `<span class="lb-emoji">🔍</span><span class="lb-name">More</span>`;
  const picker = $("lens-picker");
  picker.innerHTML = D.lenses.groups.map((g) => {
    const ls = D.lenses.lenses.filter((l) => l.group === g.id);
    if (!ls.length) return "";
    return `<div class="lp-group"><h4>${esc(g.name)}</h4><div class="lp-items">${ls.map((l) => `<button class="lp-item" data-lens="${l.id}" title="${esc(l.description)}"><span>${l.emoji}</span>${esc(l.name)}</button>`).join("")}</div></div>`;
  }).join("") + `<div class="lp-group"><h4>Map</h4><div class="lp-items"><button class="lp-item" data-lens=""><span>🗺️</span>Terrain</button></div></div>`;
  picker.querySelectorAll("[data-lens]").forEach((b) => b.addEventListener("click", () => { onPick(b.dataset.lens || null); togglePicker(false); }));
  more.addEventListener("click", () => togglePicker());
  const resBtn = $("btn-res");
  resBtn.hidden = false;
  resBtn.innerHTML = `<span class="lb-emoji">💎</span><span class="lb-name">Resources</span>`;
  return {
    sync(lensId, showRes) {
      dock.querySelectorAll("[data-lens]").forEach((b) => b.setAttribute("aria-pressed", String((b.dataset.lens || null) === lensId)));
      picker.querySelectorAll("[data-lens]").forEach((b) => b.classList.toggle("on", (b.dataset.lens || null) === lensId));
      const inQuick = lensId == null || QUICK.includes(lensId);
      more.setAttribute("aria-pressed", String(!inQuick));
      more.querySelector(".lb-name").textContent = inQuick ? "More" : lensById.get(lensId).name;
      more.querySelector(".lb-emoji").textContent = inQuick ? "🔍" : lensById.get(lensId).emoji;
      resBtn.setAttribute("aria-pressed", String(showRes));
    },
  };
}

export function initResourcePicker(D, state, onChange) {
  const el = $("res-picker");
  const cats = [["wonder", "Wonders"], ["energy", "Energy"], ["transport", "Transport"], ["knowledge", "Knowledge"],
    ["economy", "Economy"], ["nature", "Nature"], ["land", "Land"], ["mineral", "Minerals"]];
  const render = () => {
    const f = state.resFilter;
    el.innerHTML = `<div class="rp-head"><label class="rp-switch"><input type="checkbox" data-act="show"${state.showRes ? " checked" : ""}> Show resources <kbd>R</kbd></label>
      <button class="chip" data-act="all">Show every type</button></div>
      <p class="muted small">Pick types to see all of them at any zoom; with none picked, markers appear as you zoom in.</p>` +
      cats.map(([cat, name]) => {
        const ts = D.resources.types.filter((t) => t.category === cat);
        if (!ts.length) return "";
        return `<div class="lp-group"><h4>${esc(name)}</h4><div class="lp-items">${ts.map((t) => `<button class="lp-item${f.has(t.id) ? " on" : ""}" data-type="${t.id}" title="${esc(t.description)}"><span>${t.emoji}</span>${esc(t.name)} <span class="muted">${t.count}</span></button>`).join("")}</div></div>`;
      }).join("");
  };
  el.addEventListener("click", (e) => {
    const b = e.target.closest("[data-type],[data-act]");
    if (!b) return;
    if (b.dataset.type) {
      const t = b.dataset.type;
      if (state.resFilter.has(t)) state.resFilter.delete(t);
      else state.resFilter.add(t);
      state.showRes = true;
    } else if (b.dataset.act === "all") {
      state.resFilter.clear();
      state.showRes = true;
    } else if (b.dataset.act === "show") {
      state.showRes = b.checked;
    }
    render();
    onChange();
  });
  return {
    toggle(force) {
      const open = force ?? el.hidden;
      if (open) render();
      el.hidden = !open;
      $("btn-res").setAttribute("aria-expanded", String(open));
    },
    refresh: render,
  };
}

export function togglePicker(force) {
  const p = $("lens-picker");
  const open = force ?? p.hidden;
  p.hidden = !open;
  $("btn-lenses").setAttribute("aria-expanded", String(open));
}

export function renderLegend(D, lens, hoverValue) {
  const el = $("legend");
  if (!lens) {
    el.hidden = true;
    return;
  }
  el.hidden = false;
  const stops = lens.ramp.map((c, k) => `${c} ${((k / (lens.ramp.length - 1)) * 100).toFixed(0)}%`).join(",");
  const [lo, hi] = lens.domain;
  const mid = lens.scale === "log" ? Math.sqrt(Math.max(lo, 1e-6) * hi) : (lo + hi) / 2;
  let marker = "";
  if (isNum(hoverValue)) {
    const t = Math.max(0, Math.min(1, lensT(lens, hoverValue)));
    marker = `<div class="lg-marker" style="left:${(t * 100).toFixed(1)}%"><span>${esc(fmtLens(lens, hoverValue))}</span></div>`;
  }
  el.innerHTML = `<div class="lg-title">${lens.emoji} ${esc(lens.name)} <button class="icon-btn lg-info" data-pedia="lens:${lens.id}" title="About this lens">ⓘ</button></div>
    <div class="lg-unit">${esc(lens.unit)}</div>
    <div class="lg-bar" style="background:linear-gradient(90deg,${stops})">${marker}</div>
    <div class="lg-ticks"><span>${esc(fmtLens(lens, lo))}${lens.scale === "diverging" ? "" : " or less"}</span><span>${esc(fmtLens(lens, mid))}</span><span>${esc(fmtLens(lens, hi))}+</span></div>
    <div class="lg-nodata"><span class="sw" style="background:rgb(70,70,78)"></span> no data</div>`;
}

// --- search ----------------------------------------------------------------------------------------------------
export function initSearch(D, onPick) {
  const input = $("search-input");
  const box = $("search-results");
  const entries = [
    ...D.cities.map((c) => ({ kind: "city", id: c.id, name: c.name, full: c.full, sub: `${D.provById.get(c.province).name} · ${fmtShort(c.population)}`, weight: c.population })),
    ...D.provinces.map((p) => ({ kind: "prov", id: p.id, name: p.name, full: p.name, sub: "Province", weight: p.population * 2 })),
    ...D.communities.map((c) => ({ kind: "ccaa", id: c.id, name: c.name, full: c.full, sub: "Autonomous community", weight: c.population * 3 })),
    ...D.resources.items.filter((r) => ["wonder", "nuclear", "airport", "university", "peak", "tourism"].includes(r.type))
      .map((r) => ({ kind: "res", id: D.resources.items.indexOf(r), name: r.name, full: r.name_en || r.name, sub: D.resTypes.get(r.type).name, weight: 1 })),
  ].map((e) => ({ ...e, key: norm(e.name + " " + e.full) }));
  let results = [];
  let sel = 0;
  const close = () => { box.hidden = true; input.setAttribute("aria-expanded", "false"); };
  const render = () => {
    box.innerHTML = results.map((r, k) => `<div class="sr${k === sel ? " on" : ""}" role="option" data-k="${k}"><span class="sr-kind">${r.kind === "city" ? "🏙️" : r.kind === "prov" ? "🗺️" : r.kind === "ccaa" ? "🏳️" : "💎"}</span><span class="sr-name">${esc(r.name)}</span><span class="sr-sub">${esc(r.sub)}</span></div>`).join("") || `<div class="sr muted">No match</div>`;
    box.hidden = false;
    input.setAttribute("aria-expanded", "true");
    box.querySelectorAll("[data-k]").forEach((el) => el.addEventListener("mousedown", (e) => { e.preventDefault(); pick(+el.dataset.k); }));
  };
  const pick = (k) => {
    const r = results[k];
    if (!r) return;
    close();
    input.value = "";
    input.blur();
    onPick(r);
  };
  input.addEventListener("input", () => {
    const q = norm(input.value.trim());
    if (!q) return close();
    results = entries.filter((e) => e.key.includes(q)).map((e) => ({ e, s: (norm(e.name).startsWith(q) ? 2 : e.key.split(/[\s/-]/).some((w) => w.startsWith(q)) ? 1 : 0) * 1e9 + Math.log10(e.weight + 1) + (e.kind === "city" ? 1 : 0) })).sort((a, b) => b.s - a.s).slice(0, 9).map((x) => x.e);
    sel = 0;
    render();
  });
  input.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown") { sel = Math.min(results.length - 1, sel + 1); render(); e.preventDefault(); }
    else if (e.key === "ArrowUp") { sel = Math.max(0, sel - 1); render(); e.preventDefault(); }
    else if (e.key === "Enter") pick(sel);
    else if (e.key === "Escape") { close(); input.blur(); }
  });
  input.addEventListener("blur", () => setTimeout(close, 120));
  return { focus: () => input.focus() };
}

// --- almanac ---------------------------------------------------------------------------------------------------
export function initPedia(D) {
  const modal = $("pedia");
  const nav = $("pedia-nav");
  const body = $("pedia-body");
  const pages = [
    ["about", "About this map"], ["yields", "Yields"], ["lenses", "Lenses"], ["terrain", "Terrain"],
    ["resources", "Resources"], ["regions", "Communities"], ["sources", "Sources"],
  ];
  nav.innerHTML = pages.map(([id, t]) => `<button data-page="${id}">${esc(t)}</button>`).join("");
  const srcById = new Map(D.sources.map((s) => [s.id, s]));
  const srcLink = (id) => (srcById.get(id) ? `<a data-page="sources" data-src="${id}">${esc(srcById.get(id).publisher.split(" (")[0].split(";")[0])}</a>` : esc(id));
  const content = {
    about: () => `<h2>Spain as a strategy-game map</h2>
      <p>The real Spain, drawn like a 4X strategy map. Every hex is about ${fmtInt(D.world.hex_area_km2)} km² (${(D.world.grid.radius / 5).toFixed(0)} km from centre to corner): its terrain comes from CORINE land cover and a digital elevation model, its borders from the IGN's municipal boundaries, and every number from official statistics, mostly INE.</p>
      <p><b>Cities</b> are the ${D.cities.length} municipalities with at least ${fmtInt(D.nation.city_min_pop)} residents, plus every provincial capital. Their banners show the population and, close up, the five <a data-page="yields">yields</a>. The coloured borders are the 17 autonomous communities and 2 autonomous cities; dashed lines are provinces.</p>
      <p><b>Lenses</b> recolour the land by one statistic. Spain publishes most of them per municipality; a hex shows the population-weighted mix of the municipalities it covers.</p>
      <p>The Canary Islands are drawn in an inset to the south-west of the peninsula, at the same scale. Ceuta and Melilla, too small for a hex of their own, each get the hex they sit in.</p>
      <h3>Controls</h3><p>Drag to pan, scroll or pinch to zoom, click a city, a region or a resource. Press <kbd>L</kbd> for lenses, <kbd>/</kbd> to search, <kbd>?</kbd> for all shortcuts.</p>
      <p class="muted small">Vintages: Padrón ${D.nation.year} · Census ${D.nation.census_year} · ADRH ${D.nation.adrh_year} · GDP ${D.nation.gdp_year} (provinces ${D.nation.gdp_province_year}) · EPA ${esc(D.nation.epa_quarters.join(", "))}.</p>`,
    yields: () => `<h2>Yields</h2><p>Strategy games give each city yields. Here they are real counts for the municipality:</p>${D.nation.yields.map((y) => `<h3 style="color:${y.color}">${y.emoji} ${esc(y.label)}</h3><p>${esc(y.description)}</p>`).join("")}
      <p class="muted small">Census counts cover municipalities of 500+ inhabitants (about 97% of the population); national and regional totals add those up.</p>`,
    lenses: () => `<h2>Lenses</h2>${D.lenses.lenses.map((l) => `<h3 id="lens-${l.id}">${l.emoji} ${esc(l.name)} <span class="muted small">${esc(l.unit)}</span></h3><p>${esc(l.description)}</p><p class="muted small">Source: ${srcLink(l.source)} · colour range ${esc(fmtLens(l, l.domain[0]))} – ${esc(fmtLens(l, l.domain[1]))}</p>`).join("")}`,
    terrain: () => `<h2>Terrain</h2><h3>Land cover</h3><table class="tbl">${D.world.tables.cover.filter((c) => c.color).map((c) => `<tr><td><span class="sw" style="background:${c.color}"></span>${esc(c.name)}</td><td>${esc(c.rule)}</td></tr>`).join("")}</table>
      <h3>Relief</h3><table class="tbl">${D.world.tables.relief.map((r) => `<tr><td>${esc(r.name)}</td><td>${esc(r.rule)}</td></tr>`).join("")}</table>
      <h3>Water</h3><table class="tbl">${D.world.tables.water.map((r) => `<tr><td>${r.color ? `<span class="sw" style="background:${r.color}"></span>` : ""}${esc(r.name)}</td><td>${esc(r.rule)}</td></tr>`).join("")}</table>`,
    resources: () => `<h2>Resources</h2>${D.resources.types.map((t) => `<h3>${t.emoji} ${esc(t.name)} <span class="muted small">${t.count} on the map</span></h3><p>${esc(t.description)}</p><p class="muted small">Source: ${srcLink(t.source)}</p>`).join("")}`,
    regions: () => `<h2>Autonomous communities</h2><table class="tbl">${D.communities.map((c) => `<tr><td><span class="sw" style="background:${c.color}"></span><a data-ccaa="${c.id}">${esc(c.full)}</a></td><td class="num">${fmtInt(c.population)}</td><td class="num">${fmtEurShort(c.gdp)}</td><td class="num">${fmtPct(c.unemployment)}</td></tr>`).join("")}</table><p class="muted small">Population (Padrón ${D.nation.year}), GDP (${D.nation.gdp_province_year}) and EPA unemployment.</p>`,
    sources: () => `<h2>Sources</h2>${D.sources.map((s) => `<div class="src" id="src-${s.id}"><h3>${esc(s.title)}</h3><p class="muted small">${esc(s.publisher)}${s.table ? ` · table ${esc(s.table)}` : ""} · ${esc(s.license)}</p><p>${esc(s.description)}</p><p class="small">Used for: ${esc((s.used_for || []).join("; "))}</p><p class="small"><a href="${esc(s.homepage)}" target="_blank" rel="noopener">${esc(s.homepage)}</a></p></div>`).join("")}`,
  };
  let lastFocus = null;
  function open(page = "about", anchor) {
    lastFocus = document.activeElement;
    modal.hidden = false;
    nav.querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.page === page));
    body.innerHTML = (content[page] || content.about)();
    body.scrollTop = 0;
    if (anchor) {
      const a = body.querySelector("#" + CSS.escape(anchor));
      if (a) a.scrollIntoView({ block: "start" });
    }
    modal.querySelector(".close").focus();
  }
  function close() {
    modal.hidden = true;
    if (lastFocus) lastFocus.focus();
  }
  nav.addEventListener("click", (e) => {
    const b = e.target.closest("[data-page]");
    if (b) open(b.dataset.page);
  });
  body.addEventListener("click", (e) => {
    const a = e.target.closest("[data-page]");
    if (a) {
      e.preventDefault();
      open(a.dataset.page, a.dataset.src ? "src-" + a.dataset.src : null);
    }
  });
  modal.addEventListener("click", (e) => {
    if (e.target === modal || e.target.closest("[data-close]")) close();
  });
  return { open, close, isOpen: () => !modal.hidden, body };
}

export function initHelp() {
  const modal = $("help");
  const card = modal.querySelector(".help-card");
  card.innerHTML = `<button class="close icon-btn" data-close aria-label="Close help">✕</button><h2 id="help-title">Controls</h2>
    <table class="tbl keys">
    <tr><td>Drag · arrow keys</td><td>Pan</td></tr>
    <tr><td>Scroll · pinch · <kbd>+</kbd> <kbd>−</kbd></td><td>Zoom</td></tr>
    <tr><td>Double-click</td><td>Zoom in on a spot</td></tr>
    <tr><td>Click a city banner</td><td>City details</td></tr>
    <tr><td>Click land</td><td>Province (click again for its community)</td></tr>
    <tr><td><kbd>L</kbd></td><td>Lens picker</td></tr>
    <tr><td><kbd>1</kbd>–<kbd>6</kbd></td><td>Quick lenses (1 = terrain)</td></tr>
    <tr><td><kbd>R</kbd></td><td>Resources on or off</td></tr>
    <tr><td><kbd>/</kbd> or <kbd>Ctrl</kbd>+<kbd>K</kbd></td><td>Search</td></tr>
    <tr><td><kbd>0</kbd></td><td>Whole country</td></tr>
    <tr><td><kbd>M</kbd></td><td>Minimap</td></tr>
    <tr><td><kbd>Esc</kbd></td><td>Close panels</td></tr>
    </table>`;
  const open = () => { modal.hidden = false; card.querySelector(".close").focus(); };
  const close = () => { modal.hidden = true; };
  modal.addEventListener("click", (e) => { if (e.target === modal || e.target.closest("[data-close]")) close(); });
  return { open, close, isOpen: () => !modal.hidden };
}

// --- minimap ---------------------------------------------------------------------------------------------------
export class Minimap {
  constructor(canvas, overview, world, onJump) {
    this.cv = canvas;
    this.ov = overview;
    this.world = world;
    const w = overview.width;
    const h = overview.height;
    const dpr = Math.max(1, window.devicePixelRatio || 1);
    canvas.width = w * dpr;
    canvas.height = h * dpr;
    canvas.style.width = w + "px";
    canvas.style.height = h + "px";
    this.dpr = dpr;
    this.s = w / world.width;
    const jump = (e) => {
      const r = canvas.getBoundingClientRect();
      onJump((e.clientX - r.left) / this.s, (e.clientY - r.top) / this.s);
    };
    let down = false;
    canvas.addEventListener("pointerdown", (e) => { down = true; canvas.setPointerCapture(e.pointerId); jump(e); });
    canvas.addEventListener("pointermove", (e) => { if (down) jump(e); });
    canvas.addEventListener("pointerup", () => { down = false; });
  }

  draw(cam) {
    const g = this.cv.getContext("2d");
    g.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    g.drawImage(this.ov, 0, 0);
    const [x0, y0, x1, y1] = cam.viewRect(0);
    g.strokeStyle = "#f2d16b";
    g.lineWidth = 1.5;
    g.strokeRect(x0 * this.s, y0 * this.s, (x1 - x0) * this.s, (y1 - y0) * this.s);
  }
}

export function toast(msg) {
  const t = $("toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => { t.hidden = true; }, 2200);
}
