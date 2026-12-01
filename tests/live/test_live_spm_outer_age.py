"""Live acceptance of the outer-rotor air-gap element (spm_outer default: rotor on the OUTER side of
'AGE', experiments with gap_side='outer'), against the same machine by rotate-and-remesh.

pytest -m live tests/live/test_live_spm_outer_age.py [-s prints the measured table]

(a) cogging over one period by the air-gap element and by rotate-and-remesh, both with a 0.2 mm gap
    mesh (rotate-and-remesh at the default 0.35 mm is re-meshing noise: 27-29 % off, its own virtual-work
    check FAILs): peak to peak within 3 %, the same waveform; the air-gap-element run at the default
    mesh within 5 % of the 0.2 mm one and without FAIL; (b) mean torque at id = 0, iq = 10 A over one
    electrical period vs 3/2 p (psi_d i_q - psi_q i_d) from the FEM flux linkages within 3 %, and vs the
    rotate-and-remesh mean within 3 %; (c) the animation turns the rotor (outer) side: at open circuit
    the |B| of the rotor-side elements, which move with the rotor, stays put frame to frame while the
    stator teeth see the magnets pass.
"""
import math

import numpy as np
import pytest

from femm_agent import animation, experiments as ex, ipc, templates

pytestmark = pytest.mark.live

RESULTS: dict = {}


@pytest.fixture(scope="module")
def link(femm_install):
    lk = ipc.launch(femm_install, port=ipc.pick_free_port(49760))
    yield lk
    lk.close()


@pytest.fixture(scope="module", autouse=True)
def table():
    yield
    if RESULTS:
        print("\n\nmeasured (tests/live/test_live_spm_outer_age.py)")
        for k, v in RESULTS.items():
            print(f"| {k} | {v:.6g} |" if isinstance(v, float) else f"| {k} | {v} |")


@pytest.fixture(scope="module")
def models(link, tmp_path_factory):
    out = {}
    for tag, params in (("age", {}), ("rotate", {"rotor_method": "rotate"}), ("age_fine", {"mesh_gap": 0.2}),
                        ("rotate_fine", {"rotor_method": "rotate", "mesh_gap": 0.2})):
        d = tmp_path_factory.mktemp(f"spm_outer_{tag}")
        path = (d / f"{tag}.fem").as_posix()
        meta = templates.build(link, "spm_outer", path, **params)
        rot = ({"method": "age", "gap_boundary": meta["air_gap_boundary"], "gap_side": meta["air_gap_rotor_side"]}
               if meta["rotor_method"] == "age" else {"method": "rotate", "torque_groups": meta["torque_groups"]})
        out[tag] = {"meta": meta, "path": path, "rot": rot, "common": {"out_dir": d / "exp", "restore_path": path}}
    assert out["age"]["meta"]["air_gap_rotor_side"] == "outer"
    return out


def _open(link, m):
    link.call("opendocument", m["path"])         # each experiment works on the document that is open


def _cogging(link, m, steps=31):
    _open(link, m)
    meta = m["meta"]
    return ex.cogging(link, meta["rotate_groups"], slots=meta["slots"], poles=meta["poles"], steps=steps,
                      **m["rot"], **m["common"])


def test_a_cogging_age_vs_rotate(link, models):
    r_def = _cogging(link, models["age"])
    r_age = _cogging(link, models["age_fine"])
    r_rot = _cogging(link, models["rotate_fine"])
    r_rot_def = _cogging(link, models["rotate"])
    pp_def, pp_rot_def = r_def["summary"]["peak_to_peak_Nm"], r_rot_def["summary"]["peak_to_peak_Nm"]
    pp_age, pp_rot = r_age["summary"]["peak_to_peak_Nm"], r_rot["summary"]["peak_to_peak_Nm"]
    t_age = np.array([row[1] for row in r_age["rows"]])
    t_rot = np.array([row[1] for row in r_rot["rows"]])
    rms = float(np.sqrt(np.mean((t_age - t_rot) ** 2)) / pp_rot)
    chk = {c["name"]: c for c in r_age["health"]}
    vw = np.array([row[2] for row in r_def["rows"]])[1:-1]
    t_def = np.array([row[1] for row in r_def["rows"]])
    RESULTS.update({"a_pp_age_0.2mm_Nm": pp_age, "a_pp_rotate_0.2mm_Nm": pp_rot,
                    "a_pp_age/rotate-1 (0.2 mm)": pp_age / pp_rot - 1, "a_rms(age-rotate)/pp (0.2 mm)": rms,
                    "a_pp_age_default_Nm": pp_def, "a_pp_rotate_default_Nm": pp_rot_def,
                    "a_pp_age_default/age_0.2mm-1": pp_def / pp_age - 1,
                    "a_age_default_rms(T-VW)/pp": float(np.sqrt(np.mean((t_def[1:-1] - vw) ** 2)) / pp_def),
                    "a_age_default_verdict": r_def["health_summary"]["verdict"],
                    "a_age_0.2mm_verdict": r_age["health_summary"]["verdict"],
                    "a_rotate_0.2mm_verdict": r_rot["health_summary"]["verdict"],
                    "a_rotate_default_verdict": r_rot_def["health_summary"]["verdict"],
                    "a_rotate_default_failing": ",".join(r_rot_def["health_summary"]["failing"]),
                    "a_age_zero_mean": chk["cogging_zero_mean"]["value"]})
    assert abs(pp_age / pp_rot - 1) <= 0.03, (pp_age, pp_rot)
    assert np.corrcoef(t_age, t_rot)[0, 1] > 0.99               # same waveform, same sign
    assert abs(pp_def / pp_age - 1) <= 0.05
    for r in (r_def, r_age):
        assert r["health_summary"]["verdict"] != "FAIL", r["health_summary"]["failing"]


