// Which setup tab shows a template parameter (pure).
//
// ONE explicit table from the schema `group` of a parameter to a ribbon setup tab. The group values below
// are every value the two backends use (listed on 2026-12-02 from femm_agent.templates.describe(name) for
// all ten FEMM 5 templates and from the mock's PARAMETERS): tests/test_studio_frontend.py fails when a backend
// gains a group that is not in this table, so a new group cannot silently fall back. A group that is not
// listed still shows, on the Geometry tab (FALLBACK_TAB), and `unmappedGroups` names it for the page.

export const SETUP_TABS = ["geometry", "materials", "winding", "operation", "calculation"];
export const FALLBACK_TAB = "geometry";

export const GROUP_TAB = Object.freeze({
  geometry: "geometry",       // overall dimensions, stack length, air gap
  stator: "geometry",
  rotor: "geometry",
  magnets: "geometry",        // magnet shape and placement (the magnet material is in `materials`)
  domain: "geometry",         // outer air region and boundary radius
  materials: "materials",     // material names and conductivities
  winding: "winding",         // turns, layers, coil span, coil build
  excitation: "operation",    // currents, frequency, slip: the operating point
  mesh: "calculation",        // mesh sizes
  solver: "calculation",      // solver precision
});

// Units that name an operating quantity whatever group the template put the parameter in.
export const UNIT_TAB = Object.freeze({ Hz: "operation", rpm: "operation" });

/** The setup tab of one parameter schema entry {name, group, unit}. */
export function tabOfParam(p) {
  if (p && Object.prototype.hasOwnProperty.call(UNIT_TAB, p.unit)) return UNIT_TAB[p.unit];
  const g = p && p.group;
  return Object.prototype.hasOwnProperty.call(GROUP_TAB, g) ? GROUP_TAB[g] : FALLBACK_TAB;
}

/** {tab: [{group, params: [...]}, ...]} in schema group order; every parameter lands in exactly one tab. */
export function paramsByTab(schema) {
  const out = Object.fromEntries(SETUP_TABS.map((t) => [t, []]));
  const params = (schema && schema.parameters) || [];
  const order = [...((schema && schema.groups) || [])];
  for (const p of params) if (!order.includes(p.group)) order.push(p.group);
  for (const g of order) {
    const inGroup = params.filter((p) => p.group === g);
    for (const tab of SETUP_TABS) {
      const here = inGroup.filter((p) => tabOfParam(p) === tab);
      if (here.length) out[tab].push({ group: g, params: here });
    }
  }
  return out;
}

/** Groups of a schema that are not in GROUP_TAB (they show on the fallback tab). */
export function unmappedGroups(schema) {
  const gs = new Set(((schema && schema.parameters) || []).map((p) => p.group));
  return [...gs].filter((g) => !Object.prototype.hasOwnProperty.call(GROUP_TAB, g));
}

export const GROUP_TITLES = Object.freeze({
  geometry: "Geometry", stator: "Stator", rotor: "Rotor", magnets: "Magnets", winding: "Winding",
  excitation: "Excitation", materials: "Materials", domain: "Domain", mesh: "Mesh", solver: "Solver",
});

export function groupTitle(g) {
  return GROUP_TITLES[g] || String(g);
}
