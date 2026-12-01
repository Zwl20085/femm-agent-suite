"""Offline tests for the 0.3.0 review findings 2-10 (finding 1 is in test_security.py). Each test
names its finding; each failed on the code before the fix."""
import time

import pytest

from femm_agent import templates

INT_PARAMS = [(t.name, q.name, q.max) for t in templates.TEMPLATES.values() for q in t.params if q.type == "int"]


# ----------------------------------------------------------------------------- finding 2: bounded counts

def test_f2_huge_slot_count_is_refused_at_once():
    t0 = time.perf_counter()
    with pytest.raises(templates.TemplateInputError) as ei:
        templates.validate("ipm", {"slots": 3e6})
    assert time.perf_counter() - t0 < 0.5 and "out of range" in str(ei.value)


@pytest.mark.parametrize("name,param,mx", INT_PARAMS)
def test_f2_every_count_has_a_maximum(name, param, mx):
    assert mx is not None
    with pytest.raises(templates.TemplateInputError) as ei:
        templates.validate(name, {param: int(mx) + 1})
    assert "out of range" in str(ei.value) and param in str(ei.value)


@pytest.mark.parametrize("name", [n for n, t in templates.TEMPLATES.items()
                                  if any(q.name == "slots" for q in t.params)])
def test_f2_validation_at_the_cap_is_fast(name):
    worst = 0.0
    for kw in ({"slots": 1000}, {"slots": 999, "poles": 6}, {"poles": 1000},
               {"slots": 996, "poles": 166}):
        t0 = time.perf_counter()
        try:
            templates.validate(name, kw)
        except templates.TemplateInputError:
            pass
        worst = max(worst, time.perf_counter() - t0)
    assert worst < 0.5, worst


# ----------------------------------------------------------------------------- finding 3: sweep_mean order


def test_f3_sweep_mean_does_not_depend_on_the_order():
    from femm_agent import experiments as ex

    # reviewer's case: [0, 20, 10] / [1, 2, 3] is the sweep 0, 10, 20 -> 1, 3, 2: (2 * 10 + 2.5 * 10) / 20
    assert ex.sweep_mean([0, 20, 10], [1, 2, 3]) == pytest.approx(2.25)
    assert ex.sweep_mean([20, 10, 0], [2, 3, 1]) == pytest.approx(2.25)          # descending sweep
    assert ex.sweep_mean([0, 10, 20], [1, 3, 2]) == pytest.approx(2.25)
    # a repeated angle: its values are averaged, whatever order they come in
    a = ex.sweep_mean([0, 10, 10, 20], [1, 2, 4, 2])
    b = ex.sweep_mean([0, 10, 10, 20], [1, 4, 2, 2])
    assert a == b == pytest.approx(ex.sweep_mean([0, 10, 20], [1, 3, 2]))
    assert ex.sweep_mean([5, 5], [1.0, 3.0]) == 2.0                              # one angle: plain mean
    with pytest.raises(ValueError):
        ex.sweep_mean([], [])


# ----------------------------------------------------------------------------- finding 5: inductance_test kwargs


@pytest.mark.parametrize("name", ["inductor_ei", "transformer"])
def test_f5_inductance_test_is_the_tools_keyword_arguments(name, tmp_path):
    import inspect

    from femm_agent.server import build_server
    from femm_agent.sessions import SessionManager
    from test_templates import Rec

    meta = templates.build(Rec(), name, f"m/{name}.fem")
    it = meta["inductance_test"]
    _mcp, ctx = build_server(SessionManager(default_work_dir=tmp_path))
    tool = ctx.extras["tools"]["femm_experiment_inductance"]
    inspect.signature(tool).bind(**it)                     # TypeError before the fix ('note', ...)
    from femm_agent import experiments
    inspect.signature(experiments.inductance).bind(None, **it)
    assert meta["inductance_test_note"]


# ----------------------------------------------------------------------------- finding 6: reciprocity linearity


def _linear_iron_fixture(tmp_path):
    """spm_age.fem with the M-19 B-H curve removed: PM model, linear iron."""
    import re
    from pathlib import Path

    text = (Path(__file__).parent / "fixtures" / "spm_age.fem").read_text(encoding="utf-8")
    text, n = re.subn(r"(<BlockName> = \"M-19 14 mil\".*?<BHPoints> = )61\n(.*?)(\s*<EndBlock>)",
                      lambda m: m.group(1) + "0" + m.group(3), text, count=1, flags=re.S)
    assert n == 1
    p = tmp_path / "spm_linear_iron.fem"
    p.write_text(text, encoding="utf-8")
    return p


