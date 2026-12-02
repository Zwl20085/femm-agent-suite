"""Per-session serialisation of tool calls (tools/_common.run_tool + SessionManager.call_lock), offline."""
import threading
import time

from femm_agent import ipc, sessions
from femm_agent.tools._common import ToolContext, run_tool


class FakeLink:
    def __init__(self):
        self.connected = True
        self.port = 0
        self.pid = None
        self.headless = True
        self.stats = {"calls": 0, "errors": 0}

    def close(self):
        self.connected = False


def _ctx(monkeypatch, tmp_path):
    monkeypatch.setattr(ipc, "launch", lambda install, headless=True, port=None, cwd=None: FakeLink())
    sm = sessions.SessionManager(install=object(), default_work_dir=tmp_path)
    return ToolContext(sessions=sm, repo_data=tmp_path)


def _two_calls(ctx, names, hold=0.3):
    """Run one tool call per name in parallel threads; each holds the session for ``hold`` s.
    Returns [(name, start, end)] and the replies."""
    spans, replies = [], []
    barrier = threading.Barrier(len(names))

    def body(s):
        t0 = time.perf_counter()
        time.sleep(hold)
        spans.append((s.name, t0, time.perf_counter()))
        return s.name

    def worker(name):
        barrier.wait()
        replies.append(run_tool(ctx, name, body))

    ts = [threading.Thread(target=worker, args=(n,)) for n in names]
    for t in ts:
        t.start()
    for t in ts:
        t.join(10)
    return sorted(spans, key=lambda x: x[1]), replies


def test_same_session_calls_run_one_after_the_other(monkeypatch, tmp_path):
    ctx = _ctx(monkeypatch, tmp_path)
    spans, replies = _two_calls(ctx, ["main", "main"])
    assert len(spans) == 2 and all(r["ok"] for r in replies)
    (_, s0, e0), (_, s1, e1) = spans
    assert s1 >= e0                       # the second call started only after the first one ended


def test_different_sessions_run_concurrently(monkeypatch, tmp_path):
    ctx = _ctx(monkeypatch, tmp_path)
    spans, replies = _two_calls(ctx, ["a", "b"])
    assert len(spans) == 2 and all(r["ok"] for r in replies)
    (_, s0, e0), (_, s1, e1) = spans
    assert s1 < e0                        # overlapping: neither waited for the other


def test_long_call_on_one_session_does_not_block_another(monkeypatch, tmp_path):
    ctx = _ctx(monkeypatch, tmp_path)
    release = threading.Event()
    started = threading.Event()

    def long_solve(s):
        started.set()
        release.wait(10)
        return "solved"

    t = threading.Thread(target=lambda: run_tool(ctx, "slow", long_solve))
    t.start()
    assert started.wait(5)
    t0 = time.perf_counter()
    out = run_tool(ctx, "fast", lambda s: "quick")
    assert out["ok"] and out["result"] == "quick" and time.perf_counter() - t0 < 2.0
    release.set()
    t.join(10)


def test_a_tool_calling_a_tool_on_the_same_session_reenters(monkeypatch, tmp_path):
    ctx = _ctx(monkeypatch, tmp_path)
    done = []

    def outer(s):
        inner = run_tool(ctx, "main", lambda s2: s2 is s)
        done.append(inner)
        return inner["result"]

    t = threading.Thread(target=lambda: done.append(run_tool(ctx, "main", outer)))
    t.start()
    t.join(5)
    assert not t.is_alive(), "re-entrant call deadlocked"
    assert done[0]["ok"] and done[0]["result"] is True
    assert done[1]["ok"] and done[1]["result"] is True


def test_close_is_not_blocked_by_a_call_in_flight(monkeypatch, tmp_path):
    ctx = _ctx(monkeypatch, tmp_path)
    release = threading.Event()
    started = threading.Event()

    def busy(s):
        started.set()
        release.wait(10)
        return None

    t = threading.Thread(target=lambda: run_tool(ctx, "main", busy))
    t.start()
    assert started.wait(5)
    t0 = time.perf_counter()
    assert ctx.sessions.close("main") is True        # does not take the call lock
    assert time.perf_counter() - t0 < 2.0
    release.set()
    t.join(10)


