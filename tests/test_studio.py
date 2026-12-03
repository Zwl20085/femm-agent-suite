"""FEMM Studio with the FEMM 5 backend offline: the HTTP API on 127.0.0.1 with a fake engine (templates, describe, validate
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
    for name in ("js/main.js", "js/shell/dock.js", "base.css", "shell.css", "theme.js", "favicon.svg"):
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
    est = pv["meta"]["mesh_estimate"]                     # shown under the form when it carries a warning
    assert est["elements"] > 1000 and est["warning"] is None and est["threshold"] == 200_000
    assert {lab["class"] for lab in g["labels"]} >= {"steel", "magnet", "copper", "air"}
    assert all("magdir" in lab for lab in g["labels"] if lab["class"] == "magnet")
    assert {o["id"] for o in pv["offers"]} == {"cogging", "back_emf", "torque_vs_angle", "inductance_dq", "dq_map",
                                               "efficiency_map", "animation"}
    assert pv["meta"]["air_gap_boundary"] == "AGE" and "path" not in pv["meta"]
    s, v2, _ = req(studio, "POST", "/api/preview", {"template": "spm", "params": SPM_AGE})
    assert v2["result"]["cached"] is True and v2["result"]["hash"] == pv["hash"]
    assert len(studio.fakes) == 1                                # one preview engine, reused


def test_preview_geometry_error_is_an_input_error(studio, monkeypatch):
    """A builder's GeometryError (parameters the validator let through but that cannot be drawn) is a 400
    input error with the builder's message and hint, not a 500 'preview build failed'; the engine stays."""
    import dataclasses

    from femm_agent.templates_pm import GeometryError

    def bad_builder(link, path, **kw):
        raise GeometryError("magnet does not fit in the pole pitch", "Reduce magnet_arc_deg below 170.")

    monkeypatch.setitem(templates.TEMPLATES, "spm", dataclasses.replace(templates.TEMPLATES["spm"], builder=bad_builder))
    s, v, _ = req(studio, "POST", "/api/preview", {"template": "spm", "params": SPM_AGE})
    assert s == 400 and v["ok"] is False, v
    assert v["error"]["message"] == "magnet does not fit in the pole pitch"
    assert v["error"]["hint"] == "Reduce magnet_arc_deg below 170."
    assert "preview build failed" not in json.dumps(v)
    assert len(studio.fakes) == 1 and not studio.fakes[0].closed     # input error: the preview engine is kept


def test_offers_follow_metadata_not_names():
    machine = {"rotate_groups": [1], "poles": 6, "slots": 36, "circuits": ["U", "V", "W"], "air_gap_boundary": "G"}
    ids = [o["id"] for o in offers.offers(machine)]
    assert ids == ["cogging", "back_emf", "torque_vs_angle", "inductance_dq", "animation"]
    assert [o["id"] for o in offers.offers({**machine, "slots": None, "circuits": []})] == ["animation"]
    # a PM machine (magnet key) with three circuits also gets the dq map and the efficiency map
    pm = [o["id"] for o in offers.offers({**machine, "magnet": "N42"})]
    assert pm == ["cogging", "back_emf", "torque_vs_angle", "inductance_dq", "dq_map", "efficiency_map", "animation"]
    act = offers.offers({"groups": {"plunger": 1, "coil": 3}, "motion": {"groups": [1], "direction": [0, 1]},
                         "circuits": ["coil"], "units": "millimeters"}, {1: 4.0})
    assert [o["id"] for o in act] == ["force_vs_position", "inductance"]
    assert act[0]["options"][2]["default"] == 1.0                 # dy = 0.25 x the moving group's smaller side
    assert act[0]["default"] and not act[1]["default"]
    # groups alone (a transformer's windings) do not make a moving part; no keys, no offers
    assert offers.offers({"groups": {"core": 2, "primary": 3}, "circuits": ["primary", "secondary"]}) == []
    assert offers.offers({"circuits": ["wire"]}) == []
    name, args, kw = offers.call_spec("cogging", {"steps": 13, "periods": 1.0}, machine)
    assert name == "experiments.cogging" and kw["method"] == "age" and kw["gap_boundary"] == "G" and kw["poles"] == 6
    cog = offers.offers(machine)[0]
    assert cog["options"][0]["min"] == 13 and "virtual work" in cog["options"][0]["hint"]
    with pytest.raises(offers.OptionError):
        offers.clean_options(cog, {"steps": 9})                    # below 13: refused with the reason in the hint
    with pytest.raises(offers.OptionError):
        offers.clean_options(offers.offers(machine)[0], {"steps": 10 ** 6})
    with pytest.raises(offers.OptionError):
        offers.clean_options(offers.offers(machine)[0], {"bogus": 1})


