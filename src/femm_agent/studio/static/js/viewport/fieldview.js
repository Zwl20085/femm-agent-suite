// What the field layer draws, derived from the viewport state: theme colours from the CSS tokens, the
// per-region colour/state bytes, the renderer's parameters, the legend and the tooltip text.

import { fmt } from "../format.js";
import { QUANTITIES, quantitiesFor, rangeFor, isSigned } from "./colormap.js";
import { contourLevels } from "./fieldmath.js";
import { statsOf, noLinesReason } from "./fieldload.js";
import { glMatrix } from "./transform.js";
import { CLASS_TITLES, magnetTitle } from "./draw.js";

const PHASES = 5;

function hex(s) {
  const m = /^#([0-9a-f]{6})$/i.exec(String(s).trim());
  if (!m) return [0.5, 0.5, 0.5];
  const v = parseInt(m[1], 16);
  return [(v >> 16) / 255, ((v >> 8) & 255) / 255, (v & 255) / 255];
}

/** Colours of the current theme from the CSS tokens (docs/dev/studio-architecture.md), as 0..1 RGB triples. */
export function themeColours() {
  const cs = getComputedStyle(document.documentElement);
  const t = (k) => hex(cs.getPropertyValue(k));
  return {
    bg: t("--panel"), ink: t("--ink"), sel: t("--accent"), hatch: t("--fail"), flux: [0.05, 0.06, 0.08],
    cls: { steel: t("--m-steel"), magnet: t("--m-magnet"), air: t("--m-air"), nomesh: t("--m-nomesh"), copper: t("--m-copper"), unassigned: t("--m-muted") },
    magOut: t("--m-magnet-out"), magIn: t("--m-magnet-in"),
    ph: Array.from({ length: PHASES }, (_, i) => t(`--ph-${i}`)),
  };
}

/** RGBA bytes per face: its tint colour, alpha = state (0 normal, 1 hidden, 2 selected, 3 dimmed). */
export function faceStateBytes(g, idx, sel, pick, col) {
  const nf = g ? g.faces.length : 0;
  const out = new Uint8Array(Math.max(1, nf) * 4);
  const hidden = new Set(sel.hidden), chosen = new Set(sel.faces);
  for (let i = 0; i < nf; i++) {
    const f = g.faces[i];
    let c = col.cls[f.class] || col.cls.unassigned;
    if (f.class === "magnet") c = f.polarity === "out" ? col.magOut : f.polarity === "in" ? col.magIn : c;
    if (f.class === "copper" && f.circuit && idx && f.circuit in idx.phases) c = col.ph[idx.phases[f.circuit] % PHASES];
    out[4 * i] = Math.round(c[0] * 255); out[4 * i + 1] = Math.round(c[1] * 255); out[4 * i + 2] = Math.round(c[2] * 255);
    out[4 * i + 3] = hidden.has(i) ? 1 : chosen.has(i) ? 2 : pick && !pick.face(f, i) ? 3 : 0;
  }
  return out;
}

export const qtyIndex = (q) => Math.max(0, QUANTITIES.findIndex((x) => x.id === q));
export const qtyLabel = (q, diff, axisym) => {
  const qs = quantitiesFor(axisym);
  const l = (qs.find((x) => x.id === q) || qs[0]).label;
  return diff ? (q === "Bmag" ? "|ΔB|" : "Δ" + l) : l;
};

/** Colour range and flux-line levels of the shown field under the options. */
export function fieldScales(F, o, B2) {
  const stats = statsOf(F, o.qty, B2);
  const range = rangeFor(o.qty, o.range, stats, { lo: o.manLo, hi: o.manHi });
  const why = noLinesReason(F);
  const lines = !why && o.layers.lines && F.Aext ? contourLevels(F.Aext[0], F.Aext[1], o.layers.nLines) : null;
  return { stats, range, lines: lines && !lines.reason ? lines : null, linesReason: why || (lines && lines.reason) || "" };
}

