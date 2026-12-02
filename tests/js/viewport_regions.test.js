// Regions, region statistics, selection reducer and context-menu items (viewport/regions.js, selection.js).
import { test } from "node:test";
import assert from "node:assert/strict";
import { pointInPolygon, faceBoxes, faceAt, elementFaces, regionStats, regionAreas, blocksAreLabels, facesRect,
  facesOfMaterial, facesOfCircuit } from "../../src/femm_agent/studio/static/js/viewport/regions.js";
import { reduceSel, initialSel, menuItems, nextEnabled, measure, addProbe, removeProbe, selectionValue }
  from "../../src/femm_agent/studio/static/js/viewport/selection.js";

const sq = (x0, y0, s) => [[x0, y0], [x0 + s, y0], [x0 + s, y0 + s], [x0, y0 + s]];
// a 4 x 4 steel square with a 2 x 2 copper square drawn over it (largest first, as the page geometry)
const G = {
  faces: [
    { pts: sq(0, 0, 4), area: 16, label: 0, material: "Steel", class: "steel", circuit: null },
    { pts: sq(1, 1, 2), area: 4, label: 1, material: "Copper", class: "copper", circuit: "A", turns: 10 },
  ],
  labels: [{ x: 0.5, y: 0.5, material: "Steel", class: "steel" }, { x: 2, y: 2, material: "Copper", class: "copper" }],
};

test("point in polygon and the face on top", () => {
  assert.equal(pointInPolygon(sq(0, 0, 4), 2, 2), true);
  assert.equal(pointInPolygon(sq(0, 0, 4), 5, 2), false);
  const b = faceBoxes(G);
  assert.equal(faceAt(G, b, 2, 2), 1, "the smaller face drawn over the larger");
  assert.equal(faceAt(G, b, 0.5, 3.5), 0);
  assert.equal(faceAt(G, b, 9, 9), -1);
  assert.equal(faceAt(G, b, 2, 2, (i) => i === 1), 0, "a hidden face lets the one below through");
});

test("region areas subtract the faces drawn over them", () => {
  assert.deepEqual([...regionAreas(G, faceBoxes(G))], [12, 4]);
});

// two elements in the copper square (areas 2 and 1, |B| 1 and 4), one in the steel (area 0.5, |B| 2)
const F = {
  nodes: new Float32Array([1, 1, 3, 1, 3, 3, 1, 3, 2, 3, 0, 0, 1, 0, 0, 1]),
  tris: new Uint32Array([0, 1, 2, 0, 4, 3, 5, 6, 7]),
  B: new Float32Array([0.6, 0.8, 0, 4, 2, 0]),
  block: new Int32Array([1, 1, 0]), m: 3,
};
F.cents = new Float32Array([7 / 3, 5 / 3, 4 / 3, 7 / 3, 1 / 3, 1 / 3]);

test("elements to faces: through the labels when the block table is the label list, else by centroid", () => {
  const blocks = [{ material: "Steel", class: "steel" }, { material: "Copper", class: "copper" }];
  assert.equal(blocksAreLabels(blocks, G.labels), true);
  const a = elementFaces(G, F, blocks, F.cents);
  assert.equal(a.method, "labels");
  assert.deepEqual([...a.map], [1, 1, 0]);
  const b = elementFaces(G, F, [{ material: "X", class: "air" }], F.cents);
  assert.equal(b.method, "centroids");
  assert.deepEqual([...b.map], [1, 1, 0]);
});

test("region statistics against a hand computation", () => {
  const map = new Int32Array([1, 1, 0]);
  const s = regionStats(F, map, new Set([1]));
  // areas: triangle (1,1)(3,1)(3,3) = 2, triangle (1,1)(2,3)(1,3) = 1; |B| = 1 and 4
  assert.equal(s.count, 2);
  assert.ok(Math.abs(s.area - 3) < 1e-12);
  assert.ok(Math.abs(s.meanB - (2 * 1 + 1 * 4) / 3) < 1e-6);     // float32 B: 0.6 and 0.8 are not exact
  assert.equal(s.maxB, 4);
  const both = regionStats(F, map, new Set([0, 1]));
  assert.ok(Math.abs(both.meanB - (2 * 1 + 1 * 4 + 0.5 * 2) / 3.5) < 1e-6);
  assert.equal(regionStats(F, map, new Set([7])).count, 0);
});

