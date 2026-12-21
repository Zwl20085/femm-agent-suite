// The page's only way to the server: the per-launch token, JSON calls, the event stream, file URLs and
// bundles. Every /api/ call carries the token (header for fetch, ?token= for EventSource, images and
// downloads), as the server requires (docs/dev/studio-architecture.md, security model).

import { decodeBundle } from "./bundle.js";

let TOKEN = "";

export function setToken(t) {
  TOKEN = t || "";
}

/**
 * UI state the address fragment may carry (pure). `#token=...` is the launch token femm-studio prints;
 * `tab=<ribbon tab>` and `messages=open` only pre-select what is shown (used by links and headless
 * screenshots). Nothing here can run code, choose a server, or stand in for the token.
 */
export function parseHash(hash, tabIds) {
  const out = { token: null, tab: null, messages: false };
  const body = String(hash || "").replace(/^#/, "");
  for (const part of body.split("&")) {
    const i = part.indexOf("=");
    if (i < 0) continue;
    const k = part.slice(0, i), v = part.slice(i + 1);
    if (k === "token" && /^[A-Za-z0-9_-]{1,128}$/.test(v)) out.token = v;
    else if (k === "tab" && (tabIds || []).includes(v)) out.tab = v;
    else if (k === "messages" && v === "open") out.messages = true;
  }
  return out;
}

export async function api(path, body) {
  const opts = { headers: { "X-Studio-Token": TOKEN } };
  if (body !== undefined) {
    opts.method = "POST";
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  let r;
  try { r = await fetch(path, opts); } catch (e) {
    return { ok: false, status: 0, error: { message: "the FEMM Studio server is not reachable", hint: "Is femm-studio still running?" } };
  }
  let data;
  try { data = await r.json(); } catch (e) { data = { ok: false, error: { message: "HTTP " + r.status } }; }
  data.status = r.status;
  return data;
}

export function fileUrl(jobId, rel, download) {
  const p = rel.split("/").map(encodeURIComponent).join("/");
  return `/api/jobs/${jobId}/files/${p}?token=${encodeURIComponent(TOKEN)}${download ? "&download=1" : ""}`;
}

/** A tokenised address opened in a tab that already shows the page changes only the fragment, so nothing reloads:
 *  onToken(token) is called when that fragment carries another token than `current` (the server was restarted). */
export function watchHash(win, current, onToken) {
  win.addEventListener("hashchange", () => {
    const { token } = parseHash(win.location.hash, []);
    if (token && token !== current) onToken(token);
  });
}

/** Open a job's event stream. onEvent(ev) per event, onEnd() once when the job ended, onBroken(why, closed): closed is
 *  true when the browser gave the stream up (no more events will come). Returns close(). */
export function openEvents(jobId, onEvent, onEnd, onBroken) {
  const es = new EventSource(`/api/jobs/${jobId}/events?token=${encodeURIComponent(TOKEN)}`);
  let ended = false;
  es.onmessage = (m) => {
    let ev = null;
    try { ev = JSON.parse(m.data); } catch (e) { if (onBroken) onBroken("bad event: " + e); }
    if (ev) onEvent(ev);
  };
  es.addEventListener("end", () => { ended = true; es.close(); onEnd(); });
  es.onerror = () => { if (!ended && es.readyState === EventSource.CLOSED && onBroken) onBroken("event stream closed", true); };
  return () => { ended = true; es.close(); };
}

/** A job's bundle (field or table), decoded (bundle.js validates it and views the fetched buffer). */
export async function fetchBundle(jobId, kind, calc) {
  const path = kind === "field" ? `/api/jobs/${jobId}/field` : `/api/jobs/${jobId}/tables/${encodeURIComponent(calc)}`;
  const r = await fetch(path, { headers: { "X-Studio-Token": TOKEN } });
  if (!r.ok) throw new Error(`HTTP ${r.status} for ${path}`);
  return decodeBundle(await r.arrayBuffer());
}
