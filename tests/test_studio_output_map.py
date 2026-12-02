"""Output Data mapping: nothing from a calculation summary is dropped silently.

tests/fixtures/femm5_calc_summaries.json holds, per femm_agent template, the summaries a real FEMM 5 job
returned for every offered calculation (recorded with tests/tools/record_femm5_summaries.py). Every leaf of
every summary must become a row with a unit from the whitelist, or be consumed by an explicit Skip rule;
keys without a rule land in "other" and are listed here (EXPECTED_OTHER), so a new femm_agent key shows up
as a test failure instead of disappearing.
"""
import json
import math
from pathlib import Path

import pytest

from femm_agent.studio.backends.base import build_output_data
from femm_agent.studio.backends.output_rules import UNITS, Row, Skip, empty_group_hints, flatten, map_summary
from femm_agent.studio.protocol import schema
from femm_agent.studio.protocol.schema import OutputData, SchemaError

pytestmark = pytest.mark.unit

FIXTURE = Path(__file__).parent / "fixtures" / "femm5_calc_summaries.json"
calc_map = pytest.importorskip("femm_agent.studio.backends.femm5.calc_map")

# summary keys with no Output Data rule, per (template, calculation): they land in "other" without a unit.
# Empty: every recorded key has a rule. A new key fails test_every_recorded_summary_key_is_accounted_for.
EXPECTED_OTHER: dict[tuple[str, str], list[str]] = {}


def _recorded():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))["templates"]


def _cases():
    out = []
    for t, x in _recorded().items():
        for c, y in x["calculations"].items():
            out.append((t, c, y))
    return out


def test_the_fixture_covers_every_femm5_template_and_offer():
    templates = pytest.importorskip("femm_agent.templates")
    rec = _recorded()
    names = [t["name"] for t in templates.list_templates()]
    assert sorted(rec) == sorted(names), "re-record: python tests/tools/record_femm5_summaries.py <dir> --only <new>"
    for t in names:
        assert rec[t]["state"] == "done" and not rec[t]["errors"], (t, rec[t]["errors"])
        assert sorted(rec[t]["calculations"]) == sorted(rec[t]["offers"]), t
    calcs = {c for x in rec.values() for c in x["offers"]}
    assert calcs == set(calc_map.RULES), f"calc_map.RULES differs from the offered calculations: {calcs ^ set(calc_map.RULES)}"


@pytest.mark.parametrize("template,calc,rec", _cases(), ids=[f"{t}-{c}" for t, c, _ in _cases()])
def test_every_recorded_summary_key_is_accounted_for(template, calc, rec):
    rules = calc_map.rules_for(calc)
    for part, prefix in ((rec["summary"], ""), (rec["full_machine"], "full.")):
        if not part:
            continue
        m = map_summary(calc, part, rules, "PASS", prefix=prefix)
        rows = {r["key"] for _, r in m.items}
        for key, v in flatten(part):
            if v is None:
                assert key in m.absent
                continue
            assert f"{calc}.{prefix}{key}" in rows or key in m.skipped, f"{template}/{calc}: {key} dropped"
        assert m.other == EXPECTED_OTHER.get((template, calc), []), (
            f"{template}/{calc}: keys without a rule (they land in 'other'): {m.other}")
        od = build_output_data("j", "femm5", False, m.items)          # units from the whitelist, schema 1.1 rows
        for g in od.groups:
            for r in g.rows:
                assert r.unit in UNITS and r.source == f"calculation:{calc}"
                if isinstance(r.value, float):
                    assert math.isfinite(r.value)