def test_f6_linearity_for_reciprocity_comes_from_the_bh_data(tmp_path):
    from pathlib import Path

    from femm_agent import experiments_sweeps as sw
    from femm_agent import femfile

    pm_nonlinear = femfile.parse_file(Path(__file__).parent / "fixtures" / "spm_age.fem")
    pm_linear = femfile.parse_file(_linear_iron_fixture(tmp_path))
    assert any(float(m.get("H_c") or 0) > 0 for m in pm_linear.materials())          # a magnet is there
    assert sw.linear_bh(pm_linear) is True and sw.linear_bh(pm_nonlinear) is False
    assert sw.linear_bh(femfile.parse_file(Path(__file__).parent / "fixtures" / "ccore.fem")) is True



def test_f6_pm_model_with_linear_iron_gets_a_hard_reciprocity_check(tmp_path):
    from femm_agent import experiments as ex
    from test_experiments import FakeFemm

    class Fake(FakeFemm):
        M = {("A", "B"): 2e-4, ("B", "A"): 3e-4}       # 10 % of L_self = 1 mH

        def _psi(self, name):
            return super()._psi(name) + sum(self.M.get((name, k), 0.0) * i for k, i in self.currents.items())

    lin = Fake("spm_age.fem")
    lin.fixture = _linear_iron_fixture(tmp_path)
    r = ex.inductance(lin, circuits=["A", "B"], current=2.0, out_dir=tmp_path / "lin")
    chk = next(c for c in r["health"] if c["name"] == "mutual_reciprocity")
    assert chk["ok"] is False                                          # informational (None) before the fix
    r = ex.inductance(Fake("spm_age.fem"), circuits=["A", "B"], current=2.0, out_dir=tmp_path / "nl")
    chk = next(c for c in r["health"] if c["name"] == "mutual_reciprocity")
    assert chk["ok"] is None and "nonlinear B-H" in chk["message"]     # nonlinear iron: informational


# ----------------------------------------------------------------------------- finding 4: abc_radius encloses the model


@pytest.mark.parametrize("name,extra", [("solenoid", {}), ("inductor_ei", {}), ("inductor_ei", {"gap_location": "all"}),
                                        ("transformer", {}), ("transformer", {"core_type": "core"}), ("ccore", {})])
def test_f4_abc_radius_must_enclose_the_model(name, extra):
    from femm_agent import templates_devices as td

    with pytest.raises(templates.TemplateInputError) as ei:
        templates.validate(name, {**extra, "abc_radius": 5})          # validated before, failed at solve
    assert "abc_radius" in str(ei.value) and ei.value.hint
    p = templates.validate(name, extra)
    if name == "ccore":
        return
    ext = {"solenoid": td.solenoid_abc_extent, "inductor_ei": td.inductor_ei_abc_extent,
           "transformer": td.transformer_abc_extent}[name](**p)
    # measured live (tests/live/test_live_review_findings.py): 0.99 x extent fails to mesh, 1.01 x solves
    with pytest.raises(templates.TemplateInputError):
        templates.validate(name, {**extra, "abc_radius": 1.05 * ext})
    assert templates.validate(name, {**extra, "abc_radius": 1.2 * ext})["abc_radius"] == pytest.approx(1.2 * ext)


# ----------------------------------------------------------------------------- findings 7 and 8: Studio offer limits

MACHINE = {"rotate_groups": [1], "poles": 4, "slots": 12, "circuits": ["A", "B", "C"], "air_gap_boundary": "AGE"}


def test_f7_animation_frames_are_capped_and_the_hint_says_so():
    from femm_agent.studio import offers

    anim = next(o for o in offers.offers(MACHINE) if o["id"] == "animation")
    steps = next(o for o in anim["options"] if o["name"] == "steps")
    assert steps["max"] == 72 and "72" in steps["hint"] and "memory" in steps["hint"]
    assert offers.clean_options(anim, {"steps": 72})["steps"] == 72
    with pytest.raises(offers.OptionError) as ei:
        offers.clean_options(anim, {"steps": 361})                   # accepted before the fix
    assert ei.value.field == "steps"


def test_f7_frames_are_stored_compactly():
    import inspect

    from femm_agent import animation

    src = inspect.getsource(animation.rotation_frames)
    assert "np.int32" in src and "np.float32" in src


