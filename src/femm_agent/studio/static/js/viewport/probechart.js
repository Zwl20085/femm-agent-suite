// The probe chart docked in the viewport: |B|, Bn, Bt along a line, or Br, Bθ around an arc, as a small SVG
// chart with a legend, a CSV copy and a close button. NaN samples (no element there) break the curve; they
// are never drawn as zero.

import { el, sv, fill, copyText } from "../dom.js";
import { fmt } from "../format.js";
import { legendTicks } from "./colormap.js";
import { csvText } from "./fieldmath.js";

const VW = 420, VH = 180, M = { l: 44, r: 10, t: 10, b: 30 };

function path(xs, ys, X, Y) {
  let d = "", pen = false;
  for (let i = 0; i < xs.length; i++) {
    if (!Number.isFinite(ys[i])) { pen = false; continue; }
    d += (pen ? "L" : "M") + X(xs[i]).toFixed(1) + " " + Y(ys[i]).toFixed(1);
    pen = true;
  }
  return d;
}

/** Draw {xs, series: [{name, ys, cls}], xlabel, ylabel} into an svg. */
function draw(svg, c) {
  svg.textContent = "";
  svg.setAttribute("viewBox", `0 0 ${VW} ${VH}`);
  let lo = Infinity, hi = -Infinity;
  for (const s of c.series) for (const v of s.ys) if (Number.isFinite(v)) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
  if (!Number.isFinite(lo)) { lo = -1; hi = 1; }
  if (lo > 0) lo = 0;
  if (hi < 0) hi = 0;
  if (hi - lo < 1e-9) { hi += 0.5; lo -= 0.5; }
  const pad = 0.06 * (hi - lo); lo -= pad; hi += pad;
  const x0 = c.xs[0], x1 = c.xs[c.xs.length - 1] || 1;
  const X = (v) => M.l + ((v - x0) / (x1 - x0 || 1)) * (VW - M.l - M.r);
  const Y = (v) => VH - M.b - ((v - lo) / (hi - lo)) * (VH - M.t - M.b);
  for (const v of legendTicks(lo, hi, 5)) {
    svg.append(sv("line", { class: "pc-grid", x1: M.l, x2: VW - M.r, y1: Y(v), y2: Y(v) }),
      sv("text", { class: "pc-tick", x: M.l - 4, y: Y(v) + 3, "text-anchor": "end" }, fmt(v)));
  }
  for (const v of legendTicks(x0, x1, 6)) svg.append(sv("text", { class: "pc-tick", x: X(v), y: VH - M.b + 12, "text-anchor": "middle" }, fmt(v)));
  svg.append(sv("line", { class: "zero", x1: M.l, x2: VW - M.r, y1: Y(0), y2: Y(0) }));
  svg.append(sv("text", { class: "pc-alabel", x: (M.l + VW - M.r) / 2, y: VH - 4, "text-anchor": "middle" }, c.xlabel));
  svg.append(sv("text", { class: "pc-alabel", x: 10, y: M.t + 8 }, c.ylabel));
  // the first series (|B| or Br) is drawn last, on top
  for (const s of [...c.series].reverse()) svg.append(sv("path", { class: "curve " + s.cls, d: path(c.xs, s.ys, X, Y) }));
}

export function mountProbeDock(stage) {
  const title = el("strong", { class: "small" });
  const note = el("p", { class: "small muted pc-note" });
  const keys = el("span", { class: "pc-keys small" });
  const svg = sv("svg", { class: "pc-chart", role: "img", preserveAspectRatio: "none" });
  const copy = el("button", { type: "button", class: "btn small", text: "Copy CSV" });
  const close = el("button", { type: "button", class: "btn small ghost", text: "×", "aria-label": "Close the probe chart", title: "Close (the probe stays until you start another)" });
  const box = el("section", { class: "probe-dock", hidden: true, "aria-label": "Probe chart" },
    el("div", { class: "pc-head" }, title, keys, el("span", { class: "grow" }), copy, close), svg, note);
  stage.append(box);
  let csv = "";
  let onClose = null;
  copy.addEventListener("click", () => copyText(csv, copy));
  close.addEventListener("click", () => { box.hidden = true; if (onClose) onClose(); });

  function show(spec) {
    title.textContent = spec.title;
    fill(keys, ...spec.series.map((s) => el("span", { class: "key " + s.cls, text: s.name })));
    svg.setAttribute("aria-label", spec.title);
    note.textContent = spec.note || "";
    csv = csvText(spec.csvHeader, spec.csvCols);
    copy.disabled = !spec.covered;
    if (spec.covered) draw(svg, spec); else svg.textContent = "";
    svg.hidden = !spec.covered;
    box.hidden = false;
    onClose = spec.onClose || null;
  }

  return {
    /** A line probe s: fieldmath.sampleLine; u: length unit. */
    showLine(s, u, extra) {
      const gaps = s.covered < s.s.length;
      show({ title: `Line probe, ${fmt(s.length)} ${u}`, xs: s.s, xlabel: `distance along the line (${u})`, ylabel: "T",
        series: [{ name: "|B|", ys: s.B, cls: "pc-s0" }, { name: "Bn", ys: s.Bn, cls: "pc-s1" }, { name: "Bt", ys: s.Bt, cls: "pc-s2" }],
        covered: s.covered, csvHeader: [`s_${u}`, `x_${u}`, `y_${u}`, "B_T", "Bn_T", "Bt_T"], csvCols: [s.s, s.x, s.y, s.B, s.Bn, s.Bt],
        note: (s.covered ? "" : "The line crosses no element of the mesh. ") + (gaps && s.covered ? "Gaps: no element there (outside the mesh). " : "") +
          "Element-constant B of the field bundle at each sample; t along the line, n = t turned +90°.", ...extra });
    },
    /** An arc probe a: fieldmath.sampleArc. */
    showArc(a, u, extra) {
      const none = a.covered === 0;
      show({ title: `Arc probe, r = ${fmt(a.r)} ${u}`, xs: a.deg, xlabel: "angle θ (deg)", ylabel: "T",
        series: [{ name: "Br", ys: a.Br, cls: "pc-s0" }, { name: "Bθ", ys: a.Bt, cls: "pc-s1" }],
        covered: a.covered, csvHeader: ["theta_deg", "Br_T", "Btheta_T", "B_T"], csvCols: [a.deg, a.Br, a.Bt, a.B],
        note: none ? `No element of the mesh lies on this circle: nothing to plot. If this is the air gap of a model with an air-gap element (FEMM's AGE band), its field is not in the element table, so it cannot be sampled here; choose a radius in the meshed air beside the band.`
          : (a.covered < a.deg.length ? `${a.deg.length - a.covered} of ${a.deg.length} angles have no element (gaps in the curve). ` : "") +
            "Radial and tangential (counter-clockwise) components of the element-constant B about the origin.", ...extra });
    },
    hide() { box.hidden = true; },
    isOpen: () => !box.hidden,
    /** The chart's rectangle in the coordinates of `parent` (the stage) {x, y, w, h}; null while it is hidden. */
    rect(parent) {
      if (box.hidden) return null;
      const a = box.getBoundingClientRect(), p = parent.getBoundingClientRect();
      return { x: a.left - p.left, y: a.top - p.top, w: a.width, h: a.height };
    },
  };
}
