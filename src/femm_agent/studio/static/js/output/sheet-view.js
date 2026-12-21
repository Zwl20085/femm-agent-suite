// The Output Data sheet (DOM): a section index, one section per group with Variable | Value | Unit | Source |
// Check (+ B, B - A, % when a compare job is chosen), engineering numbers with the full value on hover and copy,
// collapsible groups, empty groups with the calculations that would fill them.

import { el, fill, badge, copyText } from "../dom.js";
import { eng, fullText, pctText } from "./numfmt.js";
import { filterGroups, compareSheets, rowCopyText } from "./sheet.js";

const SOURCE_TEXT = { solve: "solve", model: "model", mesh: "mesh", estimate: "estimate", derived: "derived" };

function sourceText(s) {
  if (!s) return "";
  if (s.startsWith("calculation:")) return s.slice(12).replace(/_/g, " ");
  return SOURCE_TEXT[s] || s;
}

/** Scroll the nearest scrolling ancestor of node so node is at its top (scrollIntoView would also scroll the page). */
export function scrollToTop(node) {
  let p = node.parentElement;
  while (p && !(p.scrollHeight > p.clientHeight + 1 && /(auto|scroll)/.test(getComputedStyle(p).overflowY))) p = p.parentElement;
  if (!p) return;
  const calm = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  p.scrollTo({ top: p.scrollTop + node.getBoundingClientRect().top - p.getBoundingClientRect().top - 4, behavior: calm ? "auto" : "smooth" });
}

function valueCell(v, cls) {
  const isN = typeof v === "number";
  return el("td", { class: (isN ? "num" : "txt") + (cls ? " " + cls : ""), text: eng(v), title: isN ? fullText(v) : String(v) });
}

/**
 * mountSheet(root, {onRunCalc(calcId)}) -> {render(od, cmpOd, query, collapsed), toggles}. `collapsed`: Set of group ids.
 * Returns the filtered groups and the comparison so the caller can export exactly what is shown.
 */
