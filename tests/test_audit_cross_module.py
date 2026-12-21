"""Behaviour that crosses modules: the Studio's generic comparison uses the reporting core, report.md carries the
session's doubts, a correctly run default experiment can still PASS the periodicity rule."""
import json
import math
from pathlib import Path

import pytest

from femm_agent import compare, experiments, health, reporting
from femm_agent.server import build_server
from femm_agent.studio.backends import base
from test_experiments import FakeFemm
from test_server_tools import FakeEngine, FakeSessions, tool

pytestmark = pytest.mark.unit


def _out(columns=(), rows=(), summary=None):
    return {"columns": list(columns), "rows": [list(r) for r in rows], "summary": summary or {}}


# ----------------------------------------------------------------------------- Studio comparison

def test_studio_comparison_matches_rows_whose_first_column_repeats():
    a = _out(["circuit", "current_A", "psi_Wb"], [["coil", 1.0, 0.1], ["coil", 2.0, 0.15], ["coil", 4.0, 0.2]])
    c = base.compare_outputs(a, a)
    assert c["same_within_rtol"] and [x["rows_compared"] for x in c["columns"]] == [3, 3]


def test_studio_comparison_sees_the_imaginary_part():
    a, b = (_out(["f", "V"], [[50, {"re": 1.0, "im": im}]], {"Z": {"re": 1.0, "im": im}}) for im in (1.0, 2.0))
    c = base.compare_outputs(a, b)
    assert c["same_within_rtol"] is False and c["columns"][0]["differs"]
    assert {s["key"]: s["differs"] for s in c["summary"]} == {"Z": False, "Z.im": True}


def test_studio_comparison_of_nothing_is_not_a_match():
    assert base.compare_outputs(_out(), _out())["same_within_rtol"] is False


def test_studio_comparison_and_reporting_share_one_core():
    a = {"experiment": "x", **_out(["t", "y"], [[0, 1.0], [1, 2.0]], {"p": 1.0})}
    b = {"experiment": "x", **_out(["t", "y"], [[0, 1.0], [1, 2.5]], {"p": 1.1})}
    r = reporting.compare_results(a, b, label_a="a", label_b="b")
    s = base.compare_outputs(a, b)
    assert s == {k: r[k] for k in s} and s["n_differences"] == 2


@pytest.mark.parametrize("bad", [math.nan, math.inf])
def test_a_non_finite_value_is_a_difference(bad):
    a, b = _out(["t", "y"], [[0, 1.0], [1, 1.0]], {"p": 1.0}), _out(["t", "y"], [[0, 1.0], [1, bad]], {"p": bad})
    c = compare.compare_tables(a, b)
    assert c["summary"][0]["differs"] and c["columns"][0]["differs"] and c["same_within_rtol"] is False


# ----------------------------------------------------------------------------- report.md

def test_report_md_holds_every_doubt_the_tool_returns(tmp_path):
    _mcp, ctx = build_server(FakeSessions(FakeEngine(), tmp_path))
    try:
        assert tool(ctx, "femm_new_document", physics="magnetics")["ok"]
        r = tool(ctx, "femm_report", include=["experiments"])["result"]
    finally:
        ctx.sessions.close_all()
    md = Path(r["markdown"]).read_text(encoding="utf-8")
    assert any(d.startswith("health check not run") for d in r["doubts"])      # known to the session only
    assert all(d in md for d in r["doubts"])
    assert json.loads(Path(r["json"]).read_text(encoding="utf-8"))["doubts"] == r["doubts"]


# ----------------------------------------------------------------------------- periodicity in the experiments

def test_default_cogging_passes_the_periodicity_rule(tmp_path):
    """The rule answers CHECK when the samples do not span a whole period plus the repeated end point: the
    experiment's default sweep must hand it both."""
    r = experiments.cogging(FakeFemm("spm_age.fem"), [1], slots=12, poles=4, out_dir=tmp_path)
    c = {c["name"]: c for c in r["health"]}
    assert c["cogging_periodic"]["ok"] is True and c["cogging_zero_mean"]["ok"] is True
    assert r["health_summary"]["verdict"] == "PASS"


def test_one_period_without_the_end_point_is_not_graded():
    wave = [math.sin(2 * math.pi * k / 12) for k in range(13)]
    assert health.periodicity(wave[:-1], 12)["ok"] is None
    assert health.periodicity(wave, 12)["ok"] is True
