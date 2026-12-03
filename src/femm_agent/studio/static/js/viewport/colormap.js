// Colour maps, colour ranges and legend ticks of the field view (pure).
//
// The maps are built here, not copied: a path in OKLCH (lightness, chroma, hue in the OKLab space of
// B. Ottosson, 2020; the matrices below are that colour space's published definition) is clipped to the
// sRGB gamut by lowering chroma, then resampled by arc length in OKLab so that every step of the map is
// the same perceptual distance.
//   sequential: lightness 0.30 -> 0.95 rising throughout, hue 290 (violet) -> 100 (yellow) through teal.
//     The dark end is not black and the light end not white, so both ends read on a light and on a dark
//     panel. Used for |B|.
//   diverging: blue (L 0.42) -> neutral light grey (L 0.95) -> red (L 0.42), symmetric lightness. Used for
//     signed components (Bx, By, Br, Bt) with the range symmetric about zero.

const M1 = [[0.4122214708, 0.5363325363, 0.0514459929], [0.2119034982, 0.6806995451, 0.1073969566],
  [0.0883024619, 0.2817188376, 0.6299787005]];
const M2 = [[0.2104542553, 0.7936177850, -0.0040720468], [1.9779984951, -2.4285922050, 0.4505937099],
  [0.0259040371, 0.7827717662, -0.8086757660]];
const M2I = [[1, 0.3963377774, 0.2158037573], [1, -0.1055613458, -0.0638541728], [1, -0.0894841775, -1.2914855480]];
const M1I = [[4.0767416621, -3.3077115913, 0.2309699292], [-1.2684380046, 2.6097574011, -0.3413193965],
  [-0.0041960863, -0.7034186147, 1.7076147010]];

const mul = (M, v) => [0, 1, 2].map((i) => M[i][0] * v[0] + M[i][1] * v[1] + M[i][2] * v[2]);
const toLinear = (c) => (c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4));
const toGamma = (c) => (c <= 0.0031308 ? 12.92 * c : 1.055 * Math.pow(c, 1 / 2.4) - 0.055);

export function srgbToOklab(rgb) {
  const lms = mul(M1, rgb.map(toLinear));
  return mul(M2, lms.map(Math.cbrt));
}

/** sRGB (gamma encoded, 0..1, not clipped) of an OKLab colour. */
export function oklabToSrgb(lab) {
  const lms = mul(M2I, lab).map((v) => v * v * v);
  return mul(M1I, lms).map(toGamma);
}

const inGamut = (rgb) => rgb.every((v) => v >= -1e-7 && v <= 1 + 1e-7);

/** OKLab of OKLCH (L, C, h in degrees) with the chroma lowered until the colour is inside sRGB. */
function clippedLab(L, C, h) {
  const a = Math.cos((h * Math.PI) / 180), b = Math.sin((h * Math.PI) / 180);
  if (inGamut(oklabToSrgb([L, C * a, C * b]))) return [L, C * a, C * b];
  let lo = 0, hi = C;
  for (let i = 0; i < 40; i++) {
    const mid = (lo + hi) / 2;
    if (inGamut(oklabToSrgb([L, mid * a, mid * b]))) lo = mid; else hi = mid;
  }
  return [L, lo * a, lo * b];
}

/** n colours along path(t) (t in 0..1 -> OKLab), equally spaced in OKLab arc length. */
function resample(path, n, fine = 4096) {
  const pts = [], cum = [0];
  for (let i = 0; i <= fine; i++) pts.push(path(i / fine));
  for (let i = 1; i <= fine; i++) {
    const p = pts[i], q = pts[i - 1];
    cum.push(cum[i - 1] + Math.hypot(p[0] - q[0], p[1] - q[1], p[2] - q[2]));
  }
  const total = cum[fine], lab = [];
  let j = 1;
  for (let i = 0; i < n; i++) {
    const s = (total * i) / (n - 1);
    while (j < fine && cum[j] < s) j++;
    const f = cum[j] > cum[j - 1] ? (s - cum[j - 1]) / (cum[j] - cum[j - 1]) : 0;
    lab.push(path((j - 1 + Math.min(1, Math.max(0, f))) / fine));
  }
  return lab;
}

const clamp01 = (v) => Math.min(1, Math.max(0, v));
const finish = (lab, name) => ({ name, lab, rgb: lab.map((c) => oklabToSrgb(c).map(clamp01)) });

export function sequentialMap(n = 256) {
  // chroma kept inside the sRGB gamut along the whole path (checked at every 0.001 of t), with a smooth
  // taper over the last 15 % where the gamut narrows towards light yellow: no clipping corner in the map
  const taper = (t) => (t > 0.85 ? 0.08 * ((t - 0.85) / 0.15) ** 2 : 0);
  const path = (t) => clippedLab(0.30 + 0.65 * t, 0.115 + 0.06 * t * t - 0.04 * Math.sin(Math.PI * t) - taper(t), 290 - 190 * t);
  return finish(resample(path, n), "sequential");
}

