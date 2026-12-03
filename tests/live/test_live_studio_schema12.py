"""Live FEMM 5 (marker ``live``): schema 1.2 on real models.

    set FEMM_DIR=<FEMM 5 bin folder>
    .venv\\Scripts\\python -m pytest -m live tests/live/test_live_studio_schema12.py

Every femm5 template previews to a valid ModelView whose air gap is there exactly when the builder states
radii_mm; an IPM job's dq map and efficiency map tables carry their text columns, and the efficiency column is
in % in the bundle and the job result alike.
"""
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

    st = Studio(tmp_path_factory.mktemp("live_schema12"))
    yield st
    st.shutdown()


def test_every_template_previews_with_its_air_gap(studio):
    from femm_agent.studio.protocol.schema import ModelView

    names = [t["name"] for f in studio.backend.catalogue()["families"] for t in f["templates"]]
    assert len(names) >= 5
    seen = {}
    for name in names:
        pv = studio.preview(name, {})
        mv = ModelView.from_dict(pv["model_view"])
        radii = (pv["model_view"]["meta"] or {}).get("radii_mm")
        if mv.air_gap is None:
            assert not isinstance(radii, dict) or "bore" not in radii, name
        else:
            g = mv.air_gap
            assert g.unit == mv.geometry.units and 0 < g.inner < g.probe <= g.outer, (name, g)
            assert g.inner in radii.values() and g.outer in radii.values(), (name, g, radii)
        seen[name] = mv.air_gap is not None
    print(seen)
    assert seen["ipm"] and seen["spm_outer"] and not seen["ccore"]


def test_map_tables_carry_their_text_and_the_efficiency_in_percent(studio):
    from femm_agent.studio.protocol.fields import read_table

    exps = [{"id": "dq_map", "options": {"grid": 4}}, {"id": "efficiency_map", "options": {"grid": 4}}]   # 4: the smallest grid
    jid = studio.submit("ipm", {}, exps)["job"]["id"]
    t0 = time.time()
    while not studio.get(jid).terminal:
        assert time.time() - t0 < 1800
        time.sleep(0.5)
    job = studio.get(jid)
    assert job.state == "done" and job.result["errors"] == {}, (job.error, job.result and job.result["errors"])

    dq = read_table(job.dir / job.result["tables"]["dq_map"]["path"])
    kind = dq.text["kind"]
    assert set(kind) <= {"grid", "symmetry check"} and "grid" in kind
    j_id, j_iq = [c.name for c in dq.columns].index("id_A"), [c.name for c in dq.columns].index("iq_A")
    grid = dq.data[np.array(kind) == "grid"]
    # the grid rows form a full lattice; the check points are the rows off it
    assert len(grid) == len(set(grid[:, j_id])) * len(set(grid[:, j_iq]))

    eff = read_table(job.dir / job.result["tables"]["efficiency_map"]["path"])
    names = [c.name for c in eff.columns]
    col = eff.columns[names.index("efficiency")]
    assert (col.unit, col.quantity) == ("%", "efficiency")
    e = eff.data[:, names.index("efficiency")]
    e = e[np.isfinite(e)]
    assert len(e) and 1.0 < e.max() <= 100.0          # percent, not a fraction (a fraction would be <= 1)
    assert set(eff.text["region"]) - {None} <= {"MTPA", "FW", "MTPV"}
    # the job result's rows are the same converted rows as the bundle (the first row of each)
    first = job.result["experiments"]["efficiency_map"]["rows"][0][names.index("efficiency")]
    assert first == pytest.approx(eff.data[0, names.index("efficiency")], rel=1e-15) or (
        first is None and np.isnan(eff.data[0, names.index("efficiency")]))
