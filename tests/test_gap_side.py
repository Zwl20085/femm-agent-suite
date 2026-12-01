"""Air-gap element with the rotor on the OUTER side (gap_side='outer'): the outer angle (propnum 11) is
stepped and the rotor torque is minus mo_gapintegral (the torque on the inner side), as measured on
spm_outer (docs/femm5-facts.md). Also the cogging resolution warning and the Studio's gap_side."""
import math

import pytest

from femm_agent import experiments as ex
from femm_agent import experiments_core
from femm_agent.studio import offers
from test_experiments import FakeFemm


class OuterRotorFake(FakeFemm):
    """Outer rotor on an air-gap element: the rotor position is outer angle - inner angle (only the
    relative angle matters, as measured); mo_gapintegral is the torque on the INNER side (the stator),
    i.e. minus the rotor torque 0.01 sin(12 theta); the WST block integral reads 0 across the element."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.inner = 0.0
        self.outer = 0.0
        self.props = []

    def _rotor(self):
        return self.angle + self.outer - self.inner

    def call(self, name, *args, timeout=None):
        if name == "mi_modifyboundprop":
            self.calls.append((name, args))
            self.props.append(args[1])
            if args[1] == 10:
                self.inner = args[2]
            elif args[1] == 11:
                self.outer = args[2]
            return None
        if name == "mo_gapintegral":
            self.calls.append((name, args))
            return -0.01 * math.sin(12 * math.radians(self._rotor()))
        if name == "mo_blockintegral" and args[0] == 22:
            self.calls.append((name, args))
            return 0.0
        return super().call(name, *args, timeout=timeout)


def test_outer_side_steps_the_outer_angle_and_negates_the_gap_torque(tmp_path):
    fake = OuterRotorFake("spm_age.fem")
    # in the fixture group 2 (stator iron) lies outside the element: it plays the outer rotor here
    r = ex.cogging(fake, [2], slots=12, poles=4, steps=13, method="age", gap_boundary="AGE", gap_side="outer",
                   out_dir=tmp_path)
    assert set(fake.props) == {11}                                         # only the outer angle moved
    assert fake.outer == pytest.approx(0) and fake.inner == 0              # restored
    for row in r["rows"]:
        assert row[1] == pytest.approx(0.01 * math.sin(12 * math.radians(row[0])), abs=1e-12)   # rotor torque
    assert r["parameters"]["gap_side"] == "outer"
    # the inner-rotor default on the same fake turns the stator side and reads the stator torque
    fake2 = OuterRotorFake("spm_age.fem")
    r2 = ex.cogging(fake2, [1], slots=12, poles=4, steps=13, method="age", gap_boundary="AGE", out_dir=tmp_path)
    assert set(fake2.props) == {10}
    assert [row[1] for row in r2["rows"]] == pytest.approx([row[1] for row in r["rows"]], abs=1e-12)
    # torque vs angle and the dq inductance carry the sign through as well
    t = ex.torque_vs_angle(OuterRotorFake("spm_age.fem"), [2], start=0, stop=10, steps=3, method="age",
                           gap_boundary="AGE", gap_side="outer", out_dir=tmp_path)
    assert t["rows"][1][1] == pytest.approx(0.01 * math.sin(math.radians(60)))
    fk = OuterRotorFake("spm_age.fem")
    fk.outer = 5.0                       # rotor turned 5 deg: rotor torque 0.01 sin(60 deg)
    d = ex.inductance(fk, dq={"circuits": ["A", "B", "C"], "poles": 4, "id": 1, "iq": 1}, gap_boundary="AGE",
                      gap_side="outer", out_dir=tmp_path)
    assert d["summary"]["cases"]["zero"]["torque"] == pytest.approx(0.01 * math.sin(math.radians(60)))


def test_wrong_gap_side_is_refused_before_solving(tmp_path):
    from femm_agent import femfile, preflight
    from test_experiments import FIX

    m = femfile.parse_file(FIX / "spm_age.fem")
    lo, hi = preflight.gap_radii(m, "AGE")
    assert lo < hi
    assert preflight.rotor_gap_side(m, "AGE", [1]) == "inner"          # rotor + magnets inside the element
    assert preflight.rotor_gap_side(m, "AGE", [2]) == "outer"          # stator iron outside
    assert preflight.rotor_gap_side(m, "AGE", [1, 2]) is None          # both sides: cannot tell
    assert preflight.rotor_gap_side(m, "AGE", [77]) is None            # no labels: cannot tell
    assert preflight.rotor_gap_side(m, "nope", [1]) is None
    for groups, side in (([1], "outer"), ([2], "inner")):
        fake = FakeFemm("spm_age.fem")
        with pytest.raises(preflight.PreflightError, match="opposite sign") as e:
            ex.cogging(fake, groups, slots=12, poles=4, steps=13, method="age", gap_boundary="AGE", gap_side=side,
                       out_dir=tmp_path)
        assert f"gap_side={'inner' if side == 'outer' else 'outer'!r}" in e.value.hint
        assert not any(n == "mi_analyze" for n, _ in fake.calls)       # refused before any solve
    with pytest.raises(preflight.PreflightError):
        ex.torque_vs_angle(FakeFemm("spm_age.fem"), [1], stop=10, steps=3, method="age", gap_boundary="AGE",
                           gap_side="outer", out_dir=tmp_path)
    with pytest.raises(preflight.PreflightError):
        ex.back_emf(FakeFemm("spm_age.fem"), [1], poles=4, steps=6, method="age", gap_boundary="AGE",
                    gap_side="outer", out_dir=tmp_path)
    # cannot tell -> no refusal
    ex.cogging(FakeFemm("spm_age.fem"), [77], slots=12, poles=4, steps=13, method="age", gap_boundary="AGE",
               gap_side="outer", out_dir=tmp_path)


def test_mutual_reciprocity_is_informational_for_nonlinear_models():
    from femm_agent.experiments_sweeps import mutual_reciprocity

    lin = mutual_reciprocity([[0.15, 0.075], [0.075, 0.038]], linear=True)
    assert lin["ok"] is True
    bad = mutual_reciprocity([[0.416, 0.267], [0.208, 0.133]], linear=True)     # linear and not reciprocal: FAIL
    assert bad["ok"] is False
    nl = mutual_reciprocity([[0.416, 0.267], [0.208, 0.133]], linear=False)     # M-19 shell at 0.2 A, M12/M21 1.28
    assert nl["ok"] is None and "equal ampere-turns" in nl["message"] and nl["value"] > 0.03
    assert mutual_reciprocity([[1.0, 0.5], [0.5, 1.0]], linear=False)["ok"] is True


def test_cogging_virtual_work_check_runs_for_the_air_gap_element(tmp_path):
    r = ex.cogging(FakeFemm("spm_age.fem"), [1], slots=12, poles=4, steps=25, method="age", gap_boundary="AGE",
                   out_dir=tmp_path)
    c = {x["name"]: x for x in r["health"]}["cogging_vs_virtual_work"]
    assert c["ok"] is True and c["tolerance"] == 0.15 and "air-gap element" in c["message"]


def test_gap_side_is_validated(tmp_path):
    with pytest.raises(experiments_core.ExperimentInputError, match="gap_side"):
        ex.cogging(FakeFemm("spm_age.fem"), [1], slots=12, poles=4, steps=13, method="age", gap_boundary="AGE",
                   gap_side="left", out_dir=tmp_path)
    with pytest.raises(experiments_core.ExperimentInputError, match="gap_side"):
        experiments_core.Ops(FakeFemm("spm_age.fem")).set_gap_angle("AGE", 1.0, "middle")


@pytest.mark.parametrize("steps,periods,warn", [(9, 1, True), (12, 1, True), (13, 1, False), (31, 1, False),
                                                (24, 2, True), (25, 2, False)])
def test_cogging_warns_below_13_samples_per_period(tmp_path, steps, periods, warn):
    r = ex.cogging(FakeFemm("spm_age.fem"), [1], slots=12, poles=4, steps=steps, periods=periods, out_dir=tmp_path)
    w = [x for x in r["warnings"] if x.startswith("cogging:")]
    assert bool(w) is warn
    if warn:
        assert "virtual-work" in w[0] and f"steps >= {12 * periods + 1}" in w[0]
    assert r["rows"]                                                   # a warning, never an error


def test_studio_passes_gap_side_from_metadata():
    meta = {"rotate_groups": [1], "poles": 10, "slots": 12, "circuits": ["A", "B", "C"], "rotor_method": "age",
            "air_gap_boundary": "AGE", "air_gap_rotor_side": "outer", "center": [0, 0],
            "drive": {"circuits": ["A", "B", "C"], "poles": 10, "theta0_deg": 0.0}}
    for oid, opts in (("cogging", {"steps": 31, "periods": 1.0}), ("back_emf", {"rpm": 1000.0, "steps": 36}),
                      ("torque_vs_angle", {"iq": 10.0, "id": 0.0, "stop": 72.0, "steps": 13}),
                      ("inductance_dq", {"id": 5.0, "iq": 5.0}),
                      ("animation", {"steps": 4, "stop": 72.0, "zero_currents": True})):
        _, _, kw = offers.call_spec(oid, opts, meta)
        assert kw["gap_side"] == "outer", oid
        assert "gap_side='outer'" in offers.call_line(oid, opts, meta)
    inner = dict(meta, air_gap_rotor_side="inner")
    assert "gap_side" not in offers.call_spec("cogging", {"steps": 31, "periods": 1.0}, inner)[2]
