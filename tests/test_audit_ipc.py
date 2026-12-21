"""Regression tests of the link, the sessions and the child processes. Offline."""
import socket
import subprocess
import sys


from pathlib import Path
from types import SimpleNamespace

import pytest

from femm_agent import ipc, star
from femm_agent.ipc import FemmLink, FemmLinkError
from femm_agent.server import build_server
from femm_agent.sessions import SessionManager
from femm_agent.tools import scripting
from femm_agent.tools._common import envelope


@pytest.fixture()
def listener():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(4)
    yield srv
    srv.close()


@pytest.mark.parametrize("bad", [0, -1, float("nan"), float("inf"), "soon"])
def test_a_bad_timeout_does_not_cost_the_session(bad):
    a, b = socket.socketpair()
    link = FemmLink(sock=a)
    with pytest.raises(ValueError) as ei:
        link.raw("1+1", timeout=bad)
    assert ei.value.tool_input and "timeout" in ei.value.hint
    assert link.connected and link.stats["calls"] == 0
    b.sendall(b"2\n")
    assert link.raw("1+1", timeout=5) == 2           # still usable
    link.close(quit_engine=False)
    b.close()


def test_send_timeout_drops_the_connection():
    """A half-sent line would be joined with the next command."""
    class Stuck:
        closed = False
        def settimeout(self, t): pass
        def gettimeout(self): return 1.0
        def sendall(self, data): raise socket.timeout("timed out")
        def close(self): self.closed = True
    s = Stuck()
    link = FemmLink(sock=s)
    with pytest.raises(FemmLinkError):
        link.raw("mi_addnode(0,0)", timeout=1)
    assert s.closed and not link.connected


def test_attach_to_something_that_is_not_femm(listener, monkeypatch):
    real = FemmLink.raw
    seen = []

    def raw(self, line, expect_reply=True, timeout=None):
        seen.append(timeout)
        return real(self, line, expect_reply, 0.1)
    monkeypatch.setattr(FemmLink, "raw", raw)
    out = envelope(lambda: ipc.connect(port=listener.getsockname()[1]))
    assert seen[0] is not None and seen[0] <= 30      # was the 600 s default
    assert not out["ok"] and "without attach" in out["error"]["hint"]


def test_attach_hints(listener):
    port = listener.getsockname()[1]
    listener.close()
    out = envelope(lambda: ipc.connect(port=port))
    assert "Start FEMM first" in out["error"]["hint"]
    assert "65535" in envelope(lambda: ipc.connect(port=99999))["error"]["hint"]     # was an OverflowError


def test_engine_that_cannot_start(tmp_path):
    inst = SimpleNamespace(headless=tmp_path / "missing_engine.exe", gui=None)
    out = envelope(lambda: ipc.launch(inst))
    assert not out["ok"] and "femm_doctor" in out["error"]["hint"] and "trace" not in out["error"]


@pytest.mark.parametrize("name", ["", " ", "../up", "a/b", "a\\b", "C:x", "..", "nul", "x" * 80, "tab\t", "end."])
def test_session_names_stay_inside_the_work_root(tmp_path, monkeypatch, name):
    monkeypatch.setattr(ipc, "launch", lambda *a, **k: pytest.fail("engine started"))
    with pytest.raises(ValueError) as ei:
        SessionManager(install=object(), default_work_dir=tmp_path / "root").open(name)
    assert ei.value.tool_input and ei.value.hint
    assert not (tmp_path / "root").exists()


def test_work_dir_is_absolute_and_errors_are_input_errors(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    seen = {}

    def launch(install, headless, port, cwd):
        seen["cwd"] = cwd
        return FemmLink(sock=None)
    monkeypatch.setattr(ipc, "launch", launch)
    sm = SessionManager(install=object(), default_work_dir="rel")
    s = sm.open("Größe 中文 1", work_dir="here dir")
    assert Path(seen["cwd"]) == tmp_path / "here dir" == s.work_dir
    (tmp_path / "file").write_text("x")
    with pytest.raises(ValueError) as ei:
        sm.open("b", work_dir=str(tmp_path / "file"))
    assert "work_dir" in ei.value.hint


@pytest.mark.parametrize("value,want", [("abc", 5.0), ("nan", 5.0), ("", 5.0), ("-3", 0.0), ("0.5", 0.5)])
def test_busy_wait_environment(monkeypatch, tmp_path, value, want):
    monkeypatch.setenv("FEMM_AGENT_SESSION_WAIT", value)
    assert SessionManager(install=object(), default_work_dir=tmp_path).busy_wait == want


# ------------------------------------------------------------------ child processes

def _tools(tmp_path, monkeypatch, record):
    exe = tmp_path / "bin" / "femm_headless.exe"
    exe.parent.mkdir()
    exe.write_text("")
    inst = SimpleNamespace(bin_dir=exe.parent, headless=exe)
    _m, ctx = build_server(SessionManager(install=inst, default_work_dir=tmp_path / "w"), include_engineering=False)

    def run(cmd, **kw):
        record.append((cmd, kw))
        return SimpleNamespace(returncode=0, stdout="ok", stderr="")
    monkeypatch.setattr(scripting.subprocess, "run", run)
    return ctx.extras["tools"]


def test_batch_and_lua_children_do_not_inherit_the_protocol_stdin(tmp_path, monkeypatch):
    record = []
    tools = _tools(tmp_path, monkeypatch, record)
    monkeypatch.setattr(scripting, "lua_command", lambda *a, **k: (["lua"], None))
    (tmp_path / "w" / "main").mkdir(parents=True)
    (tmp_path / "w" / "main" / "a.lua").write_text("x")
    (tmp_path / "w" / "main" / "a.py").write_text("x")
    assert tools["femm_run_script"](path="a.py", mode="batch")["ok"]            # relative to the work dir
    assert tools["femm_run_lua"](path="a.lua")["ok"]
    assert len(record) == 2
    for _cmd, kw in record:
        assert kw["stdin"] == subprocess.DEVNULL and kw["encoding"] == "utf-8" and kw["errors"] == "replace"
    for bad in (0, -1, float("nan")):
        r = tools["femm_run_script"](code="a=1", mode="batch", timeout=bad)
        assert not r["ok"] and "timeout" in r["error"]["message"]
    r = tools["femm_run_lua"](path="missing.lua")
    assert not r["ok"] and "work dir" in r["error"]["hint"]
    assert len(record) == 2


def test_child_output_that_is_not_in_the_locale_codec():
    code = "import sys; sys.stdout.buffer.write(b'\\xe2\\x9c\\x93 \\xff ok')"
    r = subprocess.run([sys.executable, "-c", code], timeout=60, **scripting._child_options())
    assert r.returncode == 0 and r.stdout.startswith("\u2713") and r.stdout.endswith("ok")


def test_star_reads_gh_as_utf8(tmp_path, monkeypatch):
    monkeypatch.setenv("FEMM_AGENT_HOME", str(tmp_path))
    seen = []

    def run(argv, **kw):
        seen.append(kw)
        return SimpleNamespace(returncode=0, stdout="", stderr="")
    assert star.star_repo("star", run=run, which=lambda n: "gh")["ok"]
    assert all(k["encoding"] == "utf-8" and k["errors"] == "replace" and k["stdin"] == subprocess.DEVNULL for k in seen)


def test_profile_without_a_value_is_an_error():
    from femm_agent import server
    with pytest.raises(SystemExit):
        server.main(["--profile"])


def test_os_errors_have_a_file_hint():
    def f():
        raise PermissionError(13, "Permission denied", "C:/x/model.fem")
    assert "writable" in envelope(f)["error"]["hint"]


