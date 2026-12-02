"""ipc.launch under concurrency with a fake engine process (offline): serialised port choice + start +
handshake, auto ports chosen by the OS, retries on a fresh port, and no process killed that serves
another client."""
import socket
import struct
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from femm_agent import ipc


class FakeProc:
    """Stands in for subprocess.Popen of femm_headless: binds --port after a short start-up delay (exits
    with code 1 when the port is held, like femm-qt), serves ONE client; a second client is told
    'error:femm-qt is already connected to another client' and dropped, as measured on FEMM 5."""

    started: list["FakeProc"] = []
    reject = "message"            # how a second client is turned away: "message" or "reset"
    stay_unbound = False          # True: a port it cannot bind leaves it running unbound (femm-qt, measured)

    def __init__(self, args, cwd=None, **kw):
        self.port = int(args[args.index("--port") + 1])
        self.returncode = None
        self.killed = False
        self.pid = 10000 + len(FakeProc.started)
        self._handle = 0
        FakeProc.started.append(self)
        self.srv = None
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        time.sleep(0.03)                      # start-up: wide window for a port race
        srv = socket.socket()
        try:
            srv.bind(("127.0.0.1", self.port))
        except OSError:
            srv.close()
            if FakeProc.stay_unbound:         # runs on without a socket until it is killed
                return
            time.sleep(0.25)                  # femm-qt takes a while to give up, so its launcher may
            self.returncode = 1               # meanwhile connect to the engine that holds the port
            return
        srv.listen(4)
        self.srv = srv
        client = None
        while self.returncode is None:
            try:
                conn, _ = srv.accept()
            except OSError:
                return
            if client is not None:
                try:
                    if FakeProc.reject == "reset":    # what the reviewer saw on Windows: WinError 10053 / 10054
                        conn.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                    else:
                        conn.sendall(b"error:femm-qt is already connected to another client\n")
                finally:
                    conn.close()
                continue
            client = conn
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn):
        buf = b""
        with conn:
            while True:
                try:
                    chunk = conn.recv(4096)
                except OSError:
                    break
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    if line.startswith(b"quit"):
                        self._exit(0)
                        return
                    conn.sendall(b"2\n" if line == b"1+1" else b"\n")
        self._exit(0)                         # the engine exits when its client disconnects

    def _exit(self, code):
        if self.returncode is None:
            self.returncode = code
        if self.srv is not None:
            try:
                self.srv.close()
            except OSError:
                pass

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        t0 = time.time()
        while self.returncode is None:
            if timeout is not None and time.time() - t0 > timeout:
                raise TimeoutError
            time.sleep(0.005)
        return self.returncode

    def kill(self):
        self.killed = True
        self._exit(-9)


@pytest.fixture
def fake_engines(monkeypatch):
    FakeProc.started = []
    FakeProc.reject = "message"
    monkeypatch.setattr(ipc.subprocess, "Popen", FakeProc)
    monkeypatch.setattr(ipc, "_assign_to_job", lambda proc: False)
    return SimpleNamespace(headless=Path("femm_headless.exe"), gui=None)


def _parallel_launch(install, n=2, port=None):
    out = [None] * n
    barrier = threading.Barrier(n)

    def go(k):
        barrier.wait()
        try:
            out[k] = ipc.launch(install, port=port)
        except Exception as e:                # noqa: BLE001 - reported by the test
            out[k] = e

    ts = [threading.Thread(target=go, args=(k,)) for k in range(n)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(30)
    return out


@pytest.mark.parametrize("reject", ["message", "reset"])
@pytest.mark.parametrize("port", [None, 0])
def test_parallel_auto_launches_get_their_own_working_engines(fake_engines, port, reject):
    FakeProc.reject = reject
    for _trial in range(8):
        links = _parallel_launch(fake_engines, 3, port)
        try:
            assert all(isinstance(lk, ipc.FemmLink) for lk in links), links
            assert len({lk.port for lk in links}) == 3
            for lk in links:
                assert lk.proc.poll() is None and not lk.proc.killed      # its own engine is alive
                assert lk.raw("1+1", timeout=5) == 2
        finally:
            for lk in links:
                if isinstance(lk, ipc.FemmLink):
                    lk.close(wait_lock=1)


def test_auto_launch_never_uses_femm_default_port(fake_engines, monkeypatch):
    lk = ipc.launch(fake_engines)
    try:
        assert lk.port != ipc.DEFAULT_PORT
    finally:
        lk.close(wait_lock=1)


def test_auto_port_taken_is_retried_on_a_fresh_port(fake_engines, monkeypatch):
    holder = socket.socket()
    holder.bind(("127.0.0.1", 0))
    holder.listen(1)
    held = holder.getsockname()[1]
    ports = iter([held])
    real = ipc.os_free_port
    monkeypatch.setattr(ipc, "os_free_port", lambda host="127.0.0.1": next(ports, None) or real(host))
    try:
        lk = ipc.launch(fake_engines, port=0)
        assert lk.port != held and lk.raw("1+1", timeout=5) == 2
        lk.close(wait_lock=1)
    finally:
        holder.close()


def test_a_foreign_engine_on_the_port_is_never_killed(fake_engines, monkeypatch):
    """Another engine (not started by this launch) already listens on the port the OS gave us and serves a
    client. Our engine cannot bind (like femm-qt it then keeps running unbound); our handshake reaches the
    foreign one and is refused. The launch kills ITS OWN process, retries on a fresh port, and the foreign
    engine and its client are untouched."""
    holder = socket.socket()
    holder.bind(("127.0.0.1", 0))
    port = holder.getsockname()[1]
    holder.close()
    foreign = FakeProc(["femm_headless.exe", "--port", str(port)])      # started by somebody else
    deadline = time.time() + 5
    while foreign.srv is None and time.time() < deadline:
        time.sleep(0.01)
    client = socket.create_connection(("127.0.0.1", port))
    FakeProc.stay_unbound = True
    ports = iter([port])
    real = ipc.os_free_port
    monkeypatch.setattr(ipc, "os_free_port", lambda host="127.0.0.1": next(ports, None) or real(host))
    try:
        lk = ipc.launch(fake_engines, port=0)
        ours_first = FakeProc.started[1]
        assert lk.port != port and lk.raw("1+1", timeout=5) == 2
        assert ours_first.killed                                   # our unbound engine does not linger
        assert not foreign.killed and foreign.poll() is None       # the foreign engine is untouched
        client.sendall(b"1+1\n")
        assert client.recv(16) == b"2\n"
        lk.close(wait_lock=1)
    finally:
        FakeProc.stay_unbound = False
        client.close()
        foreign.kill()


def test_explicit_port_in_use_is_an_error_with_a_hint(fake_engines):
    holder = socket.socket()
    holder.bind(("127.0.0.1", 0))
    holder.listen(1)
    try:
        with pytest.raises(ipc.FemmLinkError) as e:
            ipc.launch(fake_engines, port=holder.getsockname()[1])
        assert e.value.hint
    finally:
        holder.close()
