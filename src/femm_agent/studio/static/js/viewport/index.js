// The integrated viewport: topology and field in one view. Contract:
//
//   mount(root, ctx) -> { setMode(mode), setJob(result), destroy() }
//     mode   "class" | "material" | "winding" | "field";  result: the selected job's result (or null)
//   Reads preview, previewState, previewError, highlight, theme, selectedId, live, compareId, result from the
//   store; writes selection, probe (the point under the pointer) and probes (pinned probes with values).
//
// Layers, bottom to top, all placed by ONE view {cx, cy, k} (transform.js) in the same animation frame:
//   canvas.vp-gl  WebGL2 field (gl.js), field mode only
//   svg.geo       model geometry (draw.js): filled regions in class / material / winding mode, outlines over the field
//   svg.vp-marks  probes, measurement, line / arc probe, box zoom (marks.js), constant size on screen
//   div.vp-hit    takes the input (input.js); tooltip, context menu (menu.js), probe chart (probechart.js) above it
// Module map, store keys and shortcuts: docs/dev/studio-architecture.md, "Viewport".

import { el, sv, fill } from "../dom.js";
import { fmt, niceLength } from "../format.js";
import { drawScene, legendItems } from "./draw.js";
import { pointText, UNIT_ABBR } from "./view.js";
import { groupPicker } from "./pick.js";
import { toModel, viewBoxText, zoomAbout, panBy, boxView, rectView, zoomLimits, fitView, keepOrFit, tipPlace } from "./transform.js";
import { sequentialMap, divergingMap, lutBytes, isSigned, shownQty } from "./colormap.js";
import { faceBoxes, regionAreas } from "./regions.js";
import { initialSel } from "./selection.js";
import { createRenderer } from "./gl.js";
import { themeColours, faceStateBytes, drawParams, legendText } from "./fieldview.js";
import { mountControls, loadOpts, saveOpts } from "./controls.js";
import { mountMarks } from "./marks.js";
import { mountMenu } from "./menu.js";
import { mountProbeDock } from "./probechart.js";
import { bindInput } from "./input.js";
import { createField } from "./fieldctl.js";
import { createTools } from "./tools.js";

const MAPS = { seq: sequentialMap(256), div: divergingMap(256) };

