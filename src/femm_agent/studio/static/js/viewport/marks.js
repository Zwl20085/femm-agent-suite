// Screen-space marks over the viewport, redrawn from model coordinates with the same view transform on every
// frame: pinned probes (numbered), the measurement, the line and arc probes, the first point of a two-click
// tool, and the box-zoom rectangle. Constant size on screen at any zoom.

import { sv } from "../dom.js";
import { fmt } from "../format.js";
import { toScreen } from "./transform.js";
import { measure } from "./selection.js";

export function mountMarks(stage) {
  const svg = sv("svg", { class: "vp-marks", "aria-hidden": "true" });
  stage.append(svg);

  let size = [0, 0];
  /** A text label on a rounded plate (readable over any field colour), kept inside the stage; lines: strings. */
  function label(x, y, lines, cls) {
    const t = sv("text", { class: "mk-text" + (cls ? " " + cls : "") });
    const place = (px, py) => {
      t.setAttribute("x", px); t.setAttribute("y", py);
      for (const s of t.children) s.setAttribute("x", px);
    };
    lines.forEach((l, i) => t.append(sv("tspan", { dy: i ? 13 : 0 }, l)));
    place(x, y);
    svg.append(t);
    let b = t.getBBox();
    const [W, H] = size;
    const nx = b.x + b.width + 6 > W ? Math.max(4, W - b.width - 6) : Math.max(4, b.x);
    const ny = b.y < 4 ? 4 + (y - b.y) : b.y + b.height + 6 > H ? y - (b.y + b.height + 6 - H) : y;
    if (nx !== b.x || ny !== y) { place(nx + (x - b.x), ny); b = t.getBBox(); }
    svg.insertBefore(sv("rect", { class: "mk-plate", x: b.x - 4, y: b.y - 2, width: b.width + 8, height: b.height + 4, rx: 3 }), t);
  }

  /** s: {probes, measure: {p0, p1}, line: {p0, p1}, arc: {r}, pending: {p0, cur}, box, units} */
  function update(v, W, H, s) {
    svg.textContent = "";
    if (!v) return;
    size = [W, H];
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    const S = (p) => toScreen(v, W, H, p[0], p[1]);
    if (s.arc) {
      const [cx, cy] = S([0, 0]);
      svg.append(sv("circle", { class: "mk-arc", cx, cy, r: s.arc.r * v.k }));
      const [lx, ly] = S([s.arc.r * Math.cos(Math.PI / 4), s.arc.r * Math.sin(Math.PI / 4)]);
      label(lx + 10, ly - 10, [`arc r = ${fmt(s.arc.r)} ${s.units}`]);
    }
    const seg = (a, b, cls) => {
      const [x0, y0] = S(a), [x1, y1] = S(b);
      svg.append(sv("line", { class: cls, x1: x0, y1: y0, x2: x1, y2: y1 }),
        sv("circle", { class: "mk-end", cx: x0, cy: y0, r: 3.5 }), sv("circle", { class: "mk-end", cx: x1, cy: y1, r: 3.5 }));
      return [(x0 + x1) / 2, (y0 + y1) / 2];
    };
    if (s.line) {
      const [mx, my] = seg(s.line.p0, s.line.p1, "mk-line");
      const [ax, ay] = S(s.line.p0);
      label(ax + 8, ay - 8, ["line start"]);
      label(mx + 8, my + 16, ["line probe"]);
    }
    if (s.measure) {
      const [mx, my] = seg(s.measure.p0, s.measure.p1, "mk-measure");
      const m = measure(s.measure.p0, s.measure.p1);
      label(mx + 10, my - 18, [`${fmt(m.dist)} ${s.units} · ${m.angle.toFixed(1)}°`,
        `Δx ${fmt(m.dx)}  Δy ${fmt(m.dy)} · sweep about origin ${m.sweep.toFixed(2)}°`], "mk-big");
    }
    if (s.pending && s.pending.p0) {
      const [x0, y0] = S(s.pending.p0);
      svg.append(sv("circle", { class: "mk-end", cx: x0, cy: y0, r: 4 }));
      if (s.pending.cur) {
        const [x1, y1] = S(s.pending.cur);
        svg.append(sv("line", { class: "mk-measure mk-pending", x1: x0, y1: y0, x2: x1, y2: y1 }));
      }
    }
    for (const p of s.probes || []) {
      const [x, y] = S([p.x, p.y]);
      if (x < -20 || y < -20 || x > W + 20 || y > H + 20) continue;
      svg.append(sv("circle", { class: "mk-probe", cx: x, cy: y, r: 8 }), sv("text", { class: "mk-pnum", x, y: y + 3.5, "text-anchor": "middle" }, String(p.id)));
    }
    if (s.box) {
      const b = s.box;
      svg.append(sv("rect", { class: "mk-box", x: Math.min(b.sx0, b.sx1), y: Math.min(b.sy0, b.sy1), width: Math.abs(b.sx1 - b.sx0), height: Math.abs(b.sy1 - b.sy0) }));
    }
  }
  return { update, el: svg };
}
