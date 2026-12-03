// The parameter rows of one setup tab, grouped by schema group (groups.js decides which tab). Rows are built
// once per template; values and errors from the store update them in place (an input being typed into keeps
// its text). Hovering or focusing a group highlights the regions it shapes in the viewport.

import { el, fill, showMsg } from "../dom.js";
import { paramsByTab, groupTitle, unmappedGroups } from "../groups.js";
import { rangeText, isChanged, parseParam } from "../params.js";
import { groupPicker } from "../viewport/pick.js";

const SECONDARY_GROUPS = new Set(["mesh", "domain", "solver"]);
const groupOpen = {};                 // "<template>:<group>" -> open, for this page

export function mountParams(root, ctx, tab) {
  const { store, form } = ctx;
  const st0 = store.get();
  if (!st0.schema) { fill(root, el("p", { class: "muted small", text: "Loading the template…" })); return () => {}; }
  const groups = paramsByTab(st0.schema)[tab];
  const rows = {};
  const details = [];
  if (!groups.length) {
    fill(root, el("p", { class: "muted small", text: `This template has no ${tab} parameters.` }));
    return () => {};
  }
  const unmapped = tab === "geometry" ? unmappedGroups(st0.schema) : [];
  for (const { group, params } of groups) {
    const key = `${st0.template}:${group}`;
    const open = key in groupOpen ? groupOpen[key] : !SECONDARY_GROUPS.has(group);
    const d = el("details", { class: "pgroup", "data-group": group, open: open ? true : null });
    const sum = el("summary", {}, el("span", { text: groupTitle(group) + (unmapped.includes(group) ? " (unsorted group)" : "") }),
      el("span", { class: "gcount", text: String(params.length) }), el("span", { class: "gbadge changed", hidden: true }),
      el("span", { class: "gbadge invalid", hidden: true }));
    const body = el("div", { class: "rows" });
    for (const p of params) { const r = row(p); rows[p.name] = r; body.append(r.node); }
    d.append(sum, body);
    d.addEventListener("toggle", () => { groupOpen[key] = d.open; });
    d.addEventListener("pointerenter", () => store.set({ highlight: group }));
    d.addEventListener("pointerleave", () => { if (!d.contains(document.activeElement)) store.set({ highlight: null }); });
    d.addEventListener("focusin", () => store.set({ highlight: group }));
    d.addEventListener("focusout", (e) => { if (!d.contains(e.relatedTarget)) store.set({ highlight: null }); });
    details.push({ d, sum, params, group });
    root.append(d);
  }

  function row(p) {
    const id = "p-" + p.name;
    const msg = el("div", { class: "msg error", id: id + "-msg", role: "alert", hidden: true });
    const text = (p.description || "") + (rangeText(p) ? ` [${rangeText(p)}]` : "") + (p.nullable ? " (empty = auto)" : "");
    const desc = el("div", { class: "pdesc", id: id + "-desc", text });
    let input;
    if (p.type === "bool") {
      input = el("input", { type: "checkbox", id });
      input.addEventListener("change", () => form.setParam(p.name, input.checked));
    } else if (p.type === "choice") {
      input = el("select", { id });
      if (p.nullable) input.append(el("option", { value: "", text: "auto" }));
      for (const c of p.choices) input.append(el("option", { value: c, text: c }));
      input.addEventListener("change", () => form.setParam(p.name, input.value));
    } else if (p.type === "str") {
      input = el("input", { type: "text", id, maxlength: "200", spellcheck: "false" });
      input.addEventListener("input", () => form.setParam(p.name, input.value));
    } else {
      input = el("input", { type: "number", id, step: p.type === "int" ? "1" : "any", inputmode: "decimal",
        min: p.min !== undefined && p.min !== null && !p.exclusive_min ? p.min : null, max: p.max !== undefined && p.max !== null ? p.max : null,
        placeholder: p.nullable ? "auto" : null });
      input.addEventListener("input", () => form.setParam(p.name, input.value));
    }
    input.setAttribute("aria-describedby", id + "-desc " + id + "-msg");
    input.dataset.param = p.name;
    const reset = el("button", { type: "button", class: "reset", "aria-label": `Reset ${p.name} to default ${p.default}`,
      title: `Reset to default (${p.default === null ? "auto" : p.default})`, text: "↺" });
    reset.addEventListener("click", () => { form.resetParam(p.name); input.focus(); });
    const label = el("label", { for: id, title: text });
    p.name.split("_").forEach((part, i, all) => { label.append(part + (i < all.length - 1 ? "_" : "")); if (i < all.length - 1) label.append(el("wbr")); });
    const node = el("div", { class: "prow", "data-name": p.name }, label, p.type === "bool" ? el("div", { class: "boolcell" }, input) : input,
      el("span", { class: "unit", text: p.unit === "-" ? "" : p.unit }), reset, desc, msg);
    return { node, input, msg, p };
  }

  function setInput(r, v) {
    if (r.p.type === "bool") r.input.checked = !!v;
    else r.input.value = v === null || v === undefined ? "" : v;
  }

  function sync(st) {
    for (const r of Object.values(rows)) {
      const name = r.p.name;
      const err = st.errors[name];
      // put the store's value into the input unless the input holds text the user is typing
      if (!(err && !err.server)) {
        const typed = r.p.type === "bool" ? { value: r.input.checked } : parseParam(r.p, r.input.value);
        if (typed.error || JSON.stringify(typed.value) !== JSON.stringify(st.values[name])) setInput(r, st.values[name]);
      }
      showMsg(r.msg, err || null);
      r.input.setAttribute("aria-invalid", err ? "true" : "false");
      r.node.classList.toggle("changed", !!err || isChanged(r.p, st.values));
    }
    for (const { d, sum, params, group } of details) {
      const changed = params.filter((q) => isChanged(q, st.values) || st.errors[q.name]).length;
      const invalid = params.filter((q) => st.errors[q.name]).length;
      const [bc, bi] = sum.querySelectorAll(".gbadge");
      bc.hidden = !changed; bc.textContent = `${changed} changed`;
      bi.hidden = !invalid; bi.textContent = `${invalid} to fix`;
      if (invalid && !d.open) d.open = true;            // never hide a problem inside a collapsed group
      const mapped = !!groupPicker(group, st.preview);
      d.classList.toggle("mapped", mapped);
      sum.title = mapped ? "Hover or focus to highlight the regions this group shapes" : "";
    }
  }

  const off = store.subscribe(["values", "errors", "preview"], sync);
  sync(store.get());
  return () => { off(); store.set({ highlight: null }); };
}
