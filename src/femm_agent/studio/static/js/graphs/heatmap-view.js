// Map card body (DOM): a calculation table whose rows lie on a regular (x, y) grid drawn as coloured cells with
// labelled contour lines, a colour legend with the quantity and unit, the value of each cell on hover, and the
// envelope (largest y with a value at each x) for the efficiency map.

import { sv, fill, el } from "../dom.js";
import { gridFromPoints, contourSegments, labelPoint, envelope, rampColour, RAMP_STOPS } from "./heat.js";
import { ticks, scale, tickText } from "./axis.js";
import { eng } from "../output/numfmt.js";

const M = { l: 66, r: 92, t: 12, b: 40 };
let uid = 0;

function edges(levels) {
  const n = levels.length;
  if (n === 1) return [levels[0] - 0.5, levels[0] + 0.5];
  const e = [levels[0] - (levels[1] - levels[0]) / 2];
  for (let i = 0; i < n - 1; i++) e.push((levels[i] + levels[i + 1]) / 2);
  e.push(levels[n - 1] + (levels[n - 1] - levels[n - 2]) / 2);
  return e;
}

/** x, y, z: the rows to draw (the caller leaves out rows that are not map points, from the table's text columns);
 *  info: {xlabel, ylabel, zlabel, zunit, envelope, tags (text per row, e.g. the operating region; optional),
 *  tagName, left (what the caller left out, a sentence; optional)} */
export function drawHeatmap(box, x, y, z, info) {
  const id = `hm${++uid}`;
  const svg = sv("svg", { class: "lchart heat", role: "img", "aria-label": `${info.zlabel} map over ${info.xlabel} and ${info.ylabel}` });
  const note = el("div", { class: "small muted" });
  fill(box, svg, note);
  const g = gridFromPoints(x, y, z, info.tags);
  const zs = Array.from(g.z).filter(Number.isFinite);
  if (!zs.length || g.nx < 2 || g.ny < 2) { note.textContent = "No map: the table's rows do not form a grid with values."; return null; }
  const W = svg.clientWidth || 640, H = svg.clientHeight || 340;
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  const zlo = Math.min(...zs), zhi = Math.max(...zs);
  const ex = edges(g.xs), ey = edges(g.ys);
  const X = scale(ex[0], ex[ex.length - 1], M.l, W - M.r), Y = scale(ey[0], ey[ey.length - 1], H - M.b, M.t);
  const t = (v) => (zhi > zlo ? (v - zlo) / (zhi - zlo) : 0.5);
  for (let iy = 0; iy < g.ny; iy++) {
    for (let ix = 0; ix < g.nx; ix++) {
      const v = g.z[iy * g.nx + ix];
      if (!Number.isFinite(v)) continue;
      const r = sv("rect", { class: "hcell", x: X(ex[ix]), y: Y(ey[iy + 1]), width: Math.max(0.5, X(ex[ix + 1]) - X(ex[ix]) + 0.4),
        height: Math.max(0.5, Y(ey[iy]) - Y(ey[iy + 1]) + 0.4), fill: rampColour(t(v)) });
      const tg = g.tag[iy * g.nx + ix];
      r.append(sv("title", {}, `${info.xlabel} ${eng(g.xs[ix])}, ${info.ylabel} ${eng(g.ys[iy])}: ${info.zlabel} ${eng(v)} ${info.zunit || ""}` +
        (tg ? `; ${info.tagName || "text"} ${tg}` : "") + (g.n[iy * g.nx + ix] > 1 ? ` (mean of ${g.n[iy * g.nx + ix]} rows)` : "")));
      svg.append(r);
    }
  }
  const lv = ticks(zlo, zhi, 7).ticks.filter((v) => v > zlo && v < zhi);
  for (const L of lv) {
    const segs = contourSegments(g, L);
    if (!segs.length) continue;
    svg.append(sv("path", { class: "contour", d: segs.map((s) => `M${X(s[0]).toFixed(1)},${Y(s[1]).toFixed(1)}L${X(s[2]).toFixed(1)},${Y(s[3]).toFixed(1)}`).join("") }));
    const p = labelPoint(segs);
    if (p) svg.append(sv("text", { class: "clabel", x: X(p[0]), y: Y(p[1]) + 3, "text-anchor": "middle" }, tickText(L)));
  }
  if (info.envelope) {
    const env = envelope(g);
    if (env.length > 1) svg.append(sv("polyline", { class: "envelope", points: env.map((p) => `${X(p[0])},${Y(p[1])}`).join(" ") }));
  }
  const xt = ticks(ex[0], ex[ex.length - 1], Math.max(3, Math.floor(W / 100))), yt = ticks(ey[0], ey[ey.length - 1], 5);
  for (const v of xt.ticks) svg.append(sv("text", { class: "tick", x: X(v), y: H - M.b + 14, "text-anchor": "middle" }, tickText(v)));
  for (const v of yt.ticks) svg.append(sv("text", { class: "tick", x: M.l - 6, y: Y(v) + 3, "text-anchor": "end" }, tickText(v)));
  svg.append(sv("rect", { class: "frame", x: M.l, y: M.t, width: W - M.l - M.r, height: H - M.t - M.b }));
  svg.append(sv("text", { class: "alabel", x: (M.l + W - M.r) / 2, y: H - 6, "text-anchor": "middle" }, info.xlabel));
  svg.append(sv("text", { class: "alabel", x: 13, y: (M.t + H - M.b) / 2, "text-anchor": "middle", transform: `rotate(-90 13 ${(M.t + H - M.b) / 2})` }, info.ylabel));
  // colour legend: the ramp with ticks in the map's quantity and unit
  const defs = sv("defs");
  const lg = sv("linearGradient", { id: `${id}-g`, x1: 0, y1: 1, x2: 0, y2: 0 });
  RAMP_STOPS.forEach((c, i) => lg.append(sv("stop", { offset: i / (RAMP_STOPS.length - 1), "stop-color": c })));
  defs.append(lg);
  svg.append(defs);
  const kx = W - M.r + 10, k0 = M.t, k1 = H - M.b;
  svg.append(sv("rect", { class: "frame", x: kx, y: k0, width: 12, height: k1 - k0, fill: `url(#${id}-g)` }));
  const K = scale(zlo, zhi, k1, k0);
  for (const v of ticks(zlo, zhi, 5).ticks) svg.append(sv("text", { class: "tick", x: kx + 16, y: K(v) + 3 }, tickText(v)));
  const ly = (k0 + k1) / 2;      // the legend title runs along the bar (a long quantity name cannot cover the map)
  svg.append(sv("text", { class: "lg", x: W - 6, y: ly, "text-anchor": "middle", transform: `rotate(-90 ${W - 6} ${ly})` },
    `${info.zlabel}${info.zunit ? ` (${info.zunit})` : ""}`));
  note.textContent = `${g.nx} × ${g.ny} grid from ${x.length} rows` + (info.left ? ` (${info.left})` : "") + "; " +
    `${zs.length} cells with a value, range ${eng(zlo)} to ${eng(zhi)} ${info.zunit || ""}; ` +
    `contours at ${lv.map(tickText).join(", ") || "none"}` + (info.envelope ? `; dashed line: the largest ${info.ylabel} with a value at each ${info.xlabel} (the envelope of the table)` : "");
  return g;
}
