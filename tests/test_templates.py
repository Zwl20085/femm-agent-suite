"""Template registry (femm_agent.templates): schema completeness, validation, builders through a
recording link, and the three MCP tools through the tool registry with the fake engine."""
import inspect
import json
import math
import re

import pytest

import test_server_tools as fake
from femm_agent import benchmarks, templates, templates_pm, winding
from femm_agent.server import build_server


class Rec:
    """Records every FEMM call (name, args) and answers empty."""

    def __init__(self):
        self.calls = []

    def call(self, name, *args, **kw):
        self.calls.append((name, args))
        return ""


NAMES = sorted(templates.TEMPLATES)


def test_registry_contents():
    assert {"ccore", "coilgun", "spm", "round_wire", "ipm", "spm_outer"} <= set(NAMES)
    fams = {t["name"]: t["family"] for t in templates.list_templates()}
    assert fams["ipm"] == fams["spm_outer"] == fams["spm"] == "pm-machine"
    assert fams["ccore"] == "actuator" and fams["round_wire"] == "conductor"
    assert set(benchmarks.BUILDERS) == {"ccore", "coilgun", "spm", "round_wire"}      # unchanged


@pytest.mark.parametrize("name", NAMES)
def test_schema_is_complete_and_defaults_validate(name):
    d = templates.describe(name)
    json.dumps(d)
    assert d["units"] in ("millimeters", "inches") and d["title"] and d["description"] and d["returns"]
    for q in d["parameters"]:
        assert q["type"] in templates.TYPES and q["group"] in templates.GROUPS
        assert isinstance(q["unit"], str) and q["unit"].strip(), q
        assert isinstance(q["description"], str) and len(q["description"]) > 10, q
        if q["type"] == "choice":
            assert q["choices"] and (q["default"] in q["choices"] or q.get("nullable"))
    full = templates.validate(name, {})
    assert list(full) == [q["name"] for q in d["parameters"]]
    assert all(full[q["name"]] == q["default"] for q in d["parameters"])


@pytest.mark.parametrize("name", NAMES)
def test_spec_defaults_match_the_builder_signature(name):
    t = templates.TEMPLATES[name]
    sig = inspect.signature(t.builder).parameters
    for q in t.params:
        assert q.name in sig, (name, q.name)
        if q.name == "poles":            # builders take poles=None and fall back to their own default
            rec = Rec()
            assert t.builder(rec, "x.fem")["poles"] == q.default
            continue
        assert sig[q.name].default == q.default, (name, q.name, sig[q.name].default, q.default)


def test_lengths_have_the_problem_unit():
    for name in NAMES:
        d = templates.describe(name)
        unit = {"millimeters": "mm", "inches": "in"}[d["units"]]
        for q in d["parameters"]:
            if q["type"] == "float" and (q["group"] in ("stator", "rotor", "magnets", "domain", "mesh")
                                         or q["name"] in ("gap", "depth")) and q["unit"] not in ("1", "deg"):
                assert q["unit"] == unit, (name, q["name"], q["unit"])


