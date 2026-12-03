"""Live FEMM 5 (marker ``live``): the Output Data sheet of real jobs, cross-checked.

    set FEMM_DIR=<FEMM 5 bin folder>
    .venv\\Scripts\\python -m pytest -m live -s tests/live/test_live_studio_output.py

SPM and IPM jobs with cogging, back-EMF and Ld / Lq (+ torque vs angle on the IPM), and a C-core job with
a coil current. Every row is finite and has a unit from the whitelist and a source of the vocabulary; the
sheet's numbers are checked against independent reads (see each test). ``-s`` prints the IPM sheet.
"""
import json
import math
import time

import numpy as np
import pytest

pytestmark = pytest.mark.live

femm5 = pytest.importorskip("femm_agent.studio.backends.femm5.backend")


@pytest.fixture(scope="module")
def studio(tmp_path_factory):
    if not femm5.femm_installed():
        pytest.skip("FEMM 5 is not installed (set FEMM_DIR to its bin folder)")
    from femm_agent.studio.app import Studio

    st = Studio(tmp_path_factory.mktemp("live_output"))
    yield st
    st.shutdown()


def run(st, template, exps):
    jid = st.submit(template, {}, exps)["job"]["id"]
    t0 = time.time()
    while not st.get(jid).terminal:
        assert time.time() - t0 < 1800
        time.sleep(0.5)
    job = st.get(jid)
    assert job.state == "done", (job.error, job.result and job.result["errors"])
    from femm_agent.studio.protocol.schema import OutputData

    od = OutputData.from_dict(json.loads((job.dir / job.result["output_data"]).read_text(encoding="utf-8")))
    return job, od


def check_rows(od):
    from femm_agent.studio.backends.output_rules import UNITS
    from femm_agent.studio.protocol.schema import OUTPUT_SOURCE

    n = 0
    for g in od.groups:
        for r in g.rows:
            n += 1
            assert r.unit in UNITS, r
            assert OUTPUT_SOURCE.match(r.source), r
            if r.source == "derived":
                assert r.formula, r
            if isinstance(r.value, float):
                assert math.isfinite(r.value), r
    return n


def psi_from_bundle(job, circuit):
    """Flux linkage of a circuit from the field bundle alone (planar): psi = L sum_labels N_l / S_l int_{S_l} A dS,
    A linear on each triangle (int = area x mean nodal A), coordinates mm -> m, depth L from the bundle meta."""
    from femm_agent.studio.protocol.fields import read_field

    fb = read_field(job.dir / job.result["field_bundle"])
    a = fb.arrays
    p = a["nodes"].astype(float) * 1e-3
    t = a["triangles"].astype(np.int64)
    A = a["A"].astype(float)
    area = 0.5 * np.abs((p[t[:, 1], 0] - p[t[:, 0], 0]) * (p[t[:, 2], 1] - p[t[:, 0], 1])
                        - (p[t[:, 2], 0] - p[t[:, 0], 0]) * (p[t[:, 1], 1] - p[t[:, 0], 1]))
    ia = area * A[t].mean(axis=1)
    depth_m = fb.meta.depth * 1e-3
    psi = 0.0
    for b in fb.meta.blocks:
        if b.circuit != circuit or not b.turns:
            continue
        sel = a["block"] == b.index
        psi += b.turns * ia[sel].sum() / area[sel].sum()
    return depth_m * psi


