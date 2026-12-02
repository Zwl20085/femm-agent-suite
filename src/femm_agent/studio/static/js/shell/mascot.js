// Pip, the dock mascot: an original pixel-art hamster drawn here as SVG rects (no image files). Its pose
// comes from mascot-state.js; the animation is CSS only (shell.css, "mascot" section), with static poses
// under prefers-reduced-motion. The art is aria-hidden; the status line next to it is the accessible text.

import { sv, el } from "../dom.js";

// 16 x 12 pixels, facing right. o outline, f fur, l belly, p pink, e eye, w eye shine, n nose.
const BODY = [
  ".....oo..oo.....",
  "....opo..opo....",
  "...offfoofffo...",
  "..offffffffffo..",
  ".offffffffewffo.",
  ".offffffffeeffo.",
  "offfffffffffppno",
  "offffffffllllllo",
  ".offfffllllllllo",
  ".offffflllllllo.",
  "..oooooooooooo..",
];
const EYES_SHUT = [[10, 4, "o"], [11, 4, "o"], [10, 5, "f"], [11, 5, "f"]];   // a closed eye: one dark line
const EYES_X = [[10, 3, "e"], [12, 3, "e"], [11, 4, "e"], [10, 5, "e"], [12, 5, "e"], [11, 3, "f"], [10, 4, "f"],
  [12, 4, "f"], [11, 5, "f"]];
const LEGS_A = [[3, 11, "k"], [4, 11, "k"], [10, 11, "k"], [11, 11, "k"]];
const LEGS_B = [[2, 11, "k"], [3, 11, "k"], [11, 11, "k"], [12, 11, "k"]];
const TAIL = [[0, 7, "p"]];
const COLOURS = { o: "pip-o", f: "pip-f", l: "pip-l", p: "pip-p", e: "pip-e", w: "pip-w", n: "pip-n", k: "pip-k" };

function pixels(g, list) {
  for (const [x, y, c] of list) g.append(sv("rect", { x, y, width: 1, height: 1, class: COLOURS[c] }));
  return g;
}

function bodyPixels() {
  const out = [];
  BODY.forEach((row, y) => [...row].forEach((c, x) => { if (c !== ".") out.push([x, y, c]); }));
  return out;
}

function sparkle(x, y, cls) {
  return pixels(sv("g", { class: "pip-spark " + cls }), [[x, y - 1, "w"], [x - 1, y, "w"], [x, y, "w"], [x + 1, y, "w"], [x, y + 1, "w"]]);
}

/** The mascot's SVG (viewBox in pixels; CSS sets its size). */
export function mascotSvg() {
  const s = sv("svg", { class: "pip-art", viewBox: "-3 -6 22 18", "aria-hidden": "true", focusable: "false",
    "shape-rendering": "crispEdges" });
  const figure = sv("g", { class: "pip-figure" });
  const body = sv("g", { class: "pip-body" });
  pixels(body, bodyPixels());
  pixels(body, TAIL);
  body.append(pixels(sv("g", { class: "pip-eyes-shut" }), EYES_SHUT), pixels(sv("g", { class: "pip-eyes-x" }), EYES_X));
  figure.append(body, pixels(sv("g", { class: "pip-legs pip-legs-a" }), LEGS_A), pixels(sv("g", { class: "pip-legs pip-legs-b" }), LEGS_B));
  s.append(figure);
  s.append(sv("text", { class: "pip-z", x: 13, y: -1 }, "z"));
  s.append(sparkle(-1, -2, "s1"), sparkle(17, -3, "s2"), sparkle(8, -5, "s3"));
  const stars = sv("g", { class: "pip-stars" });
  stars.append(sv("text", { x: 3, y: -1 }, "*"), sv("text", { x: 9, y: -3 }, "*"), sv("text", { x: 14, y: -1 }, "*"));
  s.append(stars);
  s.append(pixels(sv("g", { class: "pip-tear" }), [[13, 6, "w"], [13, 7, "w"]]));
  return s;
}

/** Mount Pip in `root`: returns update(pose, line, position 0..1). */
export function mountMascot(root) {
  const rider = el("div", { class: "pip pose-idle" }, mascotSvg());
  const line = el("span", { class: "pip-line", role: "status", "aria-live": "polite" });
  root.append(rider);
  let last = { pose: "idle", line: "", pos: -1 };
  function update(pose, text, position) {
    if (pose !== last.pose) {
      rider.className = "pip pose-" + pose;
      last.pose = pose;
    }
    if (text !== last.line) { line.textContent = text; last.line = text; }
    const pos = Math.round((position || 0) * 1000) / 1000;
    if (pos !== last.pos) { rider.style.setProperty("--pos", String(pos)); last.pos = pos; }
  }
  return { update, line };
}
