// Left panels of the Geometry, Materials, Winding and Operation tabs. Each shows the template parameters
// of its tab (groups.js) and what the backend's ModelView says about that part of the model.

import { el, fill, clear } from "../dom.js";
import { fmt } from "../format.js";
import { mountSetup, quantities } from "./setup.js";

const FAMILY_TITLES = { "pm-machine": "PM machines", "induction-machine": "Induction machines", actuator: "Actuators",
  inductor: "Inductors", transformer: "Transformers", conductor: "Conductors", synthetic: "Synthetic (mock)" };

function modelSection(root, ctx, title, render) {
  const box = el("section", { class: "mv-block" }, el("div", { class: "h sub", text: title }));
  const body = el("div");
  box.append(body);
  root.append(box);
  const sync = (st) => {
    const mv = st.preview && st.preview.model_view;
    clear(body);
    if (!mv) { body.append(el("p", { class: "muted small", text: "Shown once the geometry preview is built." })); return; }
    render(body, mv, st);
  };
  const off = ctx.store.subscribe(["preview"], sync);
  sync(ctx.store.get());
  return off;
}

export function geometryPanel(root, ctx) {
  const { store, form } = ctx;
  return mountSetup(root, ctx, { tab: "geometry", title: "Geometry",
    intro: "Pick the template, then its dimensions. The viewport colours regions by class.",
    before(r) {
      const sel = el("select", { id: "template", "aria-label": "Template" });
      const desc = el("p", { class: "desc" });
      const units = el("p", { class: "muted small" });
      r.append(el("section", { class: "block" }, el("label", { for: "template", class: "h sub", text: "Template" }), sel, desc, units));
      sel.addEventListener("change", () => form.selectTemplate(sel.value));
      const sync = (st) => {
        clear(sel);
        for (const fam of (st.catalogue && st.catalogue.families) || []) {
          const g = el("optgroup", { label: FAMILY_TITLES[fam.family] || fam.family });
          for (const t of fam.templates) g.append(el("option", { value: t.name, text: `${t.title} (${t.name})` }));
          sel.append(g);
        }
        sel.disabled = !st.catalogue;
        if (st.template) sel.value = st.template;
        desc.textContent = st.schema ? st.schema.description : "";
        units.textContent = st.schema ? "lengths in " + st.schema.units : "";
      };
      const off = store.subscribe(["catalogue", "template", "schema"], sync);
      sync(store.get());
      return off;
    } });
}

export function materialsPanel(root, ctx) {
  return mountSetup(root, ctx, { tab: "materials", title: "Materials",
    intro: "Materials of the model and their properties. The viewport colours regions by material.",
    paramsTitle: "Material parameters",
    before: (r) => modelSection(r, ctx, "Materials in the model", (body, mv, st) => {
      if (!mv.materials.length) { body.append(el("p", { class: "muted small", text: "The backend lists no materials." })); return; }
      const faces = (st.preview.geometry && st.preview.geometry.faces) || [];
      mv.materials.forEach((m, i) => {
        const n = faces.filter((f) => f.material === m.name).length;
        body.append(el("details", { class: "mat", open: true }, el("summary", {}, el("i", { class: "sw mat-" + (i % 8) }),
          el("strong", { text: m.name }), el("span", { class: "muted small", text: ` ${m.class} · ${n} region${n === 1 ? "" : "s"}` })),
        m.properties.length ? quantities(m.properties, `Properties of ${m.name}`) : el("p", { class: "muted small", text: "no properties listed" })));
      });
      if (mv.synthetic) body.append(el("p", { class: "small warn-text", text: "SYNTHETIC: made-up values for display." }));
    }) });
}

export function windingPanel(root, ctx) {
  return mountSetup(root, ctx, { tab: "winding", title: "Winding",
    intro: "Circuits, phases and turns. The viewport colours conductors by phase; ⊙ / ⊗ mark the turn direction.",
    paramsTitle: "Winding parameters",
    before: (r) => modelSection(r, ctx, "Circuits", (body, mv) => {
      const ex = mv.excitations || {};
      const cs = ex.circuits || [];
      if (cs.length) {
        const t = el("table", { class: "numbers" }, el("caption", { class: "sr", text: "Circuits" }),
          el("thead", {}, el("tr", {}, ...["Circuit", "Kind", "Phase", "Turns", "Current", "Labels"].map((h, i) =>
            el("th", { scope: "col", class: i >= 3 ? "num" : null, text: h })))));
        const tb = el("tbody");
        for (const c of cs) {
          tb.append(el("tr", {}, el("td", { class: "mono", text: c.name }), el("td", { text: c.kind }), el("td", { text: c.phase || "" }),
            el("td", { class: "num", text: c.turns === null || c.turns === undefined ? "n/a" : fmt(c.turns) }),
            el("td", { class: "num", text: c.current_A === null || c.current_A === undefined ? "n/a" : `${fmt(c.current_A)} A` }),
            el("td", { class: "num", text: String((c.labels || []).length) })));
        }
        t.append(tb);
        body.append(t);
      } else body.append(el("p", { class: "muted small", text: "No circuits in this model." }));
      if ((ex.phases || []).length) body.append(el("p", { class: "small", text: `Phases: ${ex.phases.join(", ")}` }));
      if ((ex.winding || []).length) body.append(el("div", { class: "h sub", text: "Winding" }), quantities(ex.winding, "Winding data"));
    }) });
}

export function operationPanel(root, ctx) {
  return mountSetup(root, ctx, { tab: "operation", title: "Operation",
    intro: "The operating point the model is built for. Sweep settings (speed, current, steps) are per calculation, on the Calculation tab.",
    paramsTitle: "Excitation parameters",
    before: (r) => modelSection(r, ctx, "Operating point", (body, mv) => {
      if (!(mv.operating_point || []).length) { body.append(el("p", { class: "muted small", text: "The backend states no operating point." })); return; }
      body.append(quantities(mv.operating_point, "Operating point"));
      const ex = mv.excitations || {};
      const drive = (ex.circuits || []).filter((c) => typeof c.current_A === "number");
      if (drive.length) body.append(el("p", { class: "muted small", text: "Circuit currents: " + drive.map((c) => `${c.name} ${fmt(c.current_A)} A`).join(", ") }));
    }) });
}

export function emptyPanel(root, text) {
  fill(root, el("p", { class: "muted small", text }));
  return () => {};
}
