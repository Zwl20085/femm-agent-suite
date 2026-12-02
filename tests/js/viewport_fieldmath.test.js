// Field arithmetic of the viewport (static/js/viewport/fieldmath.js): line and arc probes against the mock
// backend's analytic field, flux-line levels, quantities, mesh identity, the air-gap radius.
import { test } from "node:test";
import assert from "node:assert/strict";
import { buildIndex, locate } from "../../src/femm_agent/studio/static/js/viewport/meshindex.js";
import { sampleLine, sampleArc, contourLevels, quantityOf, probeAt, sameMesh, gapRadius, nodalB, quantityStats, centroids, csvText }
  from "../../src/femm_agent/studio/static/js/viewport/fieldmath.js";

// ---- the mock backend's closed form (src/femm_agent/studio/backends/mock_model.py), ported:
//   A(r, th) = -A0 f(r) cos(p th), f = sin(pi (r - r_in) / (r_out - r_in)), r in metres, nodes in mm;
//   element B = curl of the linear interpolant of nodal A (mock_model.element_b).
const R_IN = 20, R_OUT = 75, P = 2, B_PEAK = 1.6;

function fprof(r) {           // f, f', f'' with r in metres
  const r0 = R_IN * 1e-3, R = (R_OUT - R_IN) * 1e-3, k = Math.PI / R, s = k * (r - r0);
  return [Math.sin(s), k * Math.cos(s), -k * k * Math.sin(s)];
}
const RS = Array.from({ length: 20001 }, (_, i) => (R_IN + ((R_OUT - R_IN) * i) / 20000) * 1e-3);
const A0 = B_PEAK / Math.max(...RS.map((r) => { const [f, fp] = fprof(r); return Math.max(Math.abs(fp), Math.abs((P * f) / r)); }));
// mock_model.hessian_bound: Frobenius norm of the Hessian of A, bounded component by component
const M2 = A0 * Math.max(...RS.map((r) => {
  const [f, fp, fpp] = fprof(r);
  const hrt = P * (Math.abs(fp) / r + Math.abs(f) / r ** 2), htt = Math.abs(fp) / r + (P * P * Math.abs(f)) / r ** 2;
  return Math.sqrt(fpp ** 2 + 2 * hrt ** 2 + htt ** 2);
}));
function analyticB(xmm, ymm) {
  const x = xmm * 1e-3, y = ymm * 1e-3, r = Math.hypot(x, y), ph = Math.atan2(y, x);
  const [f, fp] = fprof(r);
  const br = (A0 * f * P * Math.sin(P * ph)) / r, bt = A0 * fp * Math.cos(P * ph);
  return [br * Math.cos(ph) - bt * Math.sin(ph), br * Math.sin(ph) + bt * Math.cos(ph), br, bt];
}

function mockField(nr, nt) {
  const n = nr * nt, nodes = new Float32Array(2 * n), A = new Float32Array(n);
  for (let j = 0; j < nr; j++) {
    const r = R_IN + ((R_OUT - R_IN) * j) / (nr - 1);
    for (let i = 0; i < nt; i++) {
      const t = (2 * Math.PI * i) / nt, k = j * nt + i;
      nodes[2 * k] = r * Math.cos(t); nodes[2 * k + 1] = r * Math.sin(t);
      A[k] = -A0 * fprof(r * 1e-3)[0] * Math.cos(P * t);
    }
  }
  const tl = [];
  for (let j = 0; j < nr - 1; j++) {
    for (let i = 0; i < nt; i++) {
      const a = j * nt + i, b = j * nt + ((i + 1) % nt), c = (j + 1) * nt + ((i + 1) % nt), d = (j + 1) * nt + i;
      tl.push(a, b, c, a, c, d);
    }
  }
  const tris = new Uint32Array(tl), m = tl.length / 3, B = new Float32Array(2 * m);
  for (let e = 0; e < m; e++) {           // mock_model.element_b, metres
    const [i0, i1, i2] = [tris[3 * e], tris[3 * e + 1], tris[3 * e + 2]];
    const x0 = nodes[2 * i0] * 1e-3, y0 = nodes[2 * i0 + 1] * 1e-3, x1 = nodes[2 * i1] * 1e-3, y1 = nodes[2 * i1 + 1] * 1e-3;
    const x2 = nodes[2 * i2] * 1e-3, y2 = nodes[2 * i2 + 1] * 1e-3;
    const det = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0);
    const dadx = ((A[i1] - A[i0]) * (y2 - y0) - (A[i2] - A[i0]) * (y1 - y0)) / det;
    const dady = ((A[i2] - A[i0]) * (x1 - x0) - (A[i1] - A[i0]) * (x2 - x0)) / det;
    B[2 * e] = dady; B[2 * e + 1] = -dadx;
  }
  const F = { nodes, tris, B, A, block: new Int32Array(m), n, m };
  F.idx = buildIndex(nodes, tris);
  return F;
}

