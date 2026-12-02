// Parameter -> setup tab mapping. tests/test_studio_frontend.py checks that every group the backends use is in
// GROUP_TAB; here: the table's targets, the fallback, and that no parameter is lost or doubled.
import { test } from "node:test";
import assert from "node:assert/strict";
import { GROUP_TAB, SETUP_TABS, FALLBACK_TAB, tabOfParam, paramsByTab, unmappedGroups } from
  "../../src/femm_agent/studio/static/js/groups.js";

test("every group in the table maps to a setup tab", () => {
  for (const [g, t] of Object.entries(GROUP_TAB)) assert.ok(SETUP_TABS.includes(t), g);
  assert.ok(SETUP_TABS.includes(FALLBACK_TAB));
});

test("the decided mapping", () => {
  const tab = (group, unit = "mm") => tabOfParam({ name: "x", group, unit });
  assert.deepEqual(["geometry", "stator", "rotor", "magnets", "domain"].map((g) => tab(g)), Array(5).fill("geometry"));
  assert.equal(tab("materials", "-"), "materials");
  assert.equal(tab("winding", "1"), "winding");
  assert.equal(tab("excitation", "A"), "operation");
  assert.equal(tab("mesh"), "calculation");
  assert.equal(tab("solver", "1"), "calculation");
  assert.equal(tab("geometry", "Hz"), "operation");         // an operating quantity by its unit
  assert.equal(tab("rotor", "rpm"), "operation");
});

test("an unknown group falls back to Geometry and is reported", () => {
  assert.equal(tabOfParam({ name: "q", group: "thermal", unit: "K" }), "geometry");
  assert.equal(tabOfParam({ name: "q", group: "constructor", unit: "K" }), "geometry");   // not an Object.prototype key
  const schema = { groups: ["stator", "thermal"], parameters: [{ name: "a", group: "stator" }, { name: "b", group: "thermal" }] };
  assert.deepEqual(unmappedGroups(schema), ["thermal"]);
});

test("paramsByTab places every parameter exactly once, groups in schema order", () => {
  const schema = { groups: ["stator", "winding", "excitation", "mesh", "materials"], parameters: [
    { name: "slots", group: "stator", unit: "1" }, { name: "turns", group: "winding", unit: "1" },
    { name: "current", group: "excitation", unit: "A" }, { name: "f", group: "excitation", unit: "Hz" },
    { name: "mesh_gap", group: "mesh", unit: "mm" }, { name: "steel", group: "materials", unit: "-" },
    { name: "late", group: "zzz", unit: "mm" }] };
  const by = paramsByTab(schema);
  const all = Object.values(by).flatMap((gs) => gs.flatMap((g) => g.params.map((p) => p.name)));
  assert.deepEqual(all.sort(), schema.parameters.map((p) => p.name).sort());
  assert.deepEqual(by.geometry.map((g) => g.group), ["stator", "zzz"]);
  assert.deepEqual(by.operation, [{ group: "excitation", params: schema.parameters.slice(2, 4) }]);
  assert.deepEqual(by.calculation[0].params.map((p) => p.name), ["mesh_gap"]);
  assert.deepEqual(by.materials[0].params.map((p) => p.name), ["steel"]);
});
