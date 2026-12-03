// Chart maths: spectrum (graphs/fft.js), axis and zoom (graphs/axis.js), maps (graphs/heat.js), defaults and
// series styles.
import { test } from "node:test";
import assert from "node:assert/strict";
import { spectrum, periodWindow, uniformStep, SpectrumError } from "../../src/femm_agent/studio/static/js/graphs/fft.js";
import { ticks, scale, zoomBox, NO_ZOOM, viewDomain, nearestIndex, extent, tickText } from
  "../../src/femm_agent/studio/static/js/graphs/axis.js";
import { gridFromPoints, mapRows, contourSegments, envelope, labelPoint, rampColour, levelsOf } from
  "../../src/femm_agent/studio/static/js/graphs/heat.js";
import { defaultCharts, matchColumns, periodOf, backendThd, MAP_CALCS } from "../../src/femm_agent/studio/static/js/graphs/defaults.js";
import { rowsWhere, tableCsvRows } from "../../src/femm_agent/studio/static/js/output/stats.js";
import { seriesStyle } from "../../src/femm_agent/studio/static/js/graphs/palette.js";

const close = (a, b, tol, msg) => assert.ok(Math.abs(a - b) <= tol, `${msg || ""} ${a} vs ${b} (tol ${tol})`);

// y = 2 + 3 cos(t) + 0.5 sin(3 t) + 0.2 cos(5 t + 0.3), t = 2 pi x / P
function wave(n, period, withEnd, x0) {
  const x = [], y = [];
  const m = withEnd ? n + 1 : n;
  for (let i = 0; i < m; i++) {
    const xi = (x0 || 0) + (period * i) / n;
    const t = (2 * Math.PI * (xi - (x0 || 0))) / period;
    x.push(xi);
    y.push(2 + 3 * Math.cos(t) + 0.5 * Math.sin(3 * t) + 0.2 * Math.cos(5 * t + 0.3));
  }
  return { x, y };
}

test("spectrum of an analytic sinusoid sum: amplitudes, orders, THD (end point excluded or repeated)", () => {
  for (const withEnd of [false, true]) {
    const { x, y } = wave(36, 90, withEnd, 10);
    const s = spectrum(x, y, 90);
    assert.equal(s.periods, 1);
    assert.equal(s.samples, 36);
    assert.equal(s.droppedEnd, withEnd);
    const a = Object.fromEntries(s.orders.map((o) => [o.order, o.amplitude]));
    // double-precision DFT of 36 samples: rounding error ~ 36 x 1e-16 x 3; 1e-12 is a margin of > 1000
    close(a[0], 2, 1e-12, "mean");
    close(a[1], 3, 1e-12, "order 1");
    close(a[3], 0.5, 1e-12, "order 3");
    close(a[5], 0.2, 1e-12, "order 5");
    close(a[2], 0, 1e-12, "order 2");
    close(s.thd, Math.sqrt(0.5 ** 2 + 0.2 ** 2) / 3, 1e-12, "THD");
  }
});

test("two periods in the window: bin k is order k / 2, sub-harmonics stay zero", () => {
  const one = wave(36, 90, false);                 // 72 samples over 180 = two periods of 90
  const x = [...one.x, ...one.x.map((v) => v + 90)], y = [...one.y, ...one.y];
  const s = spectrum(x, y, 90);
  assert.equal(s.periods, 2);
  const a = Object.fromEntries(s.orders.map((o) => [o.order, o.amplitude]));
  close(a[1], 3, 1e-12);
  close(a[0.5], 0, 1e-12);
  close(s.subharmonic, 0, 1e-12);
});

test("refused: non-uniform sampling, a partial period, missing values", () => {
  const { x, y } = wave(36, 90, false);
  const bent = [...x];
  bent[5] += 0.3;
  assert.throws(() => spectrum(bent, y, 90), /non-uniform/);
  assert.throws(() => spectrum(x.slice(0, 30), y.slice(0, 30), 90), /not a whole number of periods/);
  assert.throws(() => periodWindow(x, [...y.slice(0, -1), NaN], 90), SpectrumError);
  assert.throws(() => uniformStep([0, 1, 2]), /at least 4/);
});

test("Nyquist bin is halved (same convention as femm_agent estimate.harmonics)", () => {
  const n = 8, x = [], y = [];
  for (let i = 0; i < n; i++) { x.push(i); y.push(i % 2 ? -1 : 1); }     // cos(pi i): order 4 of 8 samples
  const s = spectrum(x, y, 8);
  close(s.orders[4].amplitude, 1, 1e-12);
});

