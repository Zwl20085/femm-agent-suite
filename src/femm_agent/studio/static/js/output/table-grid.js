// A virtualised grid of a whole table (DOM): every row reachable by scrolling, only the visible ones in the DOM;
// headers with units, click to sort (again to reverse), column statistics under the header, CSV download.
// Cells of an external CSV that are not numbers are shown as their text (textContent, never markup).

import { el, fill } from "../dom.js";
import { eng, fullText } from "./numfmt.js";
import { stats, sortOrder, visibleRange, tableCsvRows } from "./stats.js";
import { tableColumn, downloadCsv } from "./tabledata.js";
import { toCsv } from "./csv.js";

const ROW_H = 22;          // px, the same as .vgrid tbody tr in output.css

export function mountGrid(root) {
  const head = el("div", { class: "vg-head" });
  const scroller = el("div", { class: "vgrid", tabindex: "0" });
  const table = el("table", { class: "numbers vg" });
  const thead = el("thead"), tbody = el("tbody");
  table.append(thead, tbody);
  scroller.append(table);
  root.append(head, scroller);
  let t = null, order = [], sortCol = -1, sortDir = 1, raf = 0;

  function header() {
    const st = t.columns.map((_, j) => stats(tableColumn(t, j)));
    const names = el("tr", {}, el("th", { class: "num idx", text: "#" }), ...t.columns.map((c, j) => {
      const b = el("button", { type: "button", class: "sorter", title: `Sort by ${c.name}` }, el("span", { text: c.name }),
        c.unit ? el("span", { class: "u", text: c.unit }) : null, sortCol === j ? el("span", { class: "dir", text: sortDir > 0 ? " ▲" : " ▼" }) : null);
      b.addEventListener("click", () => { sortDir = sortCol === j ? -sortDir : 1; sortCol = j; order = sortOrder(t.data, t.rows, t.cols, j, sortDir); header(); draw(); });
      return el("th", { scope: "col", class: "num", "aria-sort": sortCol === j ? (sortDir > 0 ? "ascending" : "descending") : "none" }, b);
    }));
    const statRow = (label, key) => el("tr", { class: "vg-stat" }, el("th", { scope: "row", class: "num idx", text: label }),
      ...st.map((s) => el("td", { class: "num", text: s[key] === null ? "" : eng(s[key]), title: s[key] === null ? null : fullText(s[key]) })));
    fill(thead, names, statRow("min", "min"), statRow("max", "max"), statRow("mean", "mean"), statRow("rms", "rms"), statRow("p-p", "p2p"));
  }

  function cellText(i, j) {
    const v = t.data[i * t.cols + j];
    if (Number.isFinite(v)) return [eng(v), fullText(v)];
    if (t.text && t.text[j]) return [t.text[j][i] || "", null];
    if (t.cells) return [t.cells[i][j], null];
    return ["", null];
  }

  function draw() {
    raf = 0;
    if (!t) return;
    const r = visibleRange(t.rows, ROW_H, scroller.scrollTop, scroller.clientHeight || 360, 10);
    const top = el("tr", { class: "sp", "aria-hidden": "true" });
    top.style.setProperty("--h", `${r.offset}px`);
    const rows = [top];
    for (let k = r.first; k < r.last; k++) {
      const i = order[k];
      const tr = el("tr", {}, el("td", { class: "num idx", text: String(i + 1) }));
      for (let j = 0; j < t.cols; j++) {
        const [txt, full] = cellText(i, j);
        tr.append(el("td", { class: Number.isFinite(t.data[i * t.cols + j]) ? "num" : "txt", text: txt, title: full }));
      }
      rows.push(tr);
    }
    const bottom = el("tr", { class: "sp", "aria-hidden": "true" });
    bottom.style.setProperty("--h", `${Math.max(0, r.total - (r.offset + (r.last - r.first) * ROW_H))}px`);
    rows.push(bottom);
    fill(tbody, rows);
  }

  scroller.addEventListener("scroll", () => { if (!raf) raf = requestAnimationFrame(draw); });

  function show(table, info) {
    t = table;
    sortCol = -1; sortDir = 1;
    if (!t) { fill(head); fill(thead); fill(tbody); return; }
    order = sortOrder(t.data, t.rows, t.cols, -1, 1);
    const dl = el("button", { type: "button", class: "btn small", text: "Download CSV", title: "Every row, full precision, units in the header" });
    dl.addEventListener("click", () => downloadCsv(`${info && info.file ? info.file : t.name}.csv`, t.external
      ? [t.columns.map((c) => (c.unit ? `${c.name} [${c.unit}]` : c.name)), ...t.cells] : tableCsvRows(t)));
    const cp = el("button", { type: "button", class: "btn small ghost", text: "Copy CSV" });
    cp.addEventListener("click", () => navigator.clipboard && navigator.clipboard.writeText(toCsv(tableCsvRows(t))));
    fill(head, el("span", { class: "small", text: `${t.rows} rows × ${t.cols} columns` }),
      info && info.note ? el("span", { class: "small muted", text: ` · ${info.note}` }) : null, el("span", { class: "grow" }), cp, dl);
    scroller.scrollTop = 0;
    header();
    draw();
  }

  return { show, redraw: () => { if (!raf) raf = requestAnimationFrame(draw); } };
}
