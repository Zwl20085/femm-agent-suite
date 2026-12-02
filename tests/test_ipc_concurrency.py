"""FemmLink under concurrent use: one request/reply exchange at a time per link (offline, fake engine)."""
import socket
import threading
import time

from femm_agent import ipc, sessions
from femm_agent.ipc import FemmLink


class EchoEngine:
    """Newline protocol server that answers every line with the line itself, slowly and in pieces,
    so an unserialised client interleaves its requests and replies."""

    def __init__(self, delay: float = 0.0005, split: bool = True):
        self.delay = delay
        self.split = split
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(1)
        self.port = self.srv.getsockname()[1]
        self.lines = 0
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        conn, _ = self.srv.accept()
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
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
                    self.lines += 1
                    if line.startswith(b"quit"):
                        return
                    time.sleep(self.delay)
                    reply = line + b"\n"
                    if self.split and len(reply) > 2:
                        conn.sendall(reply[:2])
                        time.sleep(self.delay)
                        conn.sendall(reply[2:])
                    else:
                        conn.sendall(reply)


def _hammer(link, n_threads=4, n_calls=60):
    bad: list[tuple[str, object]] = []
    errors: list[BaseException] = []

    def worker(t):
        for k in range(n_calls):
            req = f"t{t}x{k}"
            try:
                got = link.raw(req, timeout=10)
            except BaseException as e:  # noqa: BLE001 - recorded for the assertion
                errors.append(e)
                return
            if got != req:
                bad.append((req, got))

    ts = [threading.Thread(target=worker, args=(t,)) for t in range(n_threads)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(60)
    return bad, errors


def test_parallel_calls_on_one_link_keep_framing():
    eng = EchoEngine()
    link = FemmLink(port=eng.port, sock=socket.create_connection(("127.0.0.1", eng.port)))
    bad, errors = _hammer(link)
    assert not errors, errors[:3]
    assert not bad, bad[:5]
    assert link.stats["calls"] == 4 * 60
    # the journal holds every request exactly once, each one whole
    assert sorted(link.journal) == sorted(f"t{t}x{k}" for t in range(4) for k in range(60))
    link.close()


def test_raw_is_reentrant_from_the_same_thread():
    """close() calls raw('quit()') while holding the link lock: an RLock lets the owner re-enter."""
    eng = EchoEngine(delay=0, split=False)
    link = FemmLink(port=eng.port, sock=socket.create_connection(("127.0.0.1", eng.port)))
    with link.lock:
        assert link.raw("abc", timeout=5) == "abc"
        link.close()
    assert not link.connected


def test_session_manager_open_is_serialised(monkeypatch, tmp_path):
    """Two threads asking for the same new session launch ONE engine and get the same Session."""
    launched = []

    class FakeLink:
        connected = True
        port = 1
        pid = None
        headless = True
        stats = {"calls": 0, "errors": 0}

        def close(self):
            self.connected = False

    def fake_launch(install, headless=True, port=None, cwd=None):
        time.sleep(0.05)              # wide window for a race
        lk = FakeLink()
        launched.append(lk)
        return lk

    monkeypatch.setattr(ipc, "launch", fake_launch)
    sm = sessions.SessionManager(install=object(), default_work_dir=tmp_path)
    got = []
    ts = [threading.Thread(target=lambda: got.append(sm.get("main"))) for _ in range(6)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(10)
    assert len(launched) == 1
    assert len({id(s) for s in got}) == 1
    sm.close_all()
    assert not launched[0].connected