test("ticks: 1-2-2.5-5 steps covering the range; zero range widened", () => {
  const t = ticks(0.13, 9.7, 5);
  assert.equal(t.step, 2);
  assert.deepEqual(t.ticks, [2, 4, 6, 8]);
  const p = ticks(0.13, 9.7, 5, true);
  assert.deepEqual([p.lo, p.hi], [0, 10]);
  assert.deepEqual(ticks(-1e-3, 1e-3, 4).ticks.map((v) => Number(v.toPrecision(3))), [-0.001, -0.0005, 0, 0.0005, 0.001]);
  const z = ticks(5, 5, 4);
  assert.ok(z.lo < 5 && z.hi > 5);
  assert.equal(tickText(0.00025), "2.5e-4");
  assert.equal(tickText(12.5), "12.5");
});

test("scale inverts; zoom box keeps an axis on a click; reset", () => {
  const s = scale(0, 10, 100, 300);
  assert.equal(s(5), 200);
  assert.equal(s.invert(250), 7.5);
  const cur = { x: [0, 10], y: [-1, 1] };
  const z = zoomBox(NO_ZOOM, cur, 2, 4, 0.5, -0.5);
  assert.deepEqual([z.x, z.y], [[2, 4], [-0.5, 0.5]]);
  const click = zoomBox(NO_ZOOM, cur, 2, 2.05, 0, 0.001);
  assert.equal(click, NO_ZOOM);
  const xOnly = zoomBox(NO_ZOOM, cur, 2, 6, 0, 0.001);
  assert.deepEqual([xOnly.x, xOnly.y], [[2, 6], null]);
  const d = viewDomain(NO_ZOOM, [0, 10], [0, 2], 0.05);
  assert.deepEqual(d, { x: [0, 10], y: [-0.1, 2.1] });
  assert.equal(nearestIndex([0, 1, 2, 3], 2.4), 2);
  assert.deepEqual(extent([[1, NaN, 5], [-2]]), [-2, 5]);
});

test("map grid from rows, mean of repeated points, contours of a plane are exact", () => {
  const x = [], y = [], z = [];
  for (let i = 0; i < 5; i++) for (let j = 0; j < 4; j++) { x.push(i); y.push(j * 10); z.push(i + j * 10 / 10); }
  x.push(0); y.push(0); z.push(2);                          // a repeated point: mean (0 + 2) / 2 = 1
  const g = gridFromPoints(x, y, z);
  assert.deepEqual([g.nx, g.ny], [5, 4]);
  assert.equal(g.z[0], 1);
  g.z[0] = 0;
  const segs = contourSegments(g, 2.5);
  assert.ok(segs.length >= 3);
  for (const s of segs) {           // z = x + y / 10: every end point lies on x + y / 10 = 2.5 (linear interpolation is exact)
    close(s[0] + s[1] / 10, 2.5, 1e-12);
    close(s[2] + s[3] / 10, 2.5, 1e-12);
  }
  assert.ok(labelPoint(segs));
  g.z[2] = NaN;                     // a hole: no segment through cells touching it
  assert.ok(contourSegments(g, 2.5).length < segs.length);
  assert.deepEqual(levelsOf([3, 1, 1 + 1e-15, 2]), [1, 2, 3]);
});

test("envelope: the largest y with a value at each x", () => {
  const g = gridFromPoints([0, 0, 1, 1, 2], [0, 1, 0, 1, 0], [1, 1, 1, NaN, 1]);
  assert.deepEqual(envelope(g), [[0, 1], [1, 0], [2, 0]]);
  assert.equal(rampColour(0), "rgb(68, 1, 84)");
  assert.equal(rampColour(2), "rgb(253, 231, 37)");
});

test("default charts per calculation, period and backend THD", () => {
  const be = ["angle_deg_mech", "angle_deg_elec", "psi_A_Wb", "psi_B_Wb", "emf_A_V", "emf_B_V"];
  const c = defaultCharts("back_emf", be);
  assert.deepEqual(c[0], { kind: "line", x: "angle_deg_mech", ys: ["emf_A_V", "emf_B_V"], spectrum: "emf_A_V" });
  assert.deepEqual(c[1].ys, ["psi_A_Wb", "psi_B_Wb"]);
  assert.equal(defaultCharts("dq_map", ["id_A", "iq_A", "psi_d_Wb", "torque_fem_Nm"])[0].z, "torque_fem_Nm");
  assert.equal(defaultCharts("torque_vs_angle", ["current_angle_deg", "torque_Nm"])[0].spectrum, null);
  assert.deepEqual(defaultCharts("unknown", ["a", "b", "c"]), [{ kind: "line", x: "a", ys: ["b"] }]);
  assert.deepEqual(matchColumns(["emf_A_V", "emf_V", "x"], "emf_*_V"), ["emf_A_V"]);
  const res = { meta: { poles: 4 }, experiments: { cogging: { summary: { period_deg: 15 } },
    back_emf: { summary: { emf_thd: { A: 0.1 } } } } };
  assert.equal(periodOf("cogging", res).period, 15);
  assert.equal(periodOf("back_emf", res).period, 180);
  assert.equal(periodOf("dq_map", res), null);
  assert.equal(backendThd("back_emf", "emf_A_V", res).thd, 0.1);
  assert.equal(backendThd("back_emf", "psi_A_Wb", res), null);
  assert.equal(backendThd("back_emf", "emf_A_V", { experiments: { back_emf: { summary: { thd_pct: 12 } } } }).thd, 0.12);
});

