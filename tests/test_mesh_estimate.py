"""Pre-solve mesh element estimate (mesh_estimate, templates.mesh_check, the build metadata, the
Studio preview). Offline: the FEMM element counts below were measured on FEMM 5 build 06Oct2026
(mi_analyze + mo_numelements, 2026-12-02) and are the data the constants were fitted to."""
import pytest

from femm_agent import mesh_estimate, templates
from test_templates import Rec

# (template, params, FEMM 5 element count)
MEASURED = [
    ("spm", {}, 9676), ("ipm", {"layout": "v"}, 22418), ("ipm", {"layout": "flat"}, 21616),
    ("spm_outer", {}, 23740), ("induction", {}, 59799), ("inductor_ei", {}, 18130),
    ("transformer", {}, 19226), ("solenoid", {}, 15792), ("ccore", {}, 15074), ("coilgun", {}, 9855),
    ("round_wire", {}, 10750), ("spm", {"sector": 2}, 5270), ("spm_outer", {"rotor_method": "rotate"}, 18790),
    ("spm", {"gap": 0.02}, 148158), ("spm", {"mesh_gap": 0.1}, 76320),
    ("spm", {"mesh_iron": 0.8, "mesh_coil": 0.8}, 30970), ("ipm", {"mesh_gap": 0.15, "mesh_magnet": 0.4}, 56908),
    ("induction", {"gap": 0.02}, 100281), ("ccore", {"gap": 0.05}, 17428), ("inductor_ei", {"gap": 0.05}, 18708),
    ("solenoid", {"gap": 0.05}, 16011), ("transformer", {"mesh_window": 0.3, "mesh_coil": 0.3}, 47760),
    ("round_wire", {"mesh_wire": 0.05}, 84009), ("spm_outer", {"poles": 1000}, 834616),
    ("spm", {"stator_or": 1000}, 1176373), ("spm_outer", {"gap": 0.02}, 891974),
]


@pytest.mark.parametrize("name,params,actual", MEASURED, ids=[f"{n}-{p}" for n, p, _ in MEASURED])
def test_estimate_is_within_the_stated_spread_of_femm(name, params, actual):
    est = mesh_estimate.estimate(name, params)["elements"]
    assert 1 / mesh_estimate.SPREAD <= est / actual <= mesh_estimate.SPREAD, (est, actual)


def test_the_threshold_separates_the_measured_cases():
    """Every measured model above 400k elements warns, none below 30k does."""
    for name, params, actual in MEASURED:
        large = templates.mesh_check(name, params)["large"]
        if actual > 400_000:
            assert large, (name, params)
        if actual < 30_000:
            assert not large, (name, params)


def test_mesh_check_warning_and_build_metadata():
    ok = templates.mesh_check("spm", {})
    assert ok["warning"] is None and ok["threshold"] == mesh_estimate.LARGE_MESH and ok["regions"]
    big = templates.mesh_check("spm", {"stator_or": 1000})
    assert big["large"] and "mesh elements estimated" in big["warning"] and "M-19 14 mil" in big["warning"]
    meta = templates.build(Rec(), "spm", "m/x.fem", stator_or=1000)
    assert meta["mesh_estimate"]["warning"] == big["warning"] and meta["warnings"] == [big["warning"]]
    meta = templates.build(Rec(), "spm", "m/x.fem")
    assert meta["mesh_estimate"]["elements"] == ok["elements"] and "warnings" not in meta
    with pytest.raises(templates.TemplateInputError):           # invalid input is still refused by validate
        templates.mesh_check("spm", {"gap": -1})


def test_a_failing_estimate_never_stops_a_build(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("estimator bug")

    monkeypatch.setattr(mesh_estimate, "estimate", boom)
    meta = templates.build(Rec(), "ccore", "m/x.fem")
    assert meta["mesh_estimate"]["elements"] is None and "estimator bug" in meta["mesh_estimate"]["error"]


def test_thin_sum_sees_a_narrow_strip_but_not_corners():
    # a 10 x 0.1 strip with mesh size 1: narrow along both long sides; a 10 x 10 square: no narrow place
    def sq(w, h):
        return [(0.0, 0.0), (w, 0.0), (w, h), (0.0, h)]

    def sampled(poly, step=0.05):
        out = []
        for (x0, y0), (x1, y1) in zip(poly, poly[1:] + poly[:1]):
            n = max(1, int(round(((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5 / step)))
            out += [(x0 + (x1 - x0) * k / n, y0 + (y1 - y0) * k / n) for k in range(n)]
        return out

    v = sampled(sq(10.0, 0.1))
    thin, w = mesh_estimate._thin_sum(v, [list(range(len(v)))], 1.0)
    assert w == pytest.approx(0.1, rel=1e-6)
    # both long sides, less about h / 2 at each end where the far side is within h along the outline
    assert thin == pytest.approx(2 * (10 - 0.9) * (1 / 0.1 - 1), rel=0.05)
    v = sampled(sq(10.0, 10.0))
    thin, w = mesh_estimate._thin_sum(v, [list(range(len(v)))], 1.0)
    assert thin < 3 and w > 0.5            # only a little leaks in at the four right-angled corners


def test_recorder_draws_abc_shells_and_tracks_smartmesh():
    rec = mesh_estimate._Recorder()
    rec.call("mi_probdef", 0, "millimeters", "planar", 1e-8, 1, 30)
    rec.call("mi_smartmesh", 0)
    rec.call("mi_makeABC", 7, 100.0, 0, 0, 0)
    assert not rec.smartmesh and len(rec.arcs) == 16 and sum(lab["shell"] for lab in rec.labels) == 7
    radii = sorted({round(abs(x), 6) for x, y in rec.nodes})
    assert radii[0] == 100.0 and radii[-1] == pytest.approx(110.0)        # R .. 1.1 R (measured)
