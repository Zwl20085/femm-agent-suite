"""experiments_core.final_solve(False): no closing re-solve, post-processor closed, numbers unchanged;
and the port / engine-lifetime helpers of ipc (offline)."""
import socket
import threading
import time
import weakref

from femm_agent import experiments as ex
from femm_agent import experiments_core, ipc
from test_experiments import FakeFemm


def _solves(fake):
    return sum(1 for name, _ in fake.calls if name == "mi_analyze")


def test_final_solve_off_saves_one_solve_and_keeps_the_numbers(tmp_path):
    a = FakeFemm("ccore.fem")
    ref = ex.force_vs_position(a, [1], dy=0.5, steps=3, out_dir=tmp_path / "a")
    b = FakeFemm("ccore.fem")
    with experiments_core.final_solve(False):
        got = ex.force_vs_position(b, [1], dy=0.5, steps=3, out_dir=tmp_path / "b")
    assert _solves(a) == _solves(b) + 1                       # exactly the trailing re-solve is gone
    assert ref["left_solved"] is True and got["left_solved"] is False
    assert got["rows"] == ref["rows"] and got["summary"] == ref["summary"]
    assert [c["value"] for c in got["health"]] == [c["value"] for c in ref["health"]]
    assert b.calls[-1][0] == "mo_close"                       # nothing can read the last sweep step's field
    assert [n for n, _ in a.calls][:-2] == [n for n, _ in b.calls][:-1]   # same sweep; only the tail differs
    # the default comes back outside the block
    c = FakeFemm("ccore.fem")
    assert ex.force_vs_position(c, [1], dy=0.5, steps=3, out_dir=tmp_path / "c")["left_solved"] is True


def test_pick_free_port_without_start_asks_the_os_and_is_fast():
    t0 = time.perf_counter()
    ports = [ipc.pick_free_port() for _ in range(50)]
    assert time.perf_counter() - t0 < 1.0
    for p in ports[:5]:
        assert ipc.port_is_free(p)


def test_pick_free_port_with_start_skips_a_held_port_quickly():
    held = socket.socket()
    held.bind(("127.0.0.1", 0))
    held.listen(1)
    p = held.getsockname()[1]
    try:
        assert not ipc.port_is_free(p)
        t0 = time.perf_counter()
        got = ipc.pick_free_port(p, count=50)
        assert got != p and p < got < p + 50
        n_free = sum(ipc.port_is_free(q) for q in range(40000, 40200))
        assert time.perf_counter() - t0 < 1.0, n_free      # the connect probe took ~0.2 s per free port
    finally:
        held.close()


class _ListeningEngine:
    """A socket that answers every request line with an empty reply and records what it got."""

    def __init__(self):
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(1)
        self.port = self.srv.getsockname()[1]
        self.lines = []
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        conn, _ = self.srv.accept()
        buf = b""
        with conn:
            while True:
                try:
                    chunk = conn.recv(4096)
                except OSError:
                    return
                if not chunk:
                    return
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    self.lines.append(line.decode())
                    conn.sendall(b"\n")


def test_attached_links_are_never_tracked_for_cleanup(monkeypatch):
    """ipc.connect() (attach to an engine someone else started) must stay out of the atexit cleanup: the
    cleanup would send quit() and end the user's FEMM. Driven through connect() and _close_launched()."""
    monkeypatch.setattr(ipc, "_LAUNCHED", weakref.WeakValueDictionary())   # never touch real tracked engines
    eng = _ListeningEngine()
    link = ipc.connect(port=eng.port)
    try:
        assert link.proc is None and id(link) not in ipc._LAUNCHED
        assert eng.lines and eng.lines[0].startswith("setcurrentdirectory(")
        ipc._close_launched()                                 # what atexit runs
        assert link.connected and not any(x.startswith("quit") for x in eng.lines)
        assert link.raw("1+1", timeout=5) is None              # still usable (the fake answers empty)
    finally:
        link.close(quit_engine=False)
        eng.srv.close()


def test_launched_links_are_tracked_and_closed_by_the_cleanup(monkeypatch):
    """The counterpart, so the test above can tell the difference: a tracked link is closed (quit sent)."""
    monkeypatch.setattr(ipc, "_LAUNCHED", weakref.WeakValueDictionary())
    eng = _ListeningEngine()
    link = ipc.FemmLink(port=eng.port, sock=socket.create_connection(("127.0.0.1", eng.port)), proc=None)
    ipc._track(link)
    try:
        ipc._close_launched()
        deadline = time.time() + 5
        while not any(x.startswith("quit") for x in eng.lines) and time.time() < deadline:
            time.sleep(0.01)
        assert not link.connected and any(x.startswith("quit") for x in eng.lines)
    finally:
        ipc._untrack(link)
        eng.srv.close()
