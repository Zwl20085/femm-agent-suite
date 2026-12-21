"""Regression tests of the Studio's HTTP surface, job lifecycle, codec and CLI limits (mock backend, no FEMM)."""
from __future__ import annotations

import io
import json
import re
import socket
import struct
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from femm_agent import studio as studio_cli
from femm_agent.studio import app as app_module
from femm_agent.studio import server as server_module
from femm_agent.studio.app import Studio
from femm_agent.studio.backends.mock import TEMPLATE, MockBackend, MockSession
from femm_agent.studio.jsonutil import jsonable
from femm_agent.studio.protocol import bundle, schema
from femm_agent.studio.protocol.fields import read_table, write_table
from femm_agent.studio.server import make_server
from httputil import req, sse, wait_job

pytestmark = pytest.mark.integration


@pytest.fixture
def srv(tmp_path):
    st = Studio(tmp_path, backend=MockBackend(build_delay=0, solve_delay=0, step_delay=0))
    s = make_server(st)
    t = threading.Thread(target=s.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    t.start()
    yield s
    s.shutdown()
    s.server_close()
    st.shutdown()


def _raw(srv, data: bytes) -> tuple[int, bytes, bytes]:
    with socket.create_connection(("127.0.0.1", srv.port), timeout=5) as c:
        c.sendall(data)
        buf = b""
        while chunk := c.recv(65536):
            buf += chunk
    head, _, body = buf.partition(b"\r\n\r\n")
    return int(head.split()[1]) if head else 0, head, body


def _submit(srv, experiments=()):
    s, v, _ = req(srv, "POST", "/api/jobs", {"template": TEMPLATE, "experiments": [{"id": e} for e in experiments]})
    assert s == 200, v
    return v["result"]["job"]["id"]


# ------------------------------------------------------------------ requests

@pytest.mark.parametrize("path", ["/api/validate", "/api/preview", "/api/jobs"])
@pytest.mark.parametrize("raw", [b"[1]", b'"x"', b"5", b"[]", b"[" * 100_000,
                                 b'{"template":"mock_spm","params":{"current":' + b"9" * 400 + b"}}",
                                 b'{"template":"mock_spm","params":{"current":' + b"9" * 5000 + b"}}"],
                         ids=["list", "text", "number", "empty list", "deep nesting", "huge number", "5000 digits"])
def test_malformed_bodies_are_a_400_not_a_server_error(srv, path, raw):
    status, reply, _ = req(srv, "POST", path, raw=raw)
    assert (status, reply["ok"]) == (400, False)
    assert "Error" not in reply["error"]["message"]          # no Python exception name in the answer


def test_empty_body_and_null_still_mean_no_input(srv):
    for raw in (b"", b"null", b"{}"):
        assert req(srv, "POST", "/api/preview", raw=raw)[1]["error"]["message"] == "template must be a name"


def test_an_address_that_cannot_be_parsed_is_answered(srv):
    host = f"Host: 127.0.0.1:{srv.port}\r\n\r\n".encode()
    status, _, body = _raw(srv, b"GET http://[ HTTP/1.1\r\n" + host)
    assert status == 400 and json.loads(body)["ok"] is False


def test_refusals_of_http_server_itself_carry_the_envelope_and_the_security_headers(srv):
    status, head, body = _raw(srv, f"OPTIONS / HTTP/1.1\r\nHost: 127.0.0.1:{srv.port}\r\n\r\n".encode())
    assert status == 501
    assert b"Content-Security-Policy:" in head and b"nosniff" in head
    assert json.loads(body)["ok"] is False


def test_verbose_log_has_no_token(srv, monkeypatch):
    err = io.StringIO()
    monkeypatch.setattr("sys.stderr", err)
    srv.quiet = False
    assert req(srv, "GET", f"/api/status?token={srv.token}&x=1", token=False)[0] == 200
    assert "/api/status" in err.getvalue() and "&x=1" in err.getvalue()
    assert srv.token not in err.getvalue()


def test_a_client_that_goes_away_prints_no_traceback(srv, capsys):
    for exc in (ConnectionResetError(), TimeoutError()):
        try:
            raise exc
        except OSError:
            srv.handle_error(None, ("127.0.0.1", 1))
    assert capsys.readouterr().err == ""
    try:
        raise KeyError("a real bug")
    except KeyError:
        srv.handle_error(None, ("127.0.0.1", 1))
    assert "a real bug" in capsys.readouterr().err


@pytest.mark.parametrize("exc", [TimeoutError("timed out"), ConnectionRefusedError("refused"),
                                 ConnectionResetError("reset"), BrokenPipeError("pipe")], ids=lambda e: type(e).__name__)
def test_a_backend_connection_error_is_answered_not_taken_for_a_lost_client(srv, monkeypatch, exc):
    def boom(*_a, **_k):
        raise exc
    monkeypatch.setattr(srv.studio.backend, "preview", boom)
    status, reply, _ = req(srv, "POST", "/api/preview", {"template": TEMPLATE, "params": {}})
    assert status == 500 and reply["ok"] is False and type(exc).__name__ in reply["error"]["message"]


def _wait_quiet(calls, n):
    end = time.time() + 5
    while len(calls) < n and time.time() < end:
        time.sleep(0.01)
    assert len(calls) == n


def test_a_client_that_resets_is_dropped_quietly(srv, monkeypatch, capsys):
    """Once while its body is read, once while the reply is written: no traceback, no second reply."""
    done, failed = [], []
    dispatch, fail = server_module.Handler._dispatch, server_module.Handler._fail

    def spy(self, method):
        try:
            dispatch(self, method)
        finally:
            done.append(self.close_connection)
    monkeypatch.setattr(server_module.Handler, "_dispatch", spy)
    monkeypatch.setattr(server_module.Handler, "_fail", lambda self, *a: (failed.append(a), fail(self, *a)))
    gone = threading.Event()
    monkeypatch.setattr(srv.studio, "status", lambda: (gone.wait(5), "x" * 50_000_000)[1])
    head = f"Host: 127.0.0.1:{srv.port}\r\nX-Studio-Token: {srv.token}\r\n"
    for text in (f"POST /api/preview HTTP/1.1\r\n{head}Content-Type: application/json\r\nContent-Length: 500\r\n\r\n{{",
                 f"GET /api/status HTTP/1.1\r\n{head}\r\n"):
        c = socket.create_connection(("127.0.0.1", srv.port), timeout=5)
        c.sendall(text.encode())
        time.sleep(0.1)
        c.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("hh" if sys.platform == "win32" else "ii", 1, 0))
        c.close()                                        # RST
        gone.set() if text.startswith("GET") else None
        _wait_quiet(done, 1 if text.startswith("POST") else 2)
    assert done == [True, True] and failed == []
    assert capsys.readouterr().err == ""


