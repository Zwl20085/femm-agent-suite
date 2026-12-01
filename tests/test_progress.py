"""Progress hook (experiments_core.progress): every experiment loop reports each measured step and a
final done event to the active callback; a raising callback never breaks the experiment."""
import json
import threading

import pytest

from femm_agent import experiments as ex
from femm_agent import experiments_core
from test_experiments import FakeFemm


def _collect(fn):
    events = []
    with experiments_core.progress(events.append):
        res = fn()
    for e in events:
        json.dumps(e, allow_nan=False)          # small, JSON-serialisable, no NaN
    return res, events


def _check_stream(events, name, total):
    steps = [e for e in events if not e.get("done")]
    assert [e["step"] for e in steps] == list(range(1, total + 1))
    assert all(e["experiment"] == name and e["total"] == total for e in steps)
    assert all(set(e) == {"experiment", "step", "total", "solves", "elapsed_s", "values"} for e in steps)
    assert [e["solves"] for e in steps] == sorted(e["solves"] for e in steps)
    assert events[-1] == {"experiment": name, "done": True}
    return steps


def test_cogging_events_carry_the_row(tmp_path):
    fake = FakeFemm("spm_age.fem")
    res, ev = _collect(lambda: ex.cogging(fake, [1], slots=12, poles=4, steps=7, method="age", gap_boundary="AGE",
                                          out_dir=tmp_path))
    steps = _check_stream(ev, "cogging", 7)
    for e, row in zip(steps, res["rows"]):
        assert e["values"]["angle_deg"] == pytest.approx(row[0])
        assert e["values"]["cogging_torque_Nm"] == pytest.approx(row[1])
        assert set(e["values"]) == {"angle_deg", "cogging_torque_Nm", "coenergy_J"}
    assert not any("progress" in w for w in res["warnings"])


def test_every_experiment_reports(tmp_path):
    fake = FakeFemm("spm_age.fem", L=2e-3)
    _, ev = _collect(lambda: ex.torque_vs_angle(fake, [1], start=0, stop=30, steps=4, method="age",
                                                gap_boundary="AGE", out_dir=tmp_path))
    s = _check_stream(ev, "torque_vs_angle", 4)
    assert {"angle_deg", "torque_Nm", "coenergy_J", "psi_A_Wb"} <= set(s[0]["values"])
    _, ev = _collect(lambda: ex.back_emf(fake, [1], poles=4, steps=6, method="age", gap_boundary="AGE",
                                         out_dir=tmp_path))
    s = _check_stream(ev, "back_emf", 6)
    assert set(s[1]["values"]) == {"angle_deg_mech", "angle_deg_elec", "psi_A_Wb", "psi_B_Wb", "psi_C_Wb"}
    _, ev = _collect(lambda: ex.inductance(fake, current=2.0, out_dir=tmp_path))
    s = _check_stream(ev, "inductance", 4)                   # zero-current solve + one per circuit
    assert s[1]["values"]["psi_A_per_A"] == pytest.approx(2e-3)
    _, ev = _collect(lambda: ex.inductance(fake, dq={"circuits": ["A", "B", "C"], "poles": 4, "id": 1, "iq": 1},
                                           out_dir=tmp_path))
    s = _check_stream(ev, "inductance", 4)
    assert [e["values"]["case"] for e in s] == ["zero", "d", "q", "dq"]
    _, ev = _collect(lambda: ex.inductance(fake, currents=[1, 2], circuits=["A"], out_dir=tmp_path))
    _check_stream(ev, "inductance", 3)
    _, ev = _collect(lambda: ex.ac_sweep(fake, [0, 50], circuits=["A"], out_dir=tmp_path))
    s = _check_stream(ev, "ac_sweep", 2)
    assert s[1]["values"]["frequency_Hz"] == 50
    cfake = FakeFemm("ccore.fem")
    _, ev = _collect(lambda: ex.force_vs_position(cfake, [1], dy=0.5, steps=3, out_dir=tmp_path))
    s = _check_stream(ev, "force_vs_position", 3)
    assert s[2]["values"]["position"] == pytest.approx(1.0) and "F_along_motion_N" in s[2]["values"]
    cases = [{"name": f"c{i}", "params": {"I": i}} for i in (1, 2)]
    outs = [{"name": "psi", "kind": "circuit", "circuit": "coil", "quantity": "flux"}]
    _, ev = _collect(lambda: ex.parametric(cfake, cases, outs, out_dir=tmp_path))
    s = _check_stream(ev, "parametric", 2)
    assert s[0]["values"]["case"] == "c1" and s[0]["values"]["I"] == 1


def test_raising_callback_is_swallowed_with_one_warning(tmp_path):
    fake = FakeFemm("spm_age.fem")
    calls = []

    def bad(e):
        calls.append(e)
        raise RuntimeError("observer broke")

    with experiments_core.progress(bad):
        res = ex.cogging(fake, [1], slots=12, poles=4, steps=5, method="age", gap_boundary="AGE", out_dir=tmp_path)
    assert len(calls) == 6                                        # every event was still offered
    warn = [w for w in res["warnings"] if "progress callback" in w]
    assert len(warn) == 1 and "observer broke" in warn[0]
    assert res["summary"]["peak_to_peak_Nm"] > 0                  # the experiment completed normally


def test_hook_is_scoped_to_the_block_and_thread(tmp_path):
    fake = FakeFemm("spm_age.fem")
    events, other = [], []
    with experiments_core.progress(events.append):
        with experiments_core.progress(None):                    # nested None turns reporting off
            ex.cogging(fake, [1], slots=12, poles=4, steps=3, method="age", gap_boundary="AGE", out_dir=tmp_path)
        assert events == []

        def worker():                                             # a new thread does not inherit the hook
            ex.cogging(FakeFemm("spm_age.fem"), [1], slots=12, poles=4, steps=3, method="age", gap_boundary="AGE",
                       out_dir=tmp_path)
            other.append("ran")
        t = threading.Thread(target=worker)
        t.start()
        t.join()
    assert events == [] and other == ["ran"]
    ex.cogging(fake, [1], slots=12, poles=4, steps=3, method="age", gap_boundary="AGE", out_dir=tmp_path)
    assert events == []                                           # outside the block: nothing reported
