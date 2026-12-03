// The viewport's controls: toolbar (zoom, tools, layers), the field bar (quantity, colour range, threshold,
// smoothing, difference) and the colour legend. They hold no state of their own: render(opts, info) shows the
// options, a change calls onChange(patch). The options persist per browser (localStorage).

import { el, fill, lstore } from "../dom.js";
import { fmt } from "../format.js";
import { quantitiesFor, shownQty, lutBytes, legendTicks } from "./colormap.js";

export const DEFAULTS = Object.freeze({
  tool: "select", qty: "Bmag", range: "auto", manLo: 0, manHi: 2, thrOn: false, thr: 1.8, smooth: false, diff: false,
  layers: Object.freeze({ field: true, fieldA: 1, lines: true, nLines: 24, mesh: false, meshA: 0.55, outlines: true, tint: false,
    tintA: 0.35, labels: false, arrows: true, turns: true, bdry: true }),
});
const KEY = "femmStudioViewport";
const TOOLS = [["select", "Select", "Select regions (S): click, Ctrl+click adds"], ["probe", "Probe", "Pin a probe (P): click a point of the field"],
  ["measure", "Measure", "Measure (M): click two points"], ["line", "Line", "Line probe (L): click two points; |B|, Bn, Bt along the line"],
  ["arc", "Arc", "Arc probe (A): click a point to set the radius; Br and Bθ around the circle"]];
const LAYERS = [["field", "Field shading", "fieldA"], ["lines", "Flux lines", null], ["mesh", "Mesh", "meshA"], ["outlines", "Region outlines", null],
  ["tint", "Region tint", "tintA"], ["labels", "Labels", null], ["arrows", "Magnetisation arrows", null], ["turns", "Winding symbols", null],
  ["bdry", "Boundaries", null]];

export function loadOpts() {
  try {
    const o = JSON.parse(lstore(KEY) || "{}");
    return { ...DEFAULTS, ...o, tool: "select", diff: false, layers: { ...DEFAULTS.layers, ...(o.layers || {}) } };
  } catch (e) { return { ...DEFAULTS }; }
}
export const saveOpts = (o) => lstore(KEY, JSON.stringify({ ...o, tool: undefined, diff: undefined }));

const btn = (text, title, cls) => el("button", { type: "button", class: "btn " + (cls || "icon"), title, "aria-label": title, text });
function num(cls, title, step) {
  return el("input", { type: "number", class: "vp-num " + cls, step: step || "any", title, "aria-label": title });
}

