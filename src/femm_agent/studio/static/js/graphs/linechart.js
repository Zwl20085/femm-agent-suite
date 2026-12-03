// Multi-series SVG line chart (DOM): axes with quantity and unit, series styled by palette.js (colour + dash),
// hover crosshair with a readout of every visible series, drag a box to zoom, double-click to reset, legend
// buttons that hide / show a series, optional mean / peak-to-peak / RMS markers.
//   mountLineChart(box) -> { draw(model), destroy() }
//   model = { series: [{id, label, unit, x, y, cls, dash, origin}], xlabel, ylabel, markers }

import { el, sv, fill } from "../dom.js";
import { extent, ticks, scale, tickText, zoomBox, resetZoom, NO_ZOOM, viewDomain, nearestIndex } from "./axis.js";
import { stats } from "../output/stats.js";
import { eng } from "../output/numfmt.js";

let uid = 0;
const M = { l: 66, r: 14, t: 10, b: 40 };

export function mountLineChart(box) {
  const id = `lc${++uid}`;
  const svg = sv("svg", { class: "lchart", role: "img" });
  const legend = el("div", { class: "clegend" });
  const hint = el("div", { class: "chart-hint small muted", text: "drag to zoom · double-click to reset · click a legend entry to hide it" });
  box.append(svg, legend, hint);
  let model = null, zoom = NO_ZOOM, hidden = new Set(), geo = null, drag = null;

  function visible() { return model ? model.series.filter((s) => !hidden.has(s.id)) : []; }

  function draw(m) {
    if (m) model = m;
    if (!model) return;
    fill(svg);
    const W = svg.clientWidth || 640, H = svg.clientHeight || 300;
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    svg.setAttribute("aria-label", `${model.ylabel} against ${model.xlabel}`);
    const vis = visible();
    const dom = viewDomain(zoom, extent(vis.map((s) => s.x)), extent(vis.map((s) => s.y)));
    const xt = ticks(dom.x[0], dom.x[1], Math.max(3, Math.min(8, Math.floor(W / 90))));
    const yt = ticks(dom.y[0], dom.y[1], H < 240 ? 4 : 6);
    const X = scale(dom.x[0], dom.x[1], M.l, W - M.r), Y = scale(dom.y[0], dom.y[1], H - M.b, M.t);
    geo = { X, Y, W, H, dom };
    const defs = sv("defs");
    const cp = sv("clipPath", { id: `${id}-clip` });
    cp.append(sv("rect", { x: M.l, y: M.t, width: Math.max(1, W - M.l - M.r), height: Math.max(1, H - M.t - M.b) }));
    defs.append(cp);
    svg.append(defs);
    for (const v of yt.ticks) {
      svg.append(sv("line", { class: "grid", x1: M.l, x2: W - M.r, y1: Y(v), y2: Y(v) }));
      svg.append(sv("text", { class: "tick", x: M.l - 6, y: Y(v) + 3, "text-anchor": "end" }, tickText(v)));
    }
    for (const v of xt.ticks) {
      svg.append(sv("line", { class: "grid", x1: X(v), x2: X(v), y1: M.t, y2: H - M.b }));
      svg.append(sv("text", { class: "tick", x: X(v), y: H - M.b + 14, "text-anchor": "middle" }, tickText(v)));
    }
    svg.append(sv("line", { class: "axis", x1: M.l, x2: W - M.r, y1: H - M.b, y2: H - M.b }));
    svg.append(sv("line", { class: "axis", x1: M.l, x2: M.l, y1: M.t, y2: H - M.b }));
    svg.append(sv("text", { class: "alabel", x: (M.l + W - M.r) / 2, y: H - 6, "text-anchor": "middle" }, model.xlabel || ""));
    svg.append(sv("text", { class: "alabel", x: 13, y: (M.t + H - M.b) / 2, "text-anchor": "middle",
      transform: `rotate(-90 13 ${(M.t + H - M.b) / 2})` }, model.ylabel || ""));
    const g = sv("g", { "clip-path": `url(#${id}-clip)` });
    for (const s of vis) {
      const pts = [];
      for (let i = 0; i < s.x.length; i++) if (Number.isFinite(s.x[i]) && Number.isFinite(s.y[i])) pts.push(`${X(s.x[i]).toFixed(2)},${Y(s.y[i]).toFixed(2)}`);
      g.append(sv("polyline", { class: `ln ${s.cls}`, points: pts.join(" "), "stroke-dasharray": s.dash || null }));
      if (s.x.length <= 60) for (let i = 0; i < s.x.length; i++) {
        if (Number.isFinite(s.y[i])) g.append(sv("circle", { class: `dot ${s.cls}`, cx: X(s.x[i]), cy: Y(s.y[i]), r: 2.4 }));
      }
      if (model.markers) {
        const st = stats(s.y);
        if (st.n) {
          g.append(sv("line", { class: `mk ${s.cls}`, x1: M.l, x2: W - M.r, y1: Y(st.mean), y2: Y(st.mean) }));
          g.append(sv("text", { class: `mkt ${s.cls}`, x: W - M.r - 4, y: Y(st.mean) - 3, "text-anchor": "end" }, `mean ${eng(st.mean)}`));
        }
      }
    }
    svg.append(g);
    svg.append(sv("g", { class: "hover" }));
    svg.append(sv("rect", { class: "plot-hit", x: M.l, y: M.t, width: Math.max(1, W - M.l - M.r), height: Math.max(1, H - M.t - M.b) }));
    if (zoom !== NO_ZOOM) svg.append(sv("text", { class: "zoomed", x: W - M.r, y: M.t + 10, "text-anchor": "end" }, "zoomed · double-click to reset"));
    drawLegend();
  }

  function drawLegend() {
    fill(legend, model.series.map((s) => {
      const st = model.markers ? stats(s.y) : null;
      const sw = sv("svg", { class: "lsw", width: 26, height: 10, "aria-hidden": "true" });
      sw.append(sv("line", { class: `ln ${s.cls}`, x1: 1, x2: 25, y1: 5, y2: 5, "stroke-dasharray": s.dash || null }));
      const b = el("button", { type: "button", class: "lg-item" + (hidden.has(s.id) ? " off" : ""), "aria-pressed": hidden.has(s.id) ? "false" : "true",
        title: hidden.has(s.id) ? "show" : "hide" }, sw, el("span", { text: s.label }),
      st && st.n ? el("span", { class: "lg-stats", text: ` mean ${eng(st.mean)} · p-p ${eng(st.p2p)} · rms ${eng(st.rms)} ${s.unit || ""}` }) : null);
      b.addEventListener("click", () => { if (hidden.has(s.id)) hidden.delete(s.id); else hidden.add(s.id); draw(); });
      return b;
    }));
  }

  function pt(e) {
    const r = svg.getBoundingClientRect();
    return [((e.clientX - r.left) / r.width) * geo.W, ((e.clientY - r.top) / r.height) * geo.H];
  }

  function hover(px, py) {
    const g = svg.querySelector("g.hover");
    if (!g || !geo) return;
    fill(g);
    const xv = geo.X.invert(px);
    g.append(sv("line", { class: "xhair", x1: px, x2: px, y1: M.t, y2: geo.H - M.b }));
    const lines = [`x = ${eng(xv)}`];
    const rows = [];
    for (const s of visible()) {
      const i = nearestIndex(s.x, xv);
      if (i < 0 || !Number.isFinite(s.y[i])) continue;
      g.append(sv("circle", { class: `hdot ${s.cls}`, cx: geo.X(s.x[i]), cy: geo.Y(s.y[i]), r: 3.5 }));
      rows.push([s, `${s.label}: ${eng(s.y[i])} ${s.unit || ""} @ ${eng(s.x[i])}`]);
    }
    const plotW = geo.W - M.l - M.r;
    const w = Math.min(plotW - 4, 30 + 6.2 * Math.max(...[...lines, ...rows.map((r) => r[1])].map((t) => t.length)));
    const h = 8 + 14 * (rows.length + 1);
    let bx = px + w + 12 > geo.W - M.r ? px - w - 8 : px + 8;
    bx = Math.max(M.l + 2, Math.min(bx, geo.W - M.r - w - 2));
    const by = Math.max(M.t, Math.min(py - h / 2, geo.H - M.b - h));
    g.append(sv("rect", { class: "readout", x: bx, y: by, width: w, height: h, rx: 4 }));
    g.append(sv("text", { class: "rtext", x: bx + 7, y: by + 15 }, lines[0]));
    rows.forEach(([s, t], k) => {
      g.append(sv("line", { class: `ln ${s.cls}`, x1: bx + 7, x2: bx + 19, y1: by + 25 + 14 * k, y2: by + 25 + 14 * k, "stroke-dasharray": s.dash || null }));
      g.append(sv("text", { class: "rtext", x: bx + 23, y: by + 29 + 14 * k }, t));
    });
    if (drag) {
      const x0 = Math.min(drag[0], px), y0 = Math.min(drag[1], py);
      g.append(sv("rect", { class: "zbox", x: x0, y: y0, width: Math.abs(px - drag[0]), height: Math.abs(py - drag[1]) }));
    }
  }

  svg.addEventListener("pointermove", (e) => {
    if (geo && (drag || (e.target.classList && e.target.classList.contains("plot-hit")))) { const [x, y] = pt(e); hover(x, y); }
  });
  svg.addEventListener("pointerleave", () => { const g = svg.querySelector("g.hover"); if (g && !drag) fill(g); });
  svg.addEventListener("pointerdown", (e) => {
    if (!geo || !e.target.classList.contains("plot-hit")) return;
    drag = pt(e);
    svg.setPointerCapture(e.pointerId);
  });
  svg.addEventListener("pointerup", (e) => {
    if (!drag || !geo) return;
    const [x, y] = pt(e);
    const d = drag;
    drag = null;
    const cur = { x: geo.dom.x, y: geo.dom.y };
    const nz = zoomBox(zoom, cur, geo.X.invert(d[0]), geo.X.invert(x), geo.Y.invert(d[1]), geo.Y.invert(y));
    if (nz !== zoom) { zoom = nz; draw(); }
  });
  svg.addEventListener("dblclick", () => { zoom = resetZoom(); draw(); });

  return { draw, destroy() { box.textContent = ""; } };
}
