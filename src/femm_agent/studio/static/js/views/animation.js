// Animation view: the rotor rotation GIF of the selected job (a sequence of magnetostatic solutions, not
// a transient simulation).   mount(root, ctx) -> { setJob(result), destroy() }

import { el } from "../dom.js";
import { fmt } from "../format.js";
import { setImage } from "../images.js";

export function mount(root, ctx) {
  const img = el("img", { class: "light-only", alt: "Rotor rotation animation" });
  const zoom = el("button", { type: "button", class: "zoomable", title: "Open larger" }, img);
  const cap = el("figcaption", { class: "small muted" });
  const fig = el("figure", { class: "anim-fig", hidden: true }, zoom, cap);
  const empty = el("div", { class: "empty", text: "Select \"Rotation animation\" for a machine to get a GIF here. Each frame is a separate magnetostatic solve, not a transient simulation." });
  root.append(empty, fig);
  zoom.addEventListener("click", () => ctx.openLightbox(img, "Rotation animation"));
  return {
    setJob(res) {
      const anim = res && res.experiments && res.experiments.animation;
      const ok = !!(anim && anim.files && anim.files.gif);
      fig.hidden = !ok;
      empty.hidden = ok;
      if (!ok) return;
      setImage(img, res.job, anim.files.gif, res.dark || {});
      cap.textContent = `${anim.animation ? anim.animation.frames : ""} frames, fixed |B| scale 0-${anim.animation ? fmt(anim.animation.b_max_T) : "?"} T, ` +
        "fixed flux-line levels. A sequence of magnetostatic solutions, not a transient simulation.";
    },
    destroy() { root.textContent = ""; },
  };
}
