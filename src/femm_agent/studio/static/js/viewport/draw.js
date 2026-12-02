// The model drawing (SVG overlay of the integrated viewport): faces filled by colour mode (outlines only over
// the field), boundary lines, magnetisation arrows, turn marks and label names, each in its own group so the
// layer toggles are one class on the svg; and the legend for each mode. The colours live in viewport.css; this
// file only sets classes.

import { el, sv } from "../dom.js";
import { pathOf } from "./view.js";

export const CLASS_TITLES = { steel: "steel", magnet: "magnet", copper: "copper", air: "air", nomesh: "no mesh", unassigned: "unassigned" };
const MAT_COLOURS = 8;
const PHASE_COLOURS = 5;

export function magnetTitle(pol) {
  return { out: "magnet, magnetised outward", in: "magnet, magnetised inward",
    side: "magnet, magnetised along the tangent or by a formula" }[pol] || "magnet";
}

/** Stable indexes: circuits in the geometry's order, materials in the ModelView's (else first-seen) order. */
export function indexes(g, modelView) {
  const phases = {};
  for (const c of g.circuits || []) if (!(c in phases)) phases[c] = Object.keys(phases).length;
  for (const f of g.faces) if (f.circuit && !(f.circuit in phases)) phases[f.circuit] = Object.keys(phases).length;
  const mats = {};
  for (const m of (modelView && modelView.materials) || []) mats[m.name] = Object.keys(mats).length;
  for (const f of g.faces) if (f.material && !(f.material in mats)) mats[f.material] = Object.keys(mats).length;
  return { phases, mats };
}

export function faceText(f) {
  if (!f.material) return "region without its own label";
  return `${f.material} (${f.class === "magnet" ? magnetTitle(f.polarity) : CLASS_TITLES[f.class] || f.class})` +
    (f.circuit ? `, circuit ${f.circuit}, ${f.turns > 0 ? "+" : ""}${f.turns} turns` : "") + (f.group ? `, group ${f.group}` : "");
}

/** Draw the scene into `scene` (an SVG <g>); returns {faceEls, bdryEls, idx, labelG}. */
export function drawScene(scene, g, modelView) {
  scene.textContent = "";
  const facesG = sv("g", { class: "l-faces" }), bdryG = sv("g", { class: "l-bdry" }), arrowG = sv("g", { class: "l-arrows" });
  const turnsG = sv("g", { class: "l-turns" }), labelG = sv("g", { class: "l-labels" });
  const idx = indexes(g, modelView);
  const bb = g.bbox || { xmin: -1, xmax: 1, ymin: -1, ymax: 1 };
  const span = Math.max(bb.xmax - bb.xmin || 1, bb.ymax - bb.ymin || 1);
  if (g.problem_type === "axisymmetric") {
    facesG.append(sv("line", { class: "axisline", x1: 0, x2: 0, y1: -(bb.ymax + span * 50), y2: -(bb.ymin - span * 50) }));
  }
  const faceEls = g.faces.map((f, i) => {
    let cls = "face c-" + (f.class || "none");
    if (f.class === "copper" && f.circuit) cls += " ph-" + (idx.phases[f.circuit] % PHASE_COLOURS);
    if (f.class === "magnet") cls += " mag-" + (f.polarity || "side");
    if (f.material) cls += " mat-" + (idx.mats[f.material] % MAT_COLOURS);
    if (f.turns !== null && f.turns < 0) cls += " neg";
    const p = sv("path", { d: pathOf(f.pts) + "Z", class: cls, "fill-rule": "evenodd", "data-i": String(i) });
    facesG.append(p);
    return p;
  });
  const bdryEls = (g.boundaries || []).map((b) => {
    const p = sv("path", { d: pathOf(b.pts), class: "bdry" });
    p.append(sv("title", {}, "boundary " + b.boundary));
    bdryG.append(p);
    return p;
  });
  for (const lab of g.labels) {
    if (lab.material) labelG.append(sv("text", { x: lab.x, y: -lab.y, class: "lab" }, lab.material + (lab.circuit ? ` · ${lab.circuit}` : "")));
    const dir = typeof lab.direction === "number" ? lab.direction : (lab.magdir_formula ? null : lab.magdir);
    if (lab.class === "magnet" && typeof dir === "number") {
      const L = span * 0.028;
      const t = (dir * Math.PI) / 180;
      const dx = Math.cos(t) * L, dy = Math.sin(t) * L;
      const x0 = lab.x - dx / 2, y0 = lab.y - dy / 2, x1 = lab.x + dx / 2, y1 = lab.y + dy / 2;
      const hx = Math.cos(t + 2.6) * L * 0.38, hy = Math.sin(t + 2.6) * L * 0.38;
      const kx = Math.cos(t - 2.6) * L * 0.38, ky = Math.sin(t - 2.6) * L * 0.38;
      arrowG.append(sv("path", { class: "arrow", d: `M${x0} ${-y0}L${x1} ${-y1}M${x1 + hx} ${-(y1 + hy)}L${x1} ${-y1}L${x1 + kx} ${-(y1 + ky)}` }));
    } else if (lab.class === "copper" && lab.circuit && lab.turns) {
      const r = span * 0.007;
      turnsG.append(sv("circle", { class: "turns", cx: lab.x, cy: -lab.y, r }));
      if (lab.turns > 0) turnsG.append(sv("circle", { class: "turns-dot", cx: lab.x, cy: -lab.y, r: r * 0.32 }));
      else turnsG.append(sv("path", { class: "turns", d: `M${lab.x - r * 0.7} ${-lab.y - r * 0.7}L${lab.x + r * 0.7} ${-lab.y + r * 0.7}M${lab.x - r * 0.7} ${-lab.y + r * 0.7}L${lab.x + r * 0.7} ${-lab.y - r * 0.7}` }));
    }
  }
  scene.append(facesG, bdryG, arrowG, turnsG, labelG);
  return { faceEls, bdryEls, idx, labelG };
}

