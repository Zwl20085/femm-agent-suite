// FEMM Studio page: boots the store, the shell, the panels and the centre views. Module map and store keys:
// docs/dev/studio-architecture.md.

import { $, el, sstore } from "./dom.js";
import { api, setToken, parseHash, watchHash } from "./api.js";
import { createStore } from "./store.js";
import { TABS, tabById } from "./tabs.js";
import { createForm } from "./form.js";
import { createJobs, isRunKey } from "./jobs.js";
import { rethemeImages } from "./images.js";
import { mountTopbar } from "./shell/topbar.js";
import { mountRibbon } from "./shell/ribbon.js";
import { mountPanes } from "./shell/panes.js";
import { mountDock } from "./shell/dock.js";
import { mountDrawer } from "./shell/drawer.js";
import { mountLeft } from "./panels/index.js";
import { mountInspector } from "./panels/inspector.js";
import { mountLightbox } from "./views/lightbox.js";
import * as viewport from "./viewport/index.js";
import * as output from "./output/index.js";
import * as graphs from "./graphs/index.js";
import * as animation from "./views/animation.js";
import * as report from "./views/report.js";

function readHash() {
  const h = parseHash(location.hash, TABS.map((t) => t.id));
  if (location.hash) {
    try { history.replaceState(null, "", location.pathname); } catch (e) { /* ignore */ }
  }
  if (h.token) sstore("femmStudioToken", h.token);
  return { ...h, token: h.token || sstore("femmStudioToken") || "" };
}

async function start() {
  const hash = readHash();
  setToken(hash.token);
  watchHash(window, hash.token, () => location.reload());
  const lastTab = sstore("femmStudioTab");
  const tab = hash.tab || (tabById(lastTab) ? lastTab : "geometry");
  const store = createStore({ token: hash.token, activeTab: tab, colourMode: tabById(tab).mode || "class", drawerOpen: hash.messages });
  const form = createForm(store);
  const jobs = createJobs(store, form);
  const lightbox = mountLightbox();
  const ctx = { store, form, jobs, openLightbox: lightbox.open };

  mountTopbar(ctx);
  mountRibbon($("#ribbon"), ctx);
  mountLeft($("#left-panel"), ctx);
  mountInspector($("#inspector"), ctx);
  mountDrawer($("#drawer"), ctx);
  mountDock($("#dock-bar"), ctx);

  // centre: one persistent viewport for the setup tabs and Field; the other result tabs have their own views
  const views = {
    viewport: viewport.mount($("#c-viewport"), ctx),
    output: output.mount($("#c-output"), ctx),
    graphs: graphs.mount($("#c-graphs"), ctx),
    animation: animation.mount($("#c-animation"), ctx),
    report: report.mount($("#c-report"), ctx),
  };
  function showCentre(st) {
    const t = tabById(st.activeTab);
    for (const name of Object.keys(views)) $("#c-" + name).hidden = name !== t.centre;
    views.viewport.setMode(st.colourMode);
    if (t.centre === "graphs") views.graphs.refresh();
    sstore("femmStudioTab", st.activeTab);
  }
  store.subscribe(["activeTab", "colourMode"], showCentre);
  store.subscribe(["result"], (st) => { for (const v of Object.values(views)) v.setJob(st.result); });
  store.subscribe(["theme"], () => rethemeImages());
  showCentre(store.get());
  mountPanes(() => views.graphs.refresh());

  // Ctrl+Enter / Cmd+Enter runs when Run is possible (the button's own checks)
  document.addEventListener("keydown", (e) => {
    if (isRunKey(e)) {
      if (lightbox.isOpen()) return;
      e.preventDefault();
      if (!e.repeat) jobs.run();                      // a held key does not queue a job per repeat
    }
  });

  if (!hash.token) return;
  const s = await api("/api/status");
  if (!s.ok) { store.set({ status: null, token: s.status === 401 ? "" : hash.token }); return; }
  const b = await api("/api/backend");
  store.set({ status: s.result, backend: b.ok ? b.result : s.result.backend });
  await form.loadCatalogue();
  await jobs.restore();
}

start().catch((e) => {
  const box = document.getElementById("doctor");
  if (box) { box.hidden = false; box.append(el("h2", { text: "The page failed to start: " + e.message })); }
  throw e;
});
