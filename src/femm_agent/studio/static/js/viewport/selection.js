// Selection, visibility, context-menu items, probes and measurements of the viewport (pure).

const EMPTY = Object.freeze({ faces: Object.freeze([]), hidden: Object.freeze([]) });
export const initialSel = () => EMPTY;

const uniq = (a) => [...new Set(a)];
const same = (a, b) => a.length === b.length && a.every((v, i) => v === b[i]);

/**
 * Selection and visibility reducer. State {faces: [face index] (the last one is the primary), hidden: [sorted]}.
 * Actions: pick {face, add} (a click; add = Ctrl / Cmd toggles), set {faces}, clear, hide {faces},
 * isolate {faces, total}, showAll. Returns the same object when nothing changes.
 */
export function reduceSel(st, a) {
  let faces = st.faces, hidden = st.hidden;
  switch (a.type) {
    case "pick":
      if (!(a.face >= 0)) faces = a.add ? faces : [];
      else if (a.add) faces = faces.includes(a.face) ? faces.filter((f) => f !== a.face) : [...faces, a.face];
      else faces = [a.face];
      break;
    case "set": faces = uniq(a.faces.filter((f) => f >= 0 && !hidden.includes(f))); break;
    case "clear": faces = []; break;
    case "hide":
      hidden = uniq([...hidden, ...a.faces]).sort((x, y) => x - y);
      faces = faces.filter((f) => !hidden.includes(f));
      break;
    case "isolate": {
      const keep = new Set(a.faces);
      hidden = Array.from({ length: a.total }, (_, i) => i).filter((i) => !keep.has(i));
      faces = faces.filter((f) => keep.has(f));
      break;
    }
    case "showAll": hidden = []; break;
    default: return st;
  }
  if (same(faces, st.faces) && same(hidden, st.hidden)) return st;
  return Object.freeze({ faces: Object.freeze(faces), hidden: Object.freeze(hidden) });
}

/**
 * Context-menu items for a right click. c: {face (-1: empty space), material, circuit, inMesh, hasField,
 * hiddenCount, clipboard}. Every item is {id, label, enabled, reason}: a disabled item says why.
 */
export function menuItems(c) {
  const noFace = c.face >= 0 ? "" : "no region under the pointer";
  const noField = c.hasField ? (c.inMesh ? "" : "outside the field's mesh") : "no field loaded: select a finished job";
  const clip = c.clipboard ? "" : "the clipboard is not available on this page";
  const item = (id, label, reason) => ({ id, label, enabled: !reason, reason: reason || "" });
  return [
    item("properties", "Properties", noFace),
    item("selectMaterial", c.material ? `Select all regions of ${c.material}` : "Select all regions of this material",
      noFace || (c.material ? "" : "the region has no material")),
    item("selectCircuit", c.circuit ? `Select circuit / phase ${c.circuit}` : "Select this circuit / phase",
      noFace || (c.circuit ? "" : "the region is in no circuit")),
    item("zoomRegion", "Zoom to region", noFace),
    item("isolate", "Isolate", noFace),
    item("hide", "Hide", noFace),
    item("showAll", "Show all", c.hiddenCount > 0 ? "" : "nothing is hidden"),
    item("pinProbe", "Pin a probe here", noField),
    item("measure", "Start a measurement here", ""),
    item("copyCoords", "Copy coordinates", clip),
    item("copyValue", "Copy value", noField || clip),
  ];
}

/** Index of the next enabled item from i in direction d (+1 / -1), wrapping; -1 if none is enabled. */
export function nextEnabled(items, i, d) {
  for (let k = 1; k <= items.length; k++) {
    const j = (((i + d * k) % items.length) + items.length) % items.length;
    if (items[j].enabled) return j;
  }
  return -1;
}

/** Distance and angles between two model points. angle: direction of p0 -> p1; sweep: angle about the origin. */
export function measure(p0, p1) {
  const dx = p1[0] - p0[0], dy = p1[1] - p0[1];
  let sweep = ((Math.atan2(p1[1], p1[0]) - Math.atan2(p0[1], p0[0])) * 180) / Math.PI;
  if (sweep > 180) sweep -= 360;
  if (sweep <= -180) sweep += 360;
  return { dx, dy, dist: Math.hypot(dx, dy), angle: (Math.atan2(dy, dx) * 180) / Math.PI, sweep };
}

/** Probes [{id, x, y}]: numbered 1, 2, ... (a removed number is not reused while higher ones exist). */
export function addProbe(list, x, y) {
  const id = list.reduce((m, p) => Math.max(m, p.id), 0) + 1;
  return [...list, { id, x, y }];
}
export const removeProbe = (list, id) => list.filter((p) => p.id !== id);

/**
 * The `selection` store value for a set of faces (contract in docs/dev/studio-architecture.md): the primary face's
 * properties, its circuit's drive from the ModelView, and `faces` / `count` for a multi-selection. `stats`
 * (region |B| from the mesh) is added by the caller when a field is shown.
 */
export function selectionValue(g, faces, modelView, units, areas) {
  if (!faces.length) return null;
  const i = faces[faces.length - 1], f = g.faces[i];
  const circuits = (modelView && modelView.excitations && modelView.excitations.circuits) || [];
  const c = f.circuit ? circuits.find((x) => x.name === f.circuit) : null;
  const areaOf = (k) => (areas ? areas[k] : Math.abs(g.faces[k].area || 0));
  return {
    kind: "face", index: i, faces: [...faces], count: faces.length, material: f.material, class: f.class,
    circuit: f.circuit, turns: f.turns, group: f.group, area: areaOf(i), areaAll: faces.reduce((s, k) => s + areaOf(k), 0), polarity: f.polarity,
    label: f.label, units, drive: c ? { kind: c.kind, current_A: c.current_A, phase: c.phase, turns: c.turns } : null,
  };
}
