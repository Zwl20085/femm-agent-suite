// Point location in a triangle mesh (static/js/viewport/meshindex.js), checked against brute force.
import { test } from "node:test";
import assert from "node:assert/strict";
import { buildIndex, locate, locateBrute, contains, barycentric, interpolate }
  from "../../src/femm_agent/studio/static/js/viewport/meshindex.js";

// deterministic pseudo-random numbers (mulberry32)
function rng(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** A jittered structured mesh on [0, nx] x [0, ny] plus degenerate triangles appended at the end. */
function mesh(nx, ny, seed) {
  const r = rng(seed);
  const nodes = [];
  for (let j = 0; j <= ny; j++) {
    for (let i = 0; i <= nx; i++) {
      const inner = i > 0 && i < nx && j > 0 && j < ny;
      nodes.push(i + (inner ? (r() - 0.5) * 0.6 : 0), j + (inner ? (r() - 0.5) * 0.6 : 0));
    }
  }
  const tris = [];
  const id = (i, j) => j * (nx + 1) + i;
  for (let j = 0; j < ny; j++) {
    for (let i = 0; i < nx; i++) {
      tris.push(id(i, j), id(i + 1, j), id(i + 1, j + 1), id(i, j), id(i + 1, j + 1), id(i, j + 1));
    }
  }
  // degenerate: a repeated node, and three collinear nodes along the bottom edge
  tris.push(id(2, 2), id(2, 2), id(3, 3), id(0, 0), id(1, 0), id(2, 0));
  return { nodes: new Float32Array(nodes), tris: new Uint32Array(tris), m: tris.length / 3, nReal: nx * ny * 2 };
}

test("every located element contains the point, and none is found exactly when brute force finds none", () => {
  const M = mesh(30, 20, 7);
  const idx = buildIndex(M.nodes, M.tris);
  const r = rng(99);
  const pts = [];
  for (let i = 0; i < 4000; i++) pts.push([-2 + r() * 34, -2 + r() * 24]);            // inside and outside
  for (let e = 0; e < M.nReal; e += 7) {                                               // on edges and at nodes
    const a = M.tris[3 * e], b = M.tris[3 * e + 1];
    const ax = M.nodes[2 * a], ay = M.nodes[2 * a + 1], bx = M.nodes[2 * b], by = M.nodes[2 * b + 1];
    pts.push([(ax + bx) / 2, (ay + by) / 2], [ax, ay]);
  }
  pts.push([0, 0], [30, 20], [15, 0], [30, 10]);                                       // outer corners and edges
  let inside = 0;
  for (const [x, y] of pts) {
    const got = locate(idx, x, y);
    const brute = locateBrute(M.nodes, M.tris, x, y);
    assert.equal(got >= 0, brute >= 0, `found ${got}, brute force ${brute} at ${x}, ${y}`);
    if (got >= 0) {
      inside++;
      assert.ok(contains(M.nodes, M.tris, got, x, y), `element ${got} does not contain ${x}, ${y}`);
      assert.ok(got < M.nReal, "a degenerate triangle is never returned");
    }
  }
  assert.ok(inside > 3000 && inside < pts.length, "the sample has points inside and outside");
});

test("index cells: a point well outside the bbox and NaN are not located", () => {
  const M = mesh(4, 4, 1);
  const idx = buildIndex(M.nodes, M.tris);
  assert.equal(locate(idx, 100, 100), -1);
  assert.equal(locate(idx, NaN, 1), -1);
  assert.equal(locate(idx, -1e-3, 2), -1);
});

test("barycentric weights sum to one and reproduce a linear field exactly", () => {
  const M = mesh(10, 10, 3);
  const n = M.nodes.length / 2;
  const A = new Float32Array(n);
  for (let i = 0; i < n; i++) A[i] = 0.25 + 2 * M.nodes[2 * i] - 0.5 * M.nodes[2 * i + 1];
  const idx = buildIndex(M.nodes, M.tris);
  const r = rng(5);
  for (let k = 0; k < 500; k++) {
    const x = 0.01 + r() * 9.98, y = 0.01 + r() * 9.98;
    const e = locate(idx, x, y);
    const w = barycentric(M.nodes, M.tris, e, x, y);
    assert.ok(Math.abs(w[0] + w[1] + w[2] - 1) < 1e-12);
    // float32 nodal values: the linear field is exact to the float32 rounding of A (about 6e-8 x |A| <= 25)
    assert.ok(Math.abs(interpolate(M.tris, A, e, w) - (0.25 + 2 * x - 0.5 * y)) < 1e-5);
  }
});

test("hand case: a single right triangle", () => {
  const nodes = new Float32Array([0, 0, 2, 0, 0, 2]);
  const tris = new Uint32Array([0, 1, 2]);
  const A = new Float32Array([1, 3, 5]);
  const w = barycentric(nodes, tris, 0, 0.5, 0.5);
  assert.deepEqual(w.map((v) => Math.round(v * 1e12) / 1e12), [0.5, 0.25, 0.25]);
  assert.equal(interpolate(tris, A, 0, w), 0.5 * 1 + 0.25 * 3 + 0.25 * 5);
  const idx = buildIndex(nodes, tris);
  assert.equal(locate(idx, 1, 1), 0, "on the hypotenuse");
  assert.equal(locate(idx, 1.01, 1.01), -1);
});
