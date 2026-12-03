"""The FEMM 5 adapter's .ans -> field bundle step, offline, on a hand-written solution section appended to
the ccore fixture. This checks the adapter (columns, units, block table, absent A for axisymmetric), not
FEMM: the file format it relies on is the one femm_agent.femfile parses (femm-agent-suite
docs/femm5-facts.md, "Solution files")."""
import json
import re
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("femm_agent")

from femm_agent import femfile  # noqa: E402

from femm_agent.studio.backends.femm5.field import build_field_bundle  # noqa: E402
from femm_agent.studio.protocol.fields import read_field  # noqa: E402

FIX = Path(__file__).parent / "fixtures"
pytestmark = pytest.mark.unit

# a unit square in mm split into two triangles; A = -0.1 x + 0.5 y with x, y in metres, so
# B = (dA/dy, -dA/dx) = (0.5, 0.1) T in both elements
NODES = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]


def solution_text(labels=(0, 1), a_of=lambda x, y: -0.1 * x * 1e-3 + 0.5 * y * 1e-3) -> str:
    rows = [f"{x:.17g}\t{y:.17g}\t{a_of(x, y):.17g}\t0" for x, y in NODES]
    els = [f"0\t1\t2\t{labels[0]}\t-1\t-1\t-1\t0", f"0\t2\t3\t{labels[1]}\t-1\t-1\t-1\t0"]
    return "[Solution]\n4\n" + "\n".join(rows) + "\n2\n" + "\n".join(els) + "\n0\n0\n"


def make_ans(tmp_path: Path, problem: str = "planar", **kw) -> Path:
    text = (FIX / "ccore.fem").read_text(encoding="utf-8")
    if problem != "planar":
        text, n = re.subn(r"\[ProblemType\]\s*=\s*planar", f"[ProblemType] = {problem}", text)
        assert n == 1
    p = tmp_path / "m.ans"
    p.write_text(text + "\n" + solution_text(**kw), encoding="utf-8")
    return p


def test_planar_bundle_has_a_and_b_from_curl_a(tmp_path):
    ans = make_ans(tmp_path)
    info = build_field_bundle(ans, tmp_path / "field.hpb")
    fb = read_field(tmp_path / "field.hpb")
    a = fb.arrays
    np.testing.assert_array_equal(a["nodes"], np.asarray(NODES, dtype=np.float32))
    np.testing.assert_array_equal(a["triangles"], [[0, 1, 2], [0, 2, 3]])
    # B from the stated A, through float32 storage (relative 6e-8; 1e-6 is a 16x margin)
    np.testing.assert_allclose(a["B"], [[0.5, 0.1], [0.5, 0.1]], rtol=1e-6)
    np.testing.assert_allclose(a["A"], [-0.1 * x * 1e-3 + 0.5 * y * 1e-3 for x, y in NODES], rtol=1e-6, atol=1e-12)
    m = femfile.parse_file(ans)
    labs = m.block_labels()
    assert len(fb.meta.blocks) == len(labs) and [b.material for b in fb.meta.blocks] == [x["material"] for x in labs]
    np.testing.assert_array_equal(a["block"], [0, 1])
    assert fb.meta.length_unit == "mm" and fb.meta.problem_type == "planar" and fb.meta.absent == {}
    assert fb.meta.depth == pytest.approx(float(m.header["Depth"])) and not fb.meta.synthetic
    assert info["B_max_T"] == pytest.approx(np.hypot(0.5, 0.1), rel=1e-6) and info["elements"] == 2


def test_label_index_out_of_range_becomes_minus_one(tmp_path):
    ans = make_ans(tmp_path, labels=(0, 999))
    build_field_bundle(ans, tmp_path / "f.hpb")
    np.testing.assert_array_equal(read_field(tmp_path / "f.hpb").arrays["block"], [0, -1])


def test_axisymmetric_takes_b_from_the_engine_and_leaves_a_out(tmp_path):
    ans = make_ans(tmp_path, problem="axisymmetric")
    live = np.array([[0.3, -0.2], [0.1, 0.4]])
    build_field_bundle(ans, tmp_path / "f.hpb", live_b=lambda: live)
    fb = read_field(tmp_path / "f.hpb")
    assert "A" not in fb.arrays and "A" in fb.meta.absent and "not verified" in fb.meta.absent["A"]
    np.testing.assert_allclose(fb.arrays["B"], live, rtol=1e-6)
    assert fb.meta.depth is None
    with pytest.raises(ValueError, match="mo_getallb"):
        build_field_bundle(ans, tmp_path / "g.hpb")                       # no engine B: refused, not guessed
    with pytest.raises(ValueError, match="returned 1 elements"):
        build_field_bundle(ans, tmp_path / "h.hpb", live_b=lambda: live[:1])


def test_femm5_job_writes_the_field_bundle_and_output_data(tmp_path):
    """The whole FEMM 5 job pipeline with a fake engine that also writes a solution file: the field
    bundle is built from the .ans, its |B| max agrees with the PNG path's (mo_getallb of the fake:
    elements (0.5, 0.1) and (0.2, 0.3), max |B| = hypot(0.5, 0.1)), and Output Data is produced."""
    import time

    from test_studio import SPM_AGE, StudioFake

    from femm_agent.studio.app import Studio
    from femm_agent.studio.protocol.schema import JobResult, OutputData

    class AnsFake(StudioFake):
        def call(self, name, *args, timeout=None):
            if name == "mi_analyze" and self.saved:
                model = Path(self.saved[-1])
                text = model.read_text(encoding="utf-8")
                model.with_suffix(".ans").write_text(text + "\n" + solution_text(), encoding="utf-8")
            return super().call(name, *args, timeout=timeout)

    st = Studio(tmp_path / "w", engine_factory=lambda cwd: AnsFake(), femm_available=lambda: True)
    try:
        jid = st.submit("spm", SPM_AGE, [{"id": "cogging", "options": {"steps": 13}}])["job"]["id"]
        t0 = time.time()
        while not st.get(jid).terminal:
            assert time.time() - t0 < 60
            time.sleep(0.05)
        job = st.get(jid)
        res = job.result
        JobResult.from_dict(res)
        assert job.state == "done" and "field_bundle" not in res["errors"], res["errors"]
        fb = read_field(job.dir / res["field_bundle"])
        assert res["field"]["B_max_T"] == pytest.approx(np.hypot(0.5, 0.1))              # PNG path (mo_getallb)
        assert fb.meta.B_max_T == pytest.approx(res["field"]["B_max_T"], rel=1e-6)       # bundle (.ans curl A)
        assert len(fb.meta.blocks) == 20 and not fb.meta.synthetic
        tab = res["tables"]["cogging"]
        assert tab["rows"] == 13 and [c["unit"] for c in tab["columns"]][:2] == ["deg", "N*m"]
        od = OutputData.from_dict(json.loads((job.dir / res["output_data"]).read_text(encoding="utf-8")))
        assert od.backend == "femm5" and not od.synthetic
        assert od.row("field.B_max_T").value == pytest.approx(np.hypot(0.5, 0.1))
        assert od.row("model.slots").value == 12 and od.row("model.poles").value == 4
        assert od.row("cogging.option.steps").value == 13
    finally:
        st.shutdown()