def test_an_unknown_key_lands_in_other_without_a_unit_and_a_skip_is_reported():
    rules = [(r"a_Nm", Row("torque", "a", "N*m")), (r"p", Skip("a path"))]
    m = map_summary("x", {"a_Nm": 2.0, "b_V": 3.0, "p": "C:/x", "n": None, "h": [{"order": 1, "amp": 4.0}]}, rules, "PASS")
    rows = {r["key"]: (g, r) for g, r in m.items}
    assert m.other == ["b_V", "h[0].order", "h[0].amp"] and m.skipped == {"p": "a path"} and m.absent == ["n"]
    g, r = rows["x.b_V"]
    assert g == "other" and r["unit"] == "" and "unit not stated" in r["note"]     # no unit guessed from "_V"
    assert rows["x.a_Nm"][0] == "torque" and rows["x.a_Nm"][1]["verdict"] == "PASS"


def test_factor_and_sibling_labels():
    rules = [(r"L_H", Row("inductance", "L", "mH", 1e3)),
             (r"harm\[(\d+)\]\.amp", Row("torque", "harmonic {sib:order}")), (r"harm\[(\d+)\]\.order", Skip("label"))]
    m = map_summary("c", {"L_H": 0.0025, "harm": [{"order": 6, "amp": 0.1}]}, rules, None)
    rows = {r["key"]: r for _, r in m.items}
    assert rows["c.L_H"]["value"] == pytest.approx(2.5) and "x 1000" in rows["c.L_H"]["note"]
    assert rows["c.harm[0].amp"]["label"] == "harmonic 6"


def test_units_outside_the_whitelist_are_refused():
    with pytest.raises(ValueError, match="not in output_rules.UNITS"):
        build_output_data("j", "x", False, [("torque", {"key": "t", "label": "t", "value": 1.0, "unit": "Nm",
                                                        "source": "solve"})])


def test_schema_1_1_rows_need_a_known_source_and_derived_rows_a_formula():
    row = {"key": "k", "label": "l", "value": 1.0, "unit": "W", "source": "derived", "formula": "P = V I"}
    good = {"schema_version": "1.1", "job": "j", "backend": "x", "synthetic": False,
            "groups": [{"id": "losses", "title": "Losses and efficiency", "rows": [row]}],
            "empty_groups": [{"id": "torque", "title": "Torque", "calculations": [{"id": "cogging", "title": "Cogging"}]}]}
    od = OutputData.from_dict(good)
    assert od.groups[0].rows[0].formula == "P = V I" and od.empty_groups[0].calculations[0]["id"] == "cogging"
    assert OutputData.from_dict(od.to_dict()) == od
    with pytest.raises(SchemaError, match="states its formula"):
        OutputData.from_dict({**good, "groups": [{**good["groups"][0], "rows": [{**row, "formula": None}]}]})
    with pytest.raises(SchemaError, match="is not solve"):
        OutputData.from_dict({**good, "groups": [{**good["groups"][0], "rows": [{**row, "source": "health check"}]}]})
    with pytest.raises(SchemaError, match="have rows"):
        OutputData.from_dict({**good, "empty_groups": [{"id": "losses", "title": "L"}]})
    # a 1.0 document (free-form sources) still reads: the minor version is compatible
    old = {**good, "schema_version": "1.0", "groups": [{**good["groups"][0], "rows": [{**row, "source": "health check",
                                                                                         "formula": None}]}]}
    assert OutputData.from_dict(old).groups[0].rows[0].source == "health check"


def test_progress_event_units_must_be_strings():
    ev = schema.ProgressEvent.from_dict({"type": "progress", "seq": 1, "t": 0.1, "offer": "c", "values": {"a_V": 1.0},
                                         "units": {"a_V": "V"}})
    assert ev.extra["units"] == {"a_V": "V"}
    with pytest.raises(SchemaError):
        schema.ProgressEvent.from_dict({"type": "progress", "seq": 1, "t": 0.1, "offer": "c", "units": {"a": 1}})


def test_empty_group_hints_name_offered_calculations_not_run():
    offered = [{"id": "cogging", "title": "Cogging"}, {"id": "back_emf", "title": "Back-EMF"}]
    groups = {"cogging": {"torque"}, "back_emf": {"flux_voltage", "operating_point"}}
    h = empty_group_hints({"flux_voltage", "operating_point"}, offered, groups, {"back_emf"}, schema.OUTPUT_GROUPS)
    by = {e["id"]: [c["id"] for c in e["calculations"]] for e in h}
    assert by["torque"] == ["cogging"] and by["losses"] == [] and "flux_voltage" not in by and "other" not in by


