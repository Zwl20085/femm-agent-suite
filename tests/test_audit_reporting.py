"""Regression tests (reports, comparison, plots): doubts and inconclusive checks stay next to the numbers, rows are
matched on enough key columns, figures are closed."""
from pathlib import Path

import pytest

from femm_agent import health, plotting, reporting


def _res(columns, rows, name="inductance", **kw):
    return {"experiment": name, "columns": columns, "rows": rows, "summary": {}, "health": [], "files": {}, **kw}


def _md(tmp_path, **kw):
    return Path(reporting.build_report(tmp_path / "rep", "T", **kw)["markdown"]).read_text(encoding="utf-8")


def test_inconclusive_checks_are_not_reported_as_all_pass(tmp_path):
    md = _md(tmp_path, checks=[health.mesh_size(5000), health.not_applicable("energy_vs_flux_linkage", "nonlinear")])
    assert "All applicable checks pass" not in md and "CHECK" in md and "energy_vs_flux_linkage" in md


def test_report_shows_doubts_warnings_and_sector_scaling(tmp_path):
    r = _res(["speed_rpm", "efficiency"], [[1000, 0.95]], name="efficiency_map", doubts=["efficiency is an ESTIMATE"],
             warnings=["model is a 90 deg sector"], health_summary=health.summarize([]),
             full_machine={"factor": 4, "summary": {"Ld_H": 0.004}, "notes": ["rows are as drawn"]})
    md = _md(tmp_path, experiments=[r])
    for s in ("efficiency is an ESTIMATE", "model is a 90 deg sector", "rows are as drawn", "Ld_H", "**Verdict:** CHECK"):
        assert s in md


def test_report_prints_given_doubts(tmp_path):
    assert "my doubt" in _md(tmp_path, doubts=["my doubt"])


def test_figures_with_the_same_name_do_not_overwrite_each_other(tmp_path):
    figs = []
    for k in (1, 2):
        d = tmp_path / str(k) / "cogging-a"
        d.mkdir(parents=True)
        (d / "t.png").write_bytes(bytes([k]))
        figs.append((f"f{k}", str(d / "t.png")))
    out = reporting.build_report(tmp_path / "rep", "T", figures=figs)
    assert {Path(p).read_bytes() for p in out["figures"]} == {b"\x01", b"\x02"}


def test_compare_matches_rows_whose_first_column_repeats():
    # L(I) rows start with the circuit name, dq maps with id: the first column alone is not a key
    r = _res(["circuit", "current_A", "psi_Wb"], [["coil", 1.0, 0.1], ["coil", 2.0, 0.15], ["coil", 4.0, 0.2]])
    c = reporting.compare_results(r, r)
    assert c["same_within_rtol"] and {x["column"]: x["rows_compared"] for x in c["columns"]}["psi_Wb"] == 3
    # different currents: only the common operating point (2 A) is compared
    s = _res(r["columns"], [["coil", 2.0, 0.15], ["coil", 3.0, 0.18]])
    c = reporting.compare_results(r, s)
    assert {x["column"]: x["rows_compared"] for x in c["columns"]}["psi_Wb"] == 1 and c["same_within_rtol"]


def test_compare_sees_a_difference_in_the_imaginary_part():
    a = _res(["f", "V"], [[50, {"re": 1.0, "im": 1.0}]], summary={"Z": {"re": 1.0, "im": 1.0}})
    b = _res(["f", "V"], [[50, {"re": 1.0, "im": 2.0}]], summary={"Z": {"re": 1.0, "im": 2.0}})
    c = reporting.compare_results(a, b)
    assert not c["same_within_rtol"] and c["columns"][0]["differs"]
    assert {s["key"]: s["differs"] for s in c["summary"]} == {"Z": False, "Z.im": True}


def test_compare_with_nothing_in_common_is_not_a_match():
    c = reporting.compare_results(_res(["angle_deg", "T"], [[0, 1.0]]), _res(["angle_deg", "T"], [[5, 9.0]]))
    assert c["same_within_rtol"] is False and any("nothing in common" in d for d in c["doubts"])


def test_experiment_without_a_passed_check_is_a_doubt():
    r = _res(["case"], [["a"]], name="parametric", health_summary=health.summarize([]))
    assert any("parametric" in d and "no physics check" in d for d in reporting.doubts(experiments=[r]))


def test_efficiency_map_below_fifty_percent_is_drawn(tmp_path):
    pytest.importorskip("matplotlib")
    p = plotting.plot_efficiency_map(tmp_path / "e.png", [1, 2, 3], [1, 2, 3], [[10, 20, 30], [15, 25, 35], [12, 22, 32]])
    assert Path(p).is_file()


def test_a_failing_plot_leaves_no_figure_open(tmp_path):
    plt = pytest.importorskip("matplotlib.pyplot")
    before = plt.get_fignums()
    with pytest.raises(Exception):
        plotting.plot_curves(tmp_path / "x.png", [1, 2, 3], {"y": [1, 2]})
    assert plt.get_fignums() == before
