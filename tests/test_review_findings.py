"""Offline tests for the 0.3.0 review findings 2-10 (finding 1 is in test_security.py). Each test
names its finding; each failed on the code before the fix."""
import time

import pytest

from femm_agent import templates

INT_PARAMS = [(t.name, q.name, q.max) for t in templates.TEMPLATES.values() for q in t.params if q.type == "int"]


# ----------------------------------------------------------------------------- finding 2: bounded counts

def test_f2_huge_slot_count_is_refused_at_once():
    t0 = time.perf_counter()
    with pytest.raises(templates.TemplateInputError) as ei:
        templates.validate("ipm", {"slots": 3e6})
    assert time.perf_counter() - t0 < 0.5 and "out of range" in str(ei.value)


@pytest.mark.parametrize("name,param,mx", INT_PARAMS)
def test_f2_every_count_has_a_maximum(name, param, mx):
    assert mx is not None
    with pytest.raises(templates.TemplateInputError) as ei:
        templates.validate(name, {param: int(mx) + 1})
    assert "out of range" in str(ei.value) and param in str(ei.value)


@pytest.mark.parametrize("name", [n for n, t in templates.TEMPLATES.items()
                                  if any(q.name == "slots" for q in t.params)])
def test_f2_validation_at_the_cap_is_fast(name):
    worst = 0.0
    for kw in ({"slots": 1000}, {"slots": 999, "poles": 6}, {"poles": 1000},
               {"slots": 996, "poles": 166}):
        t0 = time.perf_counter()
        try:
            templates.validate(name, kw)
        except templates.TemplateInputError:
            pass
        worst = max(worst, time.perf_counter() - t0)
    assert worst < 0.5, worst


# ----------------------------------------------------------------------------- finding 3: sweep_mean order


def test_f3_sweep_mean_does_not_depend_on_the_order():
    from femm_agent import experiments as ex

    # reviewer's case: [0, 20, 10] / [1, 2, 3] is the sweep 0, 10, 20 -> 1, 3, 2: (2 * 10 + 2.5 * 10) / 20
    assert ex.sweep_mean([0, 20, 10], [1, 2, 3]) == pytest.approx(2.25)
    assert ex.sweep_mean([20, 10, 0], [2, 3, 1]) == pytest.approx(2.25)          # descending sweep
    assert ex.sweep_mean([0, 10, 20], [1, 3, 2]) == pytest.approx(2.25)
    # a repeated angle: its values are averaged, whatever order they come in
    a = ex.sweep_mean([0, 10, 10, 20], [1, 2, 4, 2])
    b = ex.sweep_mean([0, 10, 10, 20], [1, 4, 2, 2])
    assert a == b == pytest.approx(ex.sweep_mean([0, 10, 20], [1, 3, 2]))
    assert ex.sweep_mean([5, 5], [1.0, 3.0]) == 2.0                              # one angle: plain mean
    with pytest.raises(ValueError):
        ex.sweep_mean([], [])


# ----------------------------------------------------------------------------- finding 5: inductance_test kwargs


@pytest.mark.parametrize("name", ["inductor_ei", "transformer"])
def test_f5_inductance_test_is_the_tools_keyword_arguments(name, tmp_path):
    import inspect

    from femm_agent.server import build_server
    from femm_agent.sessions import SessionManager
    from test_templates import Rec

    meta = templates.build(Rec(), name, f"m/{name}.fem")
    it = meta["inductance_test"]
    _mcp, ctx = build_server(SessionManager(default_work_dir=tmp_path))
    tool = ctx.extras["tools"]["femm_experiment_inductance"]
    inspect.signature(tool).bind(**it)                     # TypeError before the fix ('note', ...)
    from femm_agent import experiments
    inspect.signature(experiments.inductance).bind(None, **it)
    assert meta["inductance_test_note"]


# ----------------------------------------------------------------------------- finding 6: reciprocity linearity


