"""Estimate grading only with a stated tolerance (Studio), health rules marked not applicable with a
reason (diagnostics.run / femm_health_check / template metadata), and the torque-vs-angle sweep mean."""
import math

import pytest

from femm_agent import diagnostics, reporting, templates
from femm_agent import experiments as ex
from femm_agent.studio import offers
from test_experiments import FakeFemm
from test_templates import Rec


def test_estimates_without_a_stated_tolerance_are_informational():
    meta = {"circuits": ["A"], "estimate": {"psi_pm_peak_Wb": 0.1, "gap_B_T": 1.0}}
    res = {"back_emf": {"summary": {"psi_fundamental_Wb": {"A": 0.07}}}}
    rows = {r["key"]: r for r in offers.estimate_rows(meta, res, {"back_emf": {"rpm": 1000}}, {"B_T": 0.5})}
    for key, ratio in (("psi_pm_peak_Wb", 0.7), ("gap_B_T", 0.5)):
        r = rows[key]
        assert r["verdict"] == "INFO" and r["tolerance_pct"] is None and r["ratio"] == pytest.approx(ratio)
        assert "no tolerance stated" in r["message"]
    # a stated tolerance grades it
    meta["estimate"]["tolerance"] = {"psi_pm_peak_Wb": 0.2}
    rows = {r["key"]: r for r in offers.estimate_rows(meta, res, {"back_emf": {"rpm": 1000}}, {"B_T": 0.5})}
    assert rows["psi_pm_peak_Wb"]["verdict"] in ("CHECK", "FAIL") and rows["psi_pm_peak_Wb"]["tolerance_pct"] == pytest.approx(20)
    assert rows["gap_B_T"]["verdict"] == "INFO"
    d = reporting.doubts(estimates=[{"name": "gap_B_T", **rows["gap_B_T"]}])
    assert any("no tolerance stated, not graded" in x for x in d)


def test_solenoid_states_a_gap_b_tolerance():
    est = templates.build(Rec(), "solenoid", "m/s.fem")["estimate"]
    assert est["tolerance"] == {"force_N": 0.25, "gap_B_T": 0.12} and "B^2" in est["notes"]
    meta = {"circuits": ["coil"], "estimate": est}
    row = offers.estimate_rows(meta, {}, {}, {"B_T": 0.2096})[0]                  # measured at the defaults
    assert row["key"] == "gap_B_T" and row["verdict"] == "PASS" and row["tolerance_pct"] == pytest.approx(12)


def test_not_applicable_rules_keep_their_value_and_reason():
    assert diagnostics.check_not_applicable(None) == {}
    na = diagnostics.check_not_applicable({"outer_boundary_far_enough": " return conductor "})
    assert na == {"outer_boundary_far_enough": "return conductor"}
    checks = [{"name": "outer_boundary_far_enough", "ok": False, "value": 0.3, "message": "B at the boundary 30 %"},
              {"name": "pm_operating_point[N42 #1]", "ok": True, "value": 0.8, "message": "ok"},
              {"name": "mesh_element_count", "ok": True, "value": 5000, "message": "5000 elements"}]
    out = diagnostics._apply_not_applicable(checks, {**na, "pm_operating_point": "demo"})
    assert out[0]["ok"] is None and out[0]["value"] == 0.3 and "return conductor" in out[0]["message"]
    assert "B at the boundary 30 %" in out[0]["message"] and out[0]["not_applicable_reason"] == "return conductor"
    assert out[1]["ok"] is None and out[2]["ok"] is True
    for bad, frag in (({"outer_boundary": "x"}, "unknown health rule"), ({"mesh_min_angle": ""}, "needs a reason"),
                      (["mesh_min_angle"], "rule_name: reason")):
        with pytest.raises(diagnostics.HealthInputError, match=frag) as e:
            diagnostics.run(None, "never-read.fem", not_applicable=bad)          # refused before touching FEMM
        assert e.value.hint and e.value.tool_input


def test_round_wire_declares_its_boundary_rule_not_applicable():
    meta = templates.build(Rec(), "round_wire", "m/w.fem")
    assert set(meta["health_not_applicable"]) == {"outer_boundary_far_enough"}
    diagnostics.check_not_applicable(meta["health_not_applicable"])             # valid names and reasons
    snippet = offers.snippet("round_wire", {}, [], meta, "0.3.0", "job")
    assert "not_applicable=meta.get('health_not_applicable')" in snippet
    compile(snippet, "snippet", "exec")


def test_sweep_mean_is_the_one_period_mean(tmp_path):
    angs = [0, 10, 20, 30]
    vals = [1.0, 2.0, 3.0, 1.0]                     # periodic: end point repeats the start
    assert ex.sweep_mean(angs, vals) == pytest.approx(sum(vals[:-1]) / 3)
    assert ex.sweep_mean([5], [2.5]) == 2.5
    assert ex.sweep_mean([0, 10, 30], [0.0, 1.0, 1.0]) == pytest.approx((5 + 20) / 30)    # uneven steps
    # torque_vs_angle: summary mean and the dq check use the same sweep mean
    fake = FakeFemm("spm_age.fem", L=2e-3)
    r = ex.torque_vs_angle(fake, [1], start=0, stop=30, steps=13, method="age", gap_boundary="AGE",
                           drive={"circuits": ["A", "B", "C"], "poles": 4, "id": 0, "iq": 10}, out_dir=tmp_path)
    tq = [row[1] for row in r["rows"]]
    a = [row[0] for row in r["rows"]]
    assert r["summary"]["mean_torque_Nm"] == pytest.approx(ex.sweep_mean(a, tq))
    assert r["summary"]["mean_torque_Nm"] == pytest.approx(sum(tq[:-1]) / 12 + (tq[-1] - tq[0]) / 24)
    chk = {c["name"]: c for c in r["health"]}["mean_torque_vs_dq"]
    assert chk["value"] == pytest.approx(r["summary"]["mean_torque_Nm"])
    assert math.isfinite(chk["expected"])
