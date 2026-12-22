// DOM helpers. No HTML strings anywhere: elements are built node by node (docs/dev/studio-architecture.md, Rules), styles go
// through classes or the CSSOM (the CSP has no 'unsafe-inline').

export const SVGNS = "http://www.w3.org/2000/svg";

export const $ = (sel, root) => (root || document).querySelector(sel);
export const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

/** el("div", {class: "x", text: "hi", onclick: fn, hidden: true}, child, ...) */
export function el(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  setAttrs(e, attrs);
  for (const k of kids) if (k !== null && k !== undefined && k !== false) e.append(k);
  return e;
}

export function sv(tag, attrs, text) {
  const e = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs || {})) if (v !== null && v !== undefined) e.setAttribute(k, v);
  if (text !== undefined && text !== null) e.textContent = text;
  return e;
}

function setAttrs(e, attrs) {
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "text") e.textContent = v;
    else if (k === "class") e.className = v;
    else if (k.startsWith("on") && typeof v === "function") e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? "" : v);
  }
}

/** A redraw that runs only when `key` (JSON) differs from its last run: a list or select rebuilt on every progress
 *  event or queue poll loses the focus, an open dropdown and the click in progress on it. */
export function onChange(draw) {
  let last = null;
  return (key, ...args) => {
    const k = JSON.stringify(key);
    if (k === last) return false;
    last = k;
    draw(...args);
    return true;
  };
}

/** Refill `node`, keeping the focus on the control with the same data-focus key. */
export function refill(node, ...kids) {
  const a = typeof document.activeElement === "undefined" ? null : document.activeElement;
  const key = a && a.dataset && node.contains(a) ? a.dataset.focus : null;
  fill(node, ...kids);
  if (key) { const b = Array.from(node.querySelectorAll("[data-focus]")).find((x) => x.dataset.focus === key); if (b) b.focus(); }
  return node;
}

export function clear(node) {
  node.textContent = "";
  return node;
}

/** Replace the children of node. */
export function fill(node, ...kids) {
  clear(node);
  for (const k of kids.flat()) if (k !== null && k !== undefined && k !== false) node.append(k);
  return node;
}

const VERDICT_TITLES = {
  PASS: "every applicable check passed", CHECK: "inconclusive: some checks not applicable or not run",
  FAIL: "a check failed: do not use this number before finding why", NA: "not applicable",
  INFO: "no tolerance stated: informational, not graded",
};

export function badge(word, title) {
  const w = ["PASS", "FAIL", "CHECK", "INFO"].includes(word) ? word : "NA";
  return el("span", { class: "badge " + (w === "INFO" ? "NA" : w), title: title || VERDICT_TITLES[w], text: w === "NA" ? "N/A" : w });
}

/** A message box: {message, hint} or nothing (hidden). */
export function showMsg(node, err) {
  clear(node);
  if (!err) { node.hidden = true; return; }
  node.append(el("span", { text: err.message || String(err) }));
  if (err.hint) node.append(el("span", { class: "hint", text: err.hint }));
  node.hidden = false;
}

export function sstore(key, val) {
  try {
    if (val === undefined) return sessionStorage.getItem(key);
    sessionStorage.setItem(key, val);
  } catch (e) { /* storage blocked */ }
  return null;
}

export function lstore(key, val) {
  try {
    if (val === undefined) return localStorage.getItem(key);
    localStorage.setItem(key, val);
  } catch (e) { /* storage blocked */ }
  return null;
}

export async function copyText(text, btn) {
  let ok = false;
  try { await navigator.clipboard.writeText(text); ok = true; } catch (e) {
    const ta = el("textarea", {});
    ta.value = text;
    document.body.append(ta);
    ta.select();
    try { ok = document.execCommand("copy"); } catch (e2) { ok = false; }
    ta.remove();
  }
  if (btn) {
    const old = btn.textContent;
    btn.textContent = ok ? "Copied" : "Copy failed";
    setTimeout(() => { btn.textContent = old; }, 1400);
  }
  return ok;
}

/** A simple numbers table: head = [label or {text, num}], rows = [[cell, ...]] (cells: text or nodes). */
export function numbersTable(caption, head, rows, cls) {
  const t = el("table", { class: "numbers" + (cls ? " " + cls : "") }, caption ? el("caption", { class: "sr", text: caption }) : null);
  t.append(el("thead", {}, el("tr", {}, ...head.map((h) => el("th", { scope: "col", class: h.num ? "num" : null, text: h.text || h })))));
  const tb = el("tbody");
  for (const r of rows) tb.append(r instanceof Element ? r : el("tr", {}, ...r.map((c) => (c instanceof Element ? c : el("td", { text: c })))));
  t.append(tb);
  return t;
}
