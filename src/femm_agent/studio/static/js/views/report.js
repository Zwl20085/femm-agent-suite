// Report view: what a job ran with and everything it wrote. Parameters used (load them back into the
// form), calculations and their options, errors, the full health table, the analytic estimates, the
// downloads and the reproduction script.
//   mount(root, ctx) -> { setJob(result), destroy() }      ctx: { store, form }

import { el, fill, badge, numbersTable, copyText } from "../dom.js";
import { fmt, bytes, showValue, unitText } from "../format.js";
import { fileUrl } from "../api.js";
import { staleParams } from "../params.js";

function section(title, ...kids) {
  return el("section", { class: "rep-block" }, el("div", { class: "h2", text: title }), ...kids);
}

export function healthGroups(res) {
  const groups = [["model (health check)", res.health ? res.health.checks : [], res.verdict]];
  for (const [k, x] of Object.entries(res.experiments || {})) groups.push([k.replace(/_/g, " "), x.health || [], x.verdict]);
  return groups;
}

export function rulesTable(res, openAll) {
  return el("div", { class: "rules" }, ...healthGroups(res).map(([name, checks, verdict]) => {
    const d = el("details", { open: openAll || verdict !== "PASS" ? true : null },
      el("summary", {}, badge(verdict), " ", name, el("span", { class: "muted small", text: ` (${checks.length} rules)` })));
    for (const c of checks) {
      d.append(el("div", { class: "rule" }, badge(c.verdict), el("span", { class: "rname", text: c.name }),
        el("span", { class: "rmsg", text: c.message || c.detail || "" })));
    }
    return d;
  }));
}

export function estimatesTable(res) {
  return numbersTable("Analytic estimate vs FEM", ["Quantity", { text: "Analytic", num: true }, { text: "FEM", num: true },
    { text: "Diff", num: true }, { text: "Tol.", num: true }, "Verdict"], (res.estimates || []).map((e) => {
    const info = e.verdict === "INFO";
    return el("tr", { title: (info ? "No tolerance stated: informational. " : "") + (e.notes || "") },
      el("td", {}, e.label, el("span", { class: "src", text: e.key + (info && typeof e.ratio === "number" ? ` · FEM / estimate ${fmt(e.ratio)}` : "") })),
      el("td", { class: "num", text: fmt(e.analytic) + " " + e.unit }), el("td", { class: "num", text: fmt(e.fem) }),
      el("td", { class: "num", text: typeof e.diff_pct === "number" ? e.diff_pct.toFixed(1) + " %" : "n/a" }),
      el("td", { class: "num", text: typeof e.tolerance_pct === "number" ? e.tolerance_pct + " %" : "none stated" }),
      el("td", {}, badge(info ? "INFO" : e.verdict)));
  }), "estimates");
}