@pytest.mark.parametrize("periods,need", [(0.25, 13), (1.0, 13), (1.5, 19), (2.0, 25), (4.0, 49)])
def test_f8_cogging_minimum_scales_with_periods(periods, need):
    from femm_agent import experiments
    from femm_agent.studio import offers

    cog = next(o for o in offers.offers(MACHINE) if o["id"] == "cogging")
    assert offers.cogging_min_steps(periods) == need
    assert offers.clean_options(cog, {"steps": need, "periods": periods})["steps"] == need
    if need > 13:
        with pytest.raises(offers.OptionError) as ei:
            offers.clean_options(cog, {"steps": need - 1, "periods": periods})     # accepted before the fix
        assert ei.value.field == "steps" and str(need) in ei.value.hint
    # the same rule as experiments.cogging's warning: (steps - 1) / periods + 1 >= 13
    assert (need - 1) / periods + 1 >= experiments.COGGING_MIN_STEPS_PER_PERIOD - 1e-9 or need == 13


# ----------------------------------------------------------------------------- finding 9: Studio races


def _studio(tmp_path, factory):
    from femm_agent.studio import app as studio_app

    return studio_app.Studio(tmp_path / "studio", engine_factory=factory, femm_available=lambda: True)


def test_f9_cache_hit_cannot_lose_its_entry_to_a_concurrent_eviction(tmp_path, monkeypatch):
    import collections
    import threading

    from femm_agent.studio import app as studio_app
    from test_studio import SPM_AGE, StudioFake

    monkeypatch.setattr(studio_app, "PREVIEW_CACHE", 1)
    st = _studio(tmp_path, lambda cwd: StudioFake())
    try:
        first = st.preview("spm", SPM_AGE)
        key = first["hash"]

        class Racy(collections.OrderedDict):
            """On the hit's lookup, another thread finishes a different preview (which evicts the hit)."""
            fired = False

            def get(self, k, default=None):
                v = super().get(k, default)
                if k == key and not Racy.fired:
                    Racy.fired = True
                    t = threading.Thread(target=st.preview, args=("spm", {**SPM_AGE, "gap": 1.4}))
                    t.start()
                    t.join(1.0)          # with the cache lock held this times out; without it the hit is evicted
                return v

        st.preview_cache = Racy(st.preview_cache)
        again = st.preview("spm", SPM_AGE)                 # KeyError in move_to_end before the fix
        assert again["cached"] is True and again["hash"] == key
    finally:
        st.shutdown()


def test_f9_cancel_while_the_engine_is_starting_stops_before_the_build(tmp_path):
    import threading
    import time as _t

    from test_studio import SPM_AGE, StudioFake

    started, release = threading.Event(), threading.Event()
    fakes = []

    def slow_factory(cwd):
        started.set()
        release.wait(5)
        f = StudioFake()
        fakes.append(f)
        return f

    st = _studio(tmp_path, slow_factory)
    try:
        # the preview (cached metadata for submit) uses the same factory: let it through first
        release.set()
        st.preview("spm", SPM_AGE)
        started.clear()
        release.clear()
        job = st.submit("spm", SPM_AGE, [])["job"]
        assert started.wait(5)                              # the worker is inside engine_factory
        st.cancel(job["id"])
        release.set()
        t0 = _t.time()
        while not st.get(job["id"]).terminal:
            assert _t.time() - t0 < 10
            _t.sleep(0.02)
        assert st.get(job["id"]).state == "cancelled"
        assert not any(name == "newdocument" for name, _ in fakes[-1].calls)   # the build never started
        assert fakes[-1].closed
    finally:
        release.set()
        st.shutdown()


def test_f9_finished_jobs_are_evicted_files_kept(tmp_path, monkeypatch):
    import time as _t

    from femm_agent.studio import app as studio_app
    from test_studio import SPM_AGE, StudioFake

    monkeypatch.setattr(studio_app, "MAX_FINISHED_JOBS", 3, raising=False)
    st = _studio(tmp_path, lambda cwd: StudioFake())
    try:
        ids = [st.submit("spm", SPM_AGE, [])["job"]["id"] for _ in range(6)]
        t0 = _t.time()
        while st.current is not None or st.queue or any(not j.terminal for j in list(st.jobs.values())):
            assert _t.time() - t0 < 30
            _t.sleep(0.05)
        _t.sleep(0.1)
        kept = [j for j in ids if j in st.jobs]
        assert kept == ids[-3:]                                     # all six were kept before the fix
        assert all((st.jobs_dir / j / "studio_result.json").is_file() for j in ids)
        with pytest.raises(studio_app.StudioError) as ei:
            st.get(ids[0])
        assert ei.value.status == 404 and "folders" in ei.value.hint
    finally:
        st.shutdown()


# ----------------------------------------------------------------------------- finding 10: local-user exposure


