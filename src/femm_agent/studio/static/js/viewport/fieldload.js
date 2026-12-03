// Loading a job's field bundle into the viewport's field shape (fieldmath.js header): fetch and decode
// (bundle.js validates and views the fetched buffer), check the arrays, build the point-location index and the
// element centroids. Each step is timed (performance.now) for the field info panel and the measurements in
// docs/dev/studio-architecture.md. Element -> region maps and quantity statistics are cached per field on demand.

import { fetchBundle } from "../api.js";
import { buildIndex } from "./meshindex.js";
import { centroids, quantityStats, nodalB, extent } from "./fieldmath.js";
import { elementFaces } from "./regions.js";

const now = () => performance.now();

/** The field of a job: {F, meta, perf} or throws with a message the viewport can show. */
export async function loadField(jobId) {
  const t0 = now();
  const b = await fetchBundle(jobId, "field");
  const t1 = now();
  if (b.kind !== "field") throw new Error(`job ${jobId}: the bundle is a ${b.kind} bundle, not a field`);
  const a = b.arrays;
  for (const k of ["nodes", "triangles", "B"]) if (!a[k]) throw new Error(`job ${jobId}: the field bundle has no ${k}`);
  const n = a.nodes.shape[0], m = a.triangles.shape[0];
  if (a.nodes.shape[1] !== 2 || a.triangles.shape[1] !== 3 || a.B.shape[0] !== m || a.nodes.dtype !== "float32" ||
    a.triangles.dtype !== "uint32" || a.B.dtype !== "float32") throw new Error(`job ${jobId}: unexpected field array shapes or types`);
  const F = {
    job: jobId, nodes: a.nodes.data, tris: a.triangles.data, B: a.B.data, n, m,
    A: a.A && a.A.dtype === "float32" && a.A.shape[0] === n ? a.A.data : null,
    block: a.block && a.block.shape[0] === m ? a.block.data : new Int32Array(m).fill(-1),
    meta: b.meta, bytes: b.dataStart + Object.values(a).reduce((s, x) => s + x.data.byteLength, 0),
  };
  const t2 = now();
  F.idx = buildIndex(F.nodes, F.tris);
  const t3 = now();
  F.cents = centroids(F);
  F.Aext = F.A ? extent(F.A) : null;
  F.cache = { stats: {}, faces: null, facesKey: null, nodalB: null };
  F.perf = { fetchDecode_ms: t1 - t0, check_ms: t2 - t1, index_ms: t3 - t2, centroids_ms: now() - t3 };
  return F;
}

/** Why there are no flux lines for this field, or "" when A is there. */
export function noLinesReason(F) {
  if (F.A) return "";
  const why = F.meta && F.meta.absent && F.meta.absent.A;
  return "no flux lines: the bundle has no A" + (why ? ` (${why})` : "");
}

/** Colour statistics of a quantity (cached per field and per compare field). */
export function statsOf(F, q, B2) {
  const key = q + (B2 ? ":diff" : "");
  if (!F.cache.stats[key]) {
    let B = F.B;
    if (B2) { B = new Float32Array(F.B.length); for (let i = 0; i < B.length; i++) B[i] = F.B[i] - B2[i]; }
    F.cache.stats[key] = quantityStats(F, q, F.cents, B);
  }
  return F.cache.stats[key];
}

/** Element -> face map for a page geometry (cached per geometry object), with its build time. */
export function facesOf(F, g) {
  if (F.cache.facesKey !== g) {
    const t = now();
    F.cache.faces = elementFaces(g, F, (F.meta && F.meta.blocks) || [], F.cents);
    F.cache.faces.ms = now() - t;
    F.cache.facesKey = g;
  }
  return F.cache.faces;
}

export function nodalOf(F) {
  if (!F.cache.nodalB) F.cache.nodalB = nodalB(F);
  return F.cache.nodalB;
}