def _cogging_offer():
    machine = {"rotate_groups": [1], "poles": 6, "slots": 9, "air_gap_boundary": "G", "circuits": ["A", "B", "C"]}
    return offers.offers(machine)[0]


PERIODS = [0.25, 0.5, 0.75, 1.0, 1.01, 1.5, 2.0, 2.5, 3.0, 3.3, 4.0]


def test_cogging_steps_minimum_rule_matches_the_server():
    """The page's minimum for cogging steps follows `periods` by the rule the server enforces."""
    cog = _cogging_offer()
    r = cog["options"][0]["min_rule"]
    for p in PERIODS:
        page = max(r["floor"], __import__("math").ceil(r["per"] * p - 1e-9) + r["plus"])
        assert page == offers.cogging_min_steps(p), p
        offers.clean_options(cog, {"steps": page, "periods": p})               # the page's minimum is accepted
        if page > 13:
            with pytest.raises(offers.OptionError):
                offers.clean_options(cog, {"steps": page - 1, "periods": p})   # one below it is refused


def test_page_offer_minimum_follows_periods():
    """Run the page's own optValue / dynMin / hintText (js/offers.js) under node."""
    import base64
    import shutil
    import subprocess

    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    # a data: URL, so node reads the file as an ES module wherever it is installed (a site-packages copy has no
    # package.json saying "type": "module"); offers.js imports nothing
    src = (Path(studio_app.__file__).parent / "static" / "js" / "offers.js").read_bytes()
    mod = "data:text/javascript;base64," + base64.b64encode(src).decode()
    cog = _cogging_offer()
    prog = (f"import {{ dynMin, hintText }} from {json.dumps(mod)};\n"
            f"const o = {json.dumps(cog)};\n"
            f"const out = {json.dumps(PERIODS)}.map((p) => {{ const opts = {{ periods: p }}; "
            "return [dynMin(o, opts, o.options[0]), hintText(o, opts, o.options[0], dynMin(o, opts, o.options[0]))]; });\n"
            "out.push([dynMin(o, {}, o.options[0]), '']);\n"
            "console.log(JSON.stringify(out));\n")
    res = json.loads(subprocess.run([node, "--input-type=module", "-e", prog], capture_output=True, text=True,
                                    check=True).stdout)
    for p, (lo, hint) in zip(PERIODS, res):
        assert lo == offers.cogging_min_steps(p) and hint.startswith(f"steps: at least {lo} for ")
    assert res[-1][0] == offers.cogging_min_steps(1.0)                          # default periods