/** Parameters of renderer.draw. */
export function drawParams(v, W, H, dpr, o, sc, col, diffOn) {
  const mat = glMatrix(v, W, H);
  const hx = Math.fround(v.cx), hy = Math.fround(v.cy);
  const L = o.layers;
  const shading = L.field ? L.fieldA : 0;
  return {
    mat: [mat[0], mat[1], 0, 0], c: [hx, hy, v.cx - hx, v.cy - hy], pxW: Math.round(W * dpr), pxH: Math.round(H * dpr), dpr,
    qty: qtyIndex(o.qty), range: sc.range, fieldA: shading, tint: L.tint ? L.tintA : 0, smooth: o.smooth, diff: diffOn,
    thr: o.thrOn ? o.thr : 0, lines: sc.lines, mesh: L.mesh ? L.meshA : 0,
    colours: { bg: col.bg, lcol: shading > 0.3 ? col.flux : col.ink, mcol: col.ink, sel: col.sel, hatch: col.hatch },
  };
}

/** Tooltip lines at a point. pr: fieldmath.probeAt result (or null), face: geometry face (or null), blk: bundle block. */
export function tipLines(coords, face, pr, blk, units, o, diffVal, axisym) {
  const out = [coords];
  const reg = blk && blk.material ? blk : face;
  if (reg && reg.material) {
    const cls = reg.class === "magnet" && face ? magnetTitle(face.polarity) : CLASS_TITLES[reg.class] || reg.class || "";
    out.push(`${reg.material}${cls ? ` (${cls})` : ""}${reg.circuit ? ` · circuit ${reg.circuit}` : ""}${typeof reg.turns === "number" && reg.circuit ? `, ${reg.turns > 0 ? "+" : ""}${fmt(reg.turns)} turns` : ""}`);
  } else if (face) out.push("region without its own label");
  if (pr && pr.e >= 0) {
    // axisymmetric models draw r across and z up: the x and y components are Br and Bz
    out.push(`|B| ${fmt(pr.B)} T   ${axisym ? "Br" : "Bx"} ${fmt(pr.bx)}   ${axisym ? "Bz" : "By"} ${fmt(pr.by)}`);
    if (!axisym && (o.qty === "Br" || o.qty === "Bt")) out.push(`Br ${fmt(pr.Br)} T   Bθ ${fmt(pr.Bt)} T`);
    out.push(pr.A === null ? "A: not in the field bundle" : `A ${fmt(pr.A)} Wb/m`);
    if (diffVal !== null && diffVal !== undefined) out.push(`${qtyLabel(o.qty, true, axisym)} ${fmt(diffVal)} T (shown − compare)`);
  } else if (pr) out.push("outside the field's mesh");
  return out;
}

/** The legend's title and note. */
export function legendText(F, o, sc, diffOn, cmpJob) {
  const axisym = !!(F.meta && F.meta.problem_type === "axisymmetric");
  const qs = quantitiesFor(axisym);
  const q = qs.find((x) => x.id === o.qty) || qs[0];
  const label = `${qtyLabel(o.qty, diffOn, axisym)} (T)${diffOn ? `, job ${F.job} − job ${cmpJob}` : ""}`;
  const rng = o.range === "auto" ? `range: 99th percentile${isSigned(o.qty) ? " of |value|, symmetric" : ""}` : o.range === "max" ? "range: full" : "range: manual";
  const st = sc.stats;
  return {
    label,
    note: `${q.title} · ${rng} · max ${fmt(isSigned(o.qty) ? st.maxabs : st.max)} T, p99 ${fmt(isSigned(o.qty) ? st.p99abs : st.p99)} T` +
      `${o.smooth ? " · smoothed (display only)" : " · per element"}${o.thrOn ? ` · hatched: |B| > ${fmt(o.thr)} T` : ""}` +
      `${sc.lines ? ` · ${sc.lines.levels.length} flux lines, ΔA ${fmt(sc.lines.step)} Wb/m` : ""}${F.meta && F.meta.synthetic ? " · SYNTHETIC field" : ""}`,
  };
}
