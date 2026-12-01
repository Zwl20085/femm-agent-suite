"""FEMM Studio offline: the HTTP API on 127.0.0.1 with a fake engine (templates, describe, validate
with hints, preview, job lifecycle to a result, SSE event stream, queue and cancel), the security
rules (Host, Origin, token, path traversal, content type) and the FEMM-missing mode."""
import http.client
import json
import threading
import time
from pathlib import Path

import pytest

from femm_agent import templates
from femm_agent.ipc import FemmLinkError
from femm_agent.studio import app as studio_app
from femm_agent.studio import geometry, offers
from femm_agent.studio.server import make_server
from test_experiments import FakeFemm

FIX = Path(__file__).parent / "fixtures"


class StudioFake(FakeFemm):
    """FakeFemm plus bulk arrays (health check, field map), a per-solve delay and kill()."""

    def __init__(self, fixture="spm_age.fem", delay=0.0):
        super().__init__(fixture)
        self.delay = delay
        self.killed = False
        self.closed = False

    def kill(self):
        self.killed = True

    def close(self):
        self.closed = True

    def call(self, name, *args, timeout=None):
        if self.killed:
            raise FemmLinkError("connection to FEMM lost (engine exited?)")
        if name == "mi_analyze" and self.delay:
            time.sleep(self.delay)
        if name == "mo_getallnodes":
            return [0.0, 0.0, 10.0, 0.0, 10.0, 10.0, 0.0, 10.0]
        if name == "mo_getallelements":
            return [1, 2, 3, 6.7, 3.3, 50.0, 1, 1, 3, 4, 3.3, 6.7, 50.0, 2]
        if name == "mo_getallb":
            return [0.5, 0.1, 0.2, 0.3]
        if name == "mo_getalla":
            return [0.001, 0.002]
        return super().call(name, *args, timeout=timeout)


@pytest.fixture
def studio(tmp_path):
    fakes = []

    def factory(cwd, delay=0.0):
        f = StudioFake(delay=studio.delay)
        fakes.append(f)
        return f

    st = studio_app.Studio(tmp_path / "studio", engine_factory=factory, femm_available=lambda: True)
    st.delay = 0.0
    st.fakes = fakes
    studio = st
    srv = make_server(st, 0)
    t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    t.start()
    st.srv = srv
    yield st
    st.shutdown()
    srv.shutdown()
    srv.server_close()


def req(st, method, path, body=None, headers=None, token=True, host=None, raw=None, ctype="application/json"):
    c = http.client.HTTPConnection("127.0.0.1", st.srv.port, timeout=30)
    h = {"Host": host or f"127.0.0.1:{st.srv.port}"}
    if token:
        h["X-Studio-Token"] = st.srv.token
    data = raw
    if body is not None:
        data = json.dumps(body).encode()
    if data is not None:
        h["Content-Type"] = ctype
    h.update(headers or {})
    c.request(method, path, body=data, headers=h)
    r = c.getresponse()
    payload = r.read()
    c.close()
    try:
        return r.status, json.loads(payload), dict(r.getheaders())
    except ValueError:
        return r.status, payload, dict(r.getheaders())


SPM_AGE = {"rotor_method": "age"}          # matches the spm_age fixture the fake engine saves


def wait_job(st, jid, timeout=30):
    t0 = time.time()
    while time.time() - t0 < timeout:
        s, v, _ = req(st, "GET", f"/api/jobs/{jid}")
        if v["result"]["job"]["state"] in ("done", "failed", "cancelled"):
            return v["result"]
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def sse(st, jid, timeout=30):
    c = http.client.HTTPConnection("127.0.0.1", st.srv.port, timeout=timeout)
    c.request("GET", f"/api/jobs/{jid}/events?token={st.srv.token}", headers={"Host": f"127.0.0.1:{st.srv.port}"})
    r = c.getresponse()
    assert r.status == 200 and r.getheader("Content-Type").startswith("text/event-stream")
    events, ids = [], []
    while True:
        line = r.fp.readline()
        if not line:
            break
        line = line.decode().rstrip("\n")
        if line.startswith("id: "):
            ids.append(int(line[4:]))
        if line.startswith("data: "):
            events.append(json.loads(line[6:]))
        if line == "event: end":
            break
    c.close()
    return events, ids