def test_failed_call_releases_the_lock(monkeypatch, tmp_path):
    ctx = _ctx(monkeypatch, tmp_path)

    def boom(s):
        raise RuntimeError("engine fell over")

    assert run_tool(ctx, "main", boom)["ok"] is False
    lk = ctx.sessions.call_lock("main")
    assert lk.acquire(timeout=1)
    lk.release()
    assert ctx.sessions.call_lock("main") is lk      # one lock per name


# --- review 6: a call queued behind a long one gives up after busy_wait seconds -------------------------------

def femm_long_solve_like(ctx, release, started):
    """Named like a tool: run_tool reports the holder by the calling function's name."""
    def body(s):
        started.set()
        release.wait(10)
        return "solved"
    return run_tool(ctx, "main", body)


def test_a_call_behind_a_long_one_returns_busy_after_the_wait(monkeypatch, tmp_path):
    ctx = _ctx(monkeypatch, tmp_path)
    ctx.sessions.busy_wait = 0.3
    release, started = threading.Event(), threading.Event()
    t = threading.Thread(target=femm_long_solve_like, args=(ctx, release, started))
    t.start()
    assert started.wait(5)
    try:
        t0 = time.perf_counter()
        out = run_tool(ctx, "main", lambda s: "never")
        waited = time.perf_counter() - t0
        assert out["ok"] is False and 0.25 <= waited < 2.0
        msg, hint = out["error"]["message"], out["error"]["hint"]
        assert "busy" in msg and "femm_long_solve_like" in msg and "main" in msg
        assert "femm_session_close" in hint and "retry" in hint.lower()
        assert out["session"] == "main"
        # another session is not affected
        assert run_tool(ctx, "other", lambda s: "ok")["result"] == "ok"
    finally:
        release.set()
        t.join(10)
    assert run_tool(ctx, "main", lambda s: "free again")["result"] == "free again"


def test_busy_wait_is_configurable_from_the_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("FEMM_AGENT_SESSION_WAIT", "2.5")
    assert sessions.SessionManager(install=object(), default_work_dir=tmp_path).busy_wait == 2.5
    monkeypatch.delenv("FEMM_AGENT_SESSION_WAIT")
    assert sessions.SessionManager(install=object(), default_work_dir=tmp_path).busy_wait == 5.0


def test_status_tools_never_queue_behind_a_call(monkeypatch, tmp_path):
    """femm_status, femm_session_list, femm_session_close and femm_doctor answer at once while another tool
    holds the session."""
    from femm_agent.server import build_server

    monkeypatch.setattr(ipc, "launch", lambda install, headless=True, port=None, cwd=None: FakeLink())
    _mcp, ctx = build_server(sessions.SessionManager(install=object(), default_work_dir=tmp_path))
    tools = ctx.extras["tools"]
    release, started = threading.Event(), threading.Event()
    t = threading.Thread(target=femm_long_solve_like, args=(ctx, release, started))
    t.start()
    assert started.wait(5)
    try:
        for name, kw in (("femm_session_list", {}), ("femm_status", {"check_version": False}),
                         ("femm_doctor", {}), ("femm_session_close", {"name": "main"})):
            t0 = time.perf_counter()
            out = tools[name](**kw)
            assert time.perf_counter() - t0 < 3.0, name
            assert out["ok"] in (True, False), name
        assert out["ok"] and out["result"]["closed"] is True
    finally:
        release.set()
        t.join(10)


def test_busy_hint_is_in_the_message_table():
    from femm_agent.tools._common import SESSION_BUSY_HINT, message_hint
    assert message_hint("session 'main' is busy with femm_solve for 12 s (waited 5.0 s)") == SESSION_BUSY_HINT