def test_offers_for_the_new_templates_come_from_metadata_keys():
    from femm_agent import experiments_induction
    from test_templates import Rec as Rec2

    def meta_of(name, **params):
        return templates.build(Rec2(), name, f"m/{name}.fem", **params)

    im = meta_of("induction")
    o = offers.offers(im)
    assert [x["id"] for x in o] == ["torque_vs_slip"] and o[0]["default"]
    opts = offers.clean_options(o[0], {})
    assert opts == {"slip_max": 1.0, "points": 10, "average_positions": False}
    name, args, kw = offers.call_spec("torque_vs_slip", opts, im)
    assert name == "experiments_induction.torque_vs_slip" and offers.resolve(name) is experiments_induction.torque_vs_slip
    assert args[0][0] == 0.0 and args[0][-1] == 1.0 and len(args[0]) == 10 and args[0] == sorted(args[0])
    assert args[0][1] == pytest.approx(0.005)
    assert kw["poles"] == 4 and kw["current"] == im["slip_test"]["current"] and "rotor_angles" not in kw
    kw2 = offers.call_spec("torque_vs_slip", dict(opts, average_positions=True), im)[2]
    assert kw2["rotor_angles"] == pytest.approx(im["rotor_angles_one_pitch"])
    assert "experiments_induction.torque_vs_slip(link, [0.0, 0.005" in offers.call_line("torque_vs_slip", opts, im)

    ind = meta_of("inductor_ei")
    o = {x["id"]: x for x in offers.offers(ind)}
    assert list(o) == ["inductance_vs_current", "inductance"] and o["inductance_vs_current"]["default"]
    lo = offers.clean_options(o["inductance_vs_current"], {})
    name, args, kw = offers.call_spec("inductance_vs_current", lo, ind)
    assert name == "experiments.inductance" and kw["circuits"] == ["coil"] and len(kw["currents"]) == lo["points"]
    assert kw["currents"][-1] == pytest.approx(max(ind["inductance_test"]["currents"]))

    tr = meta_of("transformer")
    o = offers.offers(tr)
    assert [x["id"] for x in o] == ["inductance"] and o[0]["default"]
    assert o[0]["options"][0]["default"] == tr["current_primary"]
    assert offers.call_spec("inductance", {"current": 0.2}, tr)[2]["circuits"] == ["primary", "secondary"]

    so = meta_of("solenoid")
    o = {x["id"]: x for x in offers.offers(so)}
    assert list(o) == ["force_vs_position", "inductance"] and o["force_vs_position"]["default"]
    fo = offers.clean_options(o["force_vs_position"], {})
    assert fo["group"] == 1 and fo["dx"] == 0 and fo["dy"] == pytest.approx(0.1 * so["gap_mm"]) and fo["steps"] == 9

    for m in (im, ind, tr, so):                       # every reproduction snippet compiles
        chosen = [(x["id"], offers.clean_options(x, {})) for x in offers.offers(m)]
        compile(offers.snippet(m["kind"], {}, chosen, m, "0.3.0", "job"), "snippet", "exec")


def test_headline_reads_list_entries():
    res = {"summary": {"L_secant_H": {"coil": [6e-3, 5e-3, 2.5e-3]}}, "health_summary": {"verdict": "CHECK"}}
    h = offers.headline("inductance_vs_current", res, {"circuits": ["coil"]})
    assert [x["value"] for x in h] == pytest.approx([6.0, 2.5]) and h[0]["unit"] == "mH"
    slip = {"summary": {"peak_torque_Nm": 2.48, "slip_at_peak": 0.03, "synchronous_speed_rpm": 1500.0},
            "health_summary": {"verdict": "CHECK"}}
    assert [x["value"] for x in offers.headline("torque_vs_slip", slip, {})] == [2.48, 0.03, 1500.0]


def test_params_used_marks_changes():
    full = templates.validate("solenoid", {"gap": 1.5})
    from femm_agent.studio.backends.femm5 import Femm5Backend

    used = Femm5Backend().params_used("solenoid", full)
    assert [u["name"] for u in used] == [q["name"] for q in templates.describe("solenoid")["parameters"]]
    ch = [u["name"] for u in used if u["changed"]]
    assert ch == ["gap"]
    assert studio_app._same(2, 2.0) and not studio_app._same(True, 1) and studio_app._same(None, None)


def test_geometry_faces_of_fixture():
    from femm_agent import femfile

    m = femfile.parse_file(FIX / "ccore.fem")
    g = geometry.preview_geometry(m)
    assert g["closed_outlines"] >= 3 and g["counts"]["unlabelled_faces"] == 0
    owned = {f["label"] for f in g["faces"] if f["label"] is not None}
    assert owned == set(range(len(g["labels"])))                  # every label owns a region
    json.dumps(g)


