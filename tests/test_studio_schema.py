"""The JSON schema: round trips of every protocol object and the validation errors that guard it."""
import copy
import json

import pytest

from femm_agent.studio.backends.mock import MockBackend
from femm_agent.studio.protocol import schema
from femm_agent.studio.protocol.schema import (CalcOption, FieldSetMeta, JobResult, ModelView, OutputData, ProgressEvent,
                                        SchemaError, Table)

pytestmark = pytest.mark.unit


@pytest.fixture(scope="module")
def mv_dict(tmp_path_factory):
    return MockBackend(0, 0, 0).preview("mock_spm", {"mesh_elements": 2000}, tmp_path_factory.mktemp("pv"))["model_view"]


def test_model_view_round_trip(mv_dict):
    mv = ModelView.from_dict(mv_dict)
    again = mv.to_dict()
    assert json.loads(json.dumps(again)) == again                  # plain JSON
    assert ModelView.from_dict(again) == mv                         # lossless for the known keys
    assert mv.synthetic and mv.backend == "mock" and mv.schema_version == schema.SCHEMA_VERSION
    assert {c.name for c in mv.excitations.circuits} == {"A", "B", "C"}
    assert [c.id for c in mv.calculations] == ["cogging", "back_emf", "torque_vs_angle"]
    assert {m.cls for m in mv.materials} >= {"steel", "magnet", "copper", "air"}
    # every face label indexes a label; every label of a circuit is a copper label of that circuit
    labels = mv.geometry.labels
    assert all(f.label is None or 0 <= f.label < len(labels) for f in mv.geometry.faces)
    for c in mv.excitations.circuits:
        assert c.labels and all(labels[i].circuit == c.name and labels[i].cls == "copper" for i in c.labels)


def _broken(d: dict, path: list, value) -> dict:
    d = copy.deepcopy(d)
    obj = d
    for k in path[:-1]:
        obj = obj[k]
    obj[path[-1]] = value
    return d


@pytest.mark.parametrize("path,value,match", [
    (["schema_version"], "2.0", "not compatible"),
    (["synthetic"], "yes", "true or false"),
    (["geometry", "faces", 0, "label"], 10_000, "not a label index"),
    (["geometry", "faces", 0, "class"], "plasma", "not one of"),
    (["geometry", "faces", 0, "pts"], [[0, 0], [1, 1]], "at least 3"),
    (["geometry", "labels", 0, "x"], float("nan"), "finite"),
    (["geometry", "problem_type"], "3d", "not one of"),
    (["calculations", 0, "options", 0, "type"], "string", "not one of"),
    (["calculations", 0, "options", 0, "min"], 1000.0, "min"),
    (["calculations", 1, "id"], "cogging", "repeated id"),
    (["excitations", "circuits", 0, "labels", 0], -1, ">= 0"),
    (["materials", 0, "properties", 0, "value"], [1, 2], "finite number"),
])
def test_model_view_validation_errors(mv_dict, path, value, match):
    with pytest.raises(SchemaError, match=match):
        ModelView.from_dict(_broken(mv_dict, path, value))


def test_choice_option_default_must_be_a_choice():
    ok = {"name": "g", "label": "group", "type": "choice", "default": 1, "unit": "-", "choices": [1, 2],
          "labels": ["a", "b"]}
    o = CalcOption.from_dict(ok)
    assert o.extra == {"labels": ["a", "b"]} and o.to_dict() == ok      # extra keys survive the round trip
    with pytest.raises(SchemaError, match="not one of the choices"):
        CalcOption.from_dict({**ok, "default": 3})
    with pytest.raises(SchemaError, match="true or false"):
        CalcOption.from_dict({"name": "b", "label": "b", "type": "bool", "default": 1})


def test_output_data_rules():
    good = {"schema_version": "1.0", "job": "j", "backend": "mock", "synthetic": True, "groups": [
        {"id": "torque", "title": "Torque", "rows": [{"key": "t", "label": "T", "value": 1.5, "unit": "N*m",
                                                     "source": "x", "verdict": "PASS"}]},
        {"id": "winding", "title": "Winding", "rows": [{"key": "s", "label": "slots", "value": 24}]}]}
    od = OutputData.from_dict(good)
    assert od.row("t").value == 1.5 and od.row("missing") is None
    assert OutputData.from_dict(od.to_dict()) == od
    with pytest.raises(SchemaError, match="absent values"):
        OutputData.from_dict(_broken(good, ["groups", 0, "rows", 0, "value"], None))
    with pytest.raises(SchemaError, match="OUTPUT_GROUPS order"):
        OutputData.from_dict({**good, "groups": good["groups"][::-1]})
    with pytest.raises(SchemaError, match="not one of"):
        OutputData.from_dict(_broken(good, ["groups", 0, "id"], "misc"))
    with pytest.raises(SchemaError, match="not one of"):
        OutputData.from_dict(_broken(good, ["groups", 0, "rows", 0, "verdict"], "OK"))


