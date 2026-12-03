// Maps (pure): scattered (x, y, z) rows to a regular grid, contour lines by marching squares, and the colour
// ramp. The dq flux / torque maps and the efficiency map are tables whose rows lie on a regular (x, y) grid.

import { rowsWhere } from "../output/stats.js";

/** Distinct values of xs, sorted, merging values closer than `tol` x the range (default 1e-9). */
export function levelsOf(xs, tol) {
  const v = Array.from(xs).filter(Number.isFinite).sort((a, b) => a - b);
  if (!v.length) return [];
  const t = (tol === undefined ? 1e-9 : tol) * Math.max(1e-300, v[v.length - 1] - v[0] || Math.abs(v[0]) || 1);
  const out = [v[0]];
  for (const x of v) if (x - out[out.length - 1] > t) out.push(x);
  return out;
}

function indexOf(levels, v, tol) {
  let lo = 0, hi = levels.length - 1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (Math.abs(levels[mid] - v) <= tol) return mid;
    if (levels[mid] < v) lo = mid + 1; else hi = mid - 1;
  }
  return -1;
}

/**
 * The x, y, z columns (indices ix, iy, iz) of a table's map rows: with spec.rows {column, value} only the rows whose
 * text in that column is value (stats.rowsWhere); spec.tag names a text column shown per cell. {x, y, z, tags, left}:
 * left says what was left out and why, or that the table has no such text column (a bundle older than schema 1.2:
 * then every row is drawn and the note says so; nothing is dropped by guessing).
 */
export function mapRows(t, ix, iy, iz, spec) {
  const s = spec || {};
  const sel = rowsWhere(t, s.rows);
  const keep = sel ? sel.keep : new Uint8Array(t.rows).fill(1);
  const jt = s.tag ? t.columns.findIndex((c) => c.name === s.tag) : -1;
  const txt = jt >= 0 && t.text ? t.text[jt] : null;
  const x = [], y = [], z = [], tags = txt ? [] : null;
  for (let i = 0; i < t.rows; i++) {
    if (!keep[i]) continue;
    x.push(t.data[i * t.cols + ix]); y.push(t.data[i * t.cols + iy]); z.push(t.data[i * t.cols + iz]);
    if (tags) tags.push(txt[i]);
  }
  let left = "";
  if (s.rows && !sel) left = `every row drawn: the table has no text column ${s.rows.column} to tell the ${s.rows.value} rows from the others`;
  else if (sel) {
    const parts = Object.entries(sel.left).map(([k, n]) => `${n} ${s.rows.column} = ${k}`);
    if (parts.length) left = `left out: ${parts.join(", ")} (only ${s.rows.column} = ${s.rows.value} rows are map points)`;
  }
  return { x, y, z, tags, left };
}

/** {xs, ys, z: Float64Array ny*nx (row iy = ys[iy]), n: counts, tag} with the mean z of the rows at each grid point;
 *  NaN where no row with a finite z lies. Rows with non-finite x or y are ignored. `tags` (optional): a text per row
 *  (a table's text column, e.g. the efficiency map's region); tag[k] is the text of the rows at point k when they
 *  agree, "mixed" when they do not, null without one. */
export function gridFromPoints(x, y, z, tags) {
  const xs = levelsOf(x), ys = levelsOf(y);
  const nx = xs.length, ny = ys.length;
  const sum = new Float64Array(nx * ny), cnt = new Uint32Array(nx * ny);
  const tag = new Array(nx * ny).fill(null);
  const tx = 1e-9 * Math.max(1e-300, (xs[nx - 1] - xs[0]) || 1), ty = 1e-9 * Math.max(1e-300, (ys[ny - 1] - ys[0]) || 1);
  for (let i = 0; i < x.length; i++) {
    if (!Number.isFinite(x[i]) || !Number.isFinite(y[i]) || !Number.isFinite(z[i])) continue;
    const ix = indexOf(xs, x[i], tx), iy = indexOf(ys, y[i], ty);
    if (ix < 0 || iy < 0) continue;
    const k = iy * nx + ix;
    const t = tags ? tags[i] : null;
    if (t !== null && t !== undefined) tag[k] = cnt[k] && tag[k] !== t ? "mixed" : t;
    else if (cnt[k] && tag[k] !== null) tag[k] = "mixed";
    sum[k] += z[i];
    cnt[k] += 1;
  }
  const zz = new Float64Array(nx * ny);
  for (let k = 0; k < zz.length; k++) zz[k] = cnt[k] ? sum[k] / cnt[k] : NaN;
  return { xs, ys, z: zz, n: cnt, tag, nx, ny };
}