def test_magnet_polarity_rule():
    from femm_agent import femfile

    g = geometry.preview_geometry(femfile.parse_file(FIX / "spm_age.fem"))
    mags = [lab for lab in g["labels"] if lab["class"] == "magnet"]
    assert [m["polarity"] for m in mags] == ["out", "in", "out", "in"]          # alternating poles of the 4-pole spm
    assert [m["direction"] for m in mags] == [0.0, 270.0, 180.0, 90.0]
    pol = {f["label"]: f["polarity"] for f in g["faces"] if f["class"] == "magnet"}
    assert sorted(pol.values()) == ["in", "in", "out", "out"]                   # faces carry their label's polarity
    P = geometry.magnet_polarity
    # V magnet at 45 deg polar angle, magnetised 30 deg off the radius either way: still outward
    assert P(10 * 0.7071, 10 * 0.7071, 45 + 30) == "out" and P(7.07, 7.07, 45 - 30) == "out"
    assert P(7.07, 7.07, 45 + 180 - 60) == "in"
    assert P(7.07, 7.07, 45 + 90) == "side" and P(7.07, 7.07, 45 + 75) == "side"    # tangential (parallel) magnetisation
    assert P(7.07, 7.07, 45 + 69) == "out"                                      # cos 69 deg = 0.358 > 0.35
    assert P(5.0, 2.0, 0.0, axisymmetric=True) == "out" and P(5.0, 2.0, 90.0, axisymmetric=True) == "side"
    assert P(3.0, 4.0, None) == "side"
    D = geometry.magnet_direction
    assert D(0, "theta", 0.0, 2.0) == pytest.approx(90.0) and D(0, "theta + 180", 2.0, 0.0) == pytest.approx(180.0)
    assert D(0, "theta-90", 0.0, 2.0) == pytest.approx(0.0) and D(0, "45*sin(theta)", 1, 1) is None and D(30, None, 1, 1) == 30


def test_geometry_splits_edges_at_t_junctions():
    """A divider ending mid-edge (on a segment, and on an arc) splits that edge as FEMM's mesher does:
    four regions, each owning one label (unsplit, the walk merged them into fewer faces)."""
    from femm_agent import femfile

    m = femfile.parse_file(FIX / "tjunction.fem")
    verts, edges = geometry.planar_graph(m)
    assert (0, 4) in edges and (1, 4) in edges and (0, 1) not in edges      # bottom edge split at node 4
    assert (3, 5) in edges and (2, 5) in edges and (2, 3) not in edges      # top edge split at node 5
    g = geometry.preview_geometry(m)
    assert g["closed_outlines"] == 4 and g["counts"]["unlabelled_faces"] == 0
    assert sorted(f["label"] for f in g["faces"]) == [0, 1, 2, 3]
    areas = sorted(round(f["area"], 1) for f in g["faces"])
    assert areas[2:] == [100.0, 100.0] and 76 < areas[0] <= areas[1] < 78.6   # quarter discs (sampled arcs)
    # the arc stays one boundary polyline from node 2 to node 3 through the apex (10, 20)
    assert len(g["boundaries"]) == 1 and g["boundaries"][0]["boundary"] == "A=0"
    pts = g["boundaries"][0]["pts"]
    assert pts[0] == [20.0, 10.0] and pts[-1] == [0.0, 10.0] and any(abs(p[0] - 10) < 1e-6 and abs(p[1] - 20) < 1e-6 for p in pts)
    # templates' own drawings have no T-junction: the same faces as before the split was added
    # (spm_age: 21 faces, the unlabelled one is the air-gap element band, which carries no label)
    for name, faces, unlabelled in (("ccore.fem", 12, 0), ("spm_age.fem", 21, 1)):
        c = geometry.preview_geometry(femfile.parse_file(FIX / name))["counts"]
        assert (c["faces"], c["unlabelled_faces"]) == (faces, unlabelled), name


# ============================================================================= jobs

def test_job_lifecycle_and_sse(studio):
    s, v, _ = req(studio, "POST", "/api/jobs", {"template": "spm", "params": SPM_AGE,
                                                "experiments": [{"id": "cogging", "options": {"steps": 13}}]})
    assert s == 200 and v["ok"], v
    jid = v["result"]["job"]["id"]
    events, ids = sse(studio, jid)
    assert ids == list(range(len(ids))) and len(ids) == len(events)
    types = [e["type"] for e in events]
    assert types[0] == "queued" and types[-1] == "done"
    stages = [e["stage"] for e in events if e["type"] == "stage"]
    assert stages == ["build", "solve", "health", "field", "cogging"]
    # the job carries its own chart spec (a job reopened under another template still draws its curve)
    st = {e["stage"]: e for e in events if e["type"] == "stage"}
    assert st["cogging"]["chart"]["x"] == "angle_deg" and st["cogging"]["chart"]["y"] == "cogging_torque_Nm"
    assert st["cogging"]["chart"]["title"] == "Cogging torque" and st["build"]["chart"] is None
    prog = [e for e in events if e["type"] == "progress"]
    assert [e["step"] for e in prog if not e.get("done")] == list(range(1, 14))
    assert all(e["offer"] == "cogging" for e in prog)
    assert {"angle_deg", "cogging_torque_Nm"} <= set(prog[0]["values"])
    assert any(e.get("done") for e in prog)                       # the experiment's own final event
    assert events[-1]["state"] == "done"
    view = wait_job(studio, jid)
    res = view["result"]
    assert res["verdict"] in ("PASS", "CHECK", "FAIL") and res["health"]["checks"]
    assert all(c["verdict"] in ("PASS", "CHECK", "FAIL") for c in res["health"]["checks"])
    cog = res["experiments"]["cogging"]
    assert cog["verdict"] == cog["health_summary"]["verdict"] and len(cog["rows"]) == 13
    assert view["job"]["charts"]["cogging"]["xlabel"].startswith("rotor angle")
    assert res["headline"] and all(h["verdict"] == cog["verdict"] for h in res["headline"])
    used = {u["name"]: u for u in res["params_used"]}
    assert used["rotor_method"]["value"] == "age" and used["rotor_method"]["changed"]
    assert [u["name"] for u in res["params_used"] if u["changed"]] == ["rotor_method"]
    assert cog["options"] == {"steps": 13, "periods": 1.0}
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