@pytest.mark.parametrize("name,params,fragment,hint_fragment", [
    ("ipm", {"magnt_w": 3}, "unknown parameter", "'magnt_w' -> 'magnet_w'?"),
    ("ipm", {"gap": -1}, "out of range", "mechanical air gap"),
    ("ipm", {"slots": 24.5}, "whole number", "default 24"),
    ("ipm", {"layout": "w"}, "not one of", "'flat', 'v'"),
    ("ipm", {"smartmesh": 1}, "true or false", "smart mesh"),
    ("ipm", {"magnet_w": 40}, "wider than the bridge circle", "Reduce magnet_w"),
    ("ipm", {"layout": "flat", "magnet_w": 70}, "do not fit", "Reduce magnet_w"),
    ("ipm", {"poles": 8, "magnet_w": 18, "slots": 24}, "neighbouring poles", "fewer poles"),
    ("ipm", {"slots": 25}, "no balanced 3-phase winding", "multiple of 3 t"),
    ("ipm", {"layers": 1, "coil_span": 5}, "double-layer windings only", "layers=2"),
    ("ipm", {"slot_w": 9.6}, "teeth vanish", "Reduce slot_w"),
    ("spm_outer", {"turns_per_slot": 21}, "must be even", "even turns_per_slot"),
    ("spm_outer", {"rotor_or": 43}, "no rotor back-iron", "Increase rotor_or"),
    ("spm_outer", {"stator_ir": 33}, "no stator yoke", "stator_ir"),
    ("spm", {"slots": 12, "poles": 8}, "not balanced", "whole slots per pole per phase"),
    ("spm", {"poles": 4, "pole_pairs": 2}, "exactly one", "poles"),
    ("spm", {"sector": 3}, "sector", "sector=None or 1"),
    ("spm", {"sector": 2, "rotor_method": "rotate"}, "cannot run on a sector", "rotor_method='age'"),
    ("ccore", {"core_width": 29}, "no room for the coil", "outer_w"),
    ("ccore", {"iron": "linear:abc"}, "positive number", "linear:2000"),
    ("coilgun", {"slug_radius": 0.3}, "overlaps the coil", "slug_radius < coil_ri"),
    ("round_wire", {"radius": 60}, "boundary_radius", "boundary_radius > radius"),
    ("nope", {}, "unknown template", "femm_template_list"),
])
def test_bad_params_are_refused_with_a_hint(name, params, fragment, hint_fragment):
    with pytest.raises(templates.TemplateInputError) as e:
        templates.validate(name, params)
    assert e.value.tool_input is True and isinstance(e.value, ValueError)
    assert fragment in str(e.value), str(e.value)
    assert e.value.hint and hint_fragment in e.value.hint, e.value.hint


def test_aliases_and_coercion():
    full = templates.validate("ipm", {"pole_pairs": 2, "slots": 36, "gap": 1})
    assert full["poles"] == 4 and "pole_pairs" not in full and isinstance(full["gap"], float)
    assert templates.validate("spm", {"poles": 4.0})["poles"] == 4
    assert templates.validate("spm_outer", {"coil_span": None})["coil_span"] is None
    with pytest.raises(templates.TemplateInputError):
        templates.validate("ipm", {"gap": None})                  # not nullable
    with pytest.raises(templates.TemplateInputError):
        templates.validate("ipm", ["gap", 1])


@pytest.mark.parametrize("name", ["ccore", "coilgun", "spm", "round_wire"])
def test_benchmark_templates_emit_the_benchmark_commands(name):
    a, b = Rec(), Rec()
    meta_t = templates.build(a, name, "m/x.fem")
    meta_b = benchmarks.BUILDERS[name](b, "m/x.fem")
    assert a.calls == b.calls
    assert meta_t["template"] == name and meta_t["parameters"] == templates.validate(name, {})
    assert {k: v for k, v in meta_t.items() if k not in ("template", "family", "parameters", "mesh_estimate")} == meta_b


def _labels(rec):
    """(x, y, setblockprop args) for every block label the builder placed."""
    out, last = [], None
    for name, args in rec.calls:
        if name == "mi_addblocklabel":
            last = args
        elif name == "mi_setblockprop" and last is not None:
            out.append((last[0], last[1], args))
            last = None
    return out