/**
 * Contour segments of grid g at `level` by marching squares with linear interpolation on the cell edges:
 * [[x1, y1, x2, y2], ...] in data coordinates. A cell with a NaN corner gives no segment. Saddle cells are split by
 * the cell-centre mean.
 */
export function contourSegments(g, level) {
  const { xs, ys, z, nx, ny } = g;
  const segs = [];
  const at = (ix, iy) => z[iy * nx + ix];
  for (let iy = 0; iy < ny - 1; iy++) {
    for (let ix = 0; ix < nx - 1; ix++) {
      const v = [at(ix, iy), at(ix + 1, iy), at(ix + 1, iy + 1), at(ix, iy + 1)];
      if (v.some((q) => !Number.isFinite(q))) continue;
      const c = [[xs[ix], ys[iy]], [xs[ix + 1], ys[iy]], [xs[ix + 1], ys[iy + 1]], [xs[ix], ys[iy + 1]]];
      const pts = [];
      for (let e = 0; e < 4; e++) {
        const a = v[e], b = v[(e + 1) % 4];
        if ((a < level) !== (b < level)) {
          const t = (level - a) / (b - a);
          const p = c[e], q = c[(e + 1) % 4];
          pts.push([p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1]), e]);
        }
      }
      if (pts.length === 2) segs.push([pts[0][0], pts[0][1], pts[1][0], pts[1][1]]);
      else if (pts.length === 4) {
        const centre = (v[0] + v[1] + v[2] + v[3]) / 4;
        const pair = (centre < level) === (v[0] < level) ? [[0, 3], [1, 2]] : [[0, 1], [2, 3]];
        for (const [i, j] of pair) segs.push([pts[i][0], pts[i][1], pts[j][0], pts[j][1]]);
      }
    }
  }
  return segs;
}

/** Where to put a level's label: the midpoint of its segment closest to the centre of all its segments. */
export function labelPoint(segs) {
  if (!segs.length) return null;
  let cx = 0, cy = 0;
  for (const s of segs) { cx += s[0] + s[2]; cy += s[1] + s[3]; }
  cx /= 2 * segs.length; cy /= 2 * segs.length;
  let best = null, bd = Infinity;
  for (const s of segs) {
    const mx = (s[0] + s[2]) / 2, my = (s[1] + s[3]) / 2;
    const d = (mx - cx) ** 2 + (my - cy) ** 2;
    if (d < bd) { bd = d; best = [mx, my]; }
  }
  return best;
}

/** Envelope of a map: for each x level, the largest y with a finite z ([[x, y], ...]). */
export function envelope(g) {
  const out = [];
  for (let ix = 0; ix < g.nx; ix++) {
    for (let iy = g.ny - 1; iy >= 0; iy--) {
      if (Number.isFinite(g.z[iy * g.nx + ix])) { out.push([g.xs[ix], g.ys[iy]]); break; }
    }
  }
  return out;
}

// perceptually ordered, colour-blind safe ramp (viridis key colours); the same in both themes
const RAMP = [[68, 1, 84], [72, 40, 120], [62, 74, 137], [49, 104, 142], [38, 130, 142], [31, 158, 137],
  [53, 183, 121], [109, 205, 89], [180, 222, 44], [253, 231, 37]];

/** Colour of t in [0, 1] as "rgb(r, g, b)" (clamped). */
export function rampColour(t) {
  const u = Math.max(0, Math.min(1, Number.isFinite(t) ? t : 0)) * (RAMP.length - 1);
  const i = Math.min(RAMP.length - 2, Math.floor(u)), f = u - i;
  const c = RAMP[i].map((a, k) => Math.round(a + (RAMP[i + 1][k] - a) * f));
  return `rgb(${c[0]}, ${c[1]}, ${c[2]})`;
}

export const RAMP_STOPS = RAMP.map((c) => `rgb(${c[0]}, ${c[1]}, ${c[2]})`);
