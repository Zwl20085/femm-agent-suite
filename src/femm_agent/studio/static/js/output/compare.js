// Job B (the compare job) against job A (the selected one), the same letters as the sheet above it: parameters that
// differ, headline deltas with the verdict of each difference, overlaid curves, summary values that differ, doubts.

import { el, sv, badge, numbersTable } from "../dom.js";
import { fmt, signed, relText, showValue, unitText } from "../format.js";
import { drawLines } from "../chart.js";

/** (B - A) / |A| in percent; null when a side is missing or NaN (null in JSON) or A is 0. */
const relPct = (a, b) => (a && typeof b === "number" ? (b - a) / Math.abs(a) * 100 : null);

export function renderCompare(box, c) {
  box.append(el("div", { class: "chdr" }, el("strong", { class: "small", text: `Job ${c.b.id} (B) vs this job (A)` }),
    badge(c.verdict, "verdict of the differences: the weaker of the two jobs' model health")));
  if (!c.same_template) box.append(el("p", { class: "small muted", text: `Different templates: A ${c.a.template}, B ${c.b.template}.` }));
  if (c.params.length) {
    box.append(el("div", { class: "h2", text: "Parameters that differ" }), numbersTable("Parameters that differ",
      ["Parameter", { text: "A", num: true }, { text: "B", num: true }, "Unit"],
      c.params.map((p) => el("tr", {}, el("td", { class: "mono", text: p.name }), el("td", { class: "num", text: showValue(p.a) }),
        el("td", { class: "num", text: showValue(p.b) }), el("td", { class: "unitc", text: unitText(p.unit) })))));
  } else box.append(el("p", { class: "small muted", text: "Same parameters." }));
  box.append(el("div", { class: "h2", text: "Headline numbers" }), numbersTable("Headline numbers, B against A",
    ["Quantity", { text: "A", num: true }, { text: "B", num: true }, { text: "B − A", num: true }, "Checks"],
    c.headline.map((h) => {
      const vb = h.verdict ? badge(h.verdict, `difference of a ${h.verdict_a || "n/a"} and a ${h.verdict_b || "n/a"} number: the weaker verdict`)
        : el("span", { class: "badge NA", text: "N/A", title: "only in one job" });
      return el("tr", {}, el("td", {}, h.label, el("span", { class: "src", text: (h.source || "").replace(/_/g, " ") + (unitText(h.unit) ? ` · ${h.unit}` : "") })),
        el("td", { class: "num", text: fmt(h.a) }), el("td", { class: "num", text: fmt(h.b) }),
        el("td", { class: "num" }, signed(h.diff), h.rel_pct !== null && h.rel_pct !== undefined ? el("span", { class: "src", text: relText(h.rel_pct) }) : null),
        el("td", {}, vb));
    })));
  for (const e of c.experiments) {
    box.append(el("div", { class: "h2" }, e.title + " ", badge(e.verdict, `A ${e.verdict_a}, B ${e.verdict_b}: the weaker verdict`)));
    if (e.curve) {
      const svg = sv("svg", { class: "cmp", role: "img", "aria-label": `${e.title}: A solid, B dashed` });
      box.append(svg);
      requestAnimationFrame(() => drawLines(svg, [{ pts: e.curve.a }, { pts: e.curve.b, cls: "b" }], e.curve.xlabel, e.curve.ylabel));
      box.append(el("div", { class: "small muted" }, el("span", { class: "key" }, el("i"), `A ${c.a.id.slice(-6)} (this job)`),
        el("span", { class: "key" }, el("i", { class: "b" }), `B ${c.b.id.slice(-6)}`)));
    }
    const diffs = e.summary.filter((s) => s.differs);
    if (!e.summary.length && !e.columns.length) {       // no difference found, but nothing was compared either
      box.append(el("p", { class: "small muted", text: "Nothing in common to compare: no shared summary value and no row at the same point." }));
      continue;
    }
    box.append(el("p", { class: "small muted", text: `${e.n_differences} value${e.n_differences === 1 ? "" : "s"} differ by more than ${Math.round(e.rtol * 100)} % (summary values and curve columns)` }));
    if (e.not_compared) box.append(el("p", { class: "small muted", text: "No row at the same point: the curve columns were not compared." }));
    if (diffs.length) {
      const d = el("details", {}, el("summary", { class: "small", text: `Summary values that differ (${diffs.length})` }));
      d.append(numbersTable("Summary values that differ", ["Key", { text: "A", num: true }, { text: "B", num: true }, { text: "B − A", num: true }],
        diffs.slice(0, 60).map((s) => el("tr", {}, el("td", { class: "mono small", text: s.key }), el("td", { class: "num", text: fmt(s.a) }),
          el("td", { class: "num", text: fmt(s.b) }), el("td", { class: "num", text: relText(relPct(s.a, s.b)) })))));
      box.append(d);
    }
  }
  if (c.only_a.length || c.only_b.length) {
    box.append(el("p", { class: "small muted", text: `Not compared: ${[...c.only_a.map((o) => o + " (A only)"), ...c.only_b.map((o) => o + " (B only)")].join(", ")}.` }));
  }
  if (c.doubts.length) {
    const d = el("details", { open: c.verdict !== "PASS" ? true : null }, el("summary", { class: "small", text: `Doubts (${c.doubts.length})` }));
    d.append(el("ul", { class: "doubts" }, ...c.doubts.map((x) => el("li", { text: x }))));
    box.append(d);
  }
}
