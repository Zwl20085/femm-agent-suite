"""Offline tests for the FEMM text-file parser (femm_agent.femfile)."""
from pathlib import Path

import pytest

from femm_agent import femfile

FIX = Path(__file__).parent / "fixtures"

# a hand-written miniature solution: 1 material, 1 boundary, 1 circuit, 4 nodes, 2 elements
MINI_ANS = """[Format]      =  4.0
[Frequency]   =  0
[Precision]   =  1e-08
[MinAngle]    =  30
[Depth]       =  10
[LengthUnits] =  millimeters
[ProblemType] =  planar
[Coordinates] =  cartesian
[Comment]     =  "mini"
[PointProps]   = 0
[BdryProps]   = 1
  <BeginBdry>
    <BdryName> = "A=0"
    <BdryType> = 0
  <EndBdry>
[BlockProps]  = 1
  <BeginBlock>
    <BlockName> = "Steel"
    <Mu_x> = 1
    <Mu_y> = 1
    <H_c> = 0
    <BHPoints> = 2
      0\t0
      1.5\t1000
  <EndBlock>
[CircuitProps]  = 1
  <BeginCircuit>
    <CircuitName> = "coil"
    <TotalAmps_re> = 2
    <TotalAmps_im> = 0
    <CircuitType> = 1
  <EndCircuit>
[NumPoints] = 4
0\t0\t0\t0
1\t0\t0\t0
1\t1\t0\t0
0\t1\t0\t1
[NumSegments] = 1
0\t1\t-1\t1\t0\t0
[NumArcSegments] = 1
2\t3\t90\t5\t0\t0\t0\t0
[NumHoles] = 0
[NumBlockLabels] = 1
0.5\t0.5\t1\t0\t1\t30\t2\t10\t0
[Solution]
4
0\t0\t0
1\t0\t0.001
1\t1\t0.002
0\t1\t0.001
2
0\t1\t2\t0\t0\t-1\t-1\t0
0\t2\t3\t0\t-1\t-1\t-1\t0
1
0\t1
0
0
"""

MINI_FEE = """[Format] = 1
[LengthUnits] = centimeters
[ProblemType] = planar
[BlockProps] = 1
  <BeginBlock>
    <BlockName> = "air"
    <ex> = 1
    <ey> = 1
    <qv> = 0
  <EndBlock>
[ConductorProps] = 1
  <BeginConductor>
    <ConductorName> = "one"
    <Vc> = 1
    <qc> = 0
    <ConductorType> = 1
  <EndConductor>
[NumPoints] = 1
0\t0\t0\t0\t0
[NumSegments] = 0
[NumArcSegments] = 0
[NumHoles] = 0
[NumBlockLabels] = 1
0.5\t0.5\t1\t0\t0\t0
"""


def test_parse_fixture_ccore():
    m = femfile.parse_file(FIX / "ccore.fem")
    s = m.summary()
    assert s["physics"] == "magnetics" and s["problem_type"] == "planar"
    assert s["problem"]["LengthUnits"] == "millimeters" and s["problem"]["Depth"] == 20
    assert set(s["materials_used"]) >= {"Air", "Copper", "Linear iron mu2000"}
    assert [c["name"] for c in s["circuits"]] == ["coil"]
    coil = s["circuits"][0]
    assert coil["type_name"] == "series" and coil["labels"] == 2 and coil["turns"] == 0  # +200 and -200 turns
    assert "1" in s["groups"] and s["groups"]["1"]["labels"] == 1
    bb = s["bounding_box"]
    assert bb["xmax"] - bb["xmin"] > 300  # the mi_makeABC shells (R = 3 x 60 mm)


def test_parse_fixture_spm_age():
    s = femfile.summarize_file(FIX / "spm_age.fem")
    names = {b["name"]: b for b in s["boundaries"]}
    assert names["AGE"]["type"] == 6 and names["AGE"]["type_name"] == "periodic air gap"
    assert names["AGE"]["segments"] == 4
    assert len(s["magnets"]) == 4 and all(m["material"] == "N42" for m in s["magnets"])
    mats = {m["name"]: m for m in s["materials"]}
    assert mats["M-19 14 mil"]["nonlinear"] is True and mats["N42"]["magnet"] is True
    assert sorted(c["name"] for c in s["circuits"]) == ["A", "B", "C"]
    assert all(c["labels"] == 4 for c in s["circuits"])
    # the <No Mesh> label in the AGE annulus is written as a hole
    assert s["counts"]["block_labels"] == 20 and s["counts"]["holes"] == 1