export function divergingMap(n = 256) {
  const half = Math.floor(n / 2);
  const side = (h, C0) => (t) => clippedLab(0.42 + 0.53 * t, C0 * (1 - t), h);
  const left = resample(side(258, 0.15), half);                      // blue end -> neutral
  const right = resample(side(28, 0.16), n - half).reverse();        // neutral -> red end
  // the two halves meet at the same neutral colour; keep both copies so the centre lies between entries
  return finish([...left, ...right], "diverging");
}

/** RGBA bytes of a map (a 1D texture). */
export function lutBytes(map) {
  const out = new Uint8Array(map.rgb.length * 4);
  map.rgb.forEach((c, i) => {
    out[4 * i] = Math.round(c[0] * 255);
    out[4 * i + 1] = Math.round(c[1] * 255);
    out[4 * i + 2] = Math.round(c[2] * 255);
    out[4 * i + 3] = 255;
  });
  return out;
}

/** CSS colour of a map at t in 0..1 (legend swatches). */
export function cssAt(map, t) {
  const c = map.rgb[Math.round(clamp01(t) * (map.rgb.length - 1))];
  return `rgb(${Math.round(c[0] * 255)} ${Math.round(c[1] * 255)} ${Math.round(c[2] * 255)})`;
}

// ---------------------------------------------------------------- quantities, ranges, ticks

export const QUANTITIES = Object.freeze([
  { id: "Bmag", label: "|B|", title: "flux density magnitude", signed: false },
  { id: "Bx", label: "Bx", title: "x component", signed: true },
  { id: "By", label: "By", title: "y component", signed: true },
  { id: "Br", label: "Br", title: "radial component about the origin", signed: true },
  { id: "Bt", label: "Bθ", title: "tangential component about the origin (counter-clockwise positive)", signed: true },
]);

export const isSigned = (q) => !!(QUANTITIES.find((x) => x.id === q) || {}).signed;

// An axisymmetric model is drawn r across and z up: x and y components are Br and Bz there, and the radial and
// tangential components about the origin (Br, Bθ of a planar machine) mean nothing, so they are not offered.
const AXISYMMETRIC = Object.freeze([
  QUANTITIES[0],
  { id: "Bx", label: "Br", title: "radial component (r runs across the model)", signed: true },
  { id: "By", label: "Bz", title: "axial component (z runs up the model)", signed: true },
]);

/** The quantities the viewport offers for a model (axisymmetric: |B|, Br, Bz; planar: all five). */
export const quantitiesFor = (axisym) => (axisym ? AXISYMMETRIC : QUANTITIES);

/** The quantity to show: q, or |B| when q is not offered for the model (Br / Bθ about the origin on an axisymmetric
 *  model, e.g. kept from a planar job). */
export const shownQty = (q, axisym) => (quantitiesFor(axisym).some((x) => x.id === q) ? q : "Bmag");

/** The p-quantile (0..1, nearest rank on the sorted finite values) of a typed array; NaN if none. Input untouched. */
export function quantile(arr, p) {
  const v = Float64Array.from(arr).filter((x) => Number.isFinite(x)).sort();
  if (!v.length) return NaN;
  return v[Math.min(v.length - 1, Math.max(0, Math.round(p * (v.length - 1))))];
}

/**
 * Colour range {lo, hi} for a quantity. mode auto: 99th percentile; max: the largest value; manual: the
 * user's {lo, hi}. Signed quantities are symmetric about zero (stats p99abs / maxabs of |value|). A manual
 * range that is not lo < hi falls back to auto and carries {error}.
 */
export function rangeFor(q, mode, stats, manual) {
  const signed = isSigned(q);
  const top = mode === "max" ? (signed ? stats.maxabs : stats.max) : (signed ? stats.p99abs : stats.p99);
  const auto = top > 0 && Number.isFinite(top) ? (signed ? { lo: -top, hi: top } : { lo: 0, hi: top }) : (signed ? { lo: -1, hi: 1 } : { lo: 0, hi: 1 });
  if (mode !== "manual") return auto;
  const lo = manual ? Number(manual.lo) : NaN, hi = manual ? Number(manual.hi) : NaN;
  if (Number.isFinite(lo) && Number.isFinite(hi) && lo < hi) return { lo, hi };
  return { ...auto, error: "manual range needs min < max (both numbers); showing the auto range" };
}

/** Round tick values inside [lo, hi]: the largest 1/2/5 x 10^k step that still gives at least n - 1 ticks. */
export function legendTicks(lo, hi, n) {
  if (!(hi > lo)) return [lo];
  const span = hi - lo;
  let best = null;
  const mag = Math.pow(10, Math.floor(Math.log10(span)) + 1);
  for (let m = mag; m > span * 1e-6 && !best; m /= 10) {
    for (const f of [5, 2, 1]) {
      const s = f * m / 10;
      const a = Math.ceil(lo / s - 1e-9), b = Math.floor(hi / s + 1e-9);
      if (b - a + 1 >= n - 1) { best = s; break; }
    }
  }
  const s = best || span;
  const out = [];
  for (let i = Math.ceil(lo / s - 1e-9); i <= Math.floor(hi / s + 1e-9); i++) {
    const v = Number((i * s).toPrecision(12));
    out.push(Object.is(v, -0) ? 0 : v);
  }
  return out;
}
