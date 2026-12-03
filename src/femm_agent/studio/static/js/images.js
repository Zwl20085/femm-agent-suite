// Job images: the dark twin (name.dark.png, listed in result.dark) in the dark theme when the job has one;
// an image without a twin is framed light in the dark theme (class light-only). Re-themed on theme change.

import { fileUrl } from "./api.js";

function theme() {
  return window.femmTheme ? window.femmTheme.theme() : (document.documentElement.dataset.theme || "light");
}

export function setImage(img, jobId, rel, dark) {
  img.dataset.job = jobId;
  img.dataset.rel = rel;
  img.dataset.dark = dark && dark[rel] ? dark[rel] : "";
  img.classList.toggle("light-only", !img.dataset.dark);
  themeImage(img);
}

export function themeImage(img) {
  if (!img.dataset.rel) return;
  const rel = theme() === "dark" && img.dataset.dark ? img.dataset.dark : img.dataset.rel;
  const url = fileUrl(img.dataset.job, rel);
  if (img.getAttribute("src") !== url) img.src = url;
}

export function rethemeImages() {
  document.querySelectorAll("img[data-rel]").forEach(themeImage);
}