# ============================================================================= catalogue, describe, validate

def test_page_and_static_files(studio):
    s, body, h = req(studio, "GET", "/", token=False)
    assert s == 200 and b"FEMM Studio" in body and h["Content-Type"].startswith("text/html")
    assert "script-src 'self'" in h["Content-Security-Policy"] and h["X-Frame-Options"] == "DENY"
    assert b"http://" not in body.replace(b"http://www.w3.org/2000/svg", b"")      # no external URL in the page
    for name in ("studio.js", "studio.css", "favicon.svg"):
        s, data, _ = req(studio, "GET", "/static/" + name, token=False)
        assert s == 200 and data
        assert b"https://" not in data and b"http://" not in data.replace(b"http://www.w3.org/2000/svg", b"")
    assert req(studio, "GET", "/static/../app.py", token=False)[0] == 404
    assert req(studio, "GET", "/static/%2e%2e/app.py", token=False)[0] == 404


def test_templates_describe_validate(studio):
    s, v, _ = req(studio, "GET", "/api/templates")
    fams = {f["family"]: [t["name"] for t in f["templates"]] for f in v["result"]["families"]}
    assert set(sum(fams.values(), [])) == set(templates.TEMPLATES)        # whatever the registry holds
    assert "ipm" in fams["pm-machine"] and "ccore" in fams["actuator"]
    s, v, _ = req(studio, "GET", "/api/templates/ipm")
    assert v["result"] == json.loads(json.dumps(templates.describe("ipm")))   # schema straight from the registry
    assert req(studio, "GET", "/api/templates/nope")[0] == 404
    s, v, _ = req(studio, "POST", "/api/validate", {"template": "ipm", "params": {"gap": -1}})
    assert s == 200 and v["ok"] is False
    assert v["error"]["field"] == "gap" and "out of range" in v["error"]["message"] and v["error"]["hint"]
    s, v, _ = req(studio, "POST", "/api/validate", {"template": "ipm", "params": {"magnt_w": 3}})
    assert v["ok"] is False and "magnet_w" in v["error"]["hint"]
    s, v, _ = req(studio, "POST", "/api/validate", {"template": "ipm", "params": {"slots": 24, "poles": 4}})
    assert v["ok"] and v["result"]["params"]["slots"] == 24 and len(v["result"]["params"]) == len(
        templates.describe("ipm")["parameters"])
    s, v, _ = req(studio, "POST", "/api/validate", {"template": "ipm", "params": {"steel": "x" * 500}})
    assert v["ok"] is False and v["error"]["field"] == "steel"


def test_preview_geometry_and_offers(studio):
    s, v, _ = req(studio, "POST", "/api/preview", {"template": "spm", "params": SPM_AGE})
    assert s == 200 and v["ok"], v
    pv = v["result"]
    g = pv["geometry"]
    assert g["closed_outlines"] >= 1 and g["counts"]["labels"] == 20 and len(g["labels"]) == 20
    assert {lab["class"] for lab in g["labels"]} >= {"steel", "magnet", "copper", "air"}
    assert all("magdir" in lab for lab in g["labels"] if lab["class"] == "magnet")
    assert {o["id"] for o in pv["offers"]} == {"cogging", "back_emf", "torque_vs_angle", "inductance_dq", "animation"}
    assert pv["meta"]["air_gap_boundary"] == "AGE" and "path" not in pv["meta"]
    s, v2, _ = req(studio, "POST", "/api/preview", {"template": "spm", "params": SPM_AGE})
    assert v2["result"]["cached"] is True and v2["result"]["hash"] == pv["hash"]
    assert len(studio.fakes) == 1                                # one preview engine, reused


