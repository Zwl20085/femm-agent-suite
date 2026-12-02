"""Schema 1.2: text cells of table bundles (meta.text_columns), the air gap in the ModelView and the job result,
and the efficiency column the femm5 backend states in percent."""
import json
import math

import numpy as np
import pytest

from femm_agent.studio.backends import air_gap as ag
from femm_agent.studio.backends.femm5 import backend as femm5
from femm_agent.studio.protocol import bundle, schema
from femm_agent.studio.protocol.fields import (MAX_TEXT_LENGTH, check_text_columns, read_table, text_columns,
                                        write_table)
from femm_agent.studio.protocol.schema import AirGap, Column, JobResult, ModelView, SchemaError

pytestmark = pytest.mark.unit


# ----------------------------------------------------------------------------- text columns

def test_text_columns_codes_and_categories_in_first_appearance_order():
    rows = [[0, 1, "grid"], [1, 2, "grid"], [2, None, "symmetry check"], [3, "x", 5.0]]
    tc, why = text_columns(["id_A", "v", "kind"], rows)
    assert why is None
    assert tc == {"v": {"categories": ["x"], "codes": [-1, -1, -1, 0]},
                  "kind": {"categories": ["grid", "symmetry check"], "codes": [0, 0, 1, -1]}}
    assert text_columns(["a"], [[1.0], [None]]) == ({}, None)          # no text, no entry


def test_write_and_read_a_table_with_text(tmp_path):
    cols = [Column("id_A", "A", "current"), Column("torque_Nm", "N*m", "torque"), Column("kind")]
    rows = [[-3, 1.5, "grid"], [0, 2.5, "grid"], [-6, -0.5, "symmetry check"]]
    write_table(tmp_path / "t.hpb", "dq_map", "dq map", cols, rows, "test", False)
    t = read_table(tmp_path / "t.hpb")
    assert np.isnan(t.data[:, 2]).all()
    assert t.text == {"kind": ["grid", "grid", "symmetry check"]}
    raw = json.loads((tmp_path / "t.hpb").read_bytes()[12:12 + int.from_bytes((tmp_path / "t.hpb").read_bytes()[8:12], "little")])
    assert raw["meta"]["text_columns"] == {"kind": {"categories": ["grid", "symmetry check"], "codes": [0, 0, 1]}}
    assert raw["schema_version"] == schema.SCHEMA_VERSION == "1.2"


def test_text_left_out_with_the_reason_when_too_long_or_too_big(tmp_path):
    tc, why = text_columns(["a"], [["x" * (MAX_TEXT_LENGTH + 1)]])
    assert tc == {} and "longer than" in why
    many = [[f"row {i:07d} " + "y" * 150] for i in range(4000)]          # ~650 kB of distinct texts
    tc, why = text_columns(["a"], many)
    assert tc == {} and "bytes of JSON" in why
    write_table(tmp_path / "t.hpb", "c", "c", [Column("a")], many, "test", False)
    t = read_table(tmp_path / "t.hpb")
    assert t.text == {} and "bytes of JSON" in t.meta["text_columns_absent"]
    assert len(t.data) == 4000                                           # the rows are all there


BAD = {
    "not an object": [],
    "unknown column": {"nope": {"categories": ["a"], "codes": [0, 0]}},
    "extra key": {"k": {"categories": ["a"], "codes": [0, 0], "x": 1}},
    "repeated category": {"k": {"categories": ["a", "a"], "codes": [0, 0]}},
    "too few codes": {"k": {"categories": ["a"], "codes": [0]}},
    "code out of range": {"k": {"categories": ["a"], "codes": [0, 1]}},
    "bool code": {"k": {"categories": ["a"], "codes": [0, True]}},
    "text where a number is": {"k": {"categories": ["a"], "codes": [0, -1]}, "n": {"categories": ["b"], "codes": [0, -1]}},
}


@pytest.mark.parametrize("case", sorted(BAD))
def test_check_text_columns_refuses(case):
    cols = (Column("k"), Column("n"))
    data = np.array([[np.nan, 1.0], [np.nan, 2.0]])
    with pytest.raises(SchemaError):
        check_text_columns({"text_columns": BAD[case]}, cols, data)
    check_text_columns({"text_columns": {"k": {"categories": ["a", "b"], "codes": [1, -1]}}}, cols, data)   # valid


# ----------------------------------------------------------------------------- air gap

IPM = {"radii_mm": {"rotor": 39.5, "bridge": 38.0, "age_inner": 39.8, "age_outer": 40.2, "bore": 40.5, "outer": 70.0},
       "air_gap_rotor_side": "inner", "probe_gap_radius_mm": (40.2 + 40.5) / 2}