def test_progress_event_and_job_result_rules():
    ev = ProgressEvent.from_dict({"type": "progress", "seq": 3, "t": 0.5, "offer": "cogging", "step": 2, "total": 9,
                                  "values": {"angle_deg": 1.0}})
    assert ev.extra == {"values": {"angle_deg": 1.0}} and ProgressEvent.from_dict(ev.to_dict()) == ev
    with pytest.raises(SchemaError, match="not one of"):
        ProgressEvent.from_dict({"type": "tick", "seq": 0, "t": 0})
    with pytest.raises(SchemaError):
        ProgressEvent.from_dict({"type": "done", "seq": 0, "t": 0, "state": "finished"})
    res = {"schema_version": "1.0", "job": "x", "backend": "mock", "synthetic": True, "template": "t", "state": "done",
           "verdict": "PASS", "headline": [], "files": [{"path": "a/b.csv", "bytes": 3, "kind": "csv"}], "errors": {},
           "tables": {"c": {"path": "tables/c.hpb", "rows": 3, "cols": 2}}, "field_bundle": "field.hpb",
           "output_data": "output_data.json", "snippet": None}
    jr = JobResult.from_dict(res)
    assert jr.extra == {"snippet": None} and JobResult.from_dict(jr.to_dict()) == jr
    for bad in ("../x.csv", "/etc/passwd", "C:/x", "a\\b"):
        with pytest.raises(SchemaError, match="relative path"):
            JobResult.from_dict(_broken(res, ["files", 0, "path"], bad))


def test_field_meta_and_table_rules():
    meta = {"length_unit": "mm", "problem_type": "planar", "n_nodes": 3, "n_elements": 1,
            "blocks": [{"index": 0, "material": "Air", "class": "air"}], "B_max_T": 1.0, "B_p99_T": 0.9,
            "source": "x", "synthetic": False, "absent": {"A": "not computed"}}
    fm = FieldSetMeta.from_dict(meta)
    assert fm.absent == {"A": "not computed"} and FieldSetMeta.from_dict(fm.to_dict()) == fm
    with pytest.raises(SchemaError):
        FieldSetMeta.from_dict({**meta, "B_max_T": float("inf")})
    t = {"name": "c", "title": "C", "columns": [{"name": "a"}, {"name": "b", "unit": "T"}], "rows": [[1, None]],
         "n_rows_total": 5, "decimated": True}
    assert Table.from_dict(t).rows == ((1.0, None),)
    with pytest.raises(SchemaError, match="cells for 2 columns"):
        Table.from_dict({**t, "rows": [[1]]})
    with pytest.raises(SchemaError, match="less than"):
        Table.from_dict({**t, "n_rows_total": 0})


def test_schema_version_compatibility():
    assert schema.schema_compatible("1.0") and schema.schema_compatible("1.7")
    for v in ("2.0", "0.9", "1", "x.y", None, 1.0):
        assert not schema.schema_compatible(v)


def test_build_output_data_leaves_absent_values_out():
    from femm_agent.studio.backends.base import build_output_data

    od = build_output_data("j", "x", False, [
        ("torque", {"key": "t_none", "label": "not computed", "value": None, "unit": "N*m"}),
        ("torque", {"key": "t_nan", "label": "nan", "value": float("nan"), "unit": "N*m"}),
        ("torque", {"key": "t", "label": "computed", "value": 2.5, "unit": "N*m", "verdict": "PASS", "source": "solve"}),
        ("losses", {"key": "loss", "label": "loss", "value": None, "unit": "W"}),
        ("bogus", {"key": "o", "label": "other", "value": 1, "source": "model"}),
        ("torque", {"key": "t", "label": "repeat", "value": 9.0})])
    assert [g.id for g in od.groups] == ["torque", "other"]          # no losses group: nothing was computed
    assert [r.key for r in od.groups[0].rows] == ["t"] and od.row("t").value == 2.5