def test_offers_follow_metadata_not_names():
    machine = {"rotate_groups": [1], "poles": 6, "slots": 36, "circuits": ["U", "V", "W"], "air_gap_boundary": "G"}
    ids = [o["id"] for o in offers.offers(machine)]
    assert ids == ["cogging", "back_emf", "torque_vs_angle", "inductance_dq", "animation"]
    assert [o["id"] for o in offers.offers({**machine, "slots": None, "circuits": []})] == ["animation"]
    act = offers.offers({"groups": {"plunger": 1, "coil": 3}, "circuits": ["coil"], "units": "millimeters"}, {1: 4.0})
    assert [o["id"] for o in act] == ["force_vs_position", "inductance"]
    assert act[0]["options"][2]["default"] == 1.0                 # dy = 0.25 x the moving group's smaller side
    assert offers.offers({"circuits": ["wire"]}) == []
    name, args, kw = offers.call_spec("cogging", {"steps": 9, "periods": 1.0}, machine)
    assert name == "experiments.cogging" and kw["method"] == "age" and kw["gap_boundary"] == "G" and kw["poles"] == 6
    with pytest.raises(offers.OptionError):
        offers.clean_options(offers.offers(machine)[0], {"steps": 10 ** 6})
    with pytest.raises(offers.OptionError):
        offers.clean_options(offers.offers(machine)[0], {"bogus": 1})


def test_geometry_faces_of_fixture():
    from femm_agent import femfile

    m = femfile.parse_file(FIX / "ccore.fem")
    g = geometry.preview_geometry(m)
    assert g["closed_outlines"] >= 3 and g["counts"]["unlabelled_faces"] == 0
    owned = {f["label"] for f in g["faces"] if f["label"] is not None}
    assert owned == set(range(len(g["labels"])))                  # every label owns a region
    json.dumps(g)


# ============================================================================= jobs

def test_job_lifecycle_and_sse(studio):
    s, v, _ = req(studio, "POST", "/api/jobs", {"template": "spm", "params": SPM_AGE,
                                                "experiments": [{"id": "cogging", "options": {"steps": 7}}]})
    assert s == 200 and v["ok"], v
    jid = v["result"]["job"]["id"]
    events, ids = sse(studio, jid)
    assert ids == list(range(len(ids))) and len(ids) == len(events)
    types = [e["type"] for e in events]
    assert types[0] == "queued" and types[-1] == "done"
    stages = [e["stage"] for e in events if e["type"] == "stage"]
    assert stages == ["build", "solve", "health", "field", "cogging"]
    prog = [e for e in events if e["type"] == "progress"]
    assert [e["step"] for e in prog if not e.get("done")] == list(range(1, 8))
    assert all(e["offer"] == "cogging" for e in prog)
    assert {"angle_deg", "cogging_torque_Nm"} <= set(prog[0]["values"])
    assert any(e.get("done") for e in prog)                       # the experiment's own final event
    assert events[-1]["state"] == "done"
    view = wait_job(studio, jid)
    res = view["result"]
    assert res["verdict"] in ("PASS", "CHECK", "FAIL") and res["health"]["checks"]
    assert all(c["verdict"] in ("PASS", "CHECK", "FAIL") for c in res["health"]["checks"])
    cog = res["experiments"]["cogging"]
    assert cog["verdict"] == cog["health_summary"]["verdict"] and len(cog["rows"]) == 7
    assert res["headline"] and all(h["verdict"] == cog["verdict"] for h in res["headline"])
    assert "experiments.cogging(link, [1]" in res["snippet"] and "templates.build(link, 'spm'" in res["snippet"]
    compile(res["snippet"], "snippet", "exec")
    paths = {f["path"] for f in res["files"]}
    assert "field_B.png" in paths and "reproduce.py" in paths and any(p.endswith("cogging.csv") for p in paths)
    assert Path(res["output_dir"]).is_dir() and studio.fakes[-1].closed     # the job's engine was closed
    csv = next(p for p in paths if p.endswith("cogging.csv"))
    s, data, h = req(studio, "GET", f"/api/jobs/{jid}/files/{csv}?download=1")
    assert s == 200 and data.startswith(b"angle_deg") and "attachment" in h.get("Content-Disposition", "")
    s, data, _ = req(studio, "GET", f"/api/jobs/{jid}/files/field_B.png?token={studio.srv.token}", token=False)
    assert s == 200 and data[:4] == b"\x89PNG"
    # replay from an offset (EventSource reconnect)
    c = http.client.HTTPConnection("127.0.0.1", studio.srv.port, timeout=10)
    c.request("GET", f"/api/jobs/{jid}/events?token={studio.srv.token}",
              headers={"Host": f"127.0.0.1:{studio.srv.port}", "Last-Event-ID": str(len(events) - 3)})
    tail = c.getresponse().read().decode()
    assert tail.count("data: ") == 2 + 1          # the two events after the last id seen, and the end marker
    c.close()


