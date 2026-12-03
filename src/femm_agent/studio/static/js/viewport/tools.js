// What a click, a hover, a key or a context-menu item does in the viewport: selection, pinned probes, the
// measurement, the line and arc probes; and the store values the inspector reads (selection, probe, probes).

import { copyText } from "../dom.js";
import { fmt } from "../format.js";
import { faceAt, facesRect, regionStats, facesOfMaterial, facesOfCircuit } from "./regions.js";
import { reduceSel, menuItems, addProbe, selectionValue } from "./selection.js";
import { probeAt, sampleLine, sampleArc, gapRadius, quantityOf } from "./fieldmath.js";
import { tipLines, qtyLabel } from "./fieldview.js";
import { faceText } from "./draw.js";

const TOOL_KEYS = { s: "select", p: "probe", m: "measure", l: "line", a: "arc" };
const LINE_SAMPLES = 400, ARC_SAMPLES = 720;

export function createTools(store, V, d) {
  const T = { probes: store.get().probes || [], pending: null, measure: null, line: null, arc: null, box: null, menuPt: null,
    hoverFace: -1, raf: 0, probeVal: null };
  const F = () => d.field.F;
  const fieldOn = () => V.mode === "field" && !!F();
  const regionsOn = () => !!V.g && !(V.mode === "field" && d.field.mismatch());
  const skipHidden = (i) => V.sel.hidden.includes(i);
  const faceUnder = (x, y) => (regionsOn() ? faceAt(V.g, V.boxes, x, y, skipHidden) : -1);
  const blockOf = (pr) => (pr && pr.e >= 0 && F().meta.blocks ? F().meta.blocks[pr.block] : null);

  // ---- selection -> store
  function selectionChanged() {
    let val = V.g ? selectionValue(V.g, V.sel.faces, V.pv && V.pv.model_view, d.units(), V.areas) : null;
    const fm = d.field.faceMapOf();
    if (val && F() && fm && regionsOn()) {
      const st = regionStats(F(), fm.map, new Set(V.sel.faces));
      val = { ...val, stats: { ...st, job: F().job, method: fm.method, units: d.units(),
        note: `computed in the browser from the field mesh of job ${F().job}: area-weighted mean and maximum of the element |B| over ${st.count} elements (elements given to regions by ${fm.method})` } };
    }
    store.set({ selection: val ? { ...val, text: faceText(V.g.faces[val.index]) } : null });
    d.refresh();
  }
  function dispatch(a) {
    const next = reduceSel(V.sel, a);
    if (next !== V.sel) { V.sel = next; selectionChanged(); }
  }

  // ---- probes
  function probeValues(p) {
    const f = F();
    if (!f) return { ...p, units: d.units(), job: null, inMesh: false };
    const pr = probeAt(f, p.x, p.y);
    const b = blockOf(pr);
    return { id: p.id, x: p.x, y: p.y, units: d.units(), job: f.job, inMesh: pr.e >= 0, B: pr.B, Bx: pr.bx, By: pr.by, Br: pr.Br, Bt: pr.Bt,
      A: pr.A, material: b ? b.material : null };
  }
  function pinProbe(x, y) {
    const list = addProbe(T.probes, x, y);
    T.probes = list.map((p, i) => (i === list.length - 1 ? probeValues(p) : p));
    store.set({ probes: T.probes });
    d.requestFrame();
  }
  function rerunProbes() {
    if (T.line) showLine();
    if (T.arc) showArc();
  }

  // ---- line and arc probes
  function showLine() {
    if (!F() || !T.line) return;
    d.dock.showLine(sampleLine(F(), T.line.p0, T.line.p1, LINE_SAMPLES), d.units(), { onClose: () => { T.line = null; d.requestFrame(); } });
  }
  function showArc() {
    if (!F() || !T.arc) return;
    d.dock.showArc(sampleArc(F(), T.arc.r, ARC_SAMPLES), d.units(), { onClose: () => { T.arc = null; d.requestFrame(); } });
  }
  function defaultArc() {
    const unit = F() && F().meta && F().meta.length_unit;
    // the shown job's own air gap; before the job has a result (it still runs), the previewed model's
    const res = store.get().result;
    const gap = res && res.job === F().job ? res.air_gap : V.pv && V.pv.model_view && V.pv.model_view.air_gap;
    return gapRadius(gap, unit);
  }

  function finishTwoPoint(p1) {
    const p = T.pending;
    T.pending = null;
    if (p.kind === "measure") T.measure = { p0: p.p0, p1 };
    else { T.line = { p0: p.p0, p1 }; showLine(); }
    d.requestFrame();
  }

  function click(pt, m) {
    const [x, y] = pt, tool = V.opts.tool;
    if (tool === "select") dispatch({ type: "pick", face: faceUnder(x, y), add: m.add });
    else if (tool === "probe") { if (F()) pinProbe(x, y); }
    else if (tool === "arc") { if (F()) { T.arc = { r: Math.hypot(x, y), why: "set by a click" }; showArc(); d.refresh(); } }
    else if (T.pending) finishTwoPoint([x, y]);
    else { T.pending = { kind: tool, p0: [x, y], cur: null }; d.requestFrame(); }
  }

  function hoverAt(x, y, coords) {
    if (T.pending) { T.pending = { ...T.pending, cur: [x, y] }; d.requestFrame(); }
    const face = faceUnder(x, y);
    if (face !== T.hoverFace) {
      if (V.faceEls[T.hoverFace]) V.faceEls[T.hoverFace].classList.remove("hover");
      if (V.faceEls[face]) V.faceEls[face].classList.add("hover");
      T.hoverFace = face;
    }
    const f = fieldOn() ? F() : null;
    const pr = f ? probeAt(f, x, y) : null;
    let diffVal = null;
    if (pr && pr.e >= 0 && d.field.diffOn()) {
      const c = d.field.cmp;
      diffVal = quantityOf(V.opts.qty, pr.bx - c.B[2 * pr.e], pr.by - c.B[2 * pr.e + 1], x, y);
    }
    const lines = tipLines(coords, face >= 0 ? V.g.faces[face] : null, pr, blockOf(pr), d.units(), V.opts, diffVal,
      !!V.g && V.g.problem_type === "axisymmetric");
    T.probeVal = { x, y, units: d.units(), face, text: lines.join(" · "), B: pr && pr.e >= 0 ? pr.B : null, A: pr ? pr.A : null };
    if (!T.raf) T.raf = requestAnimationFrame(() => { T.raf = 0; store.set({ probe: T.probeVal }); });
    return lines;
  }
  function hoverLeft() {
    if (V.faceEls[T.hoverFace]) V.faceEls[T.hoverFace].classList.remove("hover");
    T.hoverFace = -1;
    store.set({ probe: null });
  }

  // ---- context menu
  function openMenu(pt, sx, sy) {
    T.menuPt = pt;
    const face = faceUnder(pt[0], pt[1]);
    T.menuFace = face;
    const f = face >= 0 ? V.g.faces[face] : {};
    const inMesh = !!F() && probeAt(F(), pt[0], pt[1]).e >= 0;
    d.menu.open(menuItems({ face, material: f.material, circuit: f.circuit, inMesh, hasField: !!F(), hiddenCount: V.sel.hidden.length,
      clipboard: !!(navigator.clipboard || document.queryCommandSupported) }), sx, sy, d.hit);
  }
  const targetFaces = () => (V.sel.faces.includes(T.menuFace) ? V.sel.faces : [T.menuFace]);

  function menuAction(id) {
    const [x, y] = T.menuPt, face = T.menuFace, f = V.g && face >= 0 ? V.g.faces[face] : null;
    if (id === "properties") {
      if (!V.sel.faces.includes(face)) dispatch({ type: "pick", face });
      const card = document.querySelector("#inspector .card");
      if (card) { card.open = true; card.scrollIntoView({ block: "nearest" }); }
    } else if (id === "selectMaterial") dispatch({ type: "set", faces: facesOfMaterial(V.g, f.material) });
    else if (id === "selectCircuit") dispatch({ type: "set", faces: facesOfCircuit(V.g, f.circuit) });
    else if (id === "zoomRegion") d.fitRect(facesRect(V.boxes, [face]));
    else if (id === "isolate") dispatch({ type: "isolate", faces: targetFaces(), total: V.g.faces.length });
    else if (id === "hide") dispatch({ type: "hide", faces: targetFaces() });
    else if (id === "showAll") dispatch({ type: "showAll" });
    else if (id === "pinProbe") pinProbe(x, y);
    else if (id === "measure") { d.setOpts({ tool: "measure" }); T.pending = { kind: "measure", p0: [x, y], cur: null }; d.requestFrame(); }
    else if (id === "copyCoords") copyText(`x = ${x}, y = ${y} ${d.units()} (r = ${Math.hypot(x, y)}, theta = ${(Math.atan2(y, x) * 180) / Math.PI} deg)`);
    else if (id === "copyValue") {
      const p = probeValues({ id: 0, x, y });
      copyText(`x = ${fmt(x)} ${d.units()}, y = ${fmt(y)} ${d.units()}: |B| = ${p.B} T, Bx = ${p.Bx} T, By = ${p.By} T, Br = ${p.Br} T, Btheta = ${p.Bt} T` +
        (p.A === null ? ", A not in the bundle" : `, A = ${p.A} Wb/m`) + ` (job ${p.job}, element value)`);
    }
  }

  function key(e) {
    if (e.ctrlKey || e.metaKey || e.altKey) return false;
    const k = e.key;
    if (k === "Escape") {
      if (T.pending) T.pending = null;
      else if (T.measure || T.line || T.arc) { T.measure = null; T.line = null; T.arc = null; d.dock.hide(); }
      else dispatch({ type: "clear" });
      d.refresh();
      return true;
    }
    const tool = TOOL_KEYS[k.toLowerCase()];
    if (tool) { d.setOpts({ tool }); return true; }
    return false;
  }

  function toolChanged(tool, silent) {
    T.pending = null;
    if (silent) V.opts = { ...V.opts, tool };
    if (tool === "arc" && F() && !T.arc) {
      const g = defaultArc();
      if (g) { T.arc = { r: g.r, why: `default: ${g.source}` }; showArc(); }
    }
    d.requestFrame();
  }
  function setArc(r) {
    if (!F() || !(r > 0)) return;
    T.arc = { r, why: "typed" };
    showArc();
    d.refresh();
  }

  return {
    reset() { T.pending = null; T.measure = null; T.line = null; T.arc = null; d.dock.hide(); store.set({ selection: null }); },
    markState: () => ({ probes: T.probes, measure: T.measure, line: T.line, arc: T.arc, pending: T.pending, box: T.box, units: d.units() }),
    setBox(b) { T.box = b; d.requestFrame(); },
    click, hoverAt, hoverLeft, openMenu, menuAction, key, toolChanged, selectionChanged, setArc,
    arcInfo: () => (T.arc ? T.arc : { r: null, why: F() && !defaultArc() ? "no air-gap radius in the model metadata: click a point or type a radius" : "" }),
    zoomToRegion(pt) {
      const face = faceUnder(pt[0], pt[1]);
      if (face >= 0) d.fitRect(facesRect(V.boxes, [face])); else d.fit();
    },
    /** recompute: the field changed (new values for every probe and probe chart); else the store list changed. */
    probesChanged(recompute) {
      if (recompute) {
        T.probes = (store.get().probes || []).map(probeValues);
        store.set({ probes: T.probes });
        rerunProbes();
        selectionChanged();
      } else T.probes = store.get().probes || [];
      d.requestFrame();
    },
    label: () => qtyLabel(V.opts.qty, d.field.diffOn(), !!V.g && V.g.problem_type === "axisymmetric"),
  };
}