export function mount(root, ctx) {
  const { store, form } = ctx;
  let res = null;
  const body = el("div", { class: "report" });
  const empty = el("div", { class: "empty", text: "The report of the selected job appears here when it has finished." });
  root.append(empty, body);

  function render() {
    empty.hidden = !!res;
    body.hidden = !res;
    if (!res) return;
    const st = store.get();
    const used = res.params_used || [];
    const changed = used.filter((p) => p.changed);
    const note = el("span", { class: "muted small", "aria-live": "polite" });
    const load = el("button", { type: "button", class: "btn", text: "Load these parameters into the form" });
    load.addEventListener("click", async () => { note.textContent = await form.loadParams(res); });
    const stale = st.template === res.template ? staleParams(st.schema, st.values, st.errors, res) : null;
    const exps = Object.entries(res.experiments || {});
    const errs = Object.entries(res.errors || {});
    const snippetBtn = el("button", { type: "button", class: "btn", text: "Copy Python snippet", disabled: !res.snippet });
    snippetBtn.addEventListener("click", () => copyText(res.snippet, snippetBtn));
    const folderBtn = el("button", { type: "button", class: "btn ghost", text: "Copy output folder" });
    folderBtn.addEventListener("click", () => copyText(res.output_dir, folderBtn));
    fill(body,
      el("div", { class: "rep-head" }, badge(res.verdict), el("strong", { text: ` Report · ${res.template} · job ${res.job}` }),
        el("span", { class: "muted small", text: ` · ${res.state}${res.timing ? `, ${fmt(res.timing.total_s)} s` : ""}${res.synthetic ? " · SYNTHETIC backend" : ""}` })),
      section(`Parameters used: ${changed.length ? `${changed.length} changed from default (${changed.map((p) => p.name).join(", ")})` : "all defaults"}`,
        el("p", { class: "muted small", text: "The model this result was computed from. Highlighted: changed from the template default." +
          (stale === null ? ` The form now holds ${st.template}.` : stale.length ? ` The form differs in: ${stale.slice(0, 8).join(", ")}${stale.length > 8 ? "…" : ""}.` : " The form matches.") }),
        numbersTable("Parameters this job ran with", ["Parameter", { text: "Value", num: true }, "Unit", "Group"],
          used.map((p) => el("tr", { class: p.changed ? "changed" : "", title: p.changed ? `default ${showValue(p.default)}` : "default" },
            el("td", {}, p.name, p.changed ? el("span", { class: "src", text: `default ${showValue(p.default)}` }) : null),
            el("td", { class: "num", text: showValue(p.value) }), el("td", { class: "unitc", text: unitText(p.unit) }),
            el("td", { class: "muted small", text: p.group || "" }))), "used-table"),
        el("div", { class: "row-actions" }, load, note)),
      section("Calculations", exps.length ? el("ul", { class: "plain" }, ...exps.map(([k, x]) => el("li", {}, badge(x.verdict), ` ${k.replace(/_/g, " ")}: `,
        el("span", { class: "mono small", text: Object.entries(x.options || {}).map(([n, v]) => `${n} ${showValue(v)}`).join(", ") || "no options" }),
        el("span", { class: "muted small", text: x.rows_total ? ` · ${x.rows_total} rows` : "" }))))
        : el("p", { class: "muted small", text: "None: build, solve, health check and field only." })),
      section(`Errors (${errs.length})`, errs.length ? el("ul", { class: "doubts errors" }, ...errs.map(([k, e]) => el("li", {},
        `${k}: ${typeof e === "string" ? e : e.message}`, e && e.hint ? el("span", { class: "hint", text: e.hint }) : null)))
        : el("p", { class: "muted small", text: "No errors." })),
      section("Health rules", rulesTable(res, true)),
      (res.estimates || []).length ? section("Analytic estimate vs FEM", estimatesTable(res)) : null,
      (res.doubts || []).length ? section("Doubts", el("ul", { class: "doubts" }, ...res.doubts.map((d) => el("li", { text: d })))) : null,
      section("Downloads", el("ul", { class: "downloads" }, ...(res.files || []).filter((f) => f.path.indexOf("frames/") !== 0).map((f) => {
        const parts = f.path.split("/");
        const name = parts.pop();
        return el("li", {}, parts.length ? el("span", { class: "dir", text: parts.join("/") + "/" }) : null,
          el("a", { href: fileUrl(res.job, f.path, true), download: name, text: name }), el("span", { class: "size", text: bytes(f.bytes) }));
      }))),
      section("Reproduce", el("div", { class: "row-actions" }, snippetBtn, folderBtn),
        el("p", { class: "mono small break", text: res.output_dir || "" }),
        res.snippet ? el("details", {}, el("summary", { class: "small", text: "Show snippet" }), el("pre", { class: "code small", text: res.snippet }))
          : el("p", { class: "muted small", text: "This backend writes no reproduction script." })));
  }

  const offs = [store.subscribe(["values", "template", "errors"], () => { if (res) render(); })];
  render();
  return {
    setJob(r) { res = r; render(); },
    destroy() { offs.forEach((o) => o()); root.textContent = ""; },
  };
}
