// Colour maps, ranges and legend ticks of the field view (static/js/viewport/colormap.js).
import { test } from "node:test";
import assert from "node:assert/strict";
import { srgbToOklab, oklabToSrgb, sequentialMap, divergingMap, lutBytes, rangeFor, legendTicks, quantile, isSigned, quantitiesFor, shownQty }
  from "../../src/femm_agent/studio/static/js/viewport/colormap.js";

const dE = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);

test("OKLab round trip (sRGB -> OKLab -> sRGB) and the reference white", () => {
  for (const c of [[0, 0, 0], [1, 1, 1], [0.2, 0.5, 0.9], [1, 0, 0], [0.05, 0.95, 0.4]]) {
    const back = oklabToSrgb(srgbToOklab(c));
    // the published matrices are given to 10 digits: a round trip agrees to about 1e-7
    for (let i = 0; i < 3; i++) assert.ok(Math.abs(back[i] - c[i]) < 1e-6, `${c} -> ${back}`);
  }
  const w = srgbToOklab([1, 1, 1]);
  assert.ok(Math.abs(w[0] - 1) < 1e-4 && Math.abs(w[1]) < 1e-4 && Math.abs(w[2]) < 1e-4, String(w));
});

test("sequential map: in gamut, lightness strictly increasing, equal perceptual steps", () => {
  const m = sequentialMap(256);
  assert.equal(m.rgb.length, 256);
  for (const c of m.rgb) for (const v of c) assert.ok(v >= 0 && v <= 1, String(c));
  for (let i = 1; i < 256; i++) assert.ok(m.lab[i][0] > m.lab[i - 1][0], `L not increasing at ${i}`);
  const steps = [];
  for (let i = 1; i < 256; i++) steps.push(dE(m.lab[i], m.lab[i - 1]));
  // design requirement of this map: every step within 5 % of the mean step in OKLab (the map is resampled
  // by arc length on a 4096-point path, so what is left is that sampling, well below 5 %)
  const mean = steps.reduce((a, b) => a + b, 0) / steps.length;
  for (const s of steps) assert.ok(Math.abs(s / mean - 1) < 0.05, `step ${s} vs mean ${mean}`);
  // reads on both themes: the dark end is not black (L > 0.25) and the light end not white (L < 0.97)
  assert.ok(m.lab[0][0] > 0.25 && m.lab[255][0] < 0.97);
  // the hue moves: the two ends differ in chroma direction, not only lightness (a usable colour map)
  assert.ok(dE([0, m.lab[0][1], m.lab[0][2]], [0, m.lab[255][1], m.lab[255][2]]) > 0.1);
});

test("diverging map: neutral light centre, symmetric lightness, each half monotonic", () => {
  const m = divergingMap(256);
  const L = m.lab.map((c) => c[0]);
  for (let i = 1; i < 128; i++) assert.ok(L[i] > L[i - 1], `left half at ${i}`);
  for (let i = 129; i < 256; i++) assert.ok(L[i] < L[i - 1], `right half at ${i}`);
  for (let i = 0; i < 128; i++) assert.ok(Math.abs(L[i] - L[255 - i]) < 0.01, `asymmetric at ${i}`);
  const c = m.lab[128];
  assert.ok(Math.hypot(c[1], c[2]) < 0.02, "centre is neutral");
  assert.ok(m.lab[0][2] < -0.05 && m.lab[255][1] > 0.05, "blue below, red above");
});

test("LUT bytes: RGBA, opaque, the map's colours rounded to 8 bits", () => {
  const m = sequentialMap(256);
  const b = lutBytes(m);
  assert.equal(b.length, 1024);
  assert.equal(b[3], 255);
  assert.equal(b[4 * 100], Math.round(m.rgb[100][0] * 255));
});

test("quantile and signedness", () => {
  const a = new Float32Array([5, 1, 4, 2, 3]);
  assert.equal(quantile(a, 0), 1);
  assert.equal(quantile(a, 1), 5);
  assert.equal(quantile(a, 0.5), 3);
  assert.equal(quantile(a, 0.75), 4);
  assert.deepEqual([...a], [5, 1, 4, 2, 3], "input not reordered");
  assert.ok(Number.isNaN(quantile(new Float32Array([NaN]), 0.5)));
  assert.equal(isSigned("Bx"), true);
  assert.equal(isSigned("Bmag"), false);
});

test("range modes: auto p99, max, manual; signed quantities are symmetric", () => {
  const stats = { p99: 1.2, max: 1.9, p99abs: 0.8, maxabs: 1.5 };
  assert.deepEqual(rangeFor("Bmag", "auto", stats), { lo: 0, hi: 1.2 });
  assert.deepEqual(rangeFor("Bmag", "max", stats), { lo: 0, hi: 1.9 });
  assert.deepEqual(rangeFor("Bx", "auto", stats), { lo: -0.8, hi: 0.8 });
  assert.deepEqual(rangeFor("Br", "max", stats), { lo: -1.5, hi: 1.5 });
  assert.deepEqual(rangeFor("Bmag", "manual", stats, { lo: 0.2, hi: 2 }), { lo: 0.2, hi: 2 });
  const bad = rangeFor("Bmag", "manual", stats, { lo: 2, hi: 1 });
  assert.ok(bad.error && bad.lo === 0 && bad.hi === 1.2, "a bad manual range falls back to auto with the reason");
  assert.deepEqual(rangeFor("Bmag", "auto", { p99: 0, max: 0 }), { lo: 0, hi: 1 }, "an all-zero field still has a range");
});

test("legend ticks lie inside the range, are round and include the ends' neighbourhood", () => {
  const t = legendTicks(0, 1.23, 5);
  assert.deepEqual(t, [0, 0.2, 0.4, 0.6, 0.8, 1, 1.2]);
  const s = legendTicks(-0.8, 0.8, 4);
  assert.ok(s.includes(0) && s.every((v) => v >= -0.8 && v <= 0.8));
  assert.deepEqual(legendTicks(1, 1, 5), [1]);
});

test("axisymmetric models offer |B|, Br and Bz only (no Br / B胃 about the origin)", () => {
  assert.deepEqual(quantitiesFor(false).map((q) => q.id), ["Bmag", "Bx", "By", "Br", "Bt"]);
  assert.deepEqual(quantitiesFor(true).map((q) => [q.id, q.label]), [["Bmag", "|B|"], ["Bx", "Br"], ["By", "Bz"]]);
  assert.equal(shownQty("Bt", true), "Bmag");
  assert.equal(shownQty("Br", true), "Bmag");
  assert.equal(shownQty("By", true), "By");
  assert.equal(shownQty("Bt", false), "Bt");
  assert.ok(quantitiesFor(true).every((q) => q.signed === isSigned(q.id)));
});