function swatch(cls, text) {
  return el("span", {}, el("i", { class: "sw " + cls }), text);
}

/** Legend items for a colour mode. */
export function legendItems(mode, g, idx) {
  const present = new Set(g.faces.map((f) => (f.class === "magnet" ? "mag:" + (f.polarity || "side") : f.class)));
  const out = [];
  if (mode === "material") {
    for (const [name, i] of Object.entries(idx.mats)) if (g.faces.some((f) => f.material === name)) out.push(swatch("mat-" + (i % MAT_COLOURS), name));
  } else if (mode === "winding") {
    for (const [c, i] of Object.entries(idx.phases)) out.push(swatch("ph-" + (i % PHASE_COLOURS), "phase " + c));
    out.push(el("span", { class: "muted", text: "⊙ +turns, ⊗ −turns (paler: return side) · other regions greyed" }));
  } else {
    for (const c of ["steel", "air", "nomesh"]) if (present.has(c)) out.push(swatch("c-" + c, CLASS_TITLES[c]));
    if (present.has("mag:out")) out.push(swatch("mag-out", "magnet → outward"));
    if (present.has("mag:in")) out.push(swatch("mag-in", "magnet → inward"));
    if (present.has("mag:side")) out.push(swatch("c-magnet", "magnet, other direction"));
    for (const [c, i] of Object.entries(idx.phases)) out.push(swatch("ph-" + (i % PHASE_COLOURS), "phase " + c));
    if (g.faces.some((f) => f.class === "copper" && !f.circuit)) out.push(swatch("c-copper", "conductor"));
  }
  if ((g.boundaries || []).length) out.push(swatch("bdry", "boundary condition"));
  const axisym = g.problem_type === "axisymmetric";
  const counts = g.counts || { labels: g.labels.length, faces: g.faces.length };
  out.push(el("span", { class: "muted", text: `${counts.labels} labels, ${counts.faces} regions, units ${g.units}` +
    (axisym ? " · axisymmetric: r across, z up" : " · → magnetisation") }));
  return out;
}
