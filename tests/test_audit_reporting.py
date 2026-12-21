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


ANGLE = ["angle_deg", "torque_Nm"]


@pytest.mark.parametrize("a,b,n", [
    ([[0, 1], [10, 2], [20, 3]], [[0, 1], [10, 4], [20, 6], [0, 1.001]], 3),                 # B closes the turn
    ([[0, 1.0], [45, 2.0], [0, 1.0001]], [[0, 2.0], [45, 5.0], [0, 2.0001]], 3),
    ([[0, 1.0], [0, 1.1], [5, 2.0]], [[0, 1.001], [0, 1.101], [5, 9.0], [6, 9]], 3),
], ids=["one side repeats", "both repeat", "extra row"])
def test_compare_never_uses_a_result_column_as_a_key(a, b, n):
    """The torque is what is compared: a repeated angle pairs by occurrence, not on equal torque."""
    c = reporting.compare_results(_res(ANGLE, a, summary={"n": 3}), _res(ANGLE, b, summary={"n": 3}))
    assert [(x["column"], x["rows_compared"], x["differs"]) for x in c["columns"]] == [("torque_Nm", n, True)]
    assert c["same_within_rtol"] is False
    assert reporting.compare_results(_res(ANGLE, b), _res(ANGLE, b))["same_within_rtol"] is True


@pytest.mark.parametrize("columns,rows,other", [
    (["circuit", "current_A", "psi_Wb"], [["A", 1.0, 0.1], ["A", 2.0, 0.2], ["B", 1.0, 0.3]], [["A", 2.0, 0.4], ["A", 3.0, 0.5]]),
    (["id_A", "iq_A", "psi_d_Wb"], [[-5, 0, 0.1], [-5, 5, 0.2], [0, 5, 0.3]], [[-5, 5, 0.4], [-5, 9, 0.5]]),
    (["speed_rpm", "torque_Nm", "efficiency"], [[100, 1, 0.1], [100, 2, 0.2], [200, 1, 0.3]], [[100, 2, 0.4], [100, 3, 0.5]]),
], ids=["L(I)", "dq map", "efficiency map"])
def test_compare_widens_the_key_over_the_inputs_of_a_grid(columns, rows, other):
    c = reporting.compare_results(_res(columns, rows), _res(columns, other))
    got = {x["column"]: x for x in c["columns"]}[columns[-1]]
    assert (got["rows_compared"], got["max_abs_diff"]) == (1, pytest.approx(0.2)) and got["differs"]


def test_compare_keeps_the_repeated_symmetry_check_rows_of_a_dq_map_apart():
    cols = ["id_A", "iq_A", "psi_d_Wb", "kind"]
    a = [[0, 5, 0.1, "grid"], [0, -5, 0.2, "grid"], [0, -5, 0.3, "symmetry check"]]
    b = [[0, 5, 0.1, "grid"], [0, -5, 0.2, "grid"], [0, -5, 0.6, "symmetry check"]]
    c = {x["column"]: x for x in reporting.compare_results(_res(cols, a), _res(cols, b))["columns"]}
    assert c["psi_d_Wb"]["rows_compared"] == 3 and c["psi_d_Wb"]["max_abs_diff"] == pytest.approx(0.3)


def test_compare_with_equal_summary_but_no_row_paired_is_not_a_match():
    a, b = (_res(ANGLE, [[t, 1.0]], summary={"n": 1}) for t in (0, 5))
    c = reporting.compare_results(a, b)
    assert c["n_differences"] == 0 and c["same_within_rtol"] is False
    assert any("no row" in d and "nothing in them could be compared" in d for d in c["doubts"])
    # tables that share no column make no claim about each other: the summary decides, as before
    assert reporting.compare_results(a, _res(["f_Hz", "V"], [[5, 1.0]], summary={"n": 1}))["same_within_rtol"] is True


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
