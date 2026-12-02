// Click-to-zoom dialog for job images: fit, 100 %, 200 %, Esc closes.

import { el } from "../dom.js";
import { themeImage } from "../images.js";

export function mountLightbox() {
  const title = el("span", { class: "small" });
  const big = el("img", { alt: "" });
  const body = el("div", { class: "lb-body" }, big);
  const mk = (text, mode) => {
    const b = el("button", { type: "button", class: "btn small", "aria-pressed": "false", text });
    b.addEventListener("click", () => zoom(mode));
    return [mode, b];
  };
  const modes = [mk("fit", "fit"), mk("100 %", "1x"), mk("200 %", "2x")];
  const close = el("button", { type: "button", class: "btn small", text: "Close (Esc)" });
  const dlg = el("dialog", { class: "lightbox", "aria-label": "Image, larger" },
    el("div", { class: "lb-bar" }, title, el("span", { class: "lb-actions" }, ...modes.map(([, b]) => b), close)), body);
  document.body.append(dlg);
  close.addEventListener("click", () => dlg.close());
  dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });
  big.addEventListener("dblclick", () => zoom(body.classList.contains("fit") ? "1x" : "fit"));

  function zoom(mode) {
    body.classList.toggle("fit", mode === "fit");
    const nw = big.naturalWidth || 0;
    big.style.width = mode === "fit" || !nw ? "" : (mode === "2x" ? nw * 2 : nw) + "px";
    big.style.maxWidth = mode === "fit" ? "" : "none";
    for (const [m, b] of modes) b.setAttribute("aria-pressed", m === mode ? "true" : "false");
  }

  function open(img, text) {
    big.dataset.job = img.dataset.job || "";
    big.dataset.rel = img.dataset.rel || "";
    big.dataset.dark = img.dataset.dark || "";
    if (big.dataset.rel) themeImage(big); else big.src = img.src;
    big.alt = img.alt;
    big.classList.toggle("light-only", img.classList.contains("light-only"));
    title.textContent = text || img.alt;
    zoom("fit");
    if (typeof dlg.showModal === "function") dlg.showModal(); else dlg.setAttribute("open", "");
    close.focus();
  }
  return { open, isOpen: () => dlg.open };
}
