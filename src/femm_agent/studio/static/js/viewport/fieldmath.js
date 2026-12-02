// Field arithmetic of the viewport (pure): quantities at a point and per element, colour statistics, line and
// arc probes, flux-line levels, smoothed nodal B, mesh identity for differences, the air-gap radius.
//
// A field F is the decoded bundle as typed arrays, never converted to objects:
//   { nodes Float32Array [n*2] (model units), tris Uint32Array [m*3], B Float32Array [m*2] (T, per element),
//     A Float32Array [n] | null (Wb/m, nodal), block Int32Array [m], n, m, idx (meshindex.buildIndex) }

import { locate, barycentric, interpolate } from "./meshindex.js";
import { quantile } from "./colormap.js";
import { UNIT_ABBR } from "./view.js";

/** Value of quantity q (Bmag Bx By Br Bt) of the vector (bx, by) at the model point (x, y). */
export function quantityOf(q, bx, by, x, y) {
  if (q === "Bx") return bx;
  if (q === "By") return by;
  if (q === "Br" || q === "Bt") {
    const r = Math.hypot(x, y);
    if (!(r > 0)) return NaN;
    return q === "Br" ? (bx * x + by * y) / r : (by * x - bx * y) / r;
  }
  return Math.hypot(bx, by);
}

/** Element centroids [m*2]. */
export function centroids(F) {
  const c = new Float32Array(2 * F.m);
  for (let e = 0; e < F.m; e++) {
    const a = 2 * F.tris[3 * e], b = 2 * F.tris[3 * e + 1], d = 2 * F.tris[3 * e + 2];
    c[2 * e] = (F.nodes[a] + F.nodes[b] + F.nodes[d]) / 3;
    c[2 * e + 1] = (F.nodes[a + 1] + F.nodes[b + 1] + F.nodes[d + 1]) / 3;
  }
  return c;
}

/** Colour statistics of quantity q over the elements (B of `Bv`, default F.B): p99, max, p99abs, maxabs. */
export function quantityStats(F, q, cents, Bv) {
  const B = Bv || F.B;
  const v = new Float32Array(F.m);
  for (let e = 0; e < F.m; e++) v[e] = quantityOf(q, B[2 * e], B[2 * e + 1], cents[2 * e], cents[2 * e + 1]);
  const a = v.map(Math.abs);
  let max = -Infinity, maxabs = 0;
  for (let e = 0; e < F.m; e++) { if (v[e] > max) max = v[e]; if (a[e] > maxabs) maxabs = a[e]; }
  return { p99: quantile(v, 0.99), max, p99abs: quantile(a, 0.99), maxabs };
}

/** Everything the hover tooltip shows at (x, y): element, B, A (null when the bundle has no A). */
export function probeAt(F, x, y) {
  const e = locate(F.idx, x, y);
  if (e < 0) return { e: -1, x, y };
  const bx = F.B[2 * e], by = F.B[2 * e + 1];
  const A = F.A ? interpolate(F.tris, F.A, e, barycentric(F.nodes, F.tris, e, x, y)) : null;
  return { e, x, y, bx, by, B: Math.hypot(bx, by), Br: quantityOf("Br", bx, by, x, y), Bt: quantityOf("Bt", bx, by, x, y),
    A, block: F.block ? F.block[e] : -1 };
}

/**
 * |B|, Bn, Bt sampled at n points from p0 to p1. t is the unit vector p0 -> p1, n = t rotated +90 degrees.
 * Points outside the mesh are NaN (no element), never zero.
 */
export function sampleLine(F, p0, p1, n) {
  const L = Math.hypot(p1[0] - p0[0], p1[1] - p0[1]);
  const tx = L > 0 ? (p1[0] - p0[0]) / L : 1, ty = L > 0 ? (p1[1] - p0[1]) / L : 0;
  const out = { s: new Float64Array(n), x: new Float64Array(n), y: new Float64Array(n), B: new Float64Array(n),
    Bn: new Float64Array(n), Bt: new Float64Array(n), covered: 0, length: L };
  for (let i = 0; i < n; i++) {
    const f = n > 1 ? i / (n - 1) : 0;
    const x = p0[0] + f * (p1[0] - p0[0]), y = p0[1] + f * (p1[1] - p0[1]);
    const e = locate(F.idx, x, y);
    out.s[i] = f * L; out.x[i] = x; out.y[i] = y;
    if (e < 0) { out.B[i] = out.Bn[i] = out.Bt[i] = NaN; continue; }
    const bx = F.B[2 * e], by = F.B[2 * e + 1];
    out.B[i] = Math.hypot(bx, by);
    out.Bt[i] = bx * tx + by * ty;
    out.Bn[i] = -bx * ty + by * tx;
    out.covered++;
  }
  return out;
}