def _two_cogging_jobs(st, steps=(13, 13)):
    ids = []
    for k, n in enumerate(steps):
        params = dict(SPM_AGE, **({"magnet_t": 3.5} if k else {}))
        v = req(st, "POST", "/api/jobs", {"template": "spm", "params": params,
                                          "experiments": [{"id": "cogging", "options": {"steps": n}}]})[1]
        ids.append(v["result"]["job"]["id"])
    for j in ids:
        wait_job(st, j)
    return ids


def test_compare_jobs_content(studio):
    ja, jb = _two_cogging_jobs(studio, (13, 25))
    s, v, _ = req(studio, "GET", f"/api/jobs/{jb}/compare/{ja}")          # this job (B) against an earlier one (A)
    assert s == 200 and v["ok"], v
    c = v["result"]
    assert c["a"]["id"] == ja and c["b"]["id"] == jb and c["same_template"]
    assert [(p["name"], p["a"], p["b"]) for p in c["params"]] == [("magnet_t", 3.0, 3.5)]
    ra, rb = (wait_job(studio, j)["result"] for j in (ja, jb))
    assert c["verdict"] == studio_app.combined_verdict(ra["verdict"], rb["verdict"])
    assert len(c["headline"]) == len(ra["headline"]) + 1                 # + |B| max of the field map
    for h in c["headline"]:
        assert h["verdict"] == studio_app.combined_verdict(h["verdict_a"], h["verdict_b"])     # the weaker of the two
        if h["a"] is not None and h["b"] is not None:
            assert h["diff"] == pytest.approx(h["b"] - h["a"])
    (e,) = c["experiments"]
    assert e["id"] == "cogging" and e["title"] == "Cogging torque" and e["options_b"]["steps"] == 25
    assert e["verdict"] == studio_app.combined_verdict(e["verdict_a"], e["verdict_b"])
    assert e["curve"]["x"] == "angle_deg" and len(e["curve"]["a"]) == 13 and len(e["curve"]["b"]) == 25
    assert e["summary"] and all({"key", "a", "b", "diff", "rel_diff", "differs"} <= set(r) for r in e["summary"])
    # the experiment output came from its own JSON (full rows), not from the compact copy
    assert any(col["rows_compared"] >= 1 for col in e["columns"])
    assert any(d.startswith(f"A ({ja})") for d in c["doubts"]) and any(d.startswith(f"B ({jb})") for d in c["doubts"])
    if c["verdict"] != "PASS":
        assert "weaker verdict" in c["doubts"][0] and f"as a whole is {c['verdict']}" in c["doubts"][0]
    assert studio_app.combined_verdict("PASS", "PASS") == "PASS"
    assert studio_app.combined_verdict("PASS", "CHECK") == "CHECK" and studio_app.combined_verdict("PASS", None) == "CHECK"
    assert studio_app.combined_verdict("CHECK", "FAIL") == "FAIL"