/**
 * Bound on |B_h(element) - B(point)| for a point inside element e (T). From tests/test_studio_mock_backend.py:
 * |B_h - B(centroid)| <= sqrt(2) M2 h / sqrt(1 - |cos a|) (a: the angle between two edges, the best pair);
 * plus |B(centroid) - B(point)| <= M2 h (B = rotated grad A, so its gradient norm is at most the Hessian's
 * Frobenius norm M2, and the point is within h of the centroid); plus float32 storage of B (|B| <= 2 T, so
 * 2 x 2^-24 < 1e-6 T).
 */
function bound(F, e) {
  const p = [0, 1, 2].map((k) => [F.nodes[2 * F.tris[3 * e + k]] * 1e-3, F.nodes[2 * F.tris[3 * e + k] + 1] * 1e-3]);
  const ed = [[p[1][0] - p[0][0], p[1][1] - p[0][1]], [p[2][0] - p[1][0], p[2][1] - p[1][1]], [p[0][0] - p[2][0], p[0][1] - p[2][1]]];
  const len = ed.map((v) => Math.hypot(v[0], v[1]));
  const u = ed.map((v, i) => [v[0] / len[i], v[1] / len[i]]);
  const cos = Math.min(...[[0, 1], [1, 2], [2, 0]].map(([i, j]) => Math.abs(u[i][0] * u[j][0] + u[i][1] * u[j][1])));
  const h = Math.max(...len);
  return (Math.SQRT2 * M2 * h) / Math.sqrt(1 - cos) + M2 * h + 1e-6;
}

test("line probe: |B|, Bn, Bt against the analytic field within the interpolation bound", () => {
  const F = mockField(60, 240);
  const p0 = [-70, -30], p1 = [65, 41];
  const s = sampleLine(F, p0, p1, 400);
  const L = Math.hypot(p1[0] - p0[0], p1[1] - p0[1]), tx = (p1[0] - p0[0]) / L, ty = (p1[1] - p0[1]) / L;
  let inside = 0, outside = 0;
  for (let i = 0; i < 400; i++) {
    const e = locate(F.idx, s.x[i], s.y[i]);
    if (e < 0) { assert.ok(Number.isNaN(s.B[i]) && Number.isNaN(s.Bn[i]), "outside the mesh is NaN, not zero"); outside++; continue; }
    inside++;
    const [bx, by] = analyticB(s.x[i], s.y[i]);
    const tol = bound(F, e);
    assert.ok(Math.abs(s.B[i] - Math.hypot(bx, by)) <= tol, `|B| at ${i}`);
    assert.ok(Math.abs(s.Bt[i] - (bx * tx + by * ty)) <= tol, `Bt at ${i}`);
    assert.ok(Math.abs(s.Bn[i] - (-bx * ty + by * tx)) <= tol, `Bn at ${i}`);
  }
  assert.ok(inside > 250 && outside > 10, `${inside} inside, ${outside} in the shaft hole or beyond the outer radius`);
  assert.equal(s.covered, inside);
  assert.ok(Math.abs(s.length - L) < 1e-9 && s.s[399] === L);
});

test("arc probe: Br and Bθ against the analytic field; a radius off the mesh is all NaN", () => {
  const F = mockField(60, 240);
  const r = 47.3;
  const a = sampleArc(F, r, 360);
  assert.equal(a.covered, 360);
  let peak = 0;
  for (let i = 0; i < 360; i++) {
    const t = (a.deg[i] * Math.PI) / 180;
    const x = r * Math.cos(t), y = r * Math.sin(t);
    const [, , br, bt] = analyticB(x, y);
    const tol = bound(F, locate(F.idx, x, y));
    assert.ok(Math.abs(a.Br[i] - br) <= tol, `Br at ${a.deg[i]} deg: ${a.Br[i]} vs ${br} (tol ${tol})`);
    assert.ok(Math.abs(a.Bt[i] - bt) <= tol, `Bt at ${a.deg[i]} deg`);
    peak = Math.max(peak, Math.abs(br));
  }
  assert.ok(peak > 0.3, "the radial field is not trivially small");
  const off = sampleArc(F, 10, 90);       // inside the shaft hole: no elements
  assert.equal(off.covered, 0);
  assert.ok([...off.Br].every(Number.isNaN));
});