test("series styles differ in colour and dash", () => {
  const s = [0, 1, 2, 3, 4, 5, 6, 7].map((i) => seriesStyle(i));
  assert.equal(new Set(s.map((x) => x.cls + "|" + x.dash)).size, 8);
  assert.equal(seriesStyle(0).dash, "");
  assert.equal(seriesStyle(3, "compare").dash, "9 4");
  assert.equal(seriesStyle(3, "external").dash, "1.5 3");
});

test("THD only when the fundamental dominates; a torque ripple reports its dominant order instead", () => {
  const x = [], y = [];
  for (let i = 0; i < 36; i++) { x.push(i * 5); const t = (2 * Math.PI * i) / 36; y.push(3 + 0.1 * Math.cos(6 * t) + 1e-6 * Math.cos(t)); }
  const s = spectrum(x, y, 180);
  assert.equal(s.thd, null);
  assert.equal(s.dominant.order, 6);
  close(s.dominant.amplitude, 0.1, 1e-12);
  close(s.mean, 3, 1e-12);
});

// a dq-map table as the table bundle gives it: columns id_A, iq_A, torque, kind (text column, schema 1.2)
function dqTable(withText) {
  const rows = [];
  for (const id of [-12, -9, -6, -3, 0]) for (const iq of [0, 3, 6, 9, 12]) rows.push([id, iq, id + iq, "grid"]);
  rows.push([-6, -12, 1, "symmetry check"], [-12, -6, 2, "symmetry check"]);    // the two check points off the lattice
  const data = new Float64Array(rows.length * 4);
  rows.forEach((r, i) => r.forEach((v, j) => { data[i * 4 + j] = typeof v === "number" ? v : NaN; }));
  return { columns: [{ name: "id_A" }, { name: "iq_A" }, { name: "torque_fem_Nm" }, { name: "kind" }], rows: rows.length, cols: 4, data,
    text: withText ? { 3: rows.map((r) => r[3]) } : {} };
}

test("map rows: the dq map's check points are left out by its kind text column, and said so", () => {
  const t = dqTable(true);
  const m = mapRows(t, 0, 1, 2, MAP_CALCS.dq_map);
  assert.equal(m.x.length, 25);
  assert.match(m.left, /2 kind = symmetry check/);
  const g = gridFromPoints(m.x, m.y, m.z);
  assert.deepEqual([g.nx, g.ny], [5, 5]);
  assert.deepEqual(g.ys, [0, 3, 6, 9, 12]);
  assert.equal(g.z[1 * 5 + 2], -6 + 3);                          // iy 1 (iq 3), ix 2 (id -6)
  // without the rule every row is a map point: the lattice gains the check points' levels
  const all = mapRows(t, 0, 1, 2, {});
  assert.equal(all.x.length, 27);
  assert.deepEqual([gridFromPoints(all.x, all.y, all.z).ny], [7]);
});

test("map rows: a table without the text column (before schema 1.2) keeps every row and says why", () => {
  const m = mapRows(dqTable(false), 0, 1, 2, MAP_CALCS.dq_map);
  assert.equal(m.x.length, 27);
  assert.match(m.left, /no text column kind/);
});

test("rowsWhere and the per-cell tag of a map (the efficiency map's region)", () => {
  const t = dqTable(true);
  const w = rowsWhere(t, { column: "kind", value: "grid" });
  assert.equal(w.keep.reduce((a, b) => a + b, 0), 25);
  assert.deepEqual(w.left, { "symmetry check": 2 });
  assert.equal(rowsWhere(t, { column: "nope", value: "x" }), null);
  const g = gridFromPoints([0, 1, 0, 1, 1], [0, 0, 1, 1, 1], [1, 2, 3, 4, 5], ["MTPA", "MTPA", "FW", "FW", "MTPV"]);
  assert.deepEqual(g.tag, ["MTPA", "MTPA", "FW", "mixed"]);
  assert.deepEqual(gridFromPoints([0, 1], [0, 0], [1, 2]).tag, [null, null]);
});

test("table CSV rows keep the text cells", () => {
  const t = dqTable(true);
  const rows = tableCsvRows(t);
  assert.deepEqual(rows[1], [-12, 0, -12, "grid"]);
  assert.deepEqual(rows[27], [-12, -6, 2, "symmetry check"]);
  assert.equal(tableCsvRows(dqTable(false))[1][3], "");
});