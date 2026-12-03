// View transform maths of the integrated viewport (static/js/viewport/transform.js).
import { test } from "node:test";
import assert from "node:assert/strict";
import { fitView, toScreen, toModel, zoomAbout, panBy, boxView, visibleRect, glMatrix, viewBoxText, rectView, keepOrFit, tipPlace }
  from "../../src/femm_agent/studio/static/js/viewport/transform.js";

// round-trips are exact up to double rounding: a few ulps of numbers of order 1e3
const EPS = 1e-9;
const close = (a, b, eps = EPS) => assert.ok(Math.abs(a - b) <= eps * Math.max(1, Math.abs(a), Math.abs(b)), `${a} vs ${b}`);

test("fit puts the box centre in the middle and the box inside with the padding", () => {
  const v = fitView({ xmin: -10, xmax: 30, ymin: 0, ymax: 10 }, 800, 400, 0.04);
  close(v.cx, 10); close(v.cy, 5);
  // width 40 * 1.08 = 43.2 units into 800 px; height 10.8 into 400 -> the width limits: k = 800 / 43.2
  close(v.k, 800 / 43.2);
  const [sx0, sy0] = toScreen(v, 800, 400, -10, 10);
  const [sx1, sy1] = toScreen(v, 800, 400, 30, 0);
  assert.ok(sx0 > 0 && sx1 < 800 && sy0 > 0 && sy1 < 400);
  close(sx0, 800 - sx1);                     // symmetric margins
  assert.ok(sy0 < sy1, "model y up is screen y down");
});

test("toModel inverts toScreen", () => {
  const v = { cx: 3.5, cy: -7.25, k: 12.5 };
  for (const [x, y] of [[0, 0], [100, -3], [-1e3, 1e3]]) {
    const [sx, sy] = toScreen(v, 640, 480, x, y);
    const [x2, y2] = toModel(v, 640, 480, sx, sy);
    close(x2, x); close(y2, y);
  }
});

test("zoom about a screen point keeps the model point under it fixed", () => {
  const v = { cx: 0, cy: 0, k: 2 };
  const before = toModel(v, 500, 300, 410, 37);
  const z = zoomAbout(v, 3, 410, 37, 500, 300, { kmin: 0.1, kmax: 100 });
  close(z.k, 6);
  const after = toModel(z, 500, 300, 410, 37);
  close(after[0], before[0]); close(after[1], before[1]);
});

test("zoom is clamped to the limits and returns the same view when nothing changes", () => {
  const v = { cx: 1, cy: 2, k: 50 };
  const z = zoomAbout(v, 10, 0, 0, 100, 100, { kmin: 1, kmax: 100 });
  close(z.k, 100);
  assert.equal(zoomAbout(z, 2, 0, 0, 100, 100, { kmin: 1, kmax: 100 }), z);
});

test("pan moves the model by the dragged pixels (y flipped)", () => {
  const v = { cx: 0, cy: 0, k: 4 };
  const p = panBy(v, 40, -20);
  close(p.cx, -10); close(p.cy, -5);
  // the model point that was at the drag start is now under the drag end
  const m0 = toModel(v, 200, 200, 50, 60);
  const s1 = toScreen(p, 200, 200, m0[0], m0[1]);
  close(s1[0], 90); close(s1[1], 40);
});

test("box zoom fits the dragged rectangle whatever the drag direction", () => {
  const v = { cx: 0, cy: 0, k: 1 };
  const a = boxView(v, 400, 400, 100, 100, 300, 200, 0);
  const b = boxView(v, 400, 400, 300, 200, 100, 100, 0);
  assert.deepEqual(a, b);
  close(a.k, 2);                            // 200 px of 1-unit pixels into 400 px
  const c = toModel(v, 400, 400, 200, 150);
  close(a.cx, c[0]); close(a.cy, c[1]);
  assert.equal(boxView(v, 400, 400, 10, 10, 12, 11, 0), null, "a click is not a box");
});

test("visible rect, SVG viewBox and the GL matrix describe the same mapping", () => {
  const v = { cx: 12, cy: -4, k: 7.5 }, W = 640, H = 360;
  const r = visibleRect(v, W, H);
  close(r.x1 - r.x0, W / v.k); close(r.y1 - r.y0, H / v.k);
  const [x, y, w, h] = viewBoxText(v, W, H).split(" ").map(Number);
  close(x, r.x0); close(y, -r.y1); close(w, r.x1 - r.x0); close(h, r.y1 - r.y0);
  const m = glMatrix(v, W, H);              // clip = (m0 * x + m2, m1 * y + m3)
  for (const [px, py] of [[r.x0, r.y0], [r.x1, r.y1], [v.cx, v.cy], [20, 3]]) {
    const [sx, sy] = toScreen(v, W, H, px, py);
    close((m[0] * px + m[2] + 1) / 2 * W, sx, 1e-6);
    close((1 - (m[1] * py + m[3])) / 2 * H, sy, 1e-6);
  }
});

test("rectView fits a model rectangle (zoom to region)", () => {
  const v = rectView({ x0: 10, x1: 20, y0: 0, y1: 5 }, 200, 100, 0);
  close(v.cx, 15); close(v.cy, 2.5); close(v.k, 20);
});

test("keepOrFit: same template keeps a zoomed-in view, a new template refits", () => {
  const box = { xmin: -10, xmax: 10, ymin: -10, ymax: 10 };
  const zoomed = { cx: 3, cy: 3, k: 100 };
  assert.equal(keepOrFit(zoomed, true, "a", "a", box, 200, 200), zoomed);
  const f = keepOrFit(zoomed, true, "a", "b", box, 200, 200);
  assert.notEqual(f, zoomed);
  close(f.cx, 0);
  const g = keepOrFit(null, false, null, "a", box, 200, 200);
  close(g.cy, 0);
});

test("hover tooltip: below right, else another corner, never on the docked probe chart; hidden over it", () => {
  const W = 800, H = 600;
  assert.deepEqual(tipPlace(100, 100, 200, 60, W, H, null), { left: 116, top: 116 });
  assert.deepEqual(tipPlace(700, 100, 200, 60, W, H, null), { left: 488, top: 116 });            // right edge: left of it
  // the probe chart docked bottom right (as in the arc-probe layout): the pointer just above it
  const dock = { x: 332, y: 420, w: 460, h: 172 };
  const at = tipPlace(500, 380, 200, 60, W, H, dock);
  assert.deepEqual(at, { left: 516, top: 308 });                                                  // above, clear of the chart
  const r = { x: at.left, y: at.top, w: 200, h: 60 };
  assert.ok(r.y + r.h <= dock.y || r.x + r.w <= dock.x, "no overlap");
  assert.deepEqual(tipPlace(500, 380, 200, 60, W, H, null), { left: 516, top: 396 });            // without the chart: below (on it)
  assert.equal(tipPlace(600, 500, 200, 60, W, H, dock), null);                                    // pointer over the chart
  assert.equal(tipPlace(400, 300, 790, 590, W, H, dock), null);                                  // nowhere clear
});
