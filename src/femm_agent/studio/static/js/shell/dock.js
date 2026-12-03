// The status dock: one row, always visible. Segmented progress track with Pip riding it, the stage and
// step text, solves, elapsed, ETA, the running calculation's latest values, the queue, Cancel and the
// Messages toggle. Reads the followed job's live record; numbers it shows come from the job's events.

import { el, fill, $ } from "../dom.js";
import { stagePlan, trackState, etaSeconds, elapsedNow, STAGE_TITLES, isCalcStage } from "../progress.js";
import { solvesSoFar, isTerminal } from "../live.js";
import { nextMascot } from "../mascot-state.js";
import { unreadCount } from "../messages.js";
import { duration, valueText, titleCase } from "../format.js";
import { valueLabel } from "../live.js";
import { mountMascot } from "./mascot.js";

const TICK_MS = 500;
const MAX_VALUES = 3;

export function mountDock(root, ctx) {
  const { store, jobs } = ctx;
  const track = el("div", { class: "track", role: "progressbar", "aria-label": "Job progress", "aria-valuemin": "0",
    "aria-valuemax": "100", "aria-valuenow": "0" });
  const rail = el("div", { class: "track-rail" });
  track.append(rail);
  const mascot = mountMascot(track);
  const stageText = el("div", { class: "dock-stage" });
  const stats = el("div", { class: "dock-stats mono" });
  const values = el("div", { class: "dock-values mono", "aria-label": "Latest values of the running calculation" });
  const queue = el("span", { class: "dock-queue" });
  const cancel = el("button", { type: "button", class: "btn small danger", text: "Cancel", hidden: true });
  const msgBtn = el("button", { type: "button", class: "btn small dock-msg", "aria-expanded": "false", "aria-controls": "drawer" },
    el("span", { text: "Messages" }), el("span", { class: "unread", hidden: true }));
  root.append(el("div", { class: "dock-bar" },
    el("div", { class: "dock-left" }, track, el("div", { class: "dock-text" }, stageText, mascot.line)),
    stats, values, el("div", { class: "dock-right" }, queue, cancel, msgBtn)));

  cancel.addEventListener("click", () => { const l = liveOf(store.get()); if (l) jobs.cancel(l.jobId); });
  msgBtn.addEventListener("click", () => store.set({ drawerOpen: !store.get().drawerOpen }));

  let segKey = "";
  let segEls = [];
  function renderSegments(plan) {
    const key = plan.map((p) => `${p.id}:${p.share.toFixed(4)}`).join("|");
    if (key === segKey) return;
    segKey = key;
    segEls = plan.map((p) => {
      const s = el("div", { class: "seg pending", title: p.calc ? titleCase(p.id) : STAGE_TITLES[p.id] || p.id },
        el("div", { class: "seg-fill" }));
      s.style.setProperty("--share", String(p.share));
      return s;
    });
    fill(rail, segEls);
  }

  function liveOf(st) {
    // the job run or watched live in this page; else the selected job, as its events left it
    return (st.followId && st.live[st.followId]) || (st.selectedId && st.live[st.selectedId]) || null;
  }

  function render(st) {
    const live = liveOf(st);
    const now = st.now || Date.now();
    const plan = stagePlan(live && live.stages.length ? live.stages : [], live ? live.totals : {});
    renderSegments(plan);
    const tr = trackState(plan, live || {});
    tr.segments.forEach((s, i) => {
      const e = segEls[i];
      if (!e) return;
      e.className = "seg " + s.state;
      e.firstChild.style.setProperty("--fill", String(s.fill));
    });
    track.setAttribute("aria-valuenow", String(Math.round(tr.position * 100)));
    track.classList.toggle("no-job", !plan.length);
    // text
    if (!live) {
      stageText.textContent = "No job yet";
      fill(stats, el("span", { class: "muted", text: "press Run (Ctrl+Enter) on the Calculation tab" }));
      fill(values);
    } else {
      const c = live.calc;
      const step = c && c.total ? ` · step ${c.step}/${c.total}` : "";
      const head = live.state === "queued" ? `Queued${live.position > 1 ? `, position ${live.position}` : ""}`
        : live.state === "connecting" ? "Connecting…"
          : isTerminal(live.state) ? `${titleCase(live.state)}${live.verdict ? ` · health ${live.verdict}` : ""}`
            : `${isCalcStage(live.stage) ? titleCase(live.stage) : titleCase(live.label)}${step}`;
      stageText.textContent = head;
      stageText.title = `job ${live.jobId}`;
      const eta = c && live.state === "running" ? etaSeconds(c.samples, c.total) : null;
      fill(stats,
        stat("solves", String(solvesSoFar(live))),
        stat("elapsed", duration(elapsedNow(live, now))),
        stat("ETA", eta === null ? "–" : duration(eta), eta === null ? "shown after 3 measured steps of a calculation" : "this calculation, from its step rate"));
      renderValues(c, live.state === "running");
    }
    // queue, cancel, messages
    const active = st.jobs.filter((j) => !isTerminal(j.state));
    queue.textContent = active.length ? `queue ${active.length}` : "queue empty";
    queue.title = active.length ? active.map((j) => `${j.template} (${j.state})`).join(", ") : "";
    cancel.hidden = !live || isTerminal(live.state);
    const unread = unreadCount(st.messages, st.followId || st.selectedId);
    const u = msgBtn.querySelector(".unread");
    u.hidden = !unread || st.drawerOpen;
    u.textContent = String(unread);
    msgBtn.setAttribute("aria-expanded", st.drawerOpen ? "true" : "false");
    msgBtn.setAttribute("aria-label", `Messages${unread ? `, ${unread} unread` : ""}`);
    // mascot
    const mjob = live && !live.replay ? { id: live.jobId, state: live.state, stage: live.stage, label: live.label,
      calc: live.calc && live.calc.total && live.state === "running" ? live.calc : null, position: live.position,
      verdict: live.verdict, failedCalcs: Object.values(live.stageState || {}).filter((s) => s === "err").length } : null;
    const m = nextMascot(st.mascot, mjob, now);
    if (!st.mascot || m.pose !== st.mascot.pose || m.line !== st.mascot.line || m.seenTerminal !== st.mascot.seenTerminal) {
      queueMicrotask(() => store.set({ mascot: m }));
    }
    mascot.update(m.pose, m.line, tr.position);
  }

  function stat(label, value, title) {
    return el("span", { class: "stat", title: title || null }, el("span", { class: "k", text: label }), el("span", { class: "v", text: value }));
  }

  function renderValues(c, running) {
    if (!c || !c.values || !running) { fill(values); return; }
    const items = Object.entries(c.values).slice(0, 8).filter(([, v]) => v !== null && v !== undefined);
    // the first column is usually the sweep variable (angle, current, ...): show the others first
    const shown = [...items.slice(1), ...items.slice(0, 1)].slice(0, MAX_VALUES);
    fill(values, shown.map(([k, v]) => {
      const { label, unit } = valueLabel(k, c.units);
      return el("span", { class: "val", title: unit ? `${k} (unit from the backend's column metadata)` : `${k} (no unit stated by the backend)` },
        el("span", { class: "k", text: label }), el("span", { class: "v", text: `${valueText(v)}${unit ? " " + unit : ""}` }));
    }));
  }

  store.subscribe(["live", "followId", "jobs", "now", "messages", "drawerOpen", "selectedId"], render);
  render(store.get());
  // the clock: elapsed time and the mascot move between events
  setInterval(() => store.set({ now: Date.now() }), TICK_MS);
  return { render, focusMessages: () => $(".dock-msg", root).focus() };
}