export function mountControls(root, onChange, actions) {
  const zin = btn("+", "Zoom in (+)"), zout = btn("−", "Zoom out (−)"), zfit = btn("⤢", "Fit (F or 0)");
  zin.addEventListener("click", () => actions.zoom(1.25));
  zout.addEventListener("click", () => actions.zoom(1 / 1.25));
  zfit.addEventListener("click", () => actions.fit());
  const tools = el("div", { class: "vp-tools", role: "radiogroup", "aria-label": "Tool" });
  const toolBtns = TOOLS.map(([id, label, title]) => {
    const b = el("button", { type: "button", role: "radio", class: "btn small", title, text: label, "data-tool": id });
    b.addEventListener("click", () => onChange({ tool: id }));
    tools.append(b);
    return b;
  });
  // layers popover: a <details>, so it opens and closes without script and with the keyboard
  const layerRows = LAYERS.map(([id, label, alpha]) => {
    const cb = el("input", { type: "checkbox" });
    cb.addEventListener("change", () => onChange({ layers: { [id]: cb.checked } }));
    const row = el("label", { class: "lay-row" }, cb, el("span", { text: label }));
    let rng = null;
    if (alpha) {
      rng = el("input", { type: "range", min: "0", max: "1", step: "0.05", "aria-label": label + " opacity", title: "opacity" });
      rng.addEventListener("input", () => onChange({ layers: { [alpha]: Number(rng.value) } }));
      row.append(rng);
    }
    return { id, alpha, cb, rng, row };
  });
  const nLines = num("n-lines", "Number of flux lines", "1");
  nLines.min = "2"; nLines.max = "200";
  nLines.addEventListener("change", () => { const v = Math.round(Number(nLines.value)); if (v >= 2 && v <= 200) onChange({ layers: { nLines: v } }); });
  layerRows[1].row.append(nLines);
  const linesWhy = el("p", { class: "small muted lay-why" });
  const layers = el("details", { class: "vp-layers" }, el("summary", { class: "btn small", text: "Layers" }),
    el("div", { class: "lay-panel" }, ...layerRows.map((r) => r.row), linesWhy));
  const info = el("span", { class: "geo-info muted small mono", "aria-live": "polite" });
  const state = el("span", { class: "geo-state muted small" });
  const fieldInfo = el("details", { class: "vp-finfo" }, el("summary", { class: "btn small ghost", text: "Field info" }), el("div", { class: "fi-panel small mono" }));
  fieldInfo.addEventListener("toggle", () => { if (fieldInfo.open && actions.info) actions.info(); });
  root.append(el("div", { class: "toolbar vp-toolbar" }, zin, zout, zfit, tools, layers, fieldInfo, info, state));

  // field bar
  const qty = el("select", { "aria-label": "Quantity" });
  let qtyAxi = null;                 // the model kind the options were built for (axisymmetric offers |B|, Br, Bz)
  function qtyOptions(axisym) {
    if (qtyAxi === axisym) return;
    qtyAxi = axisym;
    fill(qty, ...quantitiesFor(axisym).map((q) => el("option", { value: q.id, text: q.label, title: q.title })));
  }
  qtyOptions(false);
  qty.addEventListener("change", () => onChange({ qty: qty.value }));
  const range = el("select", { "aria-label": "Colour range" }, el("option", { value: "auto", text: "auto (p99)" }), el("option", { value: "max", text: "max" }),
    el("option", { value: "manual", text: "manual" }));
  range.addEventListener("change", () => onChange({ range: range.value }));
  const lo = num("lo", "Colour range minimum (T)"), hi = num("hi", "Colour range maximum (T)");
  const man = () => onChange({ manLo: Number(lo.value), manHi: Number(hi.value) });
  lo.addEventListener("change", man); hi.addEventListener("change", man);
  const thrOn = el("input", { type: "checkbox" });
  const thr = num("thr", "Highlight elements with |B| above this (T)");
  thrOn.addEventListener("change", () => onChange({ thrOn: thrOn.checked }));
  thr.addEventListener("change", () => { const v = Number(thr.value); if (v > 0) onChange({ thr: v }); });
  const smooth = el("input", { type: "checkbox" });
  smooth.addEventListener("change", () => onChange({ smooth: smooth.checked }));
  const diff = el("input", { type: "checkbox" });
  diff.addEventListener("change", () => onChange({ diff: diff.checked }));
  const diffLab = el("label", { class: "chk" }, diff, el("span", { text: "difference to compare job" }));
  const rangeErr = el("span", { class: "small warn-text" });
  const bar = el("div", { class: "toolbar vp-fieldbar", hidden: true },
    el("label", { class: "chk" }, el("span", { text: "Quantity" }), qty), el("label", { class: "chk" }, el("span", { text: "Range" }), range),
    el("span", { class: "man" }, lo, el("span", { text: "–" }), hi, el("span", { class: "muted small", text: "T" })),
    el("label", { class: "chk", title: "Hatch the elements above a level (saturation)" }, thrOn, el("span", { text: "|B| above" }), thr, el("span", { class: "muted small", text: "T" })),
    el("label", { class: "chk", title: "Nodal average of the element B (display only; probes stay per element)" }, smooth, el("span", { text: "smooth" })),
    diffLab, rangeErr);
  // arc probe radius (shown with the Arc tool): typed, or set by a click in the view
  const arcR = num("arc-r", "Arc probe radius about the origin");
  arcR.addEventListener("change", () => { const v = Number(arcR.value); if (v > 0) actions.arc(v); });
  const arcWhy = el("span", { class: "muted small" });
  const arcBox = el("span", { class: "chk arc-box", hidden: true }, el("span", { text: "arc r" }), arcR, el("span", { class: "arc-u muted small" }), arcWhy);
  bar.append(arcBox);
  root.append(bar);

  // legend
  const cbar = el("canvas", { class: "cbar", width: "256", height: "1", "aria-hidden": "true" });
  const ticks = el("div", { class: "cticks" });
  const cnote = el("span", { class: "muted small cnote" });
  const ctitle = el("strong", { class: "small ctitle" });
  const colourLegend = el("div", { class: "vp-clegend", hidden: true }, ctitle, el("div", { class: "cscale" }, cbar, ticks), cnote);

  let lutDrawn = null;
  function drawBar(map) {
    if (lutDrawn === map) return;
    lutDrawn = map;
    const ctx = cbar.getContext("2d");
    if (!ctx) return;
    const img = ctx.createImageData(256, 1);
    img.data.set(lutBytes(map));
    ctx.putImageData(img, 0, 0);
  }

  /** Show opts; info: {mode, field, hasField, axisym, diffReason, linesReason, range, map, label, note, fieldInfo, canPick} */
  function render(o, x) {
    toolBtns.forEach((b) => { const on = b.dataset.tool === o.tool; b.classList.toggle("on", on); b.setAttribute("aria-checked", String(on)); });
    toolBtns.slice(1).forEach((b) => { const need = b.dataset.tool !== "measure"; b.disabled = need && !x.hasField; b.title = b.disabled ? "Needs a field: select a finished job" : TOOLS.find((t) => t[0] === b.dataset.tool)[2]; });
    for (const r of layerRows) {
      r.cb.checked = !!o.layers[r.id];
      if (r.rng) r.rng.value = String(o.layers[r.alpha]);
      const fieldOnly = ["field", "lines", "mesh", "tint"].includes(r.id);
      r.cb.disabled = fieldOnly && !(x.field && x.hasField);
    }
    nLines.value = String(o.layers.nLines);
    linesWhy.textContent = x.field && x.hasField ? x.linesReason || "" : "Field layers apply in the Field view with a field loaded.";
    bar.hidden = !x.field;
    qtyOptions(!!x.axisym);
    qty.value = shownQty(o.qty, !!x.axisym); range.value = o.range;
    bar.querySelector(".man").hidden = o.range !== "manual";
    lo.value = String(o.manLo); hi.value = String(o.manHi);
    thrOn.checked = o.thrOn; thr.value = String(o.thr); smooth.checked = o.smooth;
    diff.checked = o.diff && !x.diffReason; diff.disabled = !!x.diffReason;
    diffLab.title = x.diffReason || "Colour the difference shown job − compare job (identical meshes only)";
    rangeErr.textContent = (x.range && x.range.error) || "";
    arcBox.hidden = o.tool !== "arc";
    if (document.activeElement !== arcR) arcR.value = x.arc && x.arc.r ? String(Number(x.arc.r.toPrecision(6))) : "";
    arcBox.querySelector(".arc-u").textContent = x.units || "";
    arcWhy.textContent = x.arc ? x.arc.why || "" : "";
    colourLegend.hidden = !(x.field && x.hasField);
    if (!colourLegend.hidden) {
      drawBar(x.map);
      ctitle.textContent = x.label;
      const r = x.range;
      fill(ticks, ...legendTicks(r.lo, r.hi, 6).map((v) => {
        const s = el("span", { text: fmt(v) });
        s.style.left = `${(100 * (v - r.lo)) / (r.hi - r.lo)}%`;
        return s;
      }));
      cnote.textContent = x.note || "";
    }
    fill(fieldInfo.lastChild, ...(x.fieldInfo || ["No field loaded."]).map((t) => el("div", { text: t })));
  }

  return { render, info, state, colourLegend, closePopovers: () => { layers.open = false; fieldInfo.open = false; } };
}