def test_compare_endpoint_security_and_validation(studio):
    ja, jb = _two_cogging_jobs(studio)
    path = f"/api/jobs/{jb}/compare/{ja}"
    assert req(studio, "GET", path, token=False)[0] == 401
    assert req(studio, "GET", path, token=False, headers={"X-Studio-Token": "wrong"})[0] == 401
    assert req(studio, "GET", f"{path}?token={studio.srv.token}", token=False)[0] == 200       # GET may use ?token=
    assert req(studio, "GET", path, host="evil.example:%d" % studio.srv.port)[0] == 403
    assert req(studio, "GET", path, headers={"Origin": "http://evil.example"})[0] == 403
    assert req(studio, "POST", path, {})[0] == 404                       # read-only: no POST route
    s, v, _ = req(studio, "GET", f"/api/jobs/{jb}/compare/{jb}")
    assert s == 400 and "itself" in v["error"]["message"]
    for bad in ("..%2F..%2Fsecret", "20260101-000000-zzzzzz", "x", "%2e%2e", "20260101-000000-abcdef%2F..",
                "C:%5Cwindows"):
        s, v, _ = req(studio, "GET", f"/api/jobs/{jb}/compare/{bad}")
        assert s == 404, (bad, s)
    assert req(studio, "GET", f"/api/jobs/20260101-000000-abcdef/compare/{ja}")[0] == 404     # unknown job
    assert req(studio, "GET", f"/api/jobs/{jb}/compare/{ja}/extra")[0] == 404
    # a job that has not finished cannot be compared
    studio.delay = 0.2
    run = req(studio, "POST", "/api/jobs", {"template": "spm", "params": SPM_AGE,
                                            "experiments": [{"id": "cogging", "options": {"steps": 61}}]})[1]["result"]["job"]["id"]
    s, v, _ = req(studio, "GET", f"/api/jobs/{run}/compare/{ja}")
    assert s == 409 and "no result yet" in v["error"]["message"] and v["error"]["hint"]
    req(studio, "POST", f"/api/jobs/{run}/cancel", {})
    wait_job(studio, run)


def test_job_images_have_dark_twins_but_downloads_stay_light(studio):
    jid = _two_cogging_jobs(studio, (13,))[0]
    res = wait_job(studio, jid)["result"]
    paths = {f["path"] for f in res["files"]}
    assert not any(p.endswith(".dark.png") for p in paths)               # downloads list only the light images
    assert res["dark"]["field_B.png"] == "field_B.dark.png"
    pngs = [p for p in paths if p.endswith(".png")]
    assert len(pngs) >= 3 and set(res["dark"]) == set(pngs)               # field map + cogging torque + harmonics
    s, data, h = req(studio, "GET", f"/api/jobs/{jid}/files/field_B.dark.png")
    assert s == 200 and data[:4] == b"\x89PNG" and h["Content-Type"] == "image/png"
    # without dark images (Studio option) nothing extra is written
    studio.dark_images = False
    jid2 = _two_cogging_jobs(studio, (13,))[0]
    res2 = wait_job(studio, jid2)["result"]
    assert res2["dark"] == {} and not list(Path(res2["output_dir"]).rglob("*.dark.png"))


def test_animation_gif_dark_twin_is_served_not_listed(tmp_path):
    import types

    job = types.SimpleNamespace(dir=tmp_path)
    (tmp_path / "animation").mkdir()
    for name in ("animation/animation.gif", "animation/animation.dark.gif", "field_B.png", "field_B.dark.png",
                 "plot.png"):
        (tmp_path / name).write_bytes(b"x")
    files = studio_app._listing(job)
    assert {f["path"] for f in files} == {"animation/animation.gif", "field_B.png", "plot.png"}
    assert studio_app._dark_twins(job, files) == {"animation/animation.gif": "animation/animation.dark.gif",
                                                 "field_B.png": "field_B.dark.png"}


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
        assert v["result"]["available"] is False and v["result"]["doctor"]["checks"]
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
    assert studio_pkg._parser().parse_args([]).backend == "femm5"
    assert studio_pkg._parser().parse_args(["--backend", "mock"]).backend == "mock"
    text = (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    assert 'femm-studio = "femm_agent.studio:cli"' in text
    static = Path(studio_pkg.__file__).parent / "static"
    assert {p.name for p in static.iterdir()} >= {"index.html", "theme.js", "base.css", "shell.css", "favicon.svg"}
    assert (static / "js" / "main.js").is_file() and not (static / "studio.js").exists()
