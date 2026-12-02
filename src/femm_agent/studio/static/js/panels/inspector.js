// The right pane: the inspector. "Selection": what is selected (or under the pointer) in the viewport, the
// selected regions' |B| when a field is shown, and the pinned probes (removable here).
// "Model check": the selected job's overall verdict, health rules, doubts and estimate-vs-FEM rows; before
// any run, the model summary (units, counts, mesh estimate). Nothing else lives here.

import { el, fill, badge } from "../dom.js";
import { fmt, count } from "../format.js";
import { staleParams } from "../params.js";
import { rulesTable } from "../views/report.js";

function kv(rows) {
  return el("table", { class: "numbers kv" }, el("tbody", {}, ...rows.filter(Boolean).map(([k, v]) =>
    el("tr", {}, el("th", { scope: "row", text: k }), el("td", { class: "num", text: v })))));
}

// compact for the narrow pane: quantity, difference, verdict; the full table is on the Report tab
function estimateRows(res) {
  return el("table", { class: "numbers kv est" }, el("tbody", {}, ...res.estimates.map((e) => el("tr", {
    title: `analytic ${fmt(e.analytic)} ${e.unit}, FEM ${fmt(e.fem)}; tolerance ${typeof e.tolerance_pct === "number" ? e.tolerance_pct + " %" : "none stated"}${e.notes ? ". " + e.notes : ""}` },
  el("th", { scope: "row", text: e.label }),
  el("td", { class: "num", text: typeof e.diff_pct === "number" ? `${e.diff_pct.toFixed(1)} %` : "n/a" }),
  el("td", {}, badge(e.verdict === "INFO" ? "INFO" : e.verdict))))));
}

function card(title, ...kids) {
  return el("details", { class: "card", open: true }, el("summary", {}, el("span", { class: "h", text: title })), ...kids);
}

const has = (v) => v !== null && v !== undefined;

// the selected region(s): properties from the page geometry and the ModelView; with a field shown, |B| statistics
// the viewport computed from the mesh (labelled as such)
function regionRows(st, s) {
  const out = [el("p", { class: "sel-title", text: (s.material || "region without its own label") +
    (s.count > 1 ? ` (+${s.count - 1} more selected)` : "") })];
  const dr = s.drive;
  out.push(kv([
    ["class", s.class || "n/a"], s.polarity ? ["magnetisation", s.polarity] : null,
    s.circuit ? ["circuit", s.circuit] : null, dr && has(dr.phase) ? ["phase", String(dr.phase)] : null,
    s.circuit && has(s.turns) ? ["turns (this region)", String(s.turns)] : null,
    dr && has(dr.turns) ? ["turns (circuit)", fmt(dr.turns)] : null,
    dr && has(dr.current_A) ? ["current", `${fmt(dr.current_A)} A${dr.kind ? ` (${dr.kind})` : ""}`] : null,
    has(s.group) ? ["group", String(s.group)] : null,
    typeof s.area === "number" ? ["area", `${fmt(s.area)} ${s.units}²`] : null,
    s.count > 1 ? ["area, all selected", `${fmt(s.areaAll)} ${s.units}²`] : null,
    has(s.label) ? ["block label", "#" + s.label] : null]));
  const mv = st.preview && st.preview.model_view;
  const mat = mv && mv.materials.find((m) => m.name === s.material);
  if (mat && mat.properties.length) {
    out.push(el("div", { class: "h2", text: `Material: ${mat.name}` }),
      kv(mat.properties.map((q) => [q.label, `${typeof q.value === "number" ? fmt(q.value) : q.value} ${q.unit || ""}`.trim()])));
  }
  const f = s.stats;
  if (f && f.count) {
    out.push(el("div", { class: "h2", text: `Field, job ${f.job}${s.count > 1 ? `, ${s.count} regions` : ""}` }), kv([
      ["mean |B| (area-weighted)", `${fmt(f.meanB)} T`], ["max |B| (element)", `${fmt(f.maxB)} T`],
      ["meshed area", `${fmt(f.area)} ${f.units}²`], ["elements", count(f.count)]]),
    el("p", { class: "muted small", text: f.note.charAt(0).toUpperCase() + f.note.slice(1) + "." }));
  } else if (f) out.push(el("p", { class: "muted small", text: `No element of job ${f.job}'s mesh lies in this region.` }));
  out.push(el("p", { class: "muted small", text: "Ctrl+click adds a region; right click for more; Esc or a click on empty space clears." }));
  return out;
}

function probeRows(st, store) {
  const list = st.probes || [];
  if (!list.length) return [];
  const remove = (id) => () => store.set({ probes: (store.get().probes || []).filter((p) => p.id !== id) });
  return [el("div", { class: "h2", text: `Probes${list[0].job ? `, job ${list[0].job}` : ""}` }),
    el("ul", { class: "probe-list" }, ...list.map((p) => el("li", {},
      el("div", { class: "pl-head" }, el("strong", { text: "#" + p.id }),
        el("span", { class: "mono small", text: ` x ${fmt(p.x)}, y ${fmt(p.y)} ${p.units || ""}${p.material ? " · " + p.material : ""}` }),
        el("button", { type: "button", class: "btn small ghost", text: "×", "aria-label": `Remove probe ${p.id}`, title: "Remove", onclick: remove(p.id) })),
      el("div", { class: "mono small", text: p.inMesh ? `|B| ${fmt(p.B)} T · Bx ${fmt(p.Bx)} · By ${fmt(p.By)} T` + (has(p.A) ? ` · A ${fmt(p.A)} Wb/m` : " · A not in the bundle")
        : p.job ? "outside the field's mesh" : "no field shown" })))),
    el("p", { class: "muted small", text: "Element values of the shown job; they follow when another job is shown." })];
}

