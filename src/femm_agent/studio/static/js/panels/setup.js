// The frame every setup tab's left panel shares: a title and one-line purpose, the form-level messages
// (validation error not tied to a field, large-mesh warning), the tab's own sections, the parameter rows of
// that tab, and the foot (reset all, descriptions, form state).

import { el, showMsg, lstore } from "../dom.js";
import { isChanged } from "../params.js";
import { mountParams } from "./params.js";

export function mountSetup(root, ctx, spec) {
  const { store, form } = ctx;
  const offs = [];
  const formErr = el("div", { class: "msg error", role: "alert", hidden: true });
  const meshWarn = el("div", { class: "msg warn", role: "status", hidden: true });
  root.append(el("div", { class: "panel-head" }, el("div", { class: "h", text: spec.title }),
    el("p", { class: "muted small panel-intro", text: spec.intro })), formErr, meshWarn);
  if (spec.before) offs.push(spec.before(root) || (() => {}));
  const params = el("form", { class: "params", novalidate: true, autocomplete: "off" });
  params.addEventListener("submit", (e) => e.preventDefault());
  if (spec.paramsTitle !== false) root.append(el("div", { class: "h sub", text: spec.paramsTitle || "Parameters" }));
  root.append(params);
  offs.push(mountParams(params, ctx, spec.tab));
  const reset = el("button", { type: "button", class: "btn ghost small", text: "Reset all to defaults" });
  reset.addEventListener("click", () => form.resetAll());
  const desc = el("input", { type: "checkbox" });
  desc.checked = lstore("femmStudioDescs") === "1";
  const applyDesc = () => { params.classList.toggle("descs", desc.checked); lstore("femmStudioDescs", desc.checked ? "1" : "0"); };
  desc.addEventListener("change", applyDesc);
  applyDesc();
  const state = el("span", { class: "muted small", "aria-live": "polite" });
  root.append(el("div", { class: "form-foot" }, reset, el("label", { class: "small muted check" }, desc, " descriptions"), state));
  if (spec.after) offs.push(spec.after(root) || (() => {}));

  function sync(st) {
    showMsg(formErr, st.formError);
    const est = st.preview && st.preview.meta && st.preview.meta.mesh_estimate;
    showMsg(meshWarn, est && est.warning ? { message: `Large mesh: ${est.warning}` } : null);
    const n = Object.keys(st.errors).length;
    const changed = st.schema ? st.schema.parameters.filter((p) => isChanged(p, st.values)).length : 0;
    state.textContent = n ? `${n} field${n > 1 ? "s" : ""} to fix (all tabs)` : changed ? `${changed} changed from default (all tabs)` : "all defaults";
  }
  offs.push(store.subscribe(["formError", "preview", "errors", "values", "schema"], sync));
  sync(store.get());
  return () => offs.forEach((o) => o());
}

/** A small key / value table of ModelView quantities [{key, label, value, unit}]. */
export function quantities(list, caption) {
  const t = el("table", { class: "numbers kv" }, el("caption", { class: "sr", text: caption }));
  const tb = el("tbody");
  for (const q of list || []) {
    tb.append(el("tr", { title: q.key }, el("td", { text: q.label }), el("td", { class: "num", text: typeof q.value === "number" ? String(Number(q.value.toPrecision(6))) : String(q.value) }),
      el("td", { class: "unitc", text: q.unit || "" })));
  }
  t.append(tb);
  return t;
}