export function mount(root, ctx) {
  const { store } = ctx;
  const V = { view: null, W: 0, H: 0, moved: false, tpl: null, g: null, pv: null, faceEls: [], idx: null, labelG: null, boxes: null,
    areas: null, sel: initialSel(), opts: loadOpts(), mode: "class", raf: 0, col: null, pick: null, frames: [] };

  const controls = mountControls(root, (patch) => setOpts(patch), { zoom: (f) => zoomCentre(f), fit: () => fit(), arc: (r) => tools.setArc(r), info: () => refresh() });
  const canvas = el("canvas", { class: "vp-gl", hidden: true });
  const svg = sv("svg", { class: "geo mode-class", preserveAspectRatio: "none", "aria-hidden": "true" });
  const scene = sv("g", { class: "scene" });
  svg.append(scene);
  const hit = el("div", { class: "vp-hit", tabindex: "0", role: "application", "aria-roledescription": "model viewport",
    "aria-label": "Model viewport. Arrows pan, plus and minus zoom, F fits, Shift+F10 opens the actions menu, S P M L A pick a tool, Escape clears." });
  const axis = el("div", { class: "geo-axis", hidden: true, "aria-hidden": "true", text: "r = 0 (axis of symmetry)" });
  const scale = el("div", { class: "geo-scale", hidden: true, "aria-hidden": "true" }, el("span", { class: "sbar" }), el("span", { class: "lbl" }));
  const tip = el("div", { class: "vp-tip mono", hidden: true, role: "tooltip" });
  const overlay = el("div", { class: "overlay", hidden: true });
  const note = el("div", { class: "vp-note small", hidden: true, role: "status" });
  const stage = el("div", { class: "stage" }, canvas, svg);
  const marks = mountMarks(stage);
  stage.append(hit, axis, scale, note, tip, overlay);
  const legend = el("div", { class: "legend", "aria-label": "Legend" });
  root.append(stage, controls.colourLegend, legend);
  const menu = mountMenu(stage, (id) => tools.menuAction(id));
  const chart = mountProbeDock(stage);
  // a chart that opens (by a key or a click) under a tooltip placed before it was there: hide the tooltip until
  // the next pointer move places it again, clear of the chart
  const dock = { ...chart, showLine(...a) { tip.hidden = true; chart.showLine(...a); }, showArc(...a) { tip.hidden = true; chart.showArc(...a); } };

  const rend = createRenderer(canvas, () => { field.restored(); refresh(); });
  const glErr = rend.error || null;
  const units = () => (V.g ? UNIT_ABBR[V.g.units] || V.g.units || "" : "");
  const fieldMode = () => V.mode === "field";
  const field = createField(store, V, { rend: glErr ? null : rend, refresh: () => refresh(), probes: () => tools.probesChanged(true) });
  const tools = createTools(store, V, { field, menu, dock, hit, units, requestFrame: () => requestFrame(), refresh: () => refresh(),
    setOpts: (p) => setOpts(p), fitRect: (r) => setView(rectView(r, V.W, V.H, 0.15)), fit: () => fit() });

  // ---- view
  function setView(v) { if (v && v !== V.view) { V.view = v; V.moved = true; requestFrame(); } }
  function limits() { return zoomLimits(V.g ? fitView(V.g.bbox, V.W, V.H).k : 1); }
  const zoomCentre = (f) => V.view && setView(zoomAbout(V.view, f, V.W / 2, V.H / 2, V.W, V.H, limits()));
  function fit() { if (V.g && V.W) { V.view = fitView(V.g.bbox, V.W, V.H); V.moved = false; requestFrame(); } }
  function requestFrame() { if (!V.raf) V.raf = requestAnimationFrame(frame); }

  function frame() {
    V.raf = 0;
    const t0 = performance.now();
    const W = stage.clientWidth, H = stage.clientHeight;
    if (!W || !H) return;
    if (W !== V.W || H !== V.H) {
      V.W = W; V.H = H;
      if (V.g && (!V.view || !V.moved)) V.view = fitView(V.g.bbox, W, H);
    }
    if (!V.view) return;
    svg.setAttribute("viewBox", viewBoxText(V.view, W, H));
    if (V.labelG) V.labelG.setAttribute("font-size", String(11 / V.view.k));
    const showGl = fieldMode() && !!field.F && !glErr;
    canvas.hidden = !showGl;
    if (showGl) {
      const dpr = window.devicePixelRatio || 1;
      if (canvas.width !== Math.round(W * dpr) || canvas.height !== Math.round(H * dpr)) { canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr); }
      const td = performance.now();
      rend.draw(drawParams(V.view, W, H, dpr, V.opts, field.scales(), V.col, field.diffOn()));
      field.firstFrame(rend, td);
    }
    marks.update(V.view, W, H, tools.markState());
    overlays();
    V.frames.push(performance.now() - t0);
    if (V.frames.length > 120) V.frames.shift();
  }

  function overlays() {
    const k = V.view.k;
    const L = niceLength(110 / k);
    scale.firstChild.style.width = Math.round(L * k) + "px";
    scale.lastChild.textContent = `${fmt(L)} ${units()}`;
    scale.hidden = !V.g;
    if (V.g && V.g.problem_type === "axisymmetric") {
      const px = V.W / 2 + (0 - V.view.cx) * k;
      axis.hidden = px < 0 || px > V.W - 40;
      axis.style.left = Math.round(px) + "px";
    } else axis.hidden = true;
  }

  // ---- geometry
  function drawGeometry(pv) {
    const g = pv.geometry;
    Object.assign(V, drawScene(scene, g, pv.model_view), { g, pv, boxes: faceBoxes(g) });
    V.areas = regionAreas(g, V.boxes);
    if (pv.template !== V.tpl) { V.sel = initialSel(); tools.reset(); }
    if (V.W) V.view = keepOrFit(V.view, V.moved, V.tpl, pv.template, g.bbox, V.W, V.H);
    if (V.view === null || pv.template !== V.tpl) V.moved = false;
    V.tpl = pv.template;
    field.geometryChanged();
    tools.selectionChanged();
    refresh();
  }

  function renderPreview(st) {
    controls.state.textContent = st.previewState || "";
    if (st.preview) {
      if (st.preview.geometry !== (V.pv && V.pv.geometry)) drawGeometry(st.preview);
      showOverlay();
      return;
    }
    const e = st.previewError;
    if (e && e.doctor !== undefined) {
      const label = (st.backend && st.backend.label) || "The solver backend";
      showOverlay(el("strong", { text: `${label} not available` }),
        el("p", { class: "muted", text: "The geometry preview and runs need the solver backend. The parameters are still checked as you type. See the diagnosis above; after fixing the installation restart femm-studio." }));
    } else if (e) showOverlay(el("strong", { text: e.message }), el("p", { class: "muted", text: e.hint || "" }));
    else if (!V.g) showOverlay(el("span", { class: "muted", text: st.schema ? "Building the preview…" : "Loading the templates…" }));
  }

  function showOverlay(...kids) {
    fill(overlay, kids.length ? el("div", { class: "box" }, ...kids) : null);
    overlay.hidden = !kids.length;
  }

  /** Classes, face states, legends, notes and controls after any change of state; then a frame. */
  function refresh() {
    const axisym = isAxisym();
    // an axisymmetric model offers no Br / Bθ about the origin: show |B| (the saved choice stays for planar models)
    if (shownQty(V.opts.qty, axisym) !== V.opts.qty) V.opts = { ...V.opts, qty: shownQty(V.opts.qty, axisym) };
    const o = V.opts, L = o.layers, fm = fieldMode();
    svg.setAttribute("class", "geo mode-" + (fm ? "field" : V.mode) + (L.outlines ? "" : " no-outlines") + (L.labels ? "" : " no-labels") +
      (L.arrows ? "" : " no-arrows") + (L.turns ? "" : " no-turns") + (L.bdry ? "" : " no-bdry") + (fm && field.mismatch() ? " mismatch" : "") +
      (fm && field.F && !glErr ? " gl-on" : ""));
    V.pick = store.get().highlight ? groupPicker(store.get().highlight, store.get().preview) : null;
    scene.classList.toggle("dim", !!V.pick);
    const hid = new Set(V.sel.hidden), chosen = new Set(V.sel.faces);
    V.faceEls.forEach((p, i) => {
      p.classList.toggle("hl", !!(V.pick && V.pick.face(V.g.faces[i], i)));
      p.classList.toggle("selected", chosen.has(i));
      p.classList.toggle("hid", hid.has(i));
    });
    V.col = themeColours();
    const map = isSigned(o.qty) ? MAPS.div : MAPS.seq;
    if (!glErr && field.F) {
      rend.setFaceStates(faceStateBytes(field.mismatch() ? null : V.g, V.idx, V.sel, V.pick, V.col));
      rend.setLut(lutBytes(map));
    }
    const sc = fm && field.F ? field.scales() : null;
    const lt = sc ? legendText(field.F, o, sc, field.diffOn(), store.get().compareId) : null;
    controls.render(o, { field: fm, hasField: !!field.F && !glErr, axisym, diffReason: field.diffReason(), linesReason: sc ? sc.linesReason : "",
      range: sc && sc.range, map, label: lt && lt.label, note: lt && lt.note, fieldInfo: field.infoLines(V.frames),
      arc: tools.arcInfo(), units: units() });
    legend.hidden = fm && !!field.F && !glErr;
    if (V.g && !legend.hidden) fill(legend, legendItems(fm ? "class" : V.mode, V.g, V.idx));
    const msg = fm ? field.message(glErr) : "";
    note.hidden = !msg;
    note.textContent = msg;
    requestFrame();
  }

  /** The shown model is axisymmetric: the field's own problem type when a field is loaded, else the geometry's. */
  function isAxisym() {
    const pt = field.F && field.F.meta ? field.F.meta.problem_type : V.g && V.g.problem_type;
    return pt === "axisymmetric";
  }

  function setOpts(patch) {
    const o = V.opts;
    V.opts = { ...o, ...patch, layers: { ...o.layers, ...(patch.layers || {}) } };
    saveOpts(V.opts);
    if ("smooth" in patch || "diff" in patch) field.optsChanged();
    if ("tool" in patch && patch.tool !== o.tool) tools.toolChanged(patch.tool);
    refresh();
  }

  // ---- input
  const input = bindInput(hit, {
    zoom: (f, sx, sy) => V.view && setView(zoomAbout(V.view, f, sx, sy, V.W, V.H, limits())),
    pan: (dx, dy) => V.view && setView(panBy(V.view, dx, dy)),
    fit,
    box: (b) => tools.setBox(b),
    boxEnd: (b) => { tools.setBox(null); if (V.view) setView(boxView(V.view, V.W, V.H, b.sx0, b.sy0, b.sx1, b.sy1, 0)); },
    click: (sx, sy, m) => V.view && tools.click(toModel(V.view, V.W, V.H, sx, sy), m),
    dblclick: (sx, sy) => V.view && tools.zoomToRegion(toModel(V.view, V.W, V.H, sx, sy)),
    hover: (sx, sy, dragging) => { if (V.view) hover(sx, sy, dragging); },
    leave: () => { tip.hidden = true; tools.hoverLeft(); },
    context: (sx, sy) => V.view && tools.openMenu(toModel(V.view, V.W, V.H, sx, sy), sx, sy),
    key: (e) => tools.key(e),
  });

  function hover(sx, sy, dragging) {
    const t0 = performance.now();
    const [x, y] = toModel(V.view, V.W, V.H, sx, sy);
    const lines = tools.hoverAt(x, y, pointText(x, y, V.view.k, units(), V.g && V.g.problem_type === "axisymmetric"));
    field.recordHover(performance.now() - t0);
    if (dragging || !lines || menu.isOpen()) { tip.hidden = true; return; }
    fill(tip, ...lines.map((t) => el("div", { text: t })));
    tip.hidden = false;
    const at = tipPlace(sx, sy, tip.offsetWidth, tip.offsetHeight, V.W, V.H, dock.rect(stage));
    if (!at) { tip.hidden = true; return; }           // the pointer is over the probe chart, or no place is clear of it
    tip.style.left = at.left + "px";
    tip.style.top = at.top + "px";
  }

  // ---- mode, job, store
  function setMode(mode) {
    if (mode === V.mode) return;
    V.mode = mode;
    if (mode !== "field") tools.toolChanged("select", true);
    field.modeChanged();
    refresh();
  }

  const subs = [
    store.subscribe(["preview", "previewState", "previewError", "schema", "backend"], renderPreview),
    store.subscribe(["highlight", "theme"], () => refresh()),
    store.subscribe(["selectedId", "live"], () => field.watchRunning()),
    store.subscribe(["compareId"], () => field.compareChanged()),
    store.subscribe(["probes"], () => tools.probesChanged(false)),
  ];
  const ro = window.ResizeObserver ? new ResizeObserver(() => requestFrame()) : null;
  if (ro) ro.observe(stage);
  renderPreview(store.get());
  refresh();

  function destroy() {
    subs.forEach((off) => off());
    if (ro) ro.disconnect();
    input.destroy();
    field.destroy();
    if (!glErr) rend.destroy();
    if (V.raf) cancelAnimationFrame(V.raf);
    root.textContent = "";
  }
  return { setMode, setJob: (r) => field.setJob(r), destroy, focus: () => hit.focus(), fit, el: stage };
}
