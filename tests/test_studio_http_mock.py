"""A whole job over HTTP on the mock backend: submit, SSE progress, done, then the field bundle, the
table bundles and the Output Data, checked against the mock's own analytic field; ETag / 304; cancel;
the security rules on the new routes."""
import json
import threading
import time

import numpy as np
import pytest
from httputil import req, sse, wait_job

from femm_agent.studio import app as app_mod
from femm_agent.studio.app import Studio
from femm_agent.studio.backends import mock_model as mm
from femm_agent.studio.backends.mock import MockBackend
from femm_agent.studio.protocol import bundle
from femm_agent.studio.protocol.fields import read_field, read_table
from femm_agent.studio.protocol.schema import JobResult, ModelView, OutputData, ProgressEvent
from femm_agent.studio.server import make_server

pytestmark = pytest.mark.integration

PARAMS = {"mesh_elements": 4000}


@pytest.fixture
def srv(tmp_path):
    st = Studio(tmp_path / "w", backend=MockBackend(0, 0, 0))
    s = make_server(st, 0)
    threading.Thread(target=s.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    s.st = st
    yield s
    st.shutdown()
    s.shutdown()
    s.server_close()


def run_job(srv, experiments, params=PARAMS):
    s, v, _ = req(srv, "POST", "/api/jobs", {"template": "mock_spm", "params": params, "experiments": experiments})
    assert s == 200 and v["ok"], v
    return v["result"]["job"]["id"]


def test_status_capabilities_and_preview(srv):
    s, v, _ = req(srv, "GET", "/api/status")
    assert v["result"]["available"] is True and v["result"]["backend"] == {"name": "mock", "label": "Mock (synthetic)",
                                                                          "synthetic": True}
    cap = req(srv, "GET", "/api/backend")[1]["result"]
    assert cap["synthetic"] and cap["schema_version"] == "1.2" and cap["bundle_format"] == bundle.FORMAT_VERSION
    assert [g["id"] for g in cap["output_groups"]][:2] == ["operating_point", "torque"]
    assert req(srv, "GET", "/api/backends")[1]["result"] == {"active": "mock", "registered": ["femm5", "mock"]}
    fams = req(srv, "GET", "/api/templates")[1]["result"]["families"]
    assert fams[0]["templates"][0]["name"] == "mock_spm"
    assert req(srv, "GET", "/api/templates/nope")[0] == 404
    s, v, _ = req(srv, "POST", "/api/validate", {"template": "mock_spm", "params": {"poles": 5}})
    assert s == 200 and v["ok"] is False and v["error"]["field"] == "poles"
    s, v, _ = req(srv, "POST", "/api/preview", {"template": "mock_spm", "params": PARAMS})
    assert s == 200 and v["ok"]
    mv = ModelView.from_dict(v["result"]["model_view"])
    assert mv.synthetic and mv.template == "mock_spm" and len(mv.geometry.faces) == len(v["result"]["geometry"]["faces"])
    assert req(srv, "POST", "/api/preview", {"template": "mock_spm", "params": PARAMS})[1]["result"]["cached"] is True


def test_full_job_bundles_and_output_data(srv, monkeypatch):
    monkeypatch.setattr(app_mod, "JSON_TABLE_ROWS", 50)      # the JSON copy is decimated, the bundle is not
    jid = run_job(srv, [{"id": "cogging", "options": {"steps": 361}}, {"id": "back_emf"}, {"id": "torque_vs_angle"}])
    events, ids = sse(srv, jid)
    assert ids == list(range(len(events)))
    for e in events:
        ProgressEvent.from_dict(e)                            # every event fits the protocol
    assert [e["stage"] for e in events if e["type"] == "stage"] == ["build", "solve", "health", "field", "cogging",
                                                                    "back_emf", "torque_vs_angle"]
    prog = [e for e in events if e["type"] == "progress" and e["offer"] == "cogging" and not e.get("done")]
    assert [e["step"] for e in prog] == list(range(1, 362)) and prog[0]["total"] == 361
    assert events[-1] == {**events[-1], "type": "done", "state": "done"}
    view = wait_job(srv, jid)
    res = view["result"]
    jr = JobResult.from_dict(res)
    assert jr.synthetic and jr.backend == "mock" and jr.state == "done" and res["errors"] == {}

    # ---- field bundle: streamed with length and an ETag; values against the mock's analytic field
    s, raw, h = req(srv, "GET", f"/api/jobs/{jid}/field")
    assert s == 200 and h["Content-Type"] == "application/octet-stream" and int(h["Content-Length"]) == len(raw)
    assert h["Cache-Control"] == "private, no-cache" and h["ETag"].startswith('"')
    fb = read_field(raw)
    m = mm.machine(PARAMS)
    a = fb.arrays
    assert fb.meta.synthetic and fb.meta.n_elements == len(a["triangles"]) and fb.meta.length_unit == "mm"
    # nodal A equals the analytic potential at the stored (float32) nodes: float32 rounding of A
    # (relative 2**-24) and of the coordinates (2**-24 x 75 mm moves A by |grad A| x 4.5e-9 m <= 1e-8 Wb/m)
    a_exact = mm.potential(m, a["nodes"].astype(float))
    assert np.abs(a["A"] - a_exact).max() <= 1e-7 * mm.amplitude(m) + 1e-8
    # B equals the curl of the linear interpolant of the stored A on the stored nodes: what float32
    # storage changes is about eps32 x |A| / h = 6e-8 x 0.03 Wb/m / 0.5 mm = 4e-6 T; 1e-4 T is a 25x margin
    b_from_a = mm.element_b(a["nodes"].astype(float), a["triangles"].astype(np.int64), a["A"].astype(float))
    assert np.abs(a["B"] - b_from_a).max() <= 1e-4
    # and |B| stays within the analytic peak (the interpolant's gradient is a mean of the exact one)
    bmag = np.hypot(*a["B"].astype(float).T)
    assert fb.meta.B_max_T == pytest.approx(bmag.max(), rel=1e-7) and bmag.max() <= m.B_peak * (1 + 1e-6)
    # the block table: magnets carry magnet elements, slots copper elements with their phase
    classes = np.array([b.cls for b in fb.meta.blocks])[a["block"]]
    assert set(np.unique(classes)) == {"steel", "magnet", "air", "copper"}

    # ---- conditional GET: 304 without a body
    s, body, h2 = req(srv, "GET", f"/api/jobs/{jid}/field", headers={"If-None-Match": h["ETag"]})
    assert s == 304 and body == b"" and h2["ETag"] == h["ETag"]
    assert req(srv, "GET", f"/api/jobs/{jid}/field", headers={"If-None-Match": '"other"'})[0] == 200
    s, body, h3 = req(srv, "HEAD", f"/api/jobs/{jid}/field")
    assert s == 200 and body == b"" and h3["Content-Length"] == h["Content-Length"]

    # ---- tables: every row in the bundle, a decimated copy in the JSON
    s, v, _ = req(srv, "GET", f"/api/jobs/{jid}/tables")
    assert set(v["result"]) == {"cogging", "back_emf", "torque_vs_angle"} and v["result"]["cogging"]["rows"] == 361
    s, raw_t, ht = req(srv, "GET", f"/api/jobs/{jid}/tables/cogging")
    tb = read_table(raw_t)
    assert tb.data.shape == (361, 2) and [c.unit for c in tb.columns] == ["deg", "N*m"]
    cog = res["experiments"]["cogging"]
    assert cog["rows_total"] == 361 and len(cog["rows"]) < 361          # the JSON copy is decimated
    np.testing.assert_array_equal(tb.data[::8][: len(cog["rows"])], np.asarray(cog["rows"], dtype=float))
    # one cogging period of the default machine: 360 / lcm(24 slots, 4 poles) = 15 deg, end point included
    np.testing.assert_allclose(tb.data[:, 0], np.linspace(0, 360 / np.lcm(24, 4), 361), rtol=0, atol=1e-12)
    emf = read_table(req(srv, "GET", f"/api/jobs/{jid}/tables/back_emf")[1])
    assert emf.data.shape == (37, 5)

    # ---- Output Data: grouped, synthetic, and only numbers the job produced
    s, v, _ = req(srv, "GET", f"/api/jobs/{jid}/output")
    od = OutputData.from_dict(v["result"])
    assert od.synthetic and od.job == jid
    assert [g.id for g in od.groups] == ["operating_point", "torque", "flux_voltage", "inductance", "losses",
                                         "flux_density", "winding", "materials", "mesh_solver"]
    assert od.row("field.B_max_T").value == pytest.approx(fb.meta.B_max_T) and od.row("field.B_max_T").unit == "T"
    assert od.row("field.elements").value == fb.meta.n_elements
    t_peak = od.row("torque_vs_angle.peak_torque_Nm")
    assert t_peak.unit == "N*m" and t_peak.value == pytest.approx(read_table(
        req(srv, "GET", f"/api/jobs/{jid}/tables/torque_vs_angle")[1]).data[:, 3].max())
    assert t_peak.source == "calculation:torque_vs_angle" and t_peak.verdict == "CHECK"
    # the synthetic copper loss is derived and states its formula; every row has a source of the vocabulary
    p_cu = od.row("derived.P_cu_total")
    assert p_cu.source == "derived" and p_cu.formula and p_cu.value == pytest.approx(3 * 10.0 ** 2 * 0.05)
    assert all(r.source for g in od.groups for r in g.rows) and od.empty_groups == ()
    # per-region |B| from the synthetic field bundle: the largest region peak is the bundle's |B| max
    peaks = [r.value for g in od.groups for r in g.rows if r.key.startswith("field.region.") and r.key.endswith(".peak_T")]
    assert len(peaks) == 4 and max(peaks) == pytest.approx(fb.meta.B_max_T, rel=1e-12)


def test_schema_12_text_columns_and_air_gap_over_http(srv):
    s, v, _ = req(srv, "POST", "/api/preview", {"template": "mock_spm", "params": PARAMS})
    gap = v["result"]["model_view"]["air_gap"]
    m = mm.machine(PARAMS)
    assert (gap["inner"], gap["outer"], gap["probe"]) == (m.r_magnet, m.r_bore, (m.r_magnet + m.r_bore) / 2)
    assert gap["unit"] == v["result"]["model_view"]["geometry"]["units"]
    jid = run_job(srv, [{"id": "torque_vs_angle"}])
    res = wait_job(srv, jid)["result"]
    assert JobResult.from_dict(res).air_gap.inner == m.r_magnet          # the job carries its own model's gap
    tb = read_table(req(srv, "GET", f"/api/jobs/{jid}/tables/torque_vs_angle")[1])
    assert [c.name for c in tb.columns][-1] == "region" and np.isnan(tb.data[:, 4]).all()
    # the text says what the sign of i_d says, row by row
    want = ["field weakening" if d < 0 else "field strengthening" if d > 0 else "q axis" for d in tb.data[:, 1]]
    assert tb.text["region"] == want and set(want) == {"field weakening", "field strengthening", "q axis"}
    assert res["experiments"]["torque_vs_angle"]["rows"][0][4] == "field strengthening"     # -90 deg: i_d = +I


@pytest.mark.parametrize("stage,state", [("build", "failed"), ("solve", "failed"), ("health", "failed"),
                                         ("field", "done"), ("calculation", "done")])
def test_the_mock_fails_on_request(srv, stage, state):
    jid = run_job(srv, [{"id": "cogging"}], {**PARAMS, "fail_at": stage})
    view = wait_job(srv, jid)
    events, _ = sse(srv, jid)
    for e in events:
        ProgressEvent.from_dict(e)
    done = events[-1]
    assert done["type"] == "done" and done["state"] == state and view["job"]["state"] == state
    res = view["result"]
    JobResult.from_dict(res)
    msg = f"SYNTHETIC failure at the {stage} stage"
    # the done event names a model health verdict only when the health check ran (the dock shows it as
    # "health <verdict>"); the result keeps CHECK with the "no health check" doubt
    if stage in ("build", "solve", "health"):
        assert done["verdict"] is None and res["verdict"] == "CHECK"
        assert res["doubts"][0].startswith("no health check")
    else:
        assert done["verdict"] in ("PASS", "CHECK", "FAIL") and done["verdict"] == res["verdict"]
    if state == "failed":                         # the job's error, with the mock's hint (what to do next)
        assert msg in done["error"]["message"] and "fail_at to never" in done["error"]["hint"]
        assert res["state"] == "failed" and "cogging" not in res["experiments"]
        assert res["errors"]["job"] == done["error"]            # the Report lists it with the hint
    elif stage == "field":
        assert msg in res["errors"]["field"] and res["field_bundle"] is None and "cogging" in res["experiments"]
    else:                                         # the calculation stops half way: an experiment_error with the hint
        err = [e for e in events if e["type"] == "experiment_error"]
        assert len(err) == 1 and msg in err[0]["message"] and "fail_at to never" in err[0]["hint"]
        assert msg in res["errors"]["cogging"]["message"]
        steps = [e["step"] for e in events if e["type"] == "progress" and e["offer"] == "cogging"]
        assert steps == list(range(1, 61 // 2 + 1))           # default 61 steps; it fails before step 31
    assert req(srv, "GET", f"/api/jobs/{jid}/output")[0] == 200        # the Output Data and the Report still load
    s, v, _ = req(srv, "POST", "/api/validate", {"template": "mock_spm", "params": {"fail_at": "lunch"}})
    assert v["ok"] is False and v["error"]["field"] == "fail_at"


def test_output_data_leaves_out_what_was_not_computed(srv):
    jid = run_job(srv, [])                                       # no calculation at all
    wait_job(srv, jid)
    od = OutputData.from_dict(req(srv, "GET", f"/api/jobs/{jid}/output")[1]["result"])
    ids = [g.id for g in od.groups]
    assert "torque" not in ids and "inductance" not in ids
    # each empty group names the offered calculations that would fill it
    hints = {e.id: [c["id"] for c in e.calculations] for e in od.empty_groups}
    assert hints == {"torque": ["cogging", "torque_vs_angle"], "inductance": ["torque_vs_angle"]}
    assert od.row("field.B_max_T") is not None
    s, v, _ = req(srv, "GET", f"/api/jobs/{jid}/tables/cogging")
    assert s == 404


def test_cancel_a_running_job(tmp_path):
    st = Studio(tmp_path / "w", backend=MockBackend(0, 0, step_delay=0.05))
    s = make_server(st, 0)
    threading.Thread(target=s.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    try:
        jid = run_job(s, [{"id": "cogging", "options": {"steps": 361}}])
        t0 = time.time()
        while req(s, "GET", f"/api/jobs/{jid}")[1]["result"]["job"]["stage"] != "cogging":
            assert time.time() - t0 < 20
            time.sleep(0.02)
        # the field bundle exists before the calculations end: served without an ETag while running
        sf, raw, hf = req(s, "GET", f"/api/jobs/{jid}/field")
        assert sf == 200 and "ETag" not in hf and hf["Cache-Control"] == "no-store"
        time.sleep(0.2)
        assert req(s, "POST", f"/api/jobs/{jid}/cancel", {})[0] == 200
        view = wait_job(s, jid)
        assert view["job"]["state"] == "cancelled" and time.time() - t0 < 10        # 361 x 0.05 s = 18 s uncancelled
        events, _ = sse(s, jid)
        steps = [e["step"] for e in events if e["type"] == "progress"]
        assert events[-1]["state"] == "cancelled" and 0 < len(steps) < 361
    finally:
        st.shutdown()
        s.shutdown()
        s.server_close()


def test_new_routes_keep_the_security_rules(srv):
    jid = run_job(srv, [{"id": "cogging"}])
    wait_job(srv, jid)
    for path in (f"/api/jobs/{jid}/field", f"/api/jobs/{jid}/tables", f"/api/jobs/{jid}/tables/cogging",
                 f"/api/jobs/{jid}/output", "/api/backend", "/api/backends"):
        assert req(srv, "GET", path, token=False)[0] == 401, path
        assert req(srv, "GET", path, token=False, headers={"X-Studio-Token": "x"})[0] == 401, path
        assert req(srv, "GET", f"{path}?token={srv.token}", token=False)[0] == 200, path
        assert req(srv, "GET", path, host=f"evil.example:{srv.port}")[0] == 403, path
        assert req(srv, "GET", path, headers={"Origin": "http://evil.example"})[0] == 403, path
        assert req(srv, "POST", path, {})[0] == 404, path                 # read-only
        assert req(srv, "PUT", path, {})[0] == 405, path
    for bad in ("..%2Ffield", "..", "cogging%2F..%2F..%2Fx", "a%20b", "x" * 65, "%00"):
        assert req(srv, "GET", f"/api/jobs/{jid}/tables/{bad}")[0] in (400, 404), bad
    # a table bundle is served from the job's own result, so a stray .hpb in the job folder is not a table
    (srv.st.get(jid).dir / "tables" / "stray.hpb").write_bytes(b"x")
    assert req(srv, "GET", f"/api/jobs/{jid}/tables/stray")[0] == 404
    # .hpb through the file route: same confinement
    assert req(srv, "GET", f"/api/jobs/{jid}/files/field.hpb")[0] == 200
    assert req(srv, "GET", f"/api/jobs/{jid}/files/..%2F..%2Ffield.hpb")[0] in (400, 404)
    for path in ("/api/eval", "/api/call", "/api/run", "/api/script", "/api/exec"):
        assert req(srv, "POST", path, {"code": "quit()"})[0] == 404


def test_static_bundle_module_is_served(srv):
    s, body, h = req(srv, "GET", "/static/js/bundle.js", token=False)
    assert s == 200 and h["Content-Type"].startswith("text/javascript") and b"export function decodeBundle" in body
    assert b"innerHTML" not in body
    assert req(srv, "GET", "/static/js/../studio.js", token=False)[0] == 404
    assert req(srv, "GET", "/static/js/nope.js", token=False)[0] == 404
    assert req(srv, "GET", "/static/fixtures/x.js", token=False)[0] == 404


def test_page_module_folders_are_served_and_nothing_else(srv):
    """The page's ES modules live in a fixed list of sub-folders (server.STATIC_SUBDIRS); a path outside it,
    a deeper path or a traversal is 404 even when it names a real file."""
    from femm_agent.studio import server

    for name in ("js/main.js", "js/shell/dock.js", "js/panels/inspector.js", "js/viewport/index.js",
                 "js/output/index.js", "js/graphs/index.js", "js/views/report.js", "shell.css", "viewport.css"):
        s, body, h = req(srv, "GET", "/static/" + name, token=False)
        assert s == 200 and body, name
        assert "script-src 'self'" in h["Content-Security-Policy"] and "unsafe-inline" not in h["Content-Security-Policy"]
    assert server.STATIC_SUBDIRS == ("js", "js/shell", "js/panels", "js/views", "js/viewport", "js/output", "js/graphs")
    for bad in ("/static/js/shell/../main.js", "/static/js/shell/%2e%2e/main.js", "/static/js%2Fshell%2Fdock.js",
                "/static/js/shell/dock.js/x", "/static/js/shell//dock.js", "/static/../server.py",
                "/static/js/shell/../../../server.py", "/static/js/viewport/../../index.html"):
        assert req(srv, "GET", bad, token=False)[0] == 404, bad
    assert "js/viewport/index.js" in server._static_files()
    assert not any(n.count("/") > 2 or ".." in n for n in server._static_files())


# The page's API calls, in the order a session makes them, as the page's modules write them (main.js, form.js,
# jobs.js, api.js): the test below fails when the page stops making one of these calls.
PAGE_CALLS = ['api("/api/status")', 'api("/api/backend")', 'api("/api/templates")',
              'api("/api/templates/" + encodeURIComponent(name))', 'api("/api/validate", {', 'api("/api/preview", {',
              'api("/api/jobs", {', 'api("/api/jobs")', "/api/jobs/${jobId}/events?token=", 'api("/api/jobs/" + jobId)',
              "api(`/api/jobs/${jobId}/output`)", "/api/jobs/${jobId}/files/${p}",
              "api(`/api/jobs/${st.selectedId}/compare/${otherId}`)", "api(`/api/jobs/${jobId}/cancel`, {})"]


def test_the_page_flow_works_on_the_mock(srv):
    """The new page's calls in order (status, backend, templates, describe, validate, preview, run, queue,
    events, job view, Output Data, field image, compare, cancel) all answer on the mock backend, and every
    route used here is one the page's modules actually call."""
    from pathlib import Path

    import femm_agent.studio

    js = "\n".join(p.read_text(encoding="utf-8") for p in (Path(femm_agent.studio.__file__).parent / "static" / "js").rglob("*.js"))
    for call in PAGE_CALLS:
        assert call in js, f"the page no longer makes the call {call}"
    st = req(srv, "GET", "/api/status")[1]["result"]
    assert st["available"]
    cap = req(srv, "GET", "/api/backend")[1]["result"]
    assert cap["label"] == "Mock (synthetic)" and cap["synthetic"] is True       # what the top-bar pill shows
    name = req(srv, "GET", "/api/templates")[1]["result"]["families"][0]["templates"][0]["name"]
    params = {p["name"]: p["default"] for p in req(srv, "GET", f"/api/templates/{name}")[1]["result"]["parameters"]}
    params["mesh_elements"] = 3000
    assert req(srv, "POST", "/api/validate", {"template": name, "params": params})[1]["ok"]
    pv = req(srv, "POST", "/api/preview", {"template": name, "params": params})[1]["result"]
    assert pv["model_view"]["materials"] and pv["model_view"]["excitations"]["circuits"]     # Materials, Winding tabs
    assert pv["meta"]["mesh_estimate"]["elements"] > 0                                       # Calculation tab
    exps = [{"id": o["id"], "options": {}} for o in pv["offers"]]
    ids = [run_job(srv, exps, params), run_job(srv, exps[:1], {**params, "gap": 1.2})]
    assert {j["id"] for j in req(srv, "GET", "/api/jobs")[1]["result"]["jobs"]} >= set(ids)
    for j in ids:
        events, _ = sse(srv, j)
        # what the dock reads: stages with their list, steps with totals, elapsed time and values
        stages = [e for e in events if e["type"] == "stage"]
        assert stages[0]["stages"][:4] == ["build", "solve", "health", "field"]
        prog = [e for e in events if e["type"] == "progress" and not e.get("done")]
        assert prog and all({"step", "total", "elapsed_s", "values"} <= set(e) for e in prog)
        assert events[-1]["type"] == "done"
    view = wait_job(srv, ids[0])
    res = view["result"]
    assert res["field"]["png"] == "field_B.png" and res["dark"]["field_B.png"] == "field_B.dark.png"
    s, png, _ = req(srv, "GET", f"/api/jobs/{ids[0]}/files/field_B.png")
    assert s == 200 and png[:8] == b"\x89PNG\r\n\x1a\n"
    assert any("SYNTHETIC" in d for d in res["doubts"])
    od = req(srv, "GET", f"/api/jobs/{ids[0]}/output")[1]["result"]
    assert od["synthetic"] and od["groups"]
    cmp = req(srv, "GET", f"/api/jobs/{ids[1]}/compare/{ids[0]}")[1]["result"]
    assert [p["name"] for p in cmp["params"]] == ["gap"] and cmp["experiments"][0]["id"] == "cogging"
    assert json.dumps(cmp)
    assert req(srv, "POST", f"/api/jobs/{ids[0]}/cancel", {})[0] in (200, 400, 409)    # a finished job: answered, not 404
