"""FEMM Studio against a real FEMM 5 through the HTTP API: a preview of every registered template,
and full jobs for spm and ipm (build, solve, health check, cogging with progress over SSE, rotation
animation GIF). Run with -m live."""
import http.client
import json
import threading
import time
from pathlib import Path

import pytest

from femm_agent import templates
from femm_agent.studio.app import Studio
from femm_agent.studio.server import make_server

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def studio(femm_install, tmp_path_factory):
    st = Studio(tmp_path_factory.mktemp("studio_live"))
    srv = make_server(st, 0)
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()
    st.srv = srv
    yield st
    st.shutdown()
    srv.shutdown()
    srv.server_close()


def call(st, method, path, body=None):
    c = http.client.HTTPConnection("127.0.0.1", st.srv.port, timeout=900)
    h = {"Host": f"127.0.0.1:{st.srv.port}", "X-Studio-Token": st.srv.token}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    c.request(method, path, body=data, headers=h)
    r = c.getresponse()
    out = r.status, json.loads(r.read())
    c.close()
    return out


def stream(st, jid):
    c = http.client.HTTPConnection("127.0.0.1", st.srv.port, timeout=900)
    c.request("GET", f"/api/jobs/{jid}/events?token={st.srv.token}", headers={"Host": f"127.0.0.1:{st.srv.port}"})
    r = c.getresponse()
    events = []
    while True:
        line = r.fp.readline()
        if not line or line.strip() == b"event: end":
            break
        if line.startswith(b"data: "):
            events.append(json.loads(line[6:]))
    c.close()
    return events


@pytest.mark.parametrize("name", sorted(templates.TEMPLATES))
def test_live_preview_every_template(studio, name):
    t0 = time.time()
    s, v = call(studio, "POST", "/api/preview", {"template": name, "params": {}})
    assert s == 200 and v["ok"], v
    g = v["result"]["geometry"]
    assert g["closed_outlines"] >= 1
    assert g["counts"]["labels"] == len(g["labels"]) > 0
    owned = {f["label"] for f in g["faces"] if f["label"] is not None}
    assert owned == set(range(len(g["labels"]))), "every block label sits in a drawn region"
    assert all(lab["class"] in ("steel", "magnet", "copper", "air", "nomesh") for lab in g["labels"])
    print(f"{name}: preview {time.time() - t0:.2f} s, {g['closed_outlines']} regions, {len(g['labels'])} labels")


@pytest.mark.parametrize("name", ["spm", "ipm", "spm_outer"])
def test_live_studio_job(studio, name):
    s, v = call(studio, "POST", "/api/preview", {"template": name, "params": {}})
    offered = {o["id"] for o in v["result"]["offers"]}
    assert {"cogging", "back_emf", "torque_vs_angle", "inductance_dq", "animation"} <= offered
    t0 = time.time()
    s, v = call(studio, "POST", "/api/jobs", {"template": name, "params": {}, "experiments": [
        {"id": "cogging", "options": {"steps": 13}}, {"id": "animation", "options": {"steps": 6}}]})
    assert s == 200 and v["ok"], v
    jid = v["result"]["job"]["id"]
    events = stream(studio, jid)
    elapsed = time.time() - t0
    stages = [e["stage"] for e in events if e["type"] == "stage"]
    assert stages == ["build", "solve", "health", "field", "cogging", "animation"]
    cog = [e for e in events if e["type"] == "progress" and e["offer"] == "cogging" and not e.get("done")]
    assert [e["step"] for e in cog] == list(range(1, 14)) and all("cogging_torque_Nm" in e["values"] for e in cog)
    anim = [e for e in events if e["type"] == "progress" and e["offer"] == "animation" and not e.get("done")]
    assert len(anim) == 6
    assert events[-1]["type"] == "done" and events[-1]["state"] == "done", events[-1]
    s, v = call(studio, "GET", f"/api/jobs/{jid}")
    res = v["result"]["result"]
    assert res["health"]["summary"]["failed"] == 0, res["health"]["summary"]
    assert res["experiments"]["cogging"]["verdict"] == "PASS"
    pp = res["experiments"]["cogging"]["summary"]["peak_to_peak_Nm"]
    assert pp > 0
    gif = Path(res["output_dir"]) / res["experiments"]["animation"]["files"]["gif"]
    assert gif.is_file() and gif.stat().st_size > 0 and res["experiments"]["animation"]["animation"]["frames"] == 6
    assert (Path(res["output_dir"]) / "field_B.png").is_file()
    assert not res["errors"]
    assert res["params_used"] and not any(u["changed"] for u in res["params_used"])
    print(f"{name}: job {elapsed:.1f} s, cogging p-p {pp:.4g} N*m, health {res['verdict']}, gif {gif.stat().st_size} B")