/** Br, Bθ, |B| at n angles (degrees, deg0 inclusive, deg1 exclusive) on the circle of radius r about the origin. */
export function sampleArc(F, r, n, deg0 = 0, deg1 = 360) {
  const out = { deg: new Float64Array(n), Br: new Float64Array(n), Bt: new Float64Array(n), B: new Float64Array(n), covered: 0, r };
  for (let i = 0; i < n; i++) {
    const d = deg0 + ((deg1 - deg0) * i) / n;
    const t = (d * Math.PI) / 180, x = r * Math.cos(t), y = r * Math.sin(t);
    const e = locate(F.idx, x, y);
    out.deg[i] = d;
    if (e < 0) { out.Br[i] = out.Bt[i] = out.B[i] = NaN; continue; }
    const bx = F.B[2 * e], by = F.B[2 * e + 1];
    out.Br[i] = (bx * x + by * y) / r;
    out.Bt[i] = (by * x - bx * y) / r;
    out.B[i] = Math.hypot(bx, by);
    out.covered++;
  }
  return out;
}

/**
 * Flux-line levels: `count` equipotentials of A spread evenly over (Amin, Amax), half a step in from each end
 * (an end value is often a single node or a whole boundary). Level i = offset + i * step. Null with a reason
 * when there is nothing to draw.
 */
export function contourLevels(Amin, Amax, count) {
  if (!(count >= 1)) return { reason: "flux lines off" };
  if (!(Number.isFinite(Amin) && Number.isFinite(Amax)) || !(Amax - Amin > 1e-12 * Math.max(1, Math.abs(Amax), Math.abs(Amin)))) {
    return { reason: "A is constant over the mesh: no flux lines" };
  }
  const step = (Amax - Amin) / count;
  const offset = Amin + step / 2;
  const levels = [];
  for (let i = 0; i < count; i++) levels.push(offset + i * step);
  return { step, offset, levels };
}

/** [min, max] of a typed array (finite values). */
export function extent(arr) {
  let lo = Infinity, hi = -Infinity;
  for (let i = 0; i < arr.length; i++) { const v = arr[i]; if (v < lo) lo = v; if (v > hi) hi = v; }
  return [lo, hi];
}

/** Nodal B [n*2] for smoothed shading: the area-weighted mean of the element B around each node. */
export function nodalB(F, Bv) {
  const B = Bv || F.B;
  const acc = new Float64Array(2 * F.n), wsum = new Float64Array(F.n);
  for (let e = 0; e < F.m; e++) {
    const a = F.tris[3 * e], b = F.tris[3 * e + 1], c = F.tris[3 * e + 2];
    const w = Math.abs((F.nodes[2 * b] - F.nodes[2 * a]) * (F.nodes[2 * c + 1] - F.nodes[2 * a + 1]) -
      (F.nodes[2 * c] - F.nodes[2 * a]) * (F.nodes[2 * b + 1] - F.nodes[2 * a + 1]));
    for (const k of [a, b, c]) { acc[2 * k] += w * B[2 * e]; acc[2 * k + 1] += w * B[2 * e + 1]; wsum[k] += w; }
  }
  const out = new Float32Array(2 * F.n);
  for (let k = 0; k < F.n; k++) if (wsum[k] > 0) { out[2 * k] = acc[2 * k] / wsum[k]; out[2 * k + 1] = acc[2 * k + 1] / wsum[k]; }
  return out;
}

function sameBytes(a, b) {
  if (a.length !== b.length) return false;
  const x = new Uint8Array(a.buffer, a.byteOffset, a.byteLength), y = new Uint8Array(b.buffer, b.byteOffset, b.byteLength);
  for (let i = 0; i < x.length; i++) if (x[i] !== y[i]) return false;
  return true;
}

/** {same, reason}: may element B of two fields be subtracted? Only on the identical mesh (nodes and triangles). */
export function sameMesh(F, G) {
  if (!F || !G) return { same: false, reason: "no field to compare with" };
  if (F.n !== G.n || F.m !== G.m) return { same: false, reason: `different meshes (${F.m} and ${G.m} elements)` };
  if (!sameBytes(F.tris, G.tris)) return { same: false, reason: "same element count but different connectivity" };
  if (!sameBytes(F.nodes, G.nodes)) return { same: false, reason: "same connectivity but the nodes moved (a rotated rotor or another geometry)" };
  return { same: true, reason: "" };
}

/** CSV text of columns: header names, then one row per index; NaN cells are empty (no element there). */
export function csvText(header, cols) {
  const rows = [header.join(",")];
  const n = cols.length ? cols[0].length : 0;
  for (let i = 0; i < n; i++) rows.push(cols.map((c) => (Number.isFinite(c[i]) ? String(Number(c[i].toPrecision(7))) : "")).join(","));
  return rows.join("\n") + "\n";
}

/**
 * Radius of the arc probe's default circle: the backend's air gap (schema 1.2 `air_gap` of the job result or the
 * ModelView: {unit, inner, outer, probe, source}) when its unit is the field's length unit. {r, source} or null:
 * no air gap stated (absent stays absent; the user clicks or types a radius), or a unit that differs.
 */
export function gapRadius(gap, fieldUnit) {
  if (!gap || typeof gap !== "object" || typeof gap.probe !== "number" || !(gap.probe > 0)) return null;
  const abbr = (u) => UNIT_ABBR[u] || u;
  if (fieldUnit && abbr(gap.unit) !== abbr(fieldUnit)) return null;
  return { r: gap.probe, source: `air gap ${gap.inner} to ${gap.outer} ${abbr(gap.unit)} (backend: ${gap.source || "model"})` };
}