SPM = {"radii_mm": {"rotor": 30.0, "magnet": 34.0, "bore": 35.0, "outer": 60.0}}
SPM_OUTER = {"radii_mm": {"stator_inner": 10.0, "bore": 40.0, "magnet_inner": 41.0, "magnet_outer": 45.0, "outer": 50.0,
                          "age_inner": 40.3, "age_outer": 40.7}, "air_gap_rotor_side": "outer",
             "probe_gap_radius_mm": (40.0 + 40.3) / 2}
INDUCTION = {"radii_mm": {"rotor": 49.6, "bar_top": 49.0, "bar_bottom": 40.0, "bore": 50.0, "slot_bottom": 65.0, "outer": 80.0}}


@pytest.mark.parametrize("meta,inner,outer,probe", [
    (IPM, 39.5, 40.5, 40.35), (SPM, 34.0, 35.0, 34.5), (SPM_OUTER, 40.0, 41.0, 40.15), (INDUCTION, 49.6, 50.0, 49.8)])
def test_air_gap_from_builder_radii(meta, inner, outer, probe):
    g = ag.air_gap_from_meta(meta, "millimeters")
    assert (g["inner"], g["outer"]) == (inner, outer)
    assert math.isclose(g["probe"], probe, rel_tol=1e-12)     # (a + b) / 2 of the same doubles
    assert AirGap.from_dict(g).unit == "millimeters"


@pytest.mark.parametrize("meta,unit", [
    ({}, "millimeters"), ({"radii_mm": {"rotor": 1.0}}, "millimeters"), ({"radii_mm": {"bore": 5.0}}, "millimeters"),
    (SPM, "inches"), ({**SPM, "probe_gap_radius_mm": 50.0}, "millimeters"),
    ({"radii_mm": {"bore": 40.0, "rotor": 30.0}, "air_gap_rotor_side": "outer"}, "millimeters")])
def test_air_gap_absent_when_the_metadata_does_not_say(meta, unit):
    assert ag.air_gap_from_meta(meta, unit) is None


def test_air_gap_schema_checks_and_absent_key():
    with pytest.raises(SchemaError, match="inner < outer"):
        AirGap.from_dict({"unit": "mm", "inner": 2.0, "outer": 1.0, "probe": 1.5})
    with pytest.raises(SchemaError, match="inside the gap"):
        AirGap.from_dict({"unit": "mm", "inner": 1.0, "outer": 2.0, "probe": 2.5})
    from femm_agent.studio.backends.mock import MockBackend
    import tempfile
    from pathlib import Path
    mv = MockBackend(0, 0, 0).preview("mock_spm", {}, Path(tempfile.mkdtemp()))["model_view"]
    assert mv["air_gap"]["unit"] == mv["geometry"]["units"] and mv["air_gap"]["inner"] < mv["air_gap"]["outer"]
    m = ModelView.from_dict(mv)
    assert m.air_gap.probe == mv["air_gap"]["probe"]
    bad = {**mv, "air_gap": {**mv["air_gap"], "unit": "inches"}}
    with pytest.raises(SchemaError, match="geometry's length unit"):
        ModelView.from_dict(bad)
    none = {k: v for k, v in mv.items() if k != "air_gap"}
    assert "air_gap" not in ModelView.from_dict(none).to_dict()                  # absent stays absent, not null
    res = {"schema_version": "1.2", "job": "x", "backend": "mock", "synthetic": True, "template": "t", "state": "done",
           "verdict": "PASS", "headline": [], "files": [], "errors": {}}
    assert "air_gap" not in JobResult.from_dict(res).to_dict()
    assert JobResult.from_dict({**res, "air_gap": mv["air_gap"]}).air_gap.inner == mv["air_gap"]["inner"]


# ----------------------------------------------------------------------------- efficiency in percent

def test_femm5_states_the_efficiency_column_in_percent_and_converts_it():
    s = femm5.Femm5Session.__new__(femm5.Femm5Session)
    cols = ["speed_rpm", "torque_Nm", "efficiency", "region"]
    c = s.table_columns("efficiency_map", cols)
    assert (c[2].unit, c[2].quantity) == ("%", "efficiency") and c[1].unit == "N*m"
    rows = [[1000.0, 5.0, 0.95, "MTPA"], [2000.0, 4.0, None, "FW"]]
    out = s.table_rows("efficiency_map", cols, rows)
    assert out[0][2] == pytest.approx(95.0, rel=1e-15) and out[1][2] is None and out[0][3] == "MTPA"
    assert rows[0][2] == 0.95                                                   # the raw rows are untouched
    assert s.table_rows("dq_map", cols, rows) is rows                            # other calculations: as they are
    assert s.table_columns("dq_map", ["efficiency"])[0].unit == ""
    assert femm5.percent_values("efficiency_map", {"efficiency": 0.5, "speed_rpm": 3.0}) == {"efficiency": 50.0,
                                                                                         "speed_rpm": 3.0}
    assert femm5.percent_values("cogging", {"efficiency": 0.5}) == {"efficiency": 0.5}