def test_parse_mini_solution():
    m = femfile.parse_text(MINI_ANS, path="mini.ans", ext=".ans")
    assert m.physics == "magnetics"
    mat = m.materials()[0]
    assert mat["BHPoints_data"] == [[0.0, 0.0], [1.5, 1000.0]]
    lab = m.block_labels()[0]
    assert lab["material"] == "Steel" and lab["circuit"] == "coil" and lab["magdir"] == 30
    assert lab["group"] == 2 and lab["turns"] == 10 and lab["external"] is False
    assert m.nodes().shape == (4, 3) and m.elements().shape == (2, 8)
    assert list(m.element_labels()) == [0, 0]
    assert m.element_materials() == ["Steel", "Steel"]
    assert m.element_areas().tolist() == pytest.approx([0.5, 0.5])
    # A = 0.001 * (x + y) Wb/m with x, y in mm -> Bx = dA/dy = 1 T, By = -dA/dx = -1 T
    b = m.element_b_planar()
    assert b.ravel().tolist() == pytest.approx([1.0, -1.0, 1.0, -1.0])
    s = m.summary()
    assert s["solution"]["nodes"] == 4 and s["solution"]["elements"] == 2
    assert s["boundaries"][0]["segments"] == 1
    # the arc from (1,1) to (0,1) spanning 90 deg CCW bulges above y = 1
    assert s["bounding_box"]["ymax"] > 1.1


def test_arc_geometry_helpers():
    cx, cy, r = femfile.arc_center((1, 0), (0, 1), 90)
    assert (cx, cy, r) == pytest.approx((0, 0, 1))
    pts = femfile._arc_samples((1, 0), (-1, 0), 180, 4)
    assert pts[2] == pytest.approx((0, 1))


def test_other_physics_and_paths():
    m = femfile.parse_text(MINI_FEE)
    assert m.physics == "electrostatics" and m.unit_to_m == 0.01
    s = m.summary()
    assert s["materials"][0]["eps_x"] == 1 and s["circuits"][0]["ConductorName"] == "one"
    assert m.block_labels()[0]["material"] == "air"
    assert femfile.solution_path("x/motor.fem").name == "motor.ans"
    assert femfile.solution_path("cap.fee").suffix == ".res"
    assert femfile.solution_path("h.feh").suffix == ".anh"


# ----------------------------------------------------------------------------- cached arrays, node-table reader

def test_solution_arrays_are_cached_read_only_and_rebuilt_on_new_rows():
    m = femfile.parse_text(MINI_ANS, path="mini.ans", ext=".ans")
    n1, e1 = m.nodes(), m.elements()
    assert m.nodes() is n1 and m.elements() is e1 and m.element_labels().base is e1   # built once
    with pytest.raises(ValueError):
        n1[0, 0] = 99.0                                  # read-only: a caller cannot corrupt the cache
    rows = [list(r) for r in m.solution["nodes"]]
    rows[0][2] = 0.5
    m.solution["nodes"] = rows                           # a new row list is a new table
    assert m.nodes() is not n1 and m.nodes()[0, 2] == 0.5


def test_read_solution_nodes_equals_full_parse(tmp_path):
    p = tmp_path / "mini.ans"
    p.write_text(MINI_ANS, encoding="utf-8")
    full = femfile.parse_file(p).nodes()
    fast = femfile.read_solution_nodes(p)
    assert fast.shape == full.shape == (4, 3) and fast.dtype == full.dtype
    assert fast.tobytes() == full.tobytes()              # bit-identical
    q = tmp_path / "model.fem"
    q.write_text(MINI_ANS.split("[Solution]")[0], encoding="utf-8")
    with pytest.raises(ValueError):
        femfile.read_solution_nodes(q)


def test_read_solution_nodes_stops_before_the_element_table(tmp_path):
    """A broken element table does not matter to the node reader (it is never read)."""
    head, sol = MINI_ANS.split("[Solution]")
    lines = sol.strip().splitlines()
    n = int(lines[0].split()[0])
    p = tmp_path / "broken.ans"
    p.write_text(head + "[Solution]\n" + "\n".join(lines[:n + 1]) + "\n999999\nnot numbers at all\n", encoding="utf-8")
    assert femfile.read_solution_nodes(p).tobytes() == femfile.parse_text(MINI_ANS, ext=".ans").nodes().tobytes()