def test_f10a_browser_gets_a_private_launcher_not_the_token(tmp_path, monkeypatch):
    import os
    import sys
    import time as _t
    from urllib.parse import unquote, urlsplit

    import femm_agent.studio as studio_pkg
    from femm_agent.studio import server as server_mod

    opened = []
    monkeypatch.setattr(studio_pkg.webbrowser, "open", lambda u, *a, **k: opened.append(u) or True)

    def stop(self, *a, **k):
        raise KeyboardInterrupt
    monkeypatch.setattr(server_mod.StudioHTTPServer, "serve_forever", stop)
    tokens = []
    real = server_mod.make_server

    def spy(*a, **k):
        srv = real(*a, **k)
        tokens.append(srv.token)
        return srv
    monkeypatch.setattr(server_mod, "make_server", spy)
    assert studio_pkg.main(["--port", "0", "--work-dir", str(tmp_path / "w")]) == 0
    assert len(opened) == 1 and tokens
    assert tokens[0] not in opened[0] and opened[0].startswith("file:")     # the URL itself was opened before
    # the launcher file: user-only, carries the token, removed at shutdown (main returned)
    path = unquote(urlsplit(opened[0]).path)
    if sys.platform == "win32" and path.startswith("/"):
        path = path[1:]
    assert not os.path.exists(path)
    la = studio_pkg.Launcher("http://127.0.0.1:1/#token=abc", keep_s=0.3)
    text = la.path.read_text(encoding="utf-8")
    assert "#token=abc" in text and 'http-equiv="refresh"' in text
    if os.name == "posix":
        assert (la.path.stat().st_mode & 0o777) == 0o600
    _t.sleep(0.8)
    assert not la.path.exists()                                            # removed after keep_s


def test_f10b_port_cannot_be_hijacked_on_windows(tmp_path):
    import socket
    import sys

    from femm_agent.studio import app as studio_app
    from femm_agent.studio.server import make_server

    if sys.platform != "win32":
        pytest.skip("SO_EXCLUSIVEADDRUSE is Windows-only; POSIX refuses the second bind by default")
    st = studio_app.Studio(tmp_path / "s", engine_factory=lambda cwd: None, femm_available=lambda: True)
    srv = make_server(st, 0)
    try:
        # the option is set on the listening socket (it was not before the fix)
        assert srv.socket.getsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE) == 1
        # measured on Windows 11 (build 26200) with and without the option: a same-address bind with
        # SO_REUSEADDR is refused, and a wildcard bind succeeds but never receives the Studio's connections
        thief = socket.socket()
        thief.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        with pytest.raises(OSError):
            thief.bind(("127.0.0.1", srv.port))
        thief.close()
        thief = socket.socket()
        thief.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        thief.bind(("0.0.0.0", srv.port))
        thief.listen(1)
        thief.settimeout(0.5)
        c = socket.create_connection(("127.0.0.1", srv.port))
        with pytest.raises(OSError):
            thief.accept()
        c.close()
        thief.close()
    finally:
        srv.server_close()
        st.shutdown()


def test_f10c_idle_connections_are_closed(tmp_path, monkeypatch):
    import socket
    import threading
    import time as _t

    from femm_agent.studio import app as studio_app
    from femm_agent.studio import server as server_mod

    # the handler has a finite per-connection timeout (None before the fix: an idle connection never closed)
    assert server_mod.Handler.timeout is not None and 0 < server_mod.Handler.timeout <= 60
    monkeypatch.setattr(server_mod.Handler, "timeout", 0.5)            # shortened to test the behaviour
    st = studio_app.Studio(tmp_path / "s", engine_factory=lambda cwd: None, femm_available=lambda: True)
    srv = server_mod.make_server(st, 0)
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    try:
        c = socket.create_connection(("127.0.0.1", srv.port))
        c.settimeout(5)
        c.sendall(b"GET /api/status HTTP/1.1\r\nHost: 127.0.0.1")     # never finishes the request
        t0 = _t.time()
        try:
            data = c.recv(100)                                           # the server hangs up
        except socket.timeout:
            data = None                                                  # before the fix: still open after 5 s
        assert data == b"" and _t.time() - t0 < 3
        c.close()
    finally:
        srv.shutdown()
        srv.server_close()
        st.shutdown()


# ----------------------------------------------------------------------------- finding 4: the live audit's mesh failures


def test_f4_audit_thin_features_are_refused():
    # each validated before the fix and failed to mesh ("a region has no material assigned"), measured live
    for name, params in (("round_wire", {"boundary_radius": 5.001}), ("induction", {"bridge": 0.02}),
                         ("induction", {"bridge": 0.02, "bar_type": "closed"})):
        with pytest.raises(templates.TemplateInputError):
            templates.validate(name, params)
    templates.validate("round_wire", {"boundary_radius": 5.05})
    templates.validate("induction", {"bridge": 0.2})