def _linear_iron_fixture(tmp_path):
    """spm_age.fem with the M-19 B-H curve removed: PM model, linear iron."""
    import re
    from pathlib import Path

    text = (Path(__file__).parent / "fixtures" / "spm_age.fem").read_text(encoding="utf-8")
    text, n = re.subn(r"(<BlockName> = \"M-19 14 mil\".*?<BHPoints> = )61\n(.*?)(\s*<EndBlock>)",
                      lambda m: m.group(1) + "0" + m.group(3), text, count=1, flags=re.S)
    assert n == 1
    p = tmp_path / "spm_linear_iron.fem"
    p.write_text(text, encoding="utf-8")
    return p


def test_f6_linearity_for_reciprocity_comes_from_the_bh_data(tmp_path):
    from pathlib import Path

    from femm_agent import experiments_sweeps as sw
    from femm_agent import femfile

    pm_nonlinear = femfile.parse_file(Path(__file__).parent / "fixtures" / "spm_age.fem")
    pm_linear = femfile.parse_file(_linear_iron_fixture(tmp_path))
    assert any(float(m.get("H_c") or 0) > 0 for m in pm_linear.materials())          # a magnet is there
    assert sw.linear_bh(pm_linear) is True and sw.linear_bh(pm_nonlinear) is False
    assert sw.linear_bh(femfile.parse_file(Path(__file__).parent / "fixtures" / "ccore.fem")) is True



def test_f6_pm_model_with_linear_iron_gets_a_hard_reciprocity_check(tmp_path):
    from femm_agent import experiments as ex
    from test_experiments import FakeFemm

    class Fake(FakeFemm):
        M = {("A", "B"): 2e-4, ("B", "A"): 3e-4}       # 10 % of L_self = 1 mH

        def _psi(self, name):
            return super()._psi(name) + sum(self.M.get((name, k), 0.0) * i for k, i in self.currents.items())

    lin = Fake("spm_age.fem")
    lin.fixture = _linear_iron_fixture(tmp_path)
    r = ex.inductance(lin, circuits=["A", "B"], current=2.0, out_dir=tmp_path / "lin")
    chk = next(c for c in r["health"] if c["name"] == "mutual_reciprocity")
    assert chk["ok"] is False                                          # informational (None) before the fix
    r = ex.inductance(Fake("spm_age.fem"), circuits=["A", "B"], current=2.0, out_dir=tmp_path / "nl")
    chk = next(c for c in r["health"] if c["name"] == "mutual_reciprocity")
    assert chk["ok"] is None and "nonlinear B-H" in chk["message"]     # nonlinear iron: informational


# ----------------------------------------------------------------------------- finding 4: abc_radius encloses the model


@pytest.mark.parametrize("name,extra", [("solenoid", {}), ("inductor_ei", {}), ("inductor_ei", {"gap_location": "all"}),
                                        ("transformer", {}), ("transformer", {"core_type": "core"}), ("ccore", {})])
def test_f4_abc_radius_must_enclose_the_model(name, extra):
    from femm_agent import templates_devices as td

    with pytest.raises(templates.TemplateInputError) as ei:
        templates.validate(name, {**extra, "abc_radius": 5})          # validated before, failed at solve
    assert "abc_radius" in str(ei.value) and ei.value.hint
    p = templates.validate(name, extra)
    if name == "ccore":
        return
    ext = {"solenoid": td.solenoid_abc_extent, "inductor_ei": td.inductor_ei_abc_extent,
           "transformer": td.transformer_abc_extent}[name](**p)
    # measured live (tests/live/test_live_review_findings.py): 0.99 x extent fails to mesh, 1.01 x solves
    with pytest.raises(templates.TemplateInputError):
        templates.validate(name, {**extra, "abc_radius": 1.05 * ext})
    assert templates.validate(name, {**extra, "abc_radius": 1.2 * ext})["abc_radius"] == pytest.approx(1.2 * ext)
