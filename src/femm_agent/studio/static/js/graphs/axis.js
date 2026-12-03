// Axis maths for the charts (pure): data extent, nice ticks, linear scales and the zoom state.

/** [min, max] of the finite values of several arrays, or null. */
export function extent(arrays) {
  let lo = Infinity, hi = -Infinity;
  for (const a of arrays) for (const v of a) if (Number.isFinite(v)) { if (v < lo) lo = v; if (v > hi) hi = v; }
  return lo <= hi ? [lo, hi] : null;
}

/**
 * Ticks for [lo, hi] with about n intervals: the step is 1, 2, 2.5 or 5 x 10^k, the smallest such step not below
 * (hi - lo) / n; ticks are the multiples of the step inside [lo, hi] (pad: true widens lo / hi to the outer ticks).
 * A zero-width range is widened by 10 % of |lo| (or 1). Returns {lo, hi, step, ticks}.
 */
export function ticks(lo, hi, n, pad) {
  let a = lo, b = hi;
  if (!(b > a)) { const d = Math.abs(a) * 0.1 || 1; a -= d; b += d; }
  const raw = (b - a) / Math.max(1, n);
  const mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw * (1 - 1e-12)) || raw;
  if (pad) { a = Math.floor(a / step + 1e-9) * step; b = Math.ceil(b / step - 1e-9) * step; }
  const out = [];
  const first = Math.ceil(a / step - 1e-9);
  for (let k = first; k * step <= b + step * 1e-9; k++) out.push(Math.abs(k * step) < step * 1e-9 ? 0 : k * step);
  return { lo: a, hi: b, step, ticks: out };
}

/** Linear map from [d0, d1] to [r0, r1], with .invert. */
export function scale(d0, d1, r0, r1) {
  const k = d1 === d0 ? 0 : (r1 - r0) / (d1 - d0);
  const f = (v) => r0 + (v - d0) * k;
  f.invert = (p) => (k === 0 ? d0 : d0 + (p - r0) / k);
  return f;
}

/** Tick label: up to 4 significant digits, exponent form outside [1e-3, 1e5). */
export function tickText(v) {
  if (v === 0) return "0";
  const a = Math.abs(v);
  if (a >= 1e5 || a < 1e-3) return v.toExponential(2).replace("e+", "e").replace(/\.?0+e/, "e");
  return String(Number(v.toPrecision(4)));
}

// ---------------------------------------------------------------------------------------------- zoom state
// {x: [lo, hi] | null, y: [lo, hi] | null}: null means "fit the data". Pure reducers.

export const NO_ZOOM = Object.freeze({ x: null, y: null });

/** Zoom to the box dragged from (x0, y0) to (x1, y1) in data units. A box smaller than `minFrac` of the current
 *  span on an axis keeps that axis (a click, not a drag). */
export function zoomBox(state, cur, x0, x1, y0, y1, minFrac) {
  const f = minFrac === undefined ? 0.01 : minFrac;
  const wx = Math.abs(x1 - x0), wy = Math.abs(y1 - y0);
  const spanX = cur.x[1] - cur.x[0], spanY = cur.y[1] - cur.y[0];
  const nx = wx >= f * spanX ? [Math.min(x0, x1), Math.max(x0, x1)] : state.x;
  const ny = wy >= f * spanY ? [Math.min(y0, y1), Math.max(y0, y1)] : state.y;
  if (nx === state.x && ny === state.y) return state;
  return Object.freeze({ x: nx, y: ny });
}

export function resetZoom() {
  return NO_ZOOM;
}

/** The domain to draw: the zoom where set, else the data extent padded by `pad` (fraction) on y. */
export function viewDomain(state, dataX, dataY, pad) {
  const p = pad === undefined ? 0.05 : pad;
  const x = state.x || dataX || [0, 1];
  let y = state.y;
  if (!y) {
    const d = dataY || [0, 1];
    const m = (d[1] - d[0]) * p || Math.abs(d[0]) * 0.1 || 1;
    y = [d[0] - m, d[1] + m];
  }
  return { x, y };
}

/** Index of the sample of sorted-or-not xs nearest to x (linear scan; NaN skipped), -1 when none. */
export function nearestIndex(xs, x) {
  let best = -1, bd = Infinity;
  for (let i = 0; i < xs.length; i++) {
    const d = Math.abs(xs[i] - x);
    if (d < bd) { bd = d; best = i; }
  }
  return best;
}
