"""Live FEMM 5 (marker ``live``): one template job end to end through the femm5 adapter.

    .venv\\Scripts\\python -m pytest -m live -s tests/live

Needs FEMM 5 (FEMM_DIR or a default install) and femm_agent. Checks that the field bundle built from the
.ans agrees with the old PNG path (``field_snapshot`` B_max_T, from ``mo_getallb``), and that a
calculation's table bundle has every row.
"""
import time

import numpy as np
import pytest

pytestmark = pytest.mark.live

femm5 = pytest.importorskip("femm_agent.studio.backends.femm5.backend")


@pytest.fixture(scope="module")
def femm():
    if not femm5.femm_installed():
        pytest.skip("FEMM 5 is not installed (set FEMM_DIR to its bin folder)")


def test_spm_job_field_bundle_matches_the_png_path(femm, tmp_path):
    from femm_agent.studio.app import Studio
    from femm_agent.studio.protocol.fields import read_field, read_table
    from femm_agent.studio.protocol.schema import JobResult, OutputData

    st = Studio(tmp_path / "w")
    try:
        jid = st.submit("spm", {}, [{"id": "cogging", "options": {"steps": 13}}])["job"]["id"]
        t0 = time.time()
        while not st.get(jid).terminal:
            assert time.time() - t0 < 900
            time.sleep(0.5)
        job = st.get(jid)
        res = job.result
        JobResult.from_dict(res)
        assert job.state == "done" and "field_bundle" not in res["errors"], (job.error, res["errors"])
        fb = read_field(job.dir / res["field_bundle"])
        png_bmax = res["field"]["B_max_T"]
        # the .ans stores A with FEMM's printed digits; femm-agent-suite docs/femm5-facts.md records that
        # curl A from the .ans matches mo_getallb "to print precision". 1e-3 relative is an allowance for
        # that print precision plus float32 storage (6e-8); tighten it once a live run has measured it.
        assert fb.meta.B_max_T == pytest.approx(png_bmax, rel=1e-3)
        assert fb.meta.n_elements == res["field"]["elements"] and fb.meta.n_nodes == res["field"]["nodes"]
        assert "A" in fb.arrays and fb.meta.problem_type == "planar"
        b = np.hypot(*fb.arrays["B"].astype(float).T)
        assert b.max() == pytest.approx(fb.meta.B_max_T, rel=1e-7)
        info = res["field"]["bundle_info"]
        print(f"LIVE .ans -> bundle: {info['total_s']} s (parse {info['parse_s']} s, write {info['write_s']} s), "
              f"{info['elements']} elements, {info['bytes']} bytes; |B| max bundle {fb.meta.B_max_T:.6g} T, "
              f"PNG path {png_bmax:.6g} T")
        tab = read_table(job.dir / res["tables"]["cogging"]["path"])
        assert tab.data.shape[0] == 13 and tab.columns[0].unit == "deg"
        od = OutputData.from_dict(__import__("json").loads((job.dir / res["output_data"]).read_text(encoding="utf-8")))
        assert od.row("field.B_max_T").value == pytest.approx(png_bmax)
    finally:
        st.shutdown()
