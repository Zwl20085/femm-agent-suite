// Side panes: drag or arrow-key the splitters to resize, double-click / Enter / the top-bar toggles to hide;
// widths and hidden state remembered per browser (localStorage "femmStudioPanes").

import { $, lstore } from "../dom.js";

const PANE_MIN = 220;
const CENTRE_MIN = 360;
const DEFAULT_W = { left: 330, right: 340 };
const TITLES = { left: "the inputs pane", right: "the inspector" };

export function mountPanes(onChange) {
  const P = { left: null, right: null, noLeft: false, noRight: false };
  try { Object.assign(P, JSON.parse(lstore("femmStudioPanes") || "{}")); } catch (e) { /* defaults */ }
  const L = $("#layout");

  const paneMax = () => Math.max(PANE_MIN, Math.min(640, Math.round(window.innerWidth * 0.45)));
  const paneWidth = (side) => Math.round($("#pane-" + side).getBoundingClientRect().width) || DEFAULT_W[side];
  const hidden = (side) => (side === "left" ? P.noLeft : P.noRight);
  const save = () => lstore("femmStudioPanes", JSON.stringify(P));

  function apply() {
    // keep the centre at least CENTRE_MIN wide: shrink remembered widths proportionally on a smaller window
    let lw = P.left, rw = P.right;
    const room = window.innerWidth - 52 - CENTRE_MIN;
    const want = (P.noLeft ? 0 : lw || DEFAULT_W.left) + (P.noRight ? 0 : rw || DEFAULT_W.right);
    if ((lw || rw) && want > room && room > 0) {
      const f = room / want;
      if (lw) lw = Math.max(PANE_MIN, Math.round(lw * f));
      if (rw) rw = Math.max(PANE_MIN, Math.round(rw * f));
    }
    if (lw) L.style.setProperty("--left-w", lw + "px"); else L.style.removeProperty("--left-w");
    if (rw) L.style.setProperty("--right-w", rw + "px"); else L.style.removeProperty("--right-w");
    L.classList.toggle("no-left", !!P.noLeft);
    L.classList.toggle("no-right", !!P.noRight);
    for (const side of ["left", "right"]) {
      const t = $("#toggle-" + side);
      t.setAttribute("aria-pressed", hidden(side) ? "false" : "true");
      t.title = (hidden(side) ? "Show " : "Hide ") + TITLES[side];
      const sp = $("#split-" + side);
      sp.setAttribute("aria-valuemin", String(PANE_MIN));
      sp.setAttribute("aria-valuemax", String(paneMax()));
      sp.setAttribute("aria-valuenow", String(hidden(side) ? 0 : paneWidth(side)));
      sp.setAttribute("aria-valuetext", hidden(side) ? "hidden" : paneWidth(side) + " pixels");
    }
    requestAnimationFrame(() => onChange && onChange());
  }

  function toggle(side) {
    if (side === "left") P.noLeft = !P.noLeft; else P.noRight = !P.noRight;
    save();
    apply();
  }

  function setWidth(side, w) {
    P[side] = Math.max(PANE_MIN, Math.min(paneMax(), Math.round(w)));
    if (side === "left") P.noLeft = false; else P.noRight = false;
    apply();
  }

  for (const side of ["left", "right"]) {
    const sp = $("#split-" + side);
    let drag = null;
    sp.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return;
      drag = { x: e.clientX, w: hidden(side) ? 0 : paneWidth(side) };
      sp.setPointerCapture(e.pointerId);
      sp.classList.add("dragging");
      document.body.classList.add("resizing");
      e.preventDefault();
    });
    sp.addEventListener("pointermove", (e) => {
      if (!drag) return;
      const dx = e.clientX - drag.x;
      setWidth(side, drag.w + (side === "left" ? dx : -dx));
    });
    const end = () => {
      if (!drag) return;
      drag = null;
      sp.classList.remove("dragging");
      document.body.classList.remove("resizing");
      save();
    };
    sp.addEventListener("pointerup", end);
    sp.addEventListener("pointercancel", end);
    sp.addEventListener("dblclick", () => toggle(side));
    sp.addEventListener("keydown", (e) => {
      const grow = side === "left" ? "ArrowRight" : "ArrowLeft";
      const shrink = side === "left" ? "ArrowLeft" : "ArrowRight";
      const step = e.shiftKey ? 64 : 16;
      if (e.key === grow) setWidth(side, paneWidth(side) + step);
      else if (e.key === shrink) setWidth(side, paneWidth(side) - step);
      else if (e.key === "Home") setWidth(side, PANE_MIN);
      else if (e.key === "End") setWidth(side, paneMax());
      else if (e.key === "Enter" || e.key === " ") toggle(side);
      else return;
      e.preventDefault();
      save();
    });
    $("#toggle-" + side).addEventListener("click", () => toggle(side));
  }
  let t = null;
  window.addEventListener("resize", () => { clearTimeout(t); t = setTimeout(apply, 80); });
  apply();
  return { apply, toggle };
}