test("selection reducer: click, ctrl-click toggles, empty click clears, hide and isolate", () => {
  let s = initialSel();
  s = reduceSel(s, { type: "pick", face: 2 });
  assert.deepEqual(s.faces, [2]);
  s = reduceSel(s, { type: "pick", face: 5, add: true });
  assert.deepEqual(s.faces, [2, 5]);
  s = reduceSel(s, { type: "pick", face: 2, add: true });
  assert.deepEqual(s.faces, [5]);
  assert.equal(reduceSel(s, { type: "pick", face: -1, add: true }), s, "ctrl-click on nothing keeps the selection");
  assert.deepEqual(reduceSel(s, { type: "pick", face: -1 }).faces, []);
  s = reduceSel(s, { type: "set", faces: [1, 3, 5] });
  s = reduceSel(s, { type: "hide", faces: [3] });
  assert.deepEqual(s.hidden, [3]);
  assert.deepEqual(s.faces, [1, 5]);
  s = reduceSel(s, { type: "isolate", faces: [5], total: 7 });
  assert.deepEqual(s.hidden, [0, 1, 2, 3, 4, 6]);
  assert.deepEqual(s.faces, [5]);
  assert.deepEqual(reduceSel(s, { type: "showAll" }).hidden, []);
  assert.equal(reduceSel(s, { type: "nonsense" }), s);
  assert.ok(Object.isFrozen(s));
});

test("context-menu items: what is disabled and why", () => {
  const base = { face: 1, material: "Copper", circuit: "A", inMesh: true, hasField: true, hiddenCount: 0, clipboard: true };
  const on = (c) => Object.fromEntries(menuItems(c).map((i) => [i.id, i]));
  let m = on(base);
  assert.ok(Object.values(m).filter((i) => i.id !== "showAll").every((i) => i.enabled));
  assert.equal(m.showAll.enabled, false);
  assert.match(m.showAll.reason, /nothing is hidden/);
  m = on({ ...base, face: -1 });
  for (const id of ["properties", "selectMaterial", "selectCircuit", "zoomRegion", "isolate", "hide"]) {
    assert.equal(m[id].enabled, false, id);
    assert.match(m[id].reason, /no region/);
  }
  assert.equal(m.measure.enabled, true);
  m = on({ ...base, circuit: null, hasField: false });
  assert.match(m.selectCircuit.reason, /no circuit/);
  assert.match(m.pinProbe.reason, /no field/);
  assert.equal(m.copyCoords.enabled, true);
  m = on({ ...base, inMesh: false, clipboard: false });
  assert.match(m.pinProbe.reason, /outside/);
  assert.equal(m.copyCoords.enabled, false);
  assert.equal(on({ ...base, hiddenCount: 2 }).showAll.enabled, true);
});

test("keyboard walk over the menu skips disabled items and wraps", () => {
  const items = [{ enabled: true }, { enabled: false }, { enabled: true }, { enabled: false }];
  assert.equal(nextEnabled(items, 0, 1), 2);
  assert.equal(nextEnabled(items, 2, 1), 0);
  assert.equal(nextEnabled(items, 0, -1), 2);
  assert.equal(nextEnabled([{ enabled: false }], 0, 1), -1);
});

test("measurement, probes, selection value", () => {
  const m = measure([10, 0], [0, 10]);
  assert.ok(Math.abs(m.dist - Math.SQRT2 * 10) < 1e-12);
  assert.ok(Math.abs(m.angle - 135) < 1e-12);
  assert.ok(Math.abs(m.sweep - 90) < 1e-12);
  assert.ok(Math.abs(measure([-1, -0.01], [-1, 0.01]).sweep + 1.146) < 0.01, "the short way across +-180 deg");
  let p = addProbe([], 1, 2);
  p = addProbe(p, 3, 4);
  assert.deepEqual(p.map((q) => q.id), [1, 2]);
  p = removeProbe(p, 1);
  assert.deepEqual(addProbe(p, 0, 0).map((q) => q.id), [2, 3]);
  const mv = { excitations: { circuits: [{ name: "A", kind: "series", current_A: 10, phase: "A", turns: 40 }] } };
  const v = selectionValue(G, [0, 1], mv, "mm", [12, 4]);
  assert.equal(v.index, 1);
  assert.equal(v.material, "Copper");
  assert.deepEqual(v.drive, { kind: "series", current_A: 10, phase: "A", turns: 40 });
  assert.equal(v.areaAll, 16);
  assert.equal(selectionValue(G, [], mv, "mm"), null);
  assert.deepEqual(facesOfMaterial(G, "Copper"), [1]);
  assert.deepEqual(facesOfCircuit(G, "A"), [1]);
  assert.deepEqual(facesRect(faceBoxes(G), [1]), { x0: 1, x1: 3, y0: 1, y1: 3 });
});
