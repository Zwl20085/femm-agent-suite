"""Reply framing and receive cost of FemmLink against scripted fake engines (offline)."""
import socket
import threading
import time

import pytest

from femm_agent import ipc
from femm_agent.ipc import FemmLink


class ScriptedEngine:
    """Answers the n-th request with ``script[n]``: a list of (bytes, delay_before_s) pieces."""

    def __init__(self, script):
        self.script = list(script)
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(1)
        self.port = self.srv.getsockname()[1]
        self.received = []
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
                    self.received.append(line.decode())
                    if line.startswith(b"quit"):
                        return
                    pieces = self.script.pop(0) if self.script else [(b"\n", 0)]
                    for data, delay in pieces:
                        if delay:
                            time.sleep(delay)
                        conn.sendall(data)


def _link(eng):
    return FemmLink(port=eng.port, sock=socket.create_connection(("127.0.0.1", eng.port)))


def test_multiline_reply_tail_is_not_taken_for_the_next_reply():
    # measured on FEMM 5: '"a"+chr(10)+"b"' is answered with b'a\nb\n'; here the tail comes in later segments.
    # (A segment boundary falling exactly after the embedded newline cannot be told from a complete
    # one-line reply: the protocol has no length prefix. docs/femm5-facts.md records that limit.)
    eng = ScriptedEngine([[(b"a\nb", 0), (b"b\n", 0.01)], [(b"2\n", 0)]])
    link = _link(eng)
    assert link.raw('"a"+chr(10)+"b"', timeout=5) == "a"      # first line, as before
    assert link.raw("1+1", timeout=5) == 2                     # not "b"
    link.close(quit_engine=False)


def test_multiline_reply_in_one_segment():
    eng = ScriptedEngine([[(b"x\r\ny\n", 0)], [(b"5\n", 0)]])
    link = _link(eng)
    assert link.raw("q", timeout=5) == "x"
    assert link.raw("2+3", timeout=5) == 5
    link.close(quit_engine=False)


def test_reply_split_mid_line():
    eng = ScriptedEngine([[(b"1.5\t", 0), (b"2.5\t3", 0.01), (b"\n", 0.01)]])
    link = _link(eng)
    assert link.raw("mo_getb(0,0)", timeout=5) == [1.5, 2.5, 3]
    link.close(quit_engine=False)


def test_late_reply_after_timeout_is_skipped():
    """A call that times out still gets its reply later; the next call must not read it as its own."""
    eng = ScriptedEngine([[(b"slow\n", 0.6)], [(b"fast\n", 0)]])
    link = _link(eng)
    with pytest.raises(ipc.FemmLinkError):
        link.raw("mi_analyze(1)", timeout=0.2)
    assert link.connected
    assert link.raw("1+1", timeout=5) == "fast"
    link.close(quit_engine=False)


def test_error_reply_and_journal_marking_unchanged():
    eng = ScriptedEngine([[(b"error:boom\n", 0)]])
    link = _link(eng)
    with pytest.raises(ipc.FemmError):
        link.raw("x()", timeout=5)
    assert link.journal == ["#! x()  # FEMM error: boom"]
    link.close(quit_engine=False)


def test_journal_limit_counts_dropped_lines():
    eng = ScriptedEngine([])
    link = _link(eng)
    link.journal_limit = 3
    for k in range(5):
        link.raw(f"a{k}", timeout=5)
    assert link.journal == ["a0", "a1", "a2"] and link.journal_dropped == 2
    link.close(quit_engine=False)


def test_large_reply_receive_is_linear():
    """4 MB reply in 16 kB segments: the old ``buf += chunk; b'\\n' in buf`` loop rescanned the whole
    buffer per segment (measured 294 ms by the review); collecting chunks keeps it to a few ms."""
    n = 400_000
    payload = ("\t".join("1.0000000000" for _ in range(n)) + "\n").encode()
    pieces = [(payload[i:i + 16384], 0) for i in range(0, len(payload), 16384)]
    eng = ScriptedEngine([pieces])
    link = _link(eng)
    t0 = time.perf_counter()
    txt = link.raw_text("mo_getallb()", timeout=30)
    dt = time.perf_counter() - t0
    assert len(txt) == len(payload) - 1
    assert dt < 1.0, dt
    link.close(quit_engine=False)


def test_close_does_not_wait_forever_for_a_call_in_flight():
    """close() from another thread while a call blocks: after wait_lock the link is stopped hard and
    the blocked call fails at once instead of waiting for its (long) timeout."""
    eng = ScriptedEngine([[(b"done\n", 30)]])
    link = _link(eng)
    err = []

    def blocked():
        try:
            link.raw("mi_analyze(1)", timeout=60)
        except Exception as e:  # noqa: BLE001
            err.append(e)

    t = threading.Thread(target=blocked)
    t.start()
    time.sleep(0.2)
    t0 = time.time()
    link.close(wait_lock=0.3)
    t.join(5)
    assert not t.is_alive()
    assert time.time() - t0 < 3
    assert err and isinstance(err[0], ipc.FemmLinkError)
    assert not link.connected


# --- review 2: exact receive-buffer boundary, cost of the drain, port range ------------------------------------

def test_first_line_exactly_filling_the_receive_buffer_does_not_desync():
    # '"x"*65535+chr(10)+"y"': the first line plus its newline is exactly one 65536-byte recv chunk, so the
    # chunk ends with a newline although the reply goes on; the next call must still get its own reply
    first = b"x" * 65535 + b"\n"
    assert len(first) == FemmLink.RECV_SIZE
    # FEMM writes a reply at once (one piece); the receive stops after the first line, the tail is
    # already in the socket buffer and must be drained (live: tests/live/test_live_core_reliability.py)
    for pieces in ([(first + b"y\n", 0)], [(first + b"y\n" + b"z" * 70000 + b"\n", 0)]):
        eng = ScriptedEngine([pieces, [(b"2\n", 0)]])
        link = _link(eng)
        assert link.raw_text('"x"*65535+chr(10)+"y"', timeout=5) == "x" * 65535
        assert link.raw("1+1", timeout=5) == 2, len(pieces)


def test_single_line_replies_pay_no_drain_wait():
    n = 400
    eng = ScriptedEngine([[(b"2\n", 0)]] * n)
    link = _link(eng)
    t0 = time.perf_counter()
    for _ in range(n):
        link.raw_text("1+1", timeout=5)
    per_call = (time.perf_counter() - t0) / n
    assert per_call < FemmLink.DRAIN_GRACE / 5, per_call        # never the 50 ms grace on a plain reply


@pytest.mark.parametrize("start", [65500, 65535])
def test_pick_free_port_range_is_clamped_at_65535(start):
    p = ipc.pick_free_port(start, count=200)
    assert start <= p <= 65535


@pytest.mark.parametrize("bad", [0, 65536, 70000, -1, "x"])
def test_out_of_range_ports_are_a_link_error_with_a_hint(bad):
    with pytest.raises(ipc.FemmLinkError) as e:
        ipc.port_is_free(bad)
    assert e.value.hint and "65535" in e.value.hint
    with pytest.raises(ipc.FemmLinkError):
        ipc.pick_free_port(bad)
