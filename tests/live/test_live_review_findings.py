"""Review findings 4, 5 and 6 against a real FEMM 5 (run with -m live).

4: an explicit abc_radius must enclose what the builder draws: 0.99 x the computed extent fails to
   mesh, 1.01 x solves (so the extent is the true threshold); validation refuses below 1.1 x and the
   reviewer's abc_radius = 5 is refused before FEMM. round_wire's thin annulus likewise.
5: femm_experiment_inductance(**meta["inductance_test"]) works through the tool registry.
6: a PM model with linear iron gets a hard mutual_reciprocity check, and passes it.
"""
import pytest

from femm_agent import experiments, ipc, templates
from femm_agent import templates_devices as td

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def link(femm_install, tmp_path_factory):
    wd = tmp_path_factory.mktemp("review_live")
    lk = ipc.launch(femm_install, port=ipc.pick_free_port(49320), cwd=str(wd))
    lk.wd = wd
    yield lk
    lk.close()


def _solve(link, name, params):
    """Build with the builder directly (no validation), solve; True if it meshes and solves."""
    t = templates.TEMPLATES[name]
    choice = {k: v for k, v in params.items() if isinstance(v, str)}       # gap_location, core_type
    full = {**templates.validate(name, choice), **params}
    try:
        t.builder(link, (link.wd / f"{name}.fem").as_posix(), **full)
        link.call("mi_analyze", 1, timeout=300)
        link.call("mi_loadsolution")
        return True
    except ipc.FemmError as e:
        assert "no material assigned" in e.message, e.message
        return False


EXTENT = {"inductor_ei": td.inductor_ei_abc_extent, "transformer": td.transformer_abc_extent,
          "solenoid": td.solenoid_abc_extent}


@pytest.mark.parametrize("name,extra", [("solenoid", {}), ("inductor_ei", {}), ("inductor_ei", {"gap_location": "all"}),
                                        ("transformer", {}), ("transformer", {"core_type": "core"})])
def test_f4_abc_extent_is_the_meshing_threshold(link, name, extra):
    p = templates.validate(name, extra)
    ext = EXTENT[name](**p)
    assert _solve(link, name, {**extra, "abc_radius": 0.99 * ext}) is False
    assert _solve(link, name, {**extra, "abc_radius": 1.01 * ext}) is True
    with pytest.raises(templates.TemplateInputError):
        templates.validate(name, {**extra, "abc_radius": 5})
    assert _solve(link, name, {**extra, "abc_radius": 5}) is False           # what used to pass validation


def test_f4_round_wire_annulus(link):
    assert _solve(link, "round_wire", {"boundary_radius": 5.001}) is False
    assert _solve(link, "round_wire", {"boundary_radius": 5.005}) is True
    with pytest.raises(templates.TemplateInputError):
        templates.validate("round_wire", {"boundary_radius": 5.001})
    templates.validate("round_wire", {"boundary_radius": 5.05})


@pytest.mark.parametrize("bar_type", ["semi-closed", "closed"])
def test_f4_induction_bridge(link, bar_type, monkeypatch):
    # found by the audit: bridge 0.02 mm validated and failed to mesh; 0.05 mm meshes; validation asks for 0.2 mm
    from femm_agent import templates_induction

    with monkeypatch.context() as m:
        m.setattr(templates_induction, "MIN_FEATURE", 0.0)          # the builder re-checks; measure FEMM itself
        m.setattr(templates_induction, "MIN_WEB", -1.0)             # and its bar-corner check
        assert _solve(link, "induction", {"bar_type": bar_type, "bridge": 0.02, "slip": 0.0}) is False
        assert _solve(link, "induction", {"bar_type": bar_type, "bridge": 0.05, "slip": 0.0}) is True
    with pytest.raises(templates.TemplateInputError):
        templates.validate("induction", {"bar_type": bar_type, "bridge": 0.1})


@pytest.mark.parametrize("name", ["inductor_ei", "transformer"])
def test_f5_documented_inductance_call_works(tools, name):
    meta = tools.ok("femm_template_build", name=name)
    r = tools("femm_experiment_inductance", **meta["inductance_test"])
    assert r["ok"], r.get("error")
    s = r["result"]["summary"]
    assert ("L_secant_H" in s) if name == "inductor_ei" else ("L_matrix_H" in s)


def test_f6_pm_model_with_linear_iron_is_reciprocal(link):
    path = (link.wd / "spm_lin.fem").as_posix()
    templates.build(link, "spm", path, rotor_method="age")
    link.call("mi_clearbhpoints", "M-19 14 mil")
    link.call("mi_modifymaterial", "M-19 14 mil", 1, 2000)       # mu_x
    link.call("mi_modifymaterial", "M-19 14 mil", 2, 2000)       # mu_y
    link.call("mi_saveas", path)
    r = experiments.inductance(link, circuits=["A", "B"], current=5.0, out_dir=link.wd / "lin", restore_path=path)
    chk = next(c for c in r["health"] if c["name"] == "mutual_reciprocity")
    assert chk["ok"] is True, chk                    # a hard check (it was informational before the fix)
    assert chk["value"] < 1e-6, chk
    path2 = (link.wd / "spm_nl.fem").as_posix()
    templates.build(link, "spm", path2, rotor_method="age")
    r = experiments.inductance(link, circuits=["A", "B"], current=5.0, out_dir=link.wd / "nl", restore_path=path2)
    chk = next(c for c in r["health"] if c["name"] == "mutual_reciprocity")
    assert chk["ok"] in (True, None), chk            # nonlinear M-19: hard pass or informational