def test_bad_job_requests(studio):
    s, v, _ = req(studio, "POST", "/api/jobs", {"template": "spm", "params": SPM_AGE,
                                                "experiments": [{"id": "force_vs_position"}]})
    assert s == 400 and "not offered" in v["error"]["message"]
    s, v, _ = req(studio, "POST", "/api/jobs", {"template": "spm", "params": SPM_AGE,
                                                "experiments": [{"id": "cogging", "options": {"steps": 1}}]})
    assert s == 400 and v["error"]["field"] == "cogging.steps"
    s, v, _ = req(studio, "POST", "/api/jobs", {"template": "spm", "params": {"slots": -3}, "experiments": []})
    assert s == 400 and v["error"]["field"] == "slots"
    assert req(studio, "GET", "/api/jobs/20260101-000000-abcdef")[0] == 404
    assert req(studio, "GET", "/api/jobs/..%2F..%2Fetc")[0] == 404


def test_queue_and_cancel(studio):
    studio.delay = 0.15
    body = {"template": "spm", "params": SPM_AGE, "experiments": [{"id": "cogging", "options": {"steps": 61}}]}
    j1 = req(studio, "POST", "/api/jobs", body)[1]["result"]["job"]["id"]
    j2 = req(studio, "POST", "/api/jobs", body)[1]["result"]
    assert j2["job"]["state"] == "queued"
    jid2 = j2["job"]["id"]
    s, v, _ = req(studio, "GET", "/api/jobs")
    states = {j["id"]: j["state"] for j in v["result"]["jobs"]}
    assert states[jid2] == "queued"
    assert req(studio, "GET", f"/api/jobs/{jid2}")[1]["result"]["position"] >= 1
    s, v, _ = req(studio, "POST", f"/api/jobs/{jid2}/cancel", {})
    assert v["result"]["state"] == "cancelled"
    t0 = time.time()
    while req(studio, "GET", f"/api/jobs/{j1}")[1]["result"]["job"]["stage"] != "cogging":
        assert time.time() - t0 < 20
        time.sleep(0.05)
    time.sleep(0.4)
    req(studio, "POST", f"/api/jobs/{j1}/cancel", {})
    view = wait_job(studio, j1)
    assert view["job"]["state"] == "cancelled" and time.time() - t0 < 15     # did not run all 61 steps
    events, _ = sse(studio, j1)
    assert events[-1]["type"] == "done" and events[-1]["state"] == "cancelled"
    assert studio.fakes[-1].closed


# ============================================================================= security

def test_host_header_is_checked(studio):
    for bad in ("evil.example:%d" % studio.srv.port, "127.0.0.1:1", "localhost", "attacker.localhost:%d" % studio.srv.port):
        s, v, _ = req(studio, "GET", "/api/status", host=bad)
        assert s == 403 and "host" in v["error"]["message"], bad
        assert req(studio, "GET", "/", token=False, host=bad)[0] == 403
    assert req(studio, "GET", "/api/status", host=f"localhost:{studio.srv.port}")[0] == 200


def test_foreign_origin_is_refused(studio):
    for origin in ("http://evil.example", "null", f"http://127.0.0.1:{studio.srv.port + 1}",
                   f"https://127.0.0.1:{studio.srv.port}"):
        s, v, _ = req(studio, "POST", "/api/jobs", {"template": "spm", "params": {}}, headers={"Origin": origin})
        assert s == 403, origin
        assert req(studio, "GET", "/api/status", headers={"Origin": origin})[0] == 403
    s, v, _ = req(studio, "POST", "/api/validate", {"template": "spm"},
                  headers={"Origin": f"http://localhost:{studio.srv.port}"})
    assert s == 200
    s, v, _ = req(studio, "POST", "/api/validate", {"template": "spm"}, headers={"Sec-Fetch-Site": "cross-site"})
    assert s == 403
    assert studio.jobs == {}                                       # nothing was started


def test_token_is_required(studio):
    s, v, _ = req(studio, "GET", "/api/status", token=False)
    assert s == 401
    assert req(studio, "GET", "/api/templates", headers={"X-Studio-Token": "wrong"}, token=False)[0] == 401
    assert req(studio, "GET", f"/api/status?token={studio.srv.token}", token=False)[0] == 200    # GET may use ?token=
    s, v, _ = req(studio, "POST", f"/api/validate?token={studio.srv.token}", {"template": "spm"}, token=False)
    assert s == 401                                                # state-changing: header only
    assert req(studio, "GET", "/", token=False)[0] == 200          # the page itself needs no token


