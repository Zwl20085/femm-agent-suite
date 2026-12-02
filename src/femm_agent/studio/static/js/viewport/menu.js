// The viewport's context menu (right click, the context-menu key or Shift+F10). A WAI-ARIA menu: arrow keys,
// Home / End move over the enabled items, Enter or Space runs one, Escape, Tab or a click outside closes it and
// focus returns to the viewport. A disabled item stays visible with the reason it does not apply.

import { el } from "../dom.js";
import { nextEnabled } from "./selection.js";

export function mountMenu(container, onPick) {
  const box = el("div", { class: "ctx-menu", role: "menu", hidden: true, "aria-label": "Viewport actions" });
  container.append(box);
  let items = [], btns = [], at = -1, back = null;

  function focusAt(i) {
    if (i < 0) return;
    at = i;
    btns[i].focus();
  }

  function close() {
    if (box.hidden) return;
    box.hidden = true;
    document.removeEventListener("pointerdown", outside, true);
    if (back && back.focus) back.focus();
  }

  function outside(e) {
    if (!box.contains(e.target)) close();
  }

  function run(i) {
    const it = items[i];
    if (!it || !it.enabled) return;
    close();
    onPick(it.id);
  }

  function open(list, sx, sy, returnTo) {
    items = list;
    back = returnTo;
    box.textContent = "";
    btns = list.map((it, i) => {
      const b = el("button", { type: "button", role: "menuitem", class: "ctx-item", tabindex: "-1", "aria-disabled": it.enabled ? null : "true",
        title: it.reason || null }, el("span", { class: "ctx-label", text: it.label }), it.reason ? el("span", { class: "ctx-why", text: it.reason }) : null);
      b.addEventListener("click", () => run(i));
      b.addEventListener("pointermove", () => { if (it.enabled) focusAt(i); });
      box.append(b);
      return b;
    });
    box.hidden = false;
    const W = container.clientWidth, H = container.clientHeight;
    const w = box.offsetWidth, h = box.offsetHeight;
    box.style.left = Math.max(2, Math.min(sx, W - w - 2)) + "px";
    box.style.top = Math.max(2, Math.min(sy, H - h - 2)) + "px";
    document.addEventListener("pointerdown", outside, true);
    focusAt(nextEnabled(items, -1, 1));
  }

  box.addEventListener("keydown", (e) => {
    const k = e.key;
    if (k === "ArrowDown") focusAt(nextEnabled(items, at, 1));
    else if (k === "ArrowUp") focusAt(nextEnabled(items, at < 0 ? 0 : at, -1));
    else if (k === "Home") focusAt(nextEnabled(items, -1, 1));
    else if (k === "End") focusAt(nextEnabled(items, items.length, -1));
    else if (k === "Enter" || k === " ") run(at);
    else if (k === "Escape" || k === "Tab") close();
    else return;
    e.preventDefault();
    e.stopPropagation();
  });
  box.addEventListener("contextmenu", (e) => e.preventDefault());

  return { open, close, isOpen: () => !box.hidden, el: box };
}