def test_b_mean_torque_age_vs_dq_and_rotate(link, models):
    means = {}
    for tag in ("age", "rotate"):
        m = models[tag]
        _open(link, m)
        meta = m["meta"]
        p = meta["pole_pairs"]
        r = ex.torque_vs_angle(link, meta["rotate_groups"], start=0.0, stop=360.0 / p, steps=73,
                               drive=dict(meta["drive"], id=0.0, iq=10.0), **m["rot"], **m["common"])
        cols = r["columns"]
        rows = r["rows"][:-1]
        t_fem = sum(x[cols.index("torque_Nm")] for x in rows) / len(rows)
        t_dq = sum(x[cols.index("torque_dq_Nm")] for x in rows) / len(rows)
        means[tag] = t_fem
        RESULTS.update({f"b_{tag}_T_fem_Nm": t_fem, f"b_{tag}_T_dq_Nm": t_dq, f"b_{tag}_rel_diff": t_fem / t_dq - 1,
                        f"b_{tag}_verdict": r["health_summary"]["verdict"]})
        if tag == "age":
            assert t_dq > 1.0
            assert abs(t_fem / t_dq - 1) < 0.03, (t_fem, t_dq)
    RESULTS["b_age/rotate-1"] = means["age"] / means["rotate"] - 1
    assert abs(means["age"] / means["rotate"] - 1) < 0.03


def test_c_animation_turns_the_outer_side(link, models):
    m = models["age"]
    _open(link, m)
    meta = m["meta"]
    period_e = 360.0 / meta["pole_pairs"]
    got = animation.rotation_frames(link, animation.frame_angles(0, period_e, 4), meta["rotate_groups"],
                                    method="age", gap_boundary="AGE", gap_side=meta["air_gap_rotor_side"],
                                    zero_currents=True, **m["common"])
    fr = got["frames"]
    r_split = 0.5 * (meta["radii_mm"]["age_inner"] + meta["radii_mm"]["age_outer"])
    n0 = fr[0]["nodes"]
    r0 = np.hypot(n0[:, 0], n0[:, 1])
    outer, inner = r0 > r_split, r0 < r_split
    k = 1
    ang = fr[k]["angle"]
    # display: outer (rotor) nodes turned by the angle, inner (stator) nodes unchanged
    turned = animation._rotate(n0[outer], ang, (0.0, 0.0))
    assert np.allclose(fr[k]["nodes"][outer], turned) and np.allclose(fr[k]["nodes"][inner], n0[inner])
    # physics: elements on the rotor side keep their |B| (they move with the rotor), the stator teeth do not
    cen = n0[fr[0]["tri"]].mean(axis=1)
    rc = np.hypot(cen[:, 0], cen[:, 1])
    b0, b1 = fr[0]["B"], fr[k]["B"]
    rotor = (rc > meta["radii_mm"]["magnet_inner"]) & (rc < meta["radii_mm"]["outer"])
    stator = (rc > meta["radii_mm"]["bore"] - 3.0) & (rc < meta["radii_mm"]["bore"])
    ch_rotor = float(np.mean(np.abs(b1[rotor] - b0[rotor])) / np.mean(b0[rotor]))
    ch_stator = float(np.mean(np.abs(b1[stator] - b0[stator])) / np.mean(b0[stator]))
    RESULTS.update({"c_frame_angle_deg": ang, "c_rel_change_B_rotor_side": ch_rotor,
                    "c_rel_change_B_stator_teeth": ch_stator})
    assert ch_rotor < 0.25 * ch_stator, (ch_rotor, ch_stator)
    tq = [f["torque"] for f in fr]
    assert all(t is not None for t in tq)