test("the probe at a point carries element B, interpolated A and the polar components", () => {
  const F = mockField(30, 120);
  const p = probeAt(F, 30, 20);
  assert.ok(p.e >= 0);
  assert.equal(p.bx, F.B[2 * p.e]);
  assert.ok(Math.abs(p.Br - quantityOf("Br", p.bx, p.by, 30, 20)) < 1e-15);
  // A interpolated at the point lies between the element's nodal values
  const vals = [0, 1, 2].map((k) => F.A[F.tris[3 * p.e + k]]);
  assert.ok(p.A >= Math.min(...vals) - 1e-12 && p.A <= Math.max(...vals) + 1e-12);
  assert.equal(probeAt(F, 0, 0).e, -1);
  assert.equal(probeAt({ ...F, A: null }, 30, 20).A, null, "no A in the bundle: null, not zero");
});

test("quantities: Br and Bθ of a purely radial and a purely tangential vector", () => {
  assert.ok(Math.abs(quantityOf("Br", 3, 4, 3, 4) - 5) < 1e-12);
  assert.ok(Math.abs(quantityOf("Bt", 3, 4, 3, 4)) < 1e-12);
  assert.ok(Math.abs(quantityOf("Bt", -1, 0, 0, 2) - 1) < 1e-12, "counter-clockwise positive");
  assert.ok(Number.isNaN(quantityOf("Br", 1, 1, 0, 0)));
  assert.equal(quantityOf("Bmag", 3, 4, 0, 0), 5);
});

test("flux-line levels: evenly spaced, half a step in from each end; none for a flat A", () => {
  const c = contourLevels(-1, 3, 8);
  assert.equal(c.step, 0.5);
  assert.deepEqual(c.levels, [-0.75, -0.25, 0.25, 0.75, 1.25, 1.75, 2.25, 2.75]);
  assert.ok(contourLevels(2, 2, 10).reason);
  assert.ok(contourLevels(0, 1, 0).reason);
  assert.ok(contourLevels(NaN, 1, 5).reason);
});

test("quantity stats: p99 and max of |B| and of a signed component", () => {
  const F = mockField(20, 60);
  const s = quantityStats(F, "Bmag", centroids(F));
  assert.ok(s.p99 <= s.max && s.max > 0.5 && s.max <= B_PEAK * 1.2);
  const t = quantityStats(F, "Bx", centroids(F));
  assert.ok(t.maxabs >= t.p99abs && t.maxabs > 0);
});

test("smoothed nodal B averages the surrounding elements", () => {
  const nodes = new Float32Array([0, 0, 1, 0, 0, 1, 1, 1]);
  const tris = new Uint32Array([0, 1, 2, 1, 3, 2]);
  const B = new Float32Array([1, 0, 3, 0]);
  const nb = nodalB({ nodes, tris, B, n: 4, m: 2 });
  assert.deepEqual([...nb], [1, 0, 2, 0, 2, 0, 3, 0]);   // equal areas: nodes 1 and 2 average 1 and 3
});

test("same mesh: identical arrays only", () => {
  const F = mockField(5, 12), G = mockField(5, 12), H = mockField(6, 12);
  assert.equal(sameMesh(F, G).same, true);
  assert.equal(sameMesh(F, H).same, false);
  const moved = { ...G, nodes: G.nodes.slice() };
  moved.nodes[3] += 1e-3;
  assert.match(sameMesh(F, moved).reason, /nodes moved/);
  assert.equal(sameMesh(F, null).same, false);
});

test("CSV of a probe: header, rows, empty cells where there is no element", () => {
  const t = csvText(["s_mm", "B_T"], [new Float64Array([0, 0.5]), new Float64Array([1.23456789, NaN])]);
  assert.equal(t, "s_mm,B_T\n0,1.234568\n0.5,\n");
});

test("air-gap radius from the backend's air gap (schema 1.2), never from builder metadata keys", () => {
  const gap = { unit: "millimeters", inner: 44, outer: 45, probe: 44.5, source: "radii_mm: magnet 44 to bore 45" };
  const g = gapRadius(gap, "mm");
  assert.equal(g.r, 44.5);
  assert.match(g.source, /air gap 44 to 45 mm .*radii_mm/);
  assert.equal(gapRadius(gap, "millimeters").r, 44.5);
  assert.equal(gapRadius(gap, "in"), null);                        // another length unit: no default, not converted
  assert.equal(gapRadius(gap).r, 44.5);                            // no field unit to compare with
  assert.equal(gapRadius(undefined, "mm"), null);                  // absent stays absent
  assert.equal(gapRadius({ probe_gap_radius_mm: 31.5, radii_mm: { rotor: 40, bore: 45 } }, "mm"), null);
});
