// SVG line and (i_d, i_q) grid charts, (live curves, job comparison).
// The Graphs view (graphs/) has its own chart types; this stays the small shared drawer.

import { sv } from "./dom.js";
import { fmt, niceTicks, tickFmt } from "./format.js";

// sequential ramp of the grid chart: the same steps as the |B| map ramp in each theme
const RAMPS = { light: ["#f4f8fd", "#9ec5f0", "#2a78d6", "#14407a", "#0a1f3d"], dark: ["#1d2630", "#173f70", "#2a6fc4", "#6aa5f0", "#dce9fb"] };

function theme() {
  return window.femmTheme ? window.femmTheme.theme() : (document.documentElement.dataset.theme || "light");
}

/** Axes, grid and labels into an svg; returns the data -> pixel maps. */
export function axes(svg, xs, ys, xlabel, ylabel, rightPad) {
  const W = svg.clientWidth || 600, H = svg.clientHeight || 260;
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  const m = { l: 64, r: 14 + (rightPad || 0), t: 10, b: 36 };
  const xt = niceTicks(xs.length ? Math.min(...xs) : 0, xs.length ? Math.max(...xs) : 1, Math.max(3, Math.min(6, Math.floor(W / 90))));
  const yt = niceTicks(ys.length ? Math.min(...ys) : -1, ys.length ? Math.max(...ys) : 1, H < 220 ? 4 : 5);
  const X = (v) => m.l + ((v - xt.lo) / (xt.hi - xt.lo)) * (W - m.l - m.r);
  const Y = (v) => H - m.b - ((v - yt.lo) / (yt.hi - yt.lo)) * (H - m.t - m.b);
  for (const v of yt.ticks) {
    svg.append(sv("line", { class: "grid", x1: m.l, x2: W - m.r, y1: Y(v), y2: Y(v) }));
    svg.append(sv("text", { class: "tick", x: m.l - 6, y: Y(v) + 3, "text-anchor": "end" }, tickFmt(v)));
  }
  for (const v of xt.ticks) svg.append(sv("text", { class: "tick", x: X(v), y: H - m.b + 14, "text-anchor": "middle" }, tickFmt(v)));
  svg.append(sv("line", { class: "axis", x1: m.l, x2: W - m.r, y1: H - m.b, y2: H - m.b }));
  svg.append(sv("line", { class: "axis", x1: m.l, x2: m.l, y1: m.t, y2: H - m.b }));
  svg.append(sv("text", { class: "alabel", x: (m.l + W - m.r) / 2, y: H - 4, "text-anchor": "middle" }, xlabel || ""));
  svg.append(sv("text", { class: "alabel", x: 12, y: (m.t + H - m.b) / 2, "text-anchor": "middle",
    transform: `rotate(-90 12 ${(m.t + H - m.b) / 2})` }, ylabel || ""));
  return { X, Y, W, H, m, xt, yt };
}

/** series: [{pts: [[x, y]], cls, live}] */
export function drawLines(svg, series, xlabel, ylabel) {
  svg.textContent = "";
  const all = series.flatMap((s) => s.pts);
  const a = axes(svg, all.map((p) => p[0]), all.map((p) => p[1]), xlabel, ylabel);
  for (const s of series) {
    if (!s.pts.length) continue;
    svg.append(sv("polyline", { class: "series" + (s.cls ? " " + s.cls : ""), points: s.pts.map((p) => `${a.X(p[0])},${a.Y(p[1])}`).join(" ") }));
    const dots = s.pts.length <= 400;
    s.pts.forEach((p, i) => {
      const last = s.live && i === s.pts.length - 1;
      if (dots || last) svg.append(sv("circle", { class: "pt" + (s.cls ? " " + s.cls : "") + (last ? " last" : ""), cx: a.X(p[0]), cy: a.Y(p[1]), r: last ? 4 : 2.5 }));
    });
  }
}

function rampColor(t) {
  const r = RAMPS[theme()] || RAMPS.light;
  t = Math.max(0, Math.min(1, t)) * (r.length - 1);
  const i = Math.min(r.length - 2, Math.floor(t)), f = t - i;
  const a = parseInt(r[i].slice(1), 16), b = parseInt(r[i + 1].slice(1), 16);
  const ch = (s) => Math.round(((a >> s) & 255) * (1 - f) + ((b >> s) & 255) * f);
  return "#" + [16, 8, 0].map((s) => ch(s).toString(16).padStart(2, "0")).join("");
}

function minStep(vals) {
  const u = Array.from(new Set(vals)).sort((p, q) => p - q);
  let s = Infinity;
  for (let i = 1; i < u.length; i++) s = Math.min(s, u[i] - u[i - 1]);
  return Number.isFinite(s) ? s : null;
}

/** A grid chart c = {cells: [{x, y, sum, n}], xlabel, ylabel, z, zlabel}. */
export function drawGrid(svg, c) {
  svg.textContent = "";
  const cells = c.cells;
  const xs = cells.map((q) => q.x), ys = cells.map((q) => q.y);
  const dx = minStep(xs), dy = minStep(ys);
  const ex = xs.length ? [Math.min(...xs) - (dx || 0) / 2, Math.max(...xs) + (dx || 0) / 2] : [];
  const ey = ys.length ? [Math.min(...ys) - (dy || 0) / 2, Math.max(...ys) + (dy || 0) / 2] : [];
  const a = axes(svg, ex, ey, c.xlabel, c.ylabel, 70);
  if (!cells.length) return;
  const zs = cells.map((q) => q.sum / q.n);
  const zlo = Math.min(...zs), zhi = Math.max(...zs);
  const pw = dx ? Math.abs(a.X(dx) - a.X(0)) : 18, ph = dy ? Math.abs(a.Y(0) - a.Y(dy)) : 18;
  const w = Math.max(4, Math.min(48, pw * 0.86)), h = Math.max(4, Math.min(48, ph * 0.86));
  cells.forEach((q, i) => {
    const r = sv("rect", { class: "cell", x: a.X(q.x) - w / 2, y: a.Y(q.y) - h / 2, width: w, height: h, rx: 2,
      fill: rampColor(zhi > zlo ? (zs[i] - zlo) / (zhi - zlo) : 0.5) });
    r.append(sv("title", {}, `i_d ${fmt(q.x)} A, i_q ${fmt(q.y)} A: ${c.zlabel || c.z} ${fmt(zs[i])} (mean of ${q.n} rotor position${q.n > 1 ? "s" : ""})`));
    svg.append(r);
  });
  const gid = "ramp-" + theme();
  const defs = sv("defs");
  const lg = sv("linearGradient", { id: gid, x1: 0, y1: 1, x2: 0, y2: 0 });
  (RAMPS[theme()] || RAMPS.light).forEach((col, i, arr) => lg.append(sv("stop", { offset: i / (arr.length - 1), "stop-color": col })));
  defs.append(lg);
  svg.append(defs);
  const kx = a.W - 54, ky0 = a.m.t + 22, ky1 = a.H - a.m.b - 8;
  svg.append(sv("text", { class: "lg", x: a.W - 4, y: a.m.t + 10, "text-anchor": "end" }, c.zlabel || c.z));
  svg.append(sv("rect", { x: kx, y: ky0, width: 12, height: ky1 - ky0, fill: `url(#${gid})`, class: "cell" }));
  svg.append(sv("text", { class: "tick", x: kx + 16, y: ky0 + 8 }, tickFmt(zhi)));
  svg.append(sv("text", { class: "tick", x: kx + 16, y: ky1 }, tickFmt(zlo)));
}
