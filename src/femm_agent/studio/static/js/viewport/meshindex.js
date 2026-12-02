// Point location in the field's triangle mesh (pure). A uniform grid over the mesh's bounding box holds, per
// cell, every triangle whose bounding box overlaps the cell (compressed rows: two Int32Arrays, built in two
// passes straight from the bundle's typed arrays, no per-triangle objects). A query tests only the triangles
// of one cell, so a hover lookup costs a few dozen operations whatever the mesh size.
//
// Containment is the barycentric test with a small tolerance, so a point on a shared edge or at a node is
// inside (one of the triangles that share it is returned). Degenerate triangles (area below 1e-12 of the
// squared longest edge) contain nothing and are never returned.

const REL_EPS = 1e-9;        // barycentric tolerance: points within ~1e-9 of the triangle's size of an edge count
const DEGENERATE = 1e-12;    // |2 x area| / longest edge^2 below this: a sliver of no area

function twiceArea(nodes, tris, e) {
  const a = 2 * tris[3 * e], b = 2 * tris[3 * e + 1], c = 2 * tris[3 * e + 2];
  return (nodes[b] - nodes[a]) * (nodes[c + 1] - nodes[a + 1]) - (nodes[c] - nodes[a]) * (nodes[b + 1] - nodes[a + 1]);
}

function isDegenerate(nodes, tris, e) {
  const a = 2 * tris[3 * e], b = 2 * tris[3 * e + 1], c = 2 * tris[3 * e + 2];
  const l2 = Math.max((nodes[b] - nodes[a]) ** 2 + (nodes[b + 1] - nodes[a + 1]) ** 2,
    (nodes[c] - nodes[b]) ** 2 + (nodes[c + 1] - nodes[b + 1]) ** 2, (nodes[a] - nodes[c]) ** 2 + (nodes[a + 1] - nodes[c + 1]) ** 2);
  return !(Math.abs(twiceArea(nodes, tris, e)) > DEGENERATE * l2);
}

/** Barycentric weights [w0, w1, w2] of (x, y) in element e (any orientation). */
export function barycentric(nodes, tris, e, x, y) {
  const a = 2 * tris[3 * e], b = 2 * tris[3 * e + 1], c = 2 * tris[3 * e + 2];
  const x0 = nodes[a], y0 = nodes[a + 1];
  const d = twiceArea(nodes, tris, e);
  const w1 = ((x - x0) * (nodes[c + 1] - y0) - (nodes[c] - x0) * (y - y0)) / d;
  const w2 = ((nodes[b] - x0) * (y - y0) - (x - x0) * (nodes[b + 1] - y0)) / d;
  return [1 - w1 - w2, w1, w2];
}

/** Does element e contain (x, y) (edges included)? False for degenerate elements. */
export function contains(nodes, tris, e, x, y) {
  if (!(Number.isFinite(x) && Number.isFinite(y)) || isDegenerate(nodes, tris, e)) return false;
  const w = barycentric(nodes, tris, e, x, y);
  return w[0] >= -REL_EPS && w[1] >= -REL_EPS && w[2] >= -REL_EPS;
}

/** Linear interpolation of a nodal array at weights w in element e. */
export function interpolate(tris, values, e, w) {
  return w[0] * values[tris[3 * e]] + w[1] * values[tris[3 * e + 1]] + w[2] * values[tris[3 * e + 2]];
}

/** Reference search: the first element containing the point, testing all of them. */
export function locateBrute(nodes, tris, x, y) {
  const m = tris.length / 3;
  for (let e = 0; e < m; e++) if (contains(nodes, tris, e, x, y)) return e;
  return -1;
}

/** Build the grid index of a mesh: nodes Float32Array [n * 2], tris Uint32Array [m * 3]. */
export function buildIndex(nodes, tris) {
  const n = nodes.length / 2, m = tris.length / 3;
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (let i = 0; i < n; i++) {
    const x = nodes[2 * i], y = nodes[2 * i + 1];
    if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
  }
  const w = Math.max(x1 - x0, 1e-12), h = Math.max(y1 - y0, 1e-12);
  // about one triangle per cell on average, in cells as square as the box allows
  const cells = Math.max(1, Math.min(m, 4 * 1024 * 1024));
  const gx = Math.max(1, Math.round(Math.sqrt((cells * w) / h))), gy = Math.max(1, Math.round(cells / gx));
  const sx = gx / w, sy = gy / h;
  const cx = (v) => Math.min(gx - 1, Math.max(0, Math.floor((v - x0) * sx)));
  const cy = (v) => Math.min(gy - 1, Math.max(0, Math.floor((v - y0) * sy)));
  const start = new Int32Array(gx * gy + 1);
  const range = new Int32Array(4 * m);              // i0, i1, j0, j1 per triangle (-1: skipped, degenerate)
  for (let e = 0; e < m; e++) {
    if (isDegenerate(nodes, tris, e)) { range[4 * e] = -1; continue; }
    const a = 2 * tris[3 * e], b = 2 * tris[3 * e + 1], c = 2 * tris[3 * e + 2];
    const i0 = cx(Math.min(nodes[a], nodes[b], nodes[c])), i1 = cx(Math.max(nodes[a], nodes[b], nodes[c]));
    const j0 = cy(Math.min(nodes[a + 1], nodes[b + 1], nodes[c + 1])), j1 = cy(Math.max(nodes[a + 1], nodes[b + 1], nodes[c + 1]));
    range[4 * e] = i0; range[4 * e + 1] = i1; range[4 * e + 2] = j0; range[4 * e + 3] = j1;
    for (let j = j0; j <= j1; j++) for (let i = i0; i <= i1; i++) start[j * gx + i + 1]++;
  }
  for (let k = 0; k < gx * gy; k++) start[k + 1] += start[k];
  const items = new Int32Array(start[gx * gy]);
  const fillAt = start.slice(0, gx * gy);
  for (let e = 0; e < m; e++) {
    if (range[4 * e] < 0) continue;
    for (let j = range[4 * e + 2]; j <= range[4 * e + 3]; j++) {
      for (let i = range[4 * e]; i <= range[4 * e + 1]; i++) items[fillAt[j * gx + i]++] = e;
    }
  }
  return { nodes, tris, x0, y0, x1, y1, gx, gy, sx, sy, start, items };
}

/** The element containing (x, y), or -1 (outside the mesh, or NaN). */
export function locate(idx, x, y) {
  if (!(x >= idx.x0 && x <= idx.x1 && y >= idx.y0 && y <= idx.y1)) {
    // allow the tolerance band on the bounding box itself (points on the outer boundary)
    const tol = REL_EPS * Math.max(idx.x1 - idx.x0, idx.y1 - idx.y0);
    if (!(x >= idx.x0 - tol && x <= idx.x1 + tol && y >= idx.y0 - tol && y <= idx.y1 + tol)) return -1;
  }
  const i = Math.min(idx.gx - 1, Math.max(0, Math.floor((x - idx.x0) * idx.sx)));
  const j = Math.min(idx.gy - 1, Math.max(0, Math.floor((y - idx.y0) * idx.sy)));
  const k = j * idx.gx + i;
  for (let p = idx.start[k]; p < idx.start[k + 1]; p++) {
    const e = idx.items[p];
    const w = barycentric(idx.nodes, idx.tris, e, x, y);
    if (w[0] >= -REL_EPS && w[1] >= -REL_EPS && w[2] >= -REL_EPS) return e;
  }
  return -1;
}