export function mountSheet(root, opts) {
  const index = el("nav", { class: "sheet-index", "aria-label": "Output Data groups" });
  const body = el("div", { class: "sheet-body" });
  root.append(index, body);
  const collapsed = new Set();
  let last = null;

  function rowEl(g, r, cmp) {
    const lab = el("td", { class: "var", title: [r.key, r.note].filter(Boolean).join("\n") }, el("span", { text: r.label }));
    if (r.formula) lab.append(el("span", { class: "formula", text: r.formula }));
    else if (r.note && r.source !== "solve" && r.note.length < 90) lab.append(el("span", { class: "rnote", text: r.note }));
    const cp = el("button", { type: "button", class: "rowcopy", title: "Copy this row (full precision)", "aria-label": `Copy ${r.label}`, text: "⧉" });
    cp.addEventListener("click", () => copyText(rowCopyText(r), cp));
    const tr = el("tr", { "data-key": r.key }, lab, valueCell(r.value), el("td", { class: "unitc", text: r.unit || "" }),
      el("td", { class: "srcc", text: sourceText(r.source), title: r.source }), el("td", { class: "chk" }, r.verdict ? badge(r.verdict) : null));
    if (cmp) {
      const c = cmp.byKey[r.key] || {};
      tr.append(c.b === undefined ? el("td", { class: "num muted", text: "–", title: "not in job B" }) : valueCell(c.b, "bcol"),
        el("td", { class: "num" + (c.changed ? " chg" : ""), text: c.delta === null || c.delta === undefined ? (c.unitDiffers ? "unit differs" : "") : (c.delta > 0 ? "+" : "") + eng(c.delta),
          title: c.delta === null || c.delta === undefined ? null : fullText(c.delta) }),
        el("td", { class: "num" + (c.changed ? " chg" : ""), text: pctText(c.pct) }));
      if (c.changed) tr.classList.add("changed");
    }
    tr.append(el("td", { class: "cp" }, cp));
    return tr;
  }

  function section(g, cmp, extraRows) {
    const isCol = collapsed.has(g.id);
    const head = el("button", { type: "button", class: "sec-toggle", "aria-expanded": isCol ? "false" : "true" },
      el("span", { class: "caret", text: isCol ? "▸" : "▾" }), el("span", { class: "sec-title", text: g.title }),
      el("span", { class: "muted small", text: ` ${g.rows.length}` }));
    head.addEventListener("click", () => { if (collapsed.has(g.id)) collapsed.delete(g.id); else collapsed.add(g.id); redraw(); });
    const cols = ["Variable", "Value", "Unit", "Source", "Check"].concat(cmp ? ["B", "B − A", "%"] : []).concat([""]);
    const table = el("table", { class: "numbers sheet" },
      el("thead", {}, el("tr", {}, ...cols.map((c, i) => el("th", { scope: "col", class: [1, 5, 6, 7].includes(i) ? "num" : null, text: c })))),
      el("tbody", {}, ...g.rows.map((r) => rowEl(g, r, cmp)), ...(extraRows || [])));
    table.hidden = isCol;
    return el("section", { class: "sheet-sec", id: `og-${g.id}`, "data-group": g.id }, el("h3", { class: "sec-h" }, head), table);
  }

  function emptySection(e, onRun) {
    const calcs = e.calculations || [];
    const p = el("p", { class: "small muted" }, calcs.length ? "No numbers in this job. Run " : "No numbers in this job, and no offered calculation fills this group.");
    calcs.forEach((c, i) => {
      const b = el("button", { type: "button", class: "linkish", text: c.title, title: `Select ${c.title} on the Calculation tab` });
      b.addEventListener("click", () => onRun && onRun(c.id));
      p.append(b, i < calcs.length - 1 ? ", " : " to get them.");
    });
    return el("section", { class: "sheet-sec empty-sec", id: `og-${e.id}` }, el("h3", { class: "sec-h" }, el("span", { class: "sec-title muted", text: e.title })), p);
  }

  function redraw() { if (last) render(...last); }

  /** Draw the sheet; returns {groups (as shown), cmp}. */
  function render(od, cmpOd, query, bLabel) {
    last = [od, cmpOd, query, bLabel];
    if (!od) { fill(index); fill(body); return { groups: [], cmp: null }; }
    const groups = filterGroups(od.groups, query);
    const cmp = cmpOd ? compareSheets(od, cmpOd) : null;
    const empties = query ? [] : (od.empty_groups || []);
    const order = (od.groups.map((g) => g.id)).concat(empties.map((e) => e.id));
    fill(index, ...groups.map((g) => indexLink(g.id, g.title, g.rows.length, cmp)),
      ...empties.map((e) => indexLink(e.id, e.title, 0, null, true)));
    const secs = [];
    for (const g of groups) {
      const onlyB = cmp ? cmp.onlyB.filter((x) => x.group === g.id).map((x) => onlyBRow(x.row)) : [];
      secs.push(section(g, cmp, onlyB));
    }
    for (const e of empties) secs.push(emptySection(e, opts && opts.onRunCalc));
    secs.sort((a, b) => order.indexOf(a.id.slice(3)) - order.indexOf(b.id.slice(3)));
    fill(body, secs.length ? secs : el("p", { class: "muted small", text: `No row matches "${query}".` }));
    return { groups, cmp };
  }

  function onlyBRow(r) {
    return el("tr", { class: "onlyb", title: "only in job B" }, el("td", { class: "var" }, el("span", { text: r.label }), el("span", { class: "rnote", text: "only in job B" })),
      el("td", { class: "num muted", text: "–" }), el("td", { class: "unitc", text: r.unit || "" }), el("td", { class: "srcc", text: sourceText(r.source) }),
      el("td"), valueCell(r.value, "bcol"), el("td"), el("td"), el("td"));
  }

  function indexLink(id, title, n, cmp, empty) {
    const a = el("a", { href: `#og-${id}`, class: empty ? "empty-link" : null }, el("span", { text: title }), el("span", { class: "n", text: empty ? "–" : String(n) }));
    a.addEventListener("click", (e) => {
      e.preventDefault();
      const t = body.querySelector(`#og-${id}`);
      if (t) scrollToTop(t);
    });
    return a;
  }

  return { render, collapseAll(v, ids) { for (const id of ids) { if (v) collapsed.add(id); else collapsed.delete(id); } redraw(); } };
}