def test_femm5_sheet_from_a_recorded_ipm_job():
    """The whole femm5 sheet from a recorded IPM job plus base-solve facts in the shape solve_facts returns."""
    from femm_agent.studio.backends.femm5.output import femm_output_data

    rec = _recorded()["ipm"]
    meta = {"rotate_groups": [1], "poles": 4, "slots": 24, "circuits": ["A", "B", "C"], "magnet": "N42",
            "steel": "M-19 14 mil", "depth_mm": 50.0, "turns_per_slot": 20, "air_gap_boundary": "AGE",
            "winding": {"q": 2.0, "kw1": 0.9659, "kw": {"1": 0.9659, "5": 0.2588}},
            "estimate": {"psi_pm_peak_Wb": 0.1234, "tolerance": {"psi_pm_peak_Wb": 0.25}, "notes": "one pole"}}
    sf = {"problem": {"type": "planar", "frequency_Hz": 0.0, "units": "millimeters", "depth": 50.0},
          "circuits": [{"name": "A", "current": {"re": 10.0, "im": 0.0}, "voltage": {"re": 0.23, "im": 0.0},
                        "flux": {"re": 0.1, "im": 0.0}, "turns": 80.0},
                       {"name": "B", "current": {"re": -5.0, "im": 0.0}, "voltage": {"re": -0.115, "im": 0.0},
                        "flux": {"re": -0.05, "im": 0.0}, "turns": 80.0}],
          "resistive_loss_W": 3.45, "torque": {"value_Nm": 1.5, "route": "gap", "boundary": "AGE", "side": "inner"}}
    exps = {c: {"summary": y["summary"], "full_machine": None, "verdict": "PASS", "options": y["options"]}
            for c, y in rec["calculations"].items() if c in ("cogging", "back_emf")}
    res = {"meta": meta, "verdict": "CHECK", "solve_facts": sf, "experiments": exps, "solve_s": 1.2,
           "field": {"bundle_B_max_T": 2.5, "B_p99_T": 2.0, "elements": 22418, "nodes": 12421,
                     "bundle_info": {"regions": [{"region": "rotor_steel", "label": "rotor iron", "peak_T": 2.5,
                                                  "p99_T": 2.1, "mean_T": 1.1, "elements": 100}]}},
           "health": {"summary": {"verdict": "CHECK"}, "facts": {"energy_J": 2.2, "coenergy_J": 13.5,
                                                                "model": "C:/x/ipm.fem"}}}
    od = femm_output_data("j", res)
    r = od.row("derived.circuit.A.R_dc")
    assert r.value == pytest.approx(0.023) and r.unit == "ohm" and r.formula
    assert od.row("derived.P_cu_total").value == pytest.approx(0.23 * 10 + 0.115 * 5)     # sum V I = sum I^2 R
    assert od.row("solve.torque_Nm").value == 1.5 and "AGE" in od.row("solve.torque_Nm").note
    assert od.row("back_emf.emf_thd.A").unit == "%"
    assert od.row("back_emf.emf_thd.A").value == pytest.approx(100 * exps["back_emf"]["summary"]["emf_thd"]["A"])
    assert od.row("field.region.rotor_steel.mean_T").value == 1.1
    assert all("C:/" not in str(r.value) for g in od.groups for r in g.rows)          # the health fact path is skipped
    hints = {e.id: [c["id"] for c in e.calculations] for e in od.empty_groups}
    assert "inductance" in hints
    from femm_agent.studio.backends.femm5.backend import femm_agent_importable
    if femm_agent_importable():          # the offers come from femm_agent's templates; without it there are none
        assert "inductance_dq" in hints["inductance"]                                 # Ld / Lq would fill it