def test_post_must_be_json_and_no_script_endpoint(studio):
    s, v, _ = req(studio, "POST", "/api/validate", raw=b"template=spm", ctype="application/x-www-form-urlencoded")
    assert s == 415
    s, v, _ = req(studio, "POST", "/api/validate", raw=b"x" * (300 * 1024))
    assert s == 413
    for path in ("/api/eval", "/api/call", "/api/run", "/api/script", "/api/exec"):
        assert req(studio, "POST", path, {"code": "quit()"})[0] == 404
    assert req(studio, "PUT", "/api/jobs", {})[0] == 405
    s, v, _ = req(studio, "POST", "/api/jobs", {"template": "spm", "params": SPM_AGE,
                                                "experiments": [{"id": "cogging", "options": {"steps": "quit()"}}]})
    assert s == 400


def test_file_serving_is_confined_to_the_job_folder(studio, tmp_path):
    jid = req(studio, "POST", "/api/jobs", {"template": "spm", "params": SPM_AGE, "experiments": []})[1]["result"]["job"]["id"]
    wait_job(studio, jid)
    secret = studio.work_dir / "secret.json"
    secret.write_text('{"secret": 1}')
    (studio.work_dir / "jobs" / "secret.png").write_bytes(b"\x89PNGsecret")
    assert req(studio, "GET", f"/api/jobs/{jid}/files/field_B.png")[0] == 200
    for bad in ("../../secret.json", "..%2F..%2Fsecret.json", "%2e%2e/%2e%2e/secret.json", "../secret.png",
                "..\\..\\secret.json", "C:%5Cwindows%5Cwin.ini", "%2Fetc%2Fpasswd", "./field_B.png",
                "field_B.png%00.png", "nonexistent.png", "", "spm.fem/.."):
        s, body, _ = req(studio, "GET", f"/api/jobs/{jid}/files/{bad}")
        assert s in (400, 404), (bad, s)
        assert b"secret" not in (body if isinstance(body, bytes) else json.dumps(body).encode()), bad
    other = req(studio, "POST", "/api/jobs", {"template": "spm", "params": SPM_AGE, "experiments": []})[1]["result"]["job"]["id"]
    wait_job(studio, other)
    s, _, _ = req(studio, "GET", f"/api/jobs/{jid}/files/..%2F{other}%2Ffield_B.png")
    assert s in (400, 404)                                         # not even another job's folder


def test_femm_missing_mode(tmp_path):
    st = studio_app.Studio(tmp_path / "s", engine_factory=lambda cwd: pytest.fail("no engine without FEMM"),
                           femm_available=lambda: False)
    srv = make_server(st, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    st.srv = srv
    try:
        s, v, _ = req(st, "GET", "/api/status")
        assert v["result"]["femm"] is False and v["result"]["doctor"]["checks"]
        assert req(st, "GET", "/api/templates")[1]["ok"]
        s, v, _ = req(st, "POST", "/api/validate", {"template": "ipm", "params": {"gap": 0.8}})
        assert v["ok"]                                             # the form still validates offline
        s, v, _ = req(st, "POST", "/api/preview", {"template": "ipm", "params": {}})
        assert s == 503 and v["doctor"]["checks"] and "FEMM_DIR" in v["error"]["hint"]
        s, v, _ = req(st, "POST", "/api/jobs", {"template": "ipm", "params": {}, "experiments": []})
        assert s == 503 and "doctor" in v
    finally:
        st.shutdown()
        srv.shutdown()
        srv.server_close()


def test_cli_entry_points(monkeypatch):
    import femm_agent.studio as studio_pkg

    assert studio_pkg._parser().parse_args(["--port", "0", "--no-browser"]).no_browser
    text = (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    assert 'femm-studio = "femm_agent.studio:cli"' in text
    static = Path(studio_pkg.__file__).parent / "static"
    assert {p.name for p in static.iterdir()} >= {"index.html", "studio.js", "studio.css", "favicon.svg"}