# ------------------------------------------------------------------ files

def test_a_file_that_cannot_be_opened_is_one_clean_error(srv, monkeypatch):
    jid = _submit(srv)
    wait_job(srv, jid)
    real = open

    def refuse(p, *a, **k):
        if str(p).endswith("field.hpb"):
            raise PermissionError("locked")
        return real(p, *a, **k)
    monkeypatch.setattr(server_module, "open", refuse, raising=False)
    status, reply, _ = req(srv, "GET", f"/api/jobs/{jid}/field")
    assert status == 500 and reply["ok"] is False


def test_an_error_after_the_headers_does_not_add_a_second_reply(srv, monkeypatch):
    jid = _submit(srv)
    wait_job(srv, jid)

    class Breaks(io.BytesIO):
        def __init__(self, path):
            super().__init__(b"x" * 100)
            self.real = open(path, "rb")

        def fileno(self):
            return self.real.fileno()

        def read(self, n=-1):
            if self.tell():
                raise OSError("disk gone")
            return super().read(10)

        def close(self):
            self.real.close()
            super().close()
    monkeypatch.setattr(server_module, "open", lambda p, mode: Breaks(p), raising=False)
    _, head, body = _raw(srv, f"GET /api/jobs/{jid}/field?token={srv.token} HTTP/1.1\r\nHost: 127.0.0.1:{srv.port}\r\n\r\n".encode())
    assert b" 200 " in head and body == b"x" * 10


# ------------------------------------------------------------------ job lifecycle

def _job(tmp_path):
    st = Studio(tmp_path, backend=MockBackend(0, 0, 0))
    st.shutdown()                                             # no worker: the test drives the job
    return app_module.Job(st, TEMPLATE, {}, [], {})


def test_the_done_event_is_kept_when_the_event_list_is_full(tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "MAX_EVENTS", 5)
    job = _job(tmp_path)
    for i in range(20):
        job.emit({"type": "progress", "offer": "x", "step": i})
    job.emit({"type": "experiment_done", "offer": "x"})
    job.finish("done", verdict="PASS")
    assert [e["type"] for e in job.events] == ["progress"] * 5 + ["experiment_done", "done"]
    assert [e["seq"] for e in job.events] == list(range(7))
    assert job.events[-1]["verdict"] == "PASS" and job.finished is not None


def test_a_terminal_job_always_has_its_done_event(tmp_path):
    """The stream ends when the job is terminal and all events are out, so the state must not be visible first."""
    job = _job(tmp_path)
    seen = []
    real = job.emit

    def watched(ev):
        t = threading.Thread(target=lambda: seen.append((job.cond.acquire(timeout=0.05) and (job.cond.release() or True))))
        t.start()
        t.join()
        real(ev)
    job.emit = watched
    job.finish("failed", {"message": "m", "hint": None})
    assert seen == [False], "another thread could read the terminal state before the done event was there"
    assert job.terminal and job.events[-1]["type"] == "done"


def test_a_backend_event_cannot_override_seq_and_t(tmp_path):
    job = _job(tmp_path)
    job.emit({"type": "log", "message": "a", "seq": 99, "t": -1})
    assert job.events[0]["seq"] == 0 and job.events[0]["t"] >= 0


