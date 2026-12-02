// Regions of the page geometry and the field elements in them (pure).
//
// The page geometry lists faces largest first; each smaller face is drawn over the larger ones, so the
// region under a point is the LAST face in the list that contains it. Elements are given to faces in one of
// two ways, whichever applies:
//   "labels"    the bundle's block table is the geometry's label list (same length, same material and class
//               at every index: the FEMM 5 backend writes one block per block label) and each face names its
//               label, so element -> block -> label -> face is exact;
//   "centroids" otherwise (the mock backend numbers its blocks differently): the face under each element's
//               centroid. Exact for meshes that follow the region boundaries, which a FE mesh does.

/** Even-odd point in polygon; pts [[x, y], ...] (closing edge implied). */
export function pointInPolygon(pts, x, y) {
  let inside = false;
  for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
    const xi = pts[i][0], yi = pts[i][1], xj = pts[j][0], yj = pts[j][1];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

/** Bounding boxes of the faces [x0, y0, x1, y1] (Float64Array [faces * 4]). */
export function faceBoxes(g) {
  const out = new Float64Array(4 * g.faces.length);
  g.faces.forEach((f, i) => {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const [x, y] of f.pts) { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
    out.set([x0, y0, x1, y1], 4 * i);
  });
  return out;
}

/** Index of the face drawn on top at (x, y), or -1. `skip(i)` leaves faces out (hidden ones). */
export function faceAt(g, boxes, x, y, skip) {
  for (let i = g.faces.length - 1; i >= 0; i--) {
    if (skip && skip(i)) continue;
    if (x < boxes[4 * i] || x > boxes[4 * i + 2] || y < boxes[4 * i + 1] || y > boxes[4 * i + 3]) continue;
    if (pointInPolygon(g.faces[i].pts, x, y)) return i;
  }
  return -1;
}

/** Can element blocks be mapped through the labels? (see the header) */
export function blocksAreLabels(blocks, labels) {
  if (!Array.isArray(blocks) || !Array.isArray(labels) || !blocks.length || blocks.length !== labels.length) return false;
  return blocks.every((b, i) => b.material === labels[i].material && b.class === labels[i].class);
}

/** {map: Int32Array [m] face per element (-1 none), method}. F: field (nodes, tris, block, m), blocks: meta.blocks. */
export function elementFaces(g, F, blocks, cents) {
  const map = new Int32Array(F.m).fill(-1);
  if (blocksAreLabels(blocks, g.labels)) {
    const faceOfLabel = new Int32Array(g.labels.length).fill(-1);
    g.faces.forEach((f, i) => { if (typeof f.label === "number" && f.label >= 0 && f.label < faceOfLabel.length) faceOfLabel[f.label] = i; });
    for (let e = 0; e < F.m; e++) {
      const b = F.block[e];
      map[e] = b >= 0 && b < faceOfLabel.length ? faceOfLabel[b] : -1;
    }
    return { map, method: "labels" };
  }
  const boxes = faceBoxes(g);
  for (let e = 0; e < F.m; e++) map[e] = faceAt(g, boxes, cents[2 * e], cents[2 * e + 1]);
  return { map, method: "centroids" };
}

/**
 * Statistics of |B| over the elements whose face is in `faces` (a Set): area (model units^2), area-weighted
 * mean |B| and the largest element |B| (T). Computed here from the mesh, not by the solver.
 */
export function regionStats(F, map, faces, Bv) {
  const B = Bv || F.B;
  let area = 0, sum = 0, max = -Infinity, count = 0;
  for (let e = 0; e < F.m; e++) {
    if (!faces.has(map[e])) continue;
    const a = 2 * F.tris[3 * e], b = 2 * F.tris[3 * e + 1], c = 2 * F.tris[3 * e + 2];
    const ar = Math.abs((F.nodes[b] - F.nodes[a]) * (F.nodes[c + 1] - F.nodes[a + 1]) - (F.nodes[c] - F.nodes[a]) * (F.nodes[b + 1] - F.nodes[a + 1])) / 2;
    const bm = Math.hypot(B[2 * e], B[2 * e + 1]);
    area += ar; sum += ar * bm; count++;
    if (bm > max) max = bm;
  }
  return count ? { count, area, meanB: sum / area, maxB: max } : { count: 0, area: 0, meanB: NaN, maxB: NaN };
}

/** A point inside face j and outside the faces drawn over it: its block label, else its first vertex average. */
function insidePoint(g, j) {
  const f = g.faces[j];
  const lab = typeof f.label === "number" ? g.labels[f.label] : null;
  if (lab) return [lab.x, lab.y];
  let x = 0, y = 0;
  for (const p of f.pts) { x += p[0]; y += p[1]; }
  return [x / f.pts.length, y / f.pts.length];
}

/**
 * Area of each region as seen (model units^2): the face's polygon area minus the polygons of the faces drawn
 * directly over it (its children: the faces whose inside point it is the topmost earlier face to contain).
 */
export function regionAreas(g, boxes) {
  const area = Float64Array.from(g.faces, (f) => Math.abs(f.area || 0));
  for (let j = 1; j < g.faces.length; j++) {
    const [x, y] = insidePoint(g, j);
    for (let i = j - 1; i >= 0; i--) {
      if (x < boxes[4 * i] || x > boxes[4 * i + 2] || y < boxes[4 * i + 1] || y > boxes[4 * i + 3]) continue;
      if (pointInPolygon(g.faces[i].pts, x, y)) { area[i] -= Math.abs(g.faces[j].area || 0); break; }
    }
  }
  return area;
}

/** Bounding rectangle {x0, x1, y0, y1} of a set of faces (zoom to region). */
export function facesRect(boxes, faces) {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const i of faces) {
    x0 = Math.min(x0, boxes[4 * i]); y0 = Math.min(y0, boxes[4 * i + 1]);
    x1 = Math.max(x1, boxes[4 * i + 2]); y1 = Math.max(y1, boxes[4 * i + 3]);
  }
  return Number.isFinite(x0) ? { x0, x1, y0, y1 } : null;
}

export const facesOfMaterial = (g, material) => g.faces.flatMap((f, i) => (material && f.material === material ? [i] : []));
export const facesOfCircuit = (g, circuit) => g.faces.flatMap((f, i) => (circuit && f.circuit === circuit ? [i] : []));
