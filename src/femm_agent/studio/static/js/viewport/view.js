// Small geometry helpers of the viewport (pure): SVG path data (model y up, SVG y down, so a model point
// (x, y) is drawn at (x, -y)), unit abbreviations and the coordinate readout. The view maths is transform.js.

export function pathOf(pts) {
  let d = "";
  for (let i = 0; i < pts.length; i++) d += (i ? "L" : "M") + pts[i][0] + " " + (-pts[i][1]);
  return d;
}

export const UNIT_ABBR = { millimeters: "mm", centimeters: "cm", meters: "m", inches: "in", mils: "mil", micrometers: "µm" };

/** Readout of a model point at scale k (px per unit): planar x, y, r, theta; axisymmetric r, z. */
export function pointText(x, y, k, units, axisym) {
  const d = Math.max(0, Math.min(4, Math.ceil(-Math.log10(1 / k)) + 1));
  const f = (v) => (Math.abs(v) < 0.5 * Math.pow(10, -d) ? 0 : v).toFixed(d);
  if (axisym) return `r ${f(x)}  z ${f(y)} ${units}`;
  const th = (Math.atan2(y, x) * 180) / Math.PI;
  return `x ${f(x)}  y ${f(y)} ${units} · r ${f(Math.hypot(x, y))}  θ ${th.toFixed(1)}°`;
}
