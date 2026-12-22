// The Messages drawer: opens upward from the dock. A timestamped log of every event of a job (stage
// changes, health verdict, warnings, errors with their hint, done), filterable by level, one log per job.

import { el, fill, clear, onChange } from "../dom.js";
import { filterMessages, countsByLevel, markSeen } from "../messages.js";

const FILTERS = [["all", "All"], ["info", "Info"], ["success", "Success"], ["warn", "Warnings + errors"], ["error", "Errors"]];

function clock(at) {
  const d = new Date(at);
  return [d.getHours(), d.getMinutes(), d.getSeconds()].map((n) => String(n).padStart(2, "0")).join(":");
}

export function mountDrawer(root, ctx) {
  const { store } = ctx;
  const jobSel = el("select", { class: "drawer-job", "aria-label": "Job whose messages are shown" });
  const filters = el("div", { class: "drawer-filters", role: "group", "aria-label": "Filter by level" });
  const btns = FILTERS.map(([id, label]) => {
    const b = el("button", { type: "button", class: "chip", "data-level": id, "aria-pressed": "false" }, el("span", { text: label }),
      el("span", { class: "n" }));
    b.addEventListener("click", () => store.set({ msgFilter: id }));
    filters.append(b);
    return b;
  });
  const close = el("button", { type: "button", class: "btn small ghost", text: "Close", "aria-label": "Close the messages" });
  const list = el("ol", { class: "drawer-list", "aria-live": "polite", "aria-relevant": "additions" });
  const empty = el("p", { class: "muted small drawer-empty", text: "No messages for this job yet." });
  root.append(el("div", { class: "drawer-head" }, el("strong", { text: "Messages" }), jobSel, filters, close), list, empty);
  let pick = null;                         // a job picked in the drawer (null: the dock's job)

  close.addEventListener("click", () => store.set({ drawerOpen: false }));
  jobSel.addEventListener("change", () => { pick = jobSel.value || null; render(store.get()); });
  root.addEventListener("keydown", (e) => { if (e.key === "Escape") { store.set({ drawerOpen: false }); e.stopPropagation(); } });

  function jobOf(st) {
    return pick && st.messages.byJob[pick] ? pick : st.followId || st.selectedId;
  }

  const drawJobs = onChange((opts) => {
    clear(jobSel);
    for (const [value, text] of opts) jobSel.append(el("option", { value, text }));
  });
  const drawList = onChange((shown) => fill(list, shown.map((m) => el("li", { class: "msg-row lv-" + m.level },
    el("span", { class: "when mono", title: m.t === null ? "added from the job's result" : `${m.t.toFixed(2)} s after the job was created` },
      clock(m.at)), el("span", { class: "lvl", text: m.level }),
    el("span", { class: "what" }, el("span", { text: m.text }), m.hint ? el("span", { class: "hint", text: m.hint }) : null)))));
  let shownKey = null;                     // job and filter the list shows (null: the drawer is closed)

  function render(st) {
    root.hidden = !st.drawerOpen;
    if (!st.drawerOpen) { shownKey = null; return; }
    const jobId = jobOf(st);
    const ids = Object.keys(st.messages.byJob).sort().reverse();
    const opts = ids.map((id) => {
      const j = st.jobs.find((x) => x.id === id);
      return [id, `${j ? j.template + " · " : ""}${id.slice(-6)}${id === st.followId ? " (dock)" : ""}`];
    });
    drawJobs(opts.length ? opts : [["", "no job yet"]], opts.length ? opts : [["", "no job yet"]]);
    if (jobSel.value !== (jobId || "")) jobSel.value = jobId || "";
    const all = (jobId && st.messages.byJob[jobId]) || [];
    const counts = countsByLevel(all);
    btns.forEach((b) => {
      const lvl = b.dataset.level;
      b.setAttribute("aria-pressed", lvl === st.msgFilter ? "true" : "false");
      const n = lvl === "all" ? all.length : lvl === "warn" ? counts.warn + counts.error : counts[lvl];
      b.querySelector(".n").textContent = String(n || 0);
    });
    const shown = filterMessages(all, st.msgFilter);
    const key = `${jobId}|${st.msgFilter}`;
    // follow the end of the log, unless the reader has scrolled up in it
    const fresh = key !== shownKey;                     // another job or filter, or the drawer was just opened
    const follow = fresh || list.scrollHeight - list.scrollTop - list.clientHeight < 40;
    shownKey = key;
    const last = shown[shown.length - 1];
    const changed = drawList([key, shown.length, last ? last.id : null], shown);
    empty.hidden = shown.length > 0;
    if (follow && (changed || fresh)) list.scrollTop = list.scrollHeight;
    if (jobId) {
      const seen = markSeen(st.messages, jobId);
      if (seen !== st.messages) queueMicrotask(() => store.set({ messages: seen }));
    }
  }

  store.subscribe(["drawerOpen", "messages", "msgFilter", "followId", "selectedId", "jobs"], render);
  render(store.get());
}