def common_checks(job, od, circuits):
    res = job.result
    n = check_rows(od)
    assert n > 40
    # |B| max: field bundle (curl of the .ans A, float32) against mo_getallb of the health check. Measured 2026-12-02 on
    # build 06Oct2026: relative difference 2.2e-9 (spm), 1.7e-8 (ipm); 1e-6 = 16 x float32 storage (6e-8).
    bb, bh = od.row("field.B_max_T").value, od.row("health.B_max_T").value
    print(f"\n  |B| max: bundle {bb:.10g} T, mo_getallb {bh:.10g} T, rel diff {abs(bb - bh) / bh:.2e}")
    assert bb == pytest.approx(bh, rel=1e-6)
    peaks = [r.value for g in od.groups for r in g.rows if r.key.startswith("field.region.") and r.key.endswith("peak_T")]
    assert peaks and max(peaks) <= bb * (1 + 1e-12)        # a region's elements are a subset of the bundle's
    # flux linkage rows against the field bundle (independent of mo_getcircuitproperties). Measured 2026-12-02: at most
    # 3.1e-9 of the largest |psi| (spm, ipm); 1e-6 is a margin of 300 that still covers float32 A (6e-8 relative)
    big = max(abs(od.row(f"solve.circuit.{c}.flux").value) for c in circuits)
    for c in circuits:
        sheet = od.row(f"solve.circuit.{c}.flux").value
        indep = psi_from_bundle(job, c)
        print(f"  psi {c}: sheet {sheet:.9g} Wb, from the bundle {indep:.9g} Wb, diff / max|psi| {abs(sheet - indep) / big:.2e}")
        assert sheet == pytest.approx(indep, abs=1e-6 * big), c
    # the torque at the built position against the first row (angle 0) of the cogging table, an independent solve
    # of the same position with zero current. Measured 2026-12-02: equal to all 9 printed digits (spm rotate route, ipm
    # air-gap element); 1e-7 relative + 1e-12 N*m allows a re-mesh to move the last digits
    tab = np.asarray(res["experiments"]["cogging"]["rows"], dtype=float)
    cols = res["experiments"]["cogging"]["columns"]
    t0 = tab[0, cols.index("cogging_torque_Nm")]
    assert tab[0, cols.index("angle_deg")] == 0.0
    currents = [od.row(f"solve.circuit.{c}.current").value for c in circuits]
    if all(i == 0 for i in currents):
        print(f"  torque: sheet {od.row('solve.torque_Nm').value:.9g} N*m, cogging row 0 {t0:.9g} N*m")
        assert od.row("solve.torque_Nm").value == pytest.approx(t0, rel=1e-7, abs=1e-12)
    # back-EMF THD in the sheet is the summary's fraction x 100
    s = res["experiments"]["back_emf"]["summary"]
    assert od.row(f"back_emf.emf_thd.{circuits[0]}").value == pytest.approx(100 * s["emf_thd"][circuits[0]], rel=1e-12)
    return n


def test_spm_sheet(studio):
    job, od = run(studio, "spm", [{"id": "cogging", "options": {"steps": 13}}, {"id": "back_emf", "options": {"steps": 12}},
                                  {"id": "inductance_dq", "options": {}}])
    n = common_checks(job, od, ["A", "B", "C"])
    print(f"\nLIVE spm sheet: {n} rows, empty groups {[e.id for e in od.empty_groups]}")


def test_ipm_sheet(studio):
    job, od = run(studio, "ipm", [{"id": "cogging", "options": {"steps": 13}}, {"id": "back_emf", "options": {"steps": 12}},
                                  {"id": "inductance_dq", "options": {}}, {"id": "torque_vs_angle", "options": {"steps": 4}}])
    n = common_checks(job, od, ["A", "B", "C"])
    print(f"\nLIVE ipm sheet ({n} rows), job {job.id}:")
    for g in od.groups:
        print(f"== {g.title}")
        for r in g.rows:
            v = f"{r.value:.6g}" if isinstance(r.value, float) else str(r.value)
            extra = f" [{r.formula}]" if r.formula else ""
            print(f"   {r.label} = {v} {r.unit}  ({r.source}{', ' + r.verdict if r.verdict else ''}){extra}")
    for e in od.empty_groups:
        print(f"== {e.title}: empty; would be filled by {[c['title'] for c in e.calculations] or 'no offered calculation'}")


def test_ccore_resistance_and_copper_loss(studio):
    """A coil with current at DC: R = V / I from mo_getcircuitproperties, and the sum of I^2 R over circuits equals
    the block integral 4 (resistive loss) over all blocks (femm-agent-suite docs/femm5-facts.md, sector table:
    3.44828 W = 3/2 x 10^2 x 0.0229885 ohm, equal to all printed digits)."""
    job, od = run(studio, "ccore", [])
    check_rows(od)
    i = od.row("solve.circuit.coil.current").value
    assert i != 0
    r = od.row("derived.circuit.coil.R_dc")
    loss = od.row("solve.resistive_loss_W")
    assert r is not None and r.value > 0, od.row("solve.circuit.coil.voltage")
    # measured 2026-12-02 (build 06Oct2026): 0.3831417624521073 W vs 0.38314176245210685 W, 1e-15 relative;
    # 1e-9 leaves room for the printed digits of the engine's reply on another model
    assert od.row("derived.P_cu_total").value == pytest.approx(loss.value, rel=1e-9)
    assert od.row("derived.P_cu_total").value == pytest.approx(i * i * r.value, rel=1e-12)
    print(f"\nLIVE ccore: I {i} A, R {r.value} ohm, sum I^2 R {od.row('derived.P_cu_total').value} W, "
          f"block integral 4 {loss.value} W")