def test_queued_is_the_first_event(srv, monkeypatch):
    real = app_module.Studio._position
    monkeypatch.setattr(app_module.Studio, "_position", lambda self, job: (time.sleep(0.2), real(self, job))[1])
    events, _ = sse(srv, _submit(srv))
    assert events[0]["type"] == "queued" and events[0]["position"] == 1
    assert events[-1]["type"] == "done"
    for e in events:
        schema.ProgressEvent.from_dict(e)


def test_internal_error_ends_the_job_with_a_finish_time(srv, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no session")
    monkeypatch.setattr(srv.studio.backend, "open_job", boom)
    view = wait_job(srv, _submit(srv))
    assert view["job"]["state"] == "failed" and view["job"]["finished"] is not None
    assert view["job"]["error"]["message"] == "internal error"


def test_a_failing_closing_evaluation_keeps_the_solved_results(srv, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("estimate broke")
    monkeypatch.setattr(MockSession, "finalize", boom)
    view = wait_job(srv, _submit(srv, ["cogging"]))
    assert view["job"]["state"] == "done"
    res = view["result"]
    assert "estimate broke" in res["errors"]["finalize"] and any("closing evaluation" in d for d in res["doubts"])
    assert res["tables"]["cogging"]["rows"] == 61 and res["field_bundle"] == "field.hpb"


def test_a_table_that_cannot_be_written_fails_that_calculation_only(srv, monkeypatch):
    real = app_module.write_table

    def picky(path, name, *a, **k):
        if name == "cogging":
            raise OSError("disk full")
        return real(path, name, *a, **k)
    monkeypatch.setattr(app_module, "write_table", picky)
    view = wait_job(srv, _submit(srv, ["cogging", "back_emf"]))
    assert view["job"]["state"] == "done"
    assert "disk full" in view["result"]["errors"]["cogging"]["message"]
    assert list(view["result"]["tables"]) == ["back_emf"] and list(view["result"]["experiments"]) == ["back_emf"]


# ------------------------------------------------------------------ codec

def _with_header(mutate) -> bytes:
    raw = bundle.encode("table", {}, [bundle.Array("data", np.zeros(1))])
    n = struct.unpack("<I", raw[8:12])[0]
    text = mutate(raw[12:12 + n].decode()).encode()
    head = raw[:8] + struct.pack("<I", len(text)) + text
    return head + b"\0" * (-len(head) % 8) + raw[-8:]


@pytest.mark.parametrize("mutate", [
    lambda t: t.replace('"name":"data"', '"name":"data\\n"'),
    lambda t: t.replace('"kind":"table"', '"kind":"table\\n"'),
    lambda t: t.replace('"dtype":"float64"', '"dtype":["float64"]'),
    lambda t: t.replace('"dtype":"float64"', '"dtype":{}'),
    lambda t: t.replace('"meta":{}', '"meta":{"n":' + "9" * 5000 + "}"),
    lambda t: t.replace('"meta":{}', '"meta":' + "[" * 200_000),
], ids=["name newline", "kind newline", "dtype list", "dtype object", "huge int", "deep nesting"])
def test_bad_headers_are_a_bundle_error(mutate):
    assert bundle.decode(_with_header(lambda t: t)).kind == "table"
    with pytest.raises(bundle.BundleError):
        bundle.decode(_with_header(mutate))


def test_table_keeps_numpy_scalars(tmp_path):
    cols = [schema.Column("a"), schema.Column("b"), schema.Column("c")]
    write_table(tmp_path / "t.hpb", "t", "t", cols, [[np.int64(3), np.float32(0.5), np.bool_(True)], [10 ** 400, 1, 2.5]],
                "test", True)
    np.testing.assert_array_equal(read_table(tmp_path / "t.hpb").data, [[3, 0.5, np.nan], [np.nan, 1, 2.5]])


def test_jsonable_complex_nan_is_null():
    assert json.dumps(jsonable({"z": complex(float("nan"), 1.0)}), allow_nan=False) == '{"z": {"re": null, "im": 1.0}}'


# ------------------------------------------------------------------ CLI and page

@pytest.mark.parametrize("port", ["70000", "-1"])
def test_cli_refuses_a_port_out_of_range(port, capsys, tmp_path):
    with pytest.raises(SystemExit) as e:
        studio_cli.main(["--backend", "mock", "--no-browser", "--work-dir", str(tmp_path), f"--port={port}"])
    assert e.value.code == 2 and "outside 0 .. 65535" in capsys.readouterr().err


def test_cli_never_tries_a_port_above_65535(monkeypatch, tmp_path):
    tried = []

    def busy(studio, port, quiet):
        tried.append(port)
        raise OSError("in use")
    monkeypatch.setattr(server_module, "make_server", busy)
    assert studio_cli.main(["--backend", "mock", "--no-browser", "--work-dir", str(tmp_path), "--port", "65530"]) == 1
    assert tried == [*range(65530, 65536), 0]


def test_row_copy_buttons_are_reachable_by_keyboard():
    """visibility: hidden takes a button out of the tab order, so its :focus-visible rule could never apply."""
    css = (Path(server_module.STATIC_DIR) / "output.css").read_text(encoding="utf-8")
    rule = re.search(r"^\.rowcopy \{([^}]*)\}", css, re.M).group(1)
    assert "visibility" not in rule and "display" not in rule
