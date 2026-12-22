"""Regression tests (templates): corners that would cross the air gap, analytic references of the SPM benchmark,
core reluctances, and a region / crossing audit of random legal parameter sets."""
import math
import random

import numpy as np
import pytest

from femm_agent import benchmarks, estimate, mesh_estimate, templates
from femm_agent.studio import geometry


def _build(name, **p):
    rec = mesh_estimate._Recorder()
    return rec, templates._get(name).builder(rec, "x.fem", **templates.validate(name, p))


def unlabelled(rec) -> int:
    """Faces of the drawing without a block label (FEMM: "a region has no material assigned")."""
    V, E = geometry.planar_graph(mesh_estimate._Model(rec), arc_step_deg=1.0)
    faces = [np.array([V[i] for i in lp["loop"]]) for lp in mesh_estimate._loops(V, E) if lp["area"] > 1e-9]

    def area(q):
        return 0.5 * abs(np.dot(q[:, 0], np.roll(q[:, 1], -1)) - np.dot(q[:, 1], np.roll(q[:, 0], -1)))
    faces.sort(key=area)
    hit = set()
    for lab in rec.labels:
        for k, q in enumerate(faces):
            if geometry._contains(q, np.array([lab["x"]]), np.array([lab["y"]]))[0]:
                hit.add(k)
                break
    return len(faces) - len(hit)


# spm_outer: a slot cut inwards from R = 40 with its flat top at 40 - 0.3 = 39.7 and half width 7 has corners at
# hypot(39.7, 7) = 40.31 > 40: they would stick out of the stator into the air gap
def test_outer_rotor_slot_corners_must_stay_inside_the_stator():
    p = dict(slots=6, poles=4, slot_w=14.0, slot_depth=7.0)
    with pytest.raises(templates.TemplateInputError, match="slot corners"):
        templates.validate("spm_outer", {**p, "tip_h": 0.3})
    assert templates.validate("spm_outer", {**p, "tip_h": 1.5})       # hypot(38.5, 7) = 39.13 < 40


# induction: bar top flat at 44.5 - 0.5 = 44.0, half width 7: hypot(44, 7) = 44.55 > 44.5 (the rotor surface)
@pytest.mark.parametrize("bar_type", ["closed", "semi-closed"])
def test_wide_rotor_bar_corners_must_stay_under_the_rotor_surface(bar_type):
    p = dict(rotor_bars=10, bar_w=14.0, bar_type=bar_type)
    with pytest.raises(templates.TemplateInputError, match="bar corners"):
        templates.validate("induction", p)
    assert templates.validate("induction", {**p, "bridge": 1.2})      # hypot(43.3, 7) = 43.86


def test_coilgun_air_label_stays_outside_a_large_slug():
    # slug r = 1.35 at z = 2.2 clears the coil (bottom at 0.85 > 0.75) but covers the usual label point (1.1, 1.5):
    # hypot(1.1, 0.7) = 1.30 < 1.35
    rec, _ = _build("coilgun", slug_radius=1.35, slug_z=2.2, coil_ro=0.6, domain_radius=6.0)
    assert unlabelled(rec) == 0


def test_spm_reference_uses_the_library_magnet_and_the_winding_factor():
    e0 = _build("spm")[1]["estimate"]
    assert e0["Br_T"] == pytest.approx(1.312, abs=0.002) and e0["winding_factor"] == pytest.approx(1.0)
    # N52: Br 1.46 T in the material data (1.2 T was assumed before)
    assert _build("spm", magnet="N52")[1]["estimate"]["Br_T"] == pytest.approx(1.46, abs=0.01)
    # 24 slots / 4 poles: q = 2, 30 deg between slots -> kw1 = cos(15 deg) = 0.9659
    e = _build("spm", slots=24, slot_w=3.0)[1]["estimate"]
    assert e["winding_factor"] == pytest.approx(math.cos(math.radians(15)), abs=1e-9)
    r_g = (23.0 + 24.5) / 2 * 1e-3
    assert e["psi_pm_peak_Wb"] == pytest.approx(
        math.cos(math.radians(15)) * estimate.spm_flux_linkage_fundamental(e["gap_B_T"], r_g, 0.05, 2, 80))


def test_transformer_magnetising_estimate_uses_each_limb_and_yoke_section():
    # core type, mm: limbs 20 wide, yokes 10 thick, mean paths 2 x 50 (limbs) and 2 x 35 (yokes):
    # l/A = 100/20 + 70/10 = 12 per unit depth; L = mu0 mu_r N^2 d / 12 = 4e-7 pi * 1000 * 1e4 * 0.04 / 12
    e = _build("transformer", core_type="core", core="linear:1000")[1]["estimate"]
    assert e["magnetising_inductance_H"] == pytest.approx(4e-7 * math.pi * 1000 * 1e4 * 0.04 / 12, rel=1e-6)


def test_ei_core_reluctance_uses_each_section():
    # yoke = i_h = 5: h = (40 - 5)/... in mm: centre leg h/20 + (h/10 + ly/5 + ly/5)/2, h = yI + 2.5 - 2.5 = 35,
    # ly = 20 + 5 = 25 -> 1.75 + (3.5 + 5 + 5)/2 = 8.5, over mu_r = 100
    e = _build("inductor_ei", yoke=5.0, i_h=5.0, core="linear:100")[1]["estimate"]
    assert e["core_reluctance_rel"] == pytest.approx(0.085)


def test_transformer_test_current_is_never_zero():
    assert _build("transformer", current_primary=0.0)[1]["inductance_test"]["current"] != 0


@pytest.mark.parametrize("name", sorted(templates.TEMPLATES))
def test_every_region_of_random_legal_models_has_a_label(name):
    rng = random.Random(11)
    t = templates._get(name)
    done = 0
    for _ in range(60):
        p = {q.name: round(q.default * math.exp(rng.uniform(-1.0, 0.8)), 3) for q in t.params
             if q.type == "float" and q.default and q.group not in ("mesh", "solver") and q.unit in ("mm", "in")
             and rng.random() < 0.4}
        try:
            rec, _ = _build(name, **p)
        except templates.TemplateInputError:
            continue
        assert unlabelled(rec) == 0, p
        done += 1
        if done == 6:
            break
    assert done