@pytest.mark.parametrize("params,magdirs", [
    ({"layout": "v"}, {330.0, 30.0, 240.0, 300.0, 150.0, 210.0, 60.0, 120.0}),
    ({"layout": "flat"}, {0.0, 270.0, 180.0, 90.0}),
])
def test_ipm_build_through_a_recorder(params, magdirs):
    rec = Rec()
    meta = templates.build(rec, "ipm", "m/ipm.fem", **params)
    json.dumps(meta)
    assert meta["d_axis_angle_deg"] == 0.0 and meta["theta0_deg"] == 0.0 and meta["air_gap_boundary"] == "AGE"
    assert meta["rotor_method"] == "age" and meta["rotate_groups"] == [1] and meta["sector"] is None
    assert meta["winding"]["kw1"] == pytest.approx(0.9659, abs=1e-4)
    labs = _labels(rec)
    mags = [a for _, _, a in labs if a[0] == "N42"]
    assert {round(a[4] % 360, 6) for a in mags} == magdirs
    coils = [a for _, _, a in labs if a[0] == "Copper"]
    assert len(coils) == 24 and all(abs(a[6]) == 20 for a in coils)
    for ph in "ABC":
        assert sum(a[6] for a in coils if a[3] == ph) == 0 and sum(1 for a in coils if a[3] == ph) == 8
    assert ("mi_addboundprop", ("AGE", 0, 0, 0, 0, 0, 0, 0, 0, 6, 0, 0)) in rec.calls
    assert sum(1 for _, _, a in labs if a[0] == "<No Mesh>") == 1
    assert rec.calls[-1] == ("mi_saveas", ("m/ipm.fem",))


def test_spm_outer_build_through_a_recorder():
    rec = Rec()
    meta = templates.build(rec, "spm_outer", "m/o.fem")
    json.dumps(meta)
    # default: air-gap element with the rotor on its OUTER side
    assert meta["rotor_method"] == "age" and meta["air_gap_boundary"] == "AGE" and meta["air_gap_rotor_side"] == "outer"
    assert meta["rotate_groups"] == [1] and meta["torque_groups"] == [1]
    r = meta["radii_mm"]
    assert r["bore"] < r["age_inner"] < r["age_outer"] < r["magnet_inner"] and "sliding" not in r
    assert meta["poles"] == 10 and meta["layers"] == 2 and meta["winding"]["kw1"] == pytest.approx(0.9330, abs=1e-4)
    labs = _labels(rec)
    coils = [a for _, _, a in labs if a[0] == "Copper"]
    assert len(coils) == 24 and all(abs(a[6]) == 20 for a in coils)     # 40 turns per slot, 20 per layer
    mags = sorted(a[4] for _, _, a in labs if a[0] == "N42")
    assert len(mags) == 10 and mags[0] == 0.0
    assert sum(1 for _, _, a in labs if a[0] == "<No Mesh>") == 1
    assert not [a for _, _, a in labs if a[0] == "Air" and a[5] == 10]                # no sliding ring
    gap_air = [(x, y) for x, y, a in labs if a[0] == "Air" and a[5] == 1]               # rotor-side gap air
    assert len(gap_air) == 1 and r["age_outer"] < math.hypot(*gap_air[0]) < r["magnet_inner"]
    props = [c for c in rec.calls if c[0] == "mi_addboundprop" and c[1][0] == "AGE"]
    assert len(props) == 1 and props[0][1][9] == 6
    w = winding.design(12, poles=10, layers=2)
    assert meta["slot_phases"] == w["layout"] and meta["slot_angles_deg"] == w["slot_angles_deg"]
    # rotate-and-remesh variant: sliding ring group 10, no air-gap element
    rec = Rec()
    meta = templates.build(rec, "spm_outer", "m/o.fem", rotor_method="rotate")
    assert meta["rotor_method"] == "rotate" and meta["rotate_groups"] == [1, 10] and meta["air_gap_boundary"] is None
    assert meta["air_gap_rotor_side"] is None and "sliding" in meta["radii_mm"]
    ring = [a for _, _, a in _labels(rec) if a[0] == "Air" and a[5] == 10]
    assert len(ring) == 1
    # ipm: rotor on the inner side
    assert templates.build(Rec(), "ipm", "m/i.fem")["air_gap_rotor_side"] == "inner"


