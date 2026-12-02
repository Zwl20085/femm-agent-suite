// The one view transform of the integrated viewport (pure). A view is {cx, cy, k}: the model point at the
// centre of the stage and the scale in CSS pixels per model unit. Model y points up, screen y down. The
// WebGL field layer (glMatrix) and the SVG overlays (viewBoxText, toScreen) are all derived from the same
// view and the same stage size, so the layers cannot drift apart.

/** Screen point (CSS px from the stage's top left) of a model point. */
export function toScreen(v, W, H, x, y) {
  return [W / 2 + (x - v.cx) * v.k, H / 2 - (y - v.cy) * v.k];
}

/** Model point under a screen point. */
export function toModel(v, W, H, sx, sy) {
  return [v.cx + (sx - W / 2) / v.k, v.cy - (sy - H / 2) / v.k];
}

/** The view that shows a model rectangle {x0, x1, y0, y1} whole, with a relative padding. */
export function rectView(r, W, H, pad = 0.04) {
  const w = Math.max(r.x1 - r.x0, 1e-12), h = Math.max(r.y1 - r.y0, 1e-12);
  const k = Math.min(W / (w * (1 + 2 * pad)), H / (h * (1 + 2 * pad)));
  return { cx: (r.x0 + r.x1) / 2, cy: (r.y0 + r.y1) / 2, k };
}

/** The fitted view of a page-geometry bbox {xmin, xmax, ymin, ymax}. */
export function fitView(bb, W, H, pad = 0.04) {
  return rectView({ x0: bb.xmin, x1: bb.xmax, y0: bb.ymin, y1: bb.ymax }, W, H, pad);
}

/** Zoom by factor f (> 1 zooms in) about a screen point; k clamped to [kmin, kmax]. Same object if unchanged. */
export function zoomAbout(v, f, sx, sy, W, H, lim) {
  const k = Math.min(lim.kmax, Math.max(lim.kmin, v.k * f));
  if (k === v.k) return v;
  const [mx, my] = toModel(v, W, H, sx, sy);
  return { cx: mx - (sx - W / 2) / k, cy: my + (sy - H / 2) / k, k };
}

/** Pan by a drag of (dsx, dsy) screen pixels: the model follows the pointer. */
export function panBy(v, dsx, dsy) {
  return { cx: v.cx - dsx / v.k, cy: v.cy + dsy / v.k, k: v.k };
}

/** The view fitting a dragged screen rectangle; null when it is smaller than 6 px either way (a click). */
export function boxView(v, W, H, sx0, sy0, sx1, sy1, pad = 0) {
  if (Math.abs(sx1 - sx0) < 6 || Math.abs(sy1 - sy0) < 6) return null;
  const [ax, ay] = toModel(v, W, H, Math.min(sx0, sx1), Math.max(sy0, sy1));
  const [bx, by] = toModel(v, W, H, Math.max(sx0, sx1), Math.min(sy0, sy1));
  return rectView({ x0: ax, x1: bx, y0: ay, y1: by }, W, H, pad);
}

/** The model rectangle the stage shows. */
export function visibleRect(v, W, H) {
  const hw = W / (2 * v.k), hh = H / (2 * v.k);
  return { x0: v.cx - hw, x1: v.cx + hw, y0: v.cy - hh, y1: v.cy + hh };
}

/** SVG viewBox (the SVG draws a model point at (x, -y), preserveAspectRatio="none" on a W x H element). */
export function viewBoxText(v, W, H) {
  const r = visibleRect(v, W, H);
  return `${r.x0} ${-r.y1} ${r.x1 - r.x0} ${r.y1 - r.y0}`;
}

/** [sx, sy, tx, ty]: clip x = sx * x + tx, clip y = sy * y + ty (WebGL, y up). */
export function glMatrix(v, W, H) {
  const sx = (2 * v.k) / W, sy = (2 * v.k) / H;
  return [sx, sy, -v.cx * sx, -v.cy * sy];
}

/** Zoom limits around the fitted scale: 1/20 of it out to 4000 times in (a 0.1 mm bridge of a 200 mm machine). */
export function zoomLimits(fitK) {
  return { kmin: fitK / 20, kmax: fitK * 4000 };
}

/**
 * Where the hover tooltip (w x h px) goes for the pointer at (sx, sy) on a W x H stage, as {left, top}, keeping clear
 * of `avoid` ({x, y, w, h}, e.g. the docked probe chart; null for none): below right of the pointer, else below
 * left, above right, above left, the first that fits on the stage without touching `avoid`. null (hide it) when the
 * pointer is over `avoid` or no place is clear.
 */
export function tipPlace(sx, sy, w, h, W, H, avoid) {
  const hit = (x, y, ww, hh) => !!avoid && x < avoid.x + avoid.w && x + ww > avoid.x && y < avoid.y + avoid.h && y + hh > avoid.y;
  if (avoid && sx >= avoid.x && sx <= avoid.x + avoid.w && sy >= avoid.y && sy <= avoid.y + avoid.h) return null;
  const spots = [[sx + 16, sy + 16], [sx - 12 - w, sy + 16], [sx + 16, sy - 12 - h], [sx - 12 - w, sy - 12 - h]];
  for (const [x, y] of spots) {
    if (x >= 0 && y >= 0 && x + w <= W && y + h <= H && !hit(x, y, w, h)) return { left: Math.round(x), top: Math.round(y) };
  }
  // no spot fits on the stage (a tooltip about as large as the stage): pushed against an edge, unless that covers avoid
  const x = sx + 16 + w > W ? Math.max(0, sx - 12 - w) : sx + 16, y = sy + 16 + h > H ? Math.max(0, sy - 12 - h) : sy + 16;
  return hit(x, y, w, h) ? null : { left: Math.round(x), top: Math.round(y) };
}

/**
 * The view to show after the drawing changed: a new template (or no view yet) fits; for the same template a
 * view the user zoomed or panned is kept, so editing a parameter or showing another job does not reset it.
 */
export function keepOrFit(view, userMoved, oldTemplate, newTemplate, bb, W, H) {
  if (view && userMoved && oldTemplate === newTemplate) return view;
  return fitView(bb, W, H);
}