function selectionBody(st, store) {
  const s = st.selection;
  const p = st.probe;
  const out = [];
  if (s && s.kind === "face") out.push(...regionRows(st, s));
  else out.push(el("p", { class: "muted small", text: "Click a region in the viewport to see its material, circuit, turns and, in the Field view, its |B|; hover to read coordinates and values; right click for actions." }));
  out.push(...probeRows(st, store));
  if (p) out.push(el("div", { class: "probe mono small", text: p.text }));
  return out;
}

function summaryBody(st) {
  const pv = st.preview;
  if (!pv) return [el("p", { class: "muted small", text: st.previewState || "No model preview yet." })];
  const g = pv.geometry || {};
  const c = g.counts || {};
  const est = pv.meta && pv.meta.mesh_estimate;
  const mv = pv.model_view || {};
  return [el("p", { class: "small", text: "No job selected: the model as previewed." }), kv([
    ["template", pv.template], ["backend", `${pv.backend}${pv.synthetic ? " (synthetic)" : ""}`], ["units", g.units || "n/a"],
    ["problem", g.problem_type || "n/a"], ["regions", String(c.faces ?? (g.faces || []).length)],
    ["block labels", String(c.labels ?? (g.labels || []).length)], c.unlabelled_faces ? ["unlabelled regions", String(c.unlabelled_faces)] : null,
    ["materials", String((mv.materials || []).length)], ["circuits", String(((mv.excitations || {}).circuits || []).length)],
    est ? ["mesh estimate", `${count(est.elements)} elements`] : ["mesh estimate", "not given by the backend"]]),
  ...(mv.notes || []).map((n) => el("p", { class: "small warn-text", text: n }))];
}

function checkBody(st) {
  const res = st.result;
  const live = st.live[st.selectedId];
  if (!res) {
    const h = live && live.health;
    return [el("p", { class: "small", text: live ? `Job ${st.selectedId} is ${live.state}.` : "Loading the job…" }),
      h ? el("div", { class: "verdict " + h.verdict }, badge(h.verdict), el("span", { text: ` model health ${h.verdict} (the full table when the job ends)` })) : null];
  }
  const hs = res.health ? res.health.summary : null;
  const stale = st.template === res.template ? staleParams(st.schema, st.values, st.errors, res) : null;
  const out = [el("div", { class: "verdict " + res.verdict }, badge(res.verdict), el("div", {}, el("strong", { text: `Model health ${res.verdict}` }),
    el("div", { class: "small muted", text: hs ? `${hs.passed} passed, ${hs.failed} failed${hs.not_applicable !== undefined ? `, ${hs.not_applicable} not applicable` : ""} · job ${res.job}` : "health check did not run" })))];
  if (stale === null) out.push(el("div", { class: "stale small", role: "status", text: `The form holds ${st.template}; this job ran ${res.template}.` }));
  else if (stale.length) out.push(el("div", { class: "stale small", role: "status", text: `Form edited since this job: ${stale.slice(0, 6).join(", ")}${stale.length > 6 ? ` and ${stale.length - 6} more` : ""}. The numbers are for the job's parameters.` }));
  const nerr = Object.keys(res.errors || {}).length;
  if (nerr) out.push(el("p", { class: "small error-text", text: `${nerr} error${nerr > 1 ? "s" : ""}: see the Report tab and Messages.` }));
  if ((res.doubts || []).length) out.push(el("div", { class: "h2", text: "Doubts" }), el("ul", { class: "doubts" }, ...res.doubts.map((d) => el("li", { text: d }))));
  if ((res.estimates || []).length) out.push(el("div", { class: "h2", text: "Analytic estimate vs FEM" }), estimateRows(res));
  out.push(el("div", { class: "h2", text: "Health rules" }), rulesTable(res, false));
  return out;
}

export function mountInspector(root, ctx) {
  const { store } = ctx;
  const sel = el("div");
  const check = el("div");
  const checkTitle = el("span", { class: "h" });
  const checkCard = el("details", { class: "card", open: true }, el("summary", {}, checkTitle), check);
  root.append(card("Selection", sel), checkCard);
  const renderSel = (st) => fill(sel, selectionBody(st, store));
  const renderCheck = (st) => {
    checkTitle.textContent = st.selectedId ? "Model check" : "Model summary";
    fill(check, st.selectedId ? checkBody(st) : summaryBody(st));
  };
  store.subscribe(["selection", "probe", "preview", "probes"], renderSel);
  store.subscribe(["selectedId", "result", "live", "preview", "previewState", "values", "template", "errors"], renderCheck);
  renderSel(store.get());
  renderCheck(store.get());
}