def test_ipm_pole_geometry_is_inside_the_rotor():
    for layout in ("v", "flat"):
        g = templates_pm.ipm_pole_geometry(layout=layout, rotor_or=35, bridge=1, magnet_w=18, magnet_t=3.5,
                                           pocket_len=2, rib=1.5, v_angle=120, poles=4)
        assert not g["problems"]
        pts = [p for grp in g["magnets"] + g["pockets"] for p in grp["pts"]]
        assert max((x * x + y * y) ** 0.5 for x, y in pts) <= g["bridge_radius"] + 1e-9
        assert g["q_axis_web"] >= 1.0 and g["min_radius"] >= templates_pm.MIN_CORE


def test_magnet_br_from_the_material_data():
    br, mu, src = templates_pm.magnet_br("N42")
    assert br == pytest.approx(1.2566370614e-6 * 1.05 * 994529, rel=1e-6) and mu == 1.05 and "linear" in src
    br, mu, src = templates_pm.magnet_br("Cast Alnico 5 (LNG40)")
    assert br == pytest.approx(1.2252) and "B-H" in src
    assert templates_pm.magnet_br("no such magnet")[0] == 1.2


# ----------------------------------------------------------------------------- MCP tools (fake engine)

@pytest.fixture()
def tools(tmp_path, monkeypatch):
    monkeypatch.setattr(fake, "fake_reply", lambda line: "")      # every material loads, every command answers
    eng = fake.FakeEngine()
    _mcp, ctx = build_server(fake.FakeSessions(eng, tmp_path))
    yield ctx, eng
    ctx.sessions.close_all()


def _tool(ctx, _name, **kw):
    r = ctx.extras["tools"][_name](**kw)
    json.dumps(r)
    assert set(r) >= {"ok", "seconds"}
    return r


def test_template_tools_registered_in_experiments_group(tools):
    ctx, _ = tools
    assert {"femm_template_list", "femm_template_describe", "femm_template_build"} <= set(ctx.extras["groups"]["experiments"])


def test_template_list_and_describe_tools(tools):
    ctx, eng = tools
    r = _tool(ctx, "femm_template_list")
    assert r["ok"] and {t["name"] for t in r["result"]} == set(NAMES)
    r = _tool(ctx, "femm_template_describe", name="ipm")
    assert r["ok"] and r["result"]["aliases"] == {"pole_pairs": "poles"}
    assert any(q["name"] == "layout" and q["choices"] == ["flat", "v"] for q in r["result"]["parameters"])
    r = _tool(ctx, "femm_template_describe", name="ipn")
    assert not r["ok"] and "'ipm'" in r["error"]["hint"]
    assert eng.received == [] and not ctx.sessions.sessions        # offline: no engine started


def test_template_build_refuses_bad_params_before_femm(tools):
    ctx, eng = tools
    r = _tool(ctx, "femm_template_build", name="ipm", params={"magnet_w": 40}, session="t1")
    assert not r["ok"] and r["session"] == "t1" and "Reduce magnet_w" in r["error"]["hint"]
    assert "trace" not in r["error"]
    assert eng.received == [] and "t1" not in ctx.sessions.sessions


def test_template_build_sets_session_state(tools):
    ctx, eng = tools
    r = _tool(ctx, "femm_template_build", name="spm_outer", params={"pole_pairs": 7}, session="t2")
    assert r["ok"], r.get("error")
    meta = r["result"]
    assert meta["template"] == "spm_outer" and meta["poles"] == 14 and meta["parameters"]["poles"] == 14
    s = ctx.sessions.sessions["t2"]
    assert s.physics == "magnetics" and s.solved is False and s.checked is False
    assert s.document == meta["path"] and s.document.endswith("/spm_outer.fem")
    assert any(re.match(r'^mi_saveas\(".*spm_outer\.fem"\)$', x) for x in eng.received)
    r = _tool(ctx, "femm_template_build", name="ipm", path="sub/m.fem", session="t2")
    assert r["ok"] and ctx.sessions.sessions["t2"].document.endswith("sub/m.fem")
