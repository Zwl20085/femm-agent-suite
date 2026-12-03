"""Golden bundles: the manifest's SHA-256 matches every golden file, the writers still produce the same
bytes (a format change must come with regenerated goldens and a schema bump), and the goldens decode
to the values the generator states."""
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pytest

from femm_agent.studio.protocol import SCHEMA_VERSION, bundle
from femm_agent.studio.protocol.fields import read_field, read_table

ROOT = Path(__file__).resolve().parents[1]
GOLDENS = ROOT / "tests" / "goldens"
sys.path.insert(0, str(ROOT / "tests" / "tools"))
import regenerate_goldens  # noqa: E402

pytestmark = pytest.mark.unit


def test_manifest_hashes_match_the_files():
    m = json.loads((GOLDENS / "manifest.json").read_text(encoding="utf-8"))
    assert m["generator"] == "tests/tools/regenerate_goldens.py"
    assert m["format_version"] == bundle.FORMAT_VERSION and m["schema_version"] == SCHEMA_VERSION
    assert set(m["files"]) == {"field_small.hpb", "table_small.hpb", "expect.json", "output_small.json"}
    for name, digest in m["files"].items():
        assert hashlib.sha256((GOLDENS / name).read_bytes()).hexdigest() == digest, name


def test_writers_reproduce_the_goldens_byte_for_byte():
    built = regenerate_goldens.build()
    for name, data in built.items():
        assert (GOLDENS / name).read_bytes() == data, (
            f"{name} differs from what the writer produces now: a format change bumps SCHEMA_VERSION and "
            "regenerates the goldens with tests/tools/regenerate_goldens.py (docs/dev/studio-architecture.md, Rules)")
    assert (GOLDENS / "manifest.json").read_bytes() == regenerate_goldens.manifest(built)


def test_golden_field_decodes_to_the_stated_field():
    fb = read_field(GOLDENS / "field_small.hpb")
    a = fb.arrays
    assert fb.meta.n_nodes == 12 and fb.meta.n_elements == 12 and fb.meta.synthetic
    # node k sits at (k % 4, k // 4) mm and A = (x^2 - x y + 2 y) / 1024 there (exact in float32)
    k = np.arange(12)
    np.testing.assert_array_equal(a["nodes"], np.column_stack([k % 4, k // 4]).astype(np.float32))
    x, y = (k % 4).astype(float), (k // 4).astype(float)
    np.testing.assert_array_equal(a["A"], ((x * x - x * y + 2 * y) / 1024).astype(np.float32))
    # B against the gradient of the linear interpolant on each triangle, solved here in float64. Two error
    # sources: float32 storage of B (relative 2**-24 = 6e-8; rtol 1e-6 is a 16x margin), and the float64
    # solve itself, which leaves ~1e-16 x |B| where the exact component is zero (seen in CI on Linux:
    # 4.1e-17 T against a stored 0.0); |B| <= 3 T here, so atol 1e-12 T is a margin of > 1000 on that
    p = a["nodes"].astype(float) * 1e-3
    t = a["triangles"].astype(int)
    av = a["A"].astype(float)
    e1, e2 = p[t[:, 1]] - p[t[:, 0]], p[t[:, 2]] - p[t[:, 0]]
    d1, d2 = av[t[:, 1]] - av[t[:, 0]], av[t[:, 2]] - av[t[:, 0]]
    grad = np.linalg.solve(np.stack([e1, e2], 1), np.stack([d1, d2], 1)[..., None])[..., 0]
    np.testing.assert_allclose(a["B"], np.column_stack([grad[:, 1], -grad[:, 0]]), rtol=1e-6, atol=1e-12)
    assert [b.material for b in fb.meta.blocks] == ["Steel", "Copper"]
    np.testing.assert_array_equal(a["block"], [0] * 6 + [1] * 6)


def test_golden_table_keeps_non_numbers_as_nan():
    tb = read_table(GOLDENS / "table_small.hpb")
    assert [c.name for c in tb.columns] == ["angle_deg", "torque_Nm", "flag"] and tb.columns[1].unit == "N*m"
    np.testing.assert_array_equal(tb.data[:, :2], [[0, 0.5], [7.5, -0.25], [15, 0.125], [22.5, 1 / 1024]])
    assert tb.data[0, 2] == 1 and np.isnan(tb.data[1, 2]) and np.isnan(tb.data[2, 2]) and tb.data[3, 2] == 2
    # schema 1.2: the text cell is kept in meta.text_columns, the missing one is not text
    assert tb.meta["text_columns"] == {"flag": {"categories": ["text"], "codes": [-1, -1, 0, -1]}}
    assert tb.text == {"flag": [None, None, "text", None]}


def test_check_mode_reports_up_to_date():
    assert regenerate_goldens.main(["--check"]) == 0