# one job per template added in 0.3.0, with the experiment its metadata offers (reduced sizes for speed)
NEW_TEMPLATE_JOBS = {
    "induction": ({"torque_vs_slip"}, [{"id": "torque_vs_slip", "options": {"points": 4}}]),
    "inductor_ei": ({"inductance_vs_current", "inductance"},
                    [{"id": "inductance_vs_current", "options": {"points": 4}}, {"id": "inductance"}]),
    "transformer": ({"inductance"}, [{"id": "inductance"}]),
    "solenoid": ({"force_vs_position", "inductance"}, [{"id": "force_vs_position", "options": {"steps": 5}}]),
}


@pytest.mark.parametrize("name", sorted(NEW_TEMPLATE_JOBS))
def test_live_studio_job_new_templates(studio, name):
    want, exps = NEW_TEMPLATE_JOBS[name]
    s, v = call(studio, "POST", "/api/preview", {"template": name, "params": {}})
    offered = {o["id"]: o for o in v["result"]["offers"]}
    assert set(offered) == want
    assert {o["id"] for o in offered.values() if o["default"]} == {e["id"] for e in exps} | (
        {"inductance"} if name == "inductor_ei" else set())
    t0 = time.time()
    s, v = call(studio, "POST", "/api/jobs", {"template": name, "params": {}, "experiments": exps})
    assert s == 200 and v["ok"], v
    jid = v["result"]["job"]["id"]
    events = stream(studio, jid)
    elapsed = time.time() - t0
    stages = [e["stage"] for e in events if e["type"] == "stage"]
    assert stages == ["build", "solve", "health", "field"] + [e["id"] for e in exps]
    assert events[-1]["type"] == "done" and events[-1]["state"] == "done", events[-1]
    s, v = call(studio, "GET", f"/api/jobs/{jid}")
    res = v["result"]["result"]
    assert not res["errors"], res["errors"]
    assert res["health"]["summary"]["failed"] == 0, res["health"]["summary"]       # model health not FAIL
    assert (Path(res["output_dir"]) / "field_B.png").is_file()
    verdicts = {k: x["verdict"] for k, x in res["experiments"].items()}
    failing = {k: x["health_summary"]["failing"] for k, x in res["experiments"].items()}
    for e in exps:
        prog = [ev for ev in events if ev["type"] == "progress" and ev["offer"] == e["id"] and not ev.get("done")]
        assert prog and prog[-1]["step"] == prog[-1]["total"]
    if name == "induction":
        prog = [ev for ev in events if ev["type"] == "progress" and ev["offer"] == "torque_vs_slip" and not ev.get("done")]
        assert [ev["values"]["slip"] for ev in prog] == [r[0] for r in res["experiments"]["torque_vs_slip"]["rows"]]
        assert all("torque_Nm" in ev["values"] for ev in prog)                          # the live curve
        assert {h["label"] for h in res["headline"]} >= {"peak torque", "slip at peak torque"}
        assert any(e["key"] == "psi_phase_peak_Wb_at_s0" for e in res["estimates"])
    if name == "transformer":
        # secant mutuals of the M-19 core are not reciprocal at one test current: informational, not FAIL
        rec = {c["name"]: c for c in res["experiments"]["inductance"]["health"]}["mutual_reciprocity"]
        assert rec["ok"] is None and "equal ampere-turns" in rec["message"]
    assert all(vd != "FAIL" for vd in verdicts.values()), failing
    print(f"{name}: job {elapsed:.1f} s, health {res['verdict']}, experiments {verdicts}, failing {failing}, "
          f"headline {[(h['label'], round(h['value'], 5)) for h in res['headline']]}")
