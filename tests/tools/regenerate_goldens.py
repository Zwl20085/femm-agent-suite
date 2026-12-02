"""Regenerate the golden bundles in tests/goldens/ and their SHA-256 manifest.

    .venv\\Scripts\\python tests\\tools\\regenerate_goldens.py          # rewrite goldens + manifest
    .venv\\Scripts\\python tests\\tools\\regenerate_goldens.py --check  # exit 1 if anything would change

The goldens are the cross-language contract: Python writes them through the real writer
(``protocol.fields.write_field`` / ``write_table``), tests/test_studio_goldens.py checks the bytes are
reproduced exactly, and tests/js/bundle.test.js decodes them in node. Every value is built from
integers and dyadic fractions with + - * / only (no transcendental functions), so the bytes are the
same on every platform. Never edit a golden by hand (docs/dev/studio-architecture.md, Rules); a commit that changes one
says so.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
GOLDENS = ROOT / "tests" / "goldens"
sys.path.insert(0, str(ROOT / "src"))

from femm_agent.studio.backends.base import build_output_data  # noqa: E402
from femm_agent.studio.protocol import bundle  # noqa: E402
from femm_agent.studio.protocol.fields import b_stats, field_arrays, read_table, write_field, write_table  # noqa: E402
from femm_agent.studio.protocol.schema import Block, Column, FieldSetMeta  # noqa: E402


def field_small() -> tuple[dict[str, np.ndarray], FieldSetMeta]:
    """A 4 x 3 node grid (mm), 12 counter-clockwise triangles, A = (x^2 - x y + 2 y) / 1024 Wb/m with x, y
    in mm, B = curl of the linear interpolant (coordinates in metres), two blocks."""
    xs, ys = np.arange(4.0), np.arange(3.0)
    X, Y = np.meshgrid(xs, ys, indexing="xy")
    nodes = np.column_stack([X.ravel(), Y.ravel()])                     # node k = (k % 4, k // 4)
    tri = []
    for j in range(2):
        for i in range(3):
            a, b = j * 4 + i, j * 4 + i + 1
            c, d = (j + 1) * 4 + i + 1, (j + 1) * 4 + i
            tri += [[a, b, c], [a, c, d]]
    tri = np.asarray(tri, dtype=np.int64)
    x, y = nodes[:, 0], nodes[:, 1]
    A = (x * x - x * y + 2.0 * y) / 1024.0
    p = nodes * 1e-3
    x0, y0 = p[tri[:, 0], 0], p[tri[:, 0], 1]
    x1, y1 = p[tri[:, 1], 0], p[tri[:, 1], 1]
    x2, y2 = p[tri[:, 2], 0], p[tri[:, 2], 1]
    a0, a1, a2 = A[tri[:, 0]], A[tri[:, 1]], A[tri[:, 2]]
    det = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
    dadx = ((a1 - a0) * (y2 - y0) - (a2 - a0) * (y1 - y0)) / det
    dady = ((a2 - a0) * (x1 - x0) - (a1 - a0) * (x2 - x0)) / det
    B = np.column_stack([dady, -dadx])
    block = np.where(np.arange(len(tri)) < 6, 0, 1)
    arrays = field_arrays(nodes, tri, B, block, A)
    bmax, bp99 = b_stats(arrays["B"])
    meta = FieldSetMeta(length_unit="mm", problem_type="planar", n_nodes=len(nodes), n_elements=len(tri),
                        blocks=(Block(0, "Steel", "steel", None, 1, None), Block(1, "Copper", "copper", "A", 3, 10.0)),
                        B_max_T=bmax, B_p99_T=bp99, source="golden: tests/tools/regenerate_goldens.py", synthetic=True,
                        depth=50.0, depth_unit="mm", notes=("golden test bundle",))
    return arrays, meta


def table_small() -> tuple[list[Column], list[list]]:
    cols = [Column("angle_deg", "deg", "rotor angle"), Column("torque_Nm", "N*m", "torque"),
            Column("flag", "", "")]
    # "flag" mixes numbers, a missing cell and a text (schema 1.2: text_columns.flag = categories ["text"],
    # codes [-1, -1, 0, -1])
    rows = [[0.0, 0.5, 1], [7.5, -0.25, None], [15.0, 0.125, "text"], [22.5, 1.0 / 1024, 2]]
    return cols, rows


def build() -> dict[str, bytes]:
    """{file name: bytes} of every golden, written through the real writers."""
    out: dict[str, bytes] = {}
    with tempfile.TemporaryDirectory() as d:
        arrays, meta = field_small()
        write_field(Path(d) / "field_small.hpb", arrays, meta)
        out["field_small.hpb"] = (Path(d) / "field_small.hpb").read_bytes()
        cols, rows = table_small()
        write_table(Path(d) / "table_small.hpb", "cogging", "Cogging torque (golden)", cols, rows,
                    source="golden", synthetic=True)
        out["table_small.hpb"] = (Path(d) / "table_small.hpb").read_bytes()
    # what the JS test checks the decoded arrays against: every value, as Python reads it back
    expect = {}
    for name in ("field_small.hpb", "table_small.hpb"):
        b = bundle.decode(out[name])
        expect[name] = {"kind": b.kind, "schema_version": b.schema_version, "data_start": b.data_start,
                        "meta": b.meta,
                        "arrays": {s.name: {"dtype": s.dtype, "shape": list(s.shape), "unit": s.unit,
                                            "quantity": s.quantity,
                                            "values": [None if isinstance(v, float) and v != v else v
                                                       for v in b.arrays[s.name].ravel().tolist()]}
                                   for s in b.specs}}
    # the text cells as the Python reader gives them (schema 1.2), keyed by column index like the JS tableText
    t = read_table(out["table_small.hpb"])
    names = [c.name for c in t.columns]
    expect["table_small.hpb"]["text"] = {str(names.index(k)): v for k, v in t.text.items()}
    out["expect.json"] = (json.dumps(expect, indent=1, sort_keys=True) + "\n").encode("utf-8")
    out["output_small.json"] = (json.dumps(output_small().to_dict(), indent=1, sort_keys=True) + "\n").encode("utf-8")
    return out


def output_small():
    """An OutputData document (schema 1.1) built and validated through the real builder: what the page's sheet
    tests (tests/js/sheet.test.js) read. Values are dyadic fractions (exact in binary)."""
    items = [
        ("torque", {"key": "cogging.peak_to_peak_Nm", "label": "cogging torque, peak to peak", "value": 0.375,
                    "unit": "N*m", "source": "calculation:cogging", "verdict": "PASS"}),
        ("flux_voltage", {"key": "solve.circuit.A.flux", "label": "circuit A: flux linkage", "value": 0.0625,
                          "unit": "Wb", "source": "solve", "verdict": "CHECK", "note": "mo_getcircuitproperties"}),
        ("losses", {"key": "derived.P_cu_total", "label": "copper loss, all circuits", "value": 3.5, "unit": "W",
                    "source": "derived", "formula": "sum over circuits of I^2 R", "verdict": "CHECK"}),
        ("winding", {"key": "derived.circuit.A.R_dc", "label": "circuit A: DC resistance", "value": 0.03125,
                     "unit": "ohm", "source": "derived", "formula": "R = V / I (magnetostatic solve, I != 0)"}),
        ("winding", {"key": "model.slots", "label": "slots", "value": 24, "source": "model"}),
        ("materials", {"key": "model.steel", "label": "steel", "value": "M-19 14 mil", "source": "model"}),
        ("mesh_solver", {"key": "field.elements", "label": "mesh elements", "value": 22418, "source": "mesh"}),
    ]
    hints = [{"id": "inductance", "title": "Inductances", "calculations": [{"id": "inductance_dq",
                                                                         "title": "Inductance Ld / Lq"}]}]
    return build_output_data("golden", "golden", True, items, hints)


def manifest(files: dict[str, bytes]) -> bytes:
    m = {"generator": "tests/tools/regenerate_goldens.py", "format_version": bundle.FORMAT_VERSION,
         "schema_version": json.loads(files["expect.json"])["field_small.hpb"]["schema_version"],
         "files": {k: hashlib.sha256(v).hexdigest() for k, v in sorted(files.items())}}
    return (json.dumps(m, indent=1, sort_keys=True) + "\n").encode("utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="report differences, write nothing")
    args = ap.parse_args(argv)
    files = build()
    files_all = {**files, "manifest.json": manifest(files)}
    changed = [k for k, v in files_all.items() if not (GOLDENS / k).is_file() or (GOLDENS / k).read_bytes() != v]
    if args.check:
        print("goldens up to date" if not changed else f"goldens differ: {changed}")
        return 1 if changed else 0
    GOLDENS.mkdir(parents=True, exist_ok=True)
    for k, v in files_all.items():
        (GOLDENS / k).write_bytes(v)
    print(f"wrote {sorted(files_all)}; changed: {changed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
