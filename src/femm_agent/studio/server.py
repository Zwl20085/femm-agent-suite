"""HTTP layer of FEMM Studio: standard library only (http.server), bound to 127.0.0.1.

Security model (a local server that can start a solver and write files):

* listens on 127.0.0.1 only (on Windows with ``SO_EXCLUSIVEADDRUSE``); there is no remote mode;
* every connection has a socket timeout (``CONNECTION_TIMEOUT_S``), so idle connections are closed;
* the browser is opened through a user-only launcher file, so the token is not on a command line
  (``femm_agent.studio.open_browser``);
* every request must carry ``Host: 127.0.0.1:<port>`` or ``localhost:<port>`` (DNS rebinding);
* a request with an ``Origin`` other than this server's is refused, and so is a state-changing
  request a browser marks ``Sec-Fetch-Site: cross-site`` / ``same-site`` (CSRF);
* every ``/api/`` call needs the per-launch random token (``X-Studio-Token`` header; GET requests
  may pass ``?token=`` instead, for EventSource, images and downloads); POST bodies must be JSON;
* no endpoint runs caller-supplied code or solver commands: the page can only pick a registered
  template, its validated parameters (numbers range-checked, names allow-listed by the backend's
  validation) and the offered calculations with range-checked options; with the FEMM 5 backend every
  string reaching FEMM goes through ``ipc.encode_str``, which refuses anything that could leave its
  string literal;
* files are served only from the job's own output folder (resolved path inside it, regular file,
  allowed suffix) and the fixed set of packaged static files.

Bulk data (``.hpb`` bundles) is streamed from disk with ``Content-Length``; a finished job's bundles
are immutable and carry an ``ETag`` (``If-None-Match`` answers 304). Every other reply is ``no-store``.
"""
from __future__ import annotations

import hashlib
import hmac
import io
import json
import mimetypes
import os
import re
import secrets
import socket
import sys
import time
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .app import Studio, StudioError
from . import backends

STATIC_DIR = Path(__file__).resolve().parent / "static"
# the only static sub-folders served: a fixed list (the page's ES modules, docs/dev/studio-architecture.md); a request
# path is served only when it names a file directly inside one of these folders
STATIC_SUBDIRS = ("js", "js/shell", "js/panels", "js/views", "js/viewport", "js/output", "js/graphs")
MAX_BODY = 256 * 1024
CONNECTION_TIMEOUT_S = 30.0
CHUNK = 1 << 20                             # bytes per write when streaming a file
BUNDLE_TYPE = "application/octet-stream"
FILE_TYPES = {".png": "image/png", ".gif": "image/gif", ".csv": "text/csv; charset=utf-8",
              ".json": "application/json", ".fem": "text/plain; charset=utf-8", ".py": "text/plain; charset=utf-8",
              ".hpb": BUNDLE_TYPE}
STATIC_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; connect-src 'self'; "
       "font-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
_JOB_RE = re.compile(r"^[0-9]{8}-[0-9]{6}-[0-9a-f]{6}$")
_CALC_RE = re.compile(r"^[A-Za-z0-9_]{1,64}$")
_TOKEN_RE = re.compile(r"(?<=token=)[^&\s\"']+")


class _ClientGone(ConnectionError):
    """The client of this request went away or stopped reading: nothing to answer, nothing worth a traceback.
    Raised only by I/O on the client's own socket, so that a TimeoutError or ConnectionError of a backend
    (its solver's socket) is still answered as a server error."""


class _ClientWriter(io.BufferedIOBase):
    """The response stream of a request (``wfile``): a failed write is a :class:`_ClientGone`."""

    def __init__(self, raw: Any):
        self._raw = raw

    def writable(self) -> bool:
        return True

    def fileno(self) -> int:
        return self._raw.fileno()

    def write(self, data: Any) -> int:
        try:
            return self._raw.write(data)
        except OSError as e:
            raise _ClientGone(str(e)) from e


def _json_int(text: str) -> int:
    """An integer of a request body. Beyond the float range (or Python's digit limit) it raises ValueError /
    OverflowError here, once, instead of in whichever backend rule first compares it with a bound."""
    n = int(text)
    float(n)
    return n


class StudioHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def server_bind(self) -> None:
        # Windows lets another process bind the same port with SO_REUSEADDR and take connections;
        # SO_EXCLUSIVEADDRUSE refuses that (POSIX does not allow it without SO_REUSEADDR on both sockets)
        excl = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        if excl is not None:
            self.socket.setsockopt(socket.SOL_SOCKET, excl, 1)
        super().server_bind()

    def handle_error(self, request: Any, client_address: Any) -> None:
        # outside Handler._dispatch (which answers every backend error) only client I/O raises these: the request
        # line that never comes, the refusal of a malformed one
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            super().handle_error(request, client_address)

    def __init__(self, studio: Studio, port: int = 0, token: str | None = None, quiet: bool = True):
        self.studio = studio
        self.token = token or secrets.token_urlsafe(24)
        self.quiet = quiet
        super().__init__(("127.0.0.1", port), Handler)
        self.port = self.server_address[1]
        self.allowed_hosts = {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}
        self.allowed_origins = {f"http://{h}" for h in self.allowed_hosts}

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/#token={self.token}"


def _static_files() -> set[str]:
    """Served static names: files directly in static/ and in its fixed sub-folders (``js/x.js``)."""
    out: set[str] = set()
    if not STATIC_DIR.is_dir():
        return out
    for p in STATIC_DIR.iterdir():
        if p.is_file() and p.suffix in STATIC_TYPES:
            out.add(p.name)
    for sub in STATIC_SUBDIRS:
        d = STATIC_DIR / sub
        if d.is_dir():
            out.update(f"{sub}/{p.name}" for p in d.iterdir() if p.is_file() and p.suffix in STATIC_TYPES)
    return out


class Handler(BaseHTTPRequestHandler):
    server: StudioHTTPServer
    server_version = "FEMMStudio"
    sys_version = ""
    # per-connection socket timeout (StreamRequestHandler.setup): an idle or trickling connection is
    # closed after this many seconds instead of pinning a server thread; the SSE stream writes a
    # keep-alive every 9 s, so it is not affected
    timeout = CONNECTION_TIMEOUT_S

    # ------------------------------------------------------------------ plumbing
    def setup(self) -> None:
        super().setup()
        self.wfile = _ClientWriter(self.wfile)

    def log_message(self, fmt: str, *args: Any) -> None:
        if not self.server.quiet:                     # the token of a ?token= request never reaches the log
            super().log_message("%s", _TOKEN_RE.sub("...", fmt % args))

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        """Refusals http.server makes itself (unknown method, malformed request): the same JSON envelope and
        security headers as every other reply."""
        self._body_done = True                         # the request may not have been parsed: nothing to drain
        self.close_connection = True
        self._fail(int(code), message or HTTPStatus(code).phrase)

    def _headers(self, status: int, ctype: str, length: int | None = None, extra: dict | None = None,
                 cache: str = "no-store") -> None:
        self._replied = True
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        if length is not None:
            self.send_header("Content-Length", str(length))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Cache-Control", cache)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()

    def _drain(self) -> None:
        """Read an unread request body before answering (else Windows resets the connection and the
        client never sees the refusal); bodies above 4 x MAX_BODY are left and the connection closes."""
        if getattr(self, "_body_done", False):
            return
        self._body_done = True
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return
        if 0 < n <= 4 * MAX_BODY:
            try:
                self.rfile.read(n)
            except OSError:
                pass

    def _json(self, status: int, payload: Any) -> None:
        self._drain()
        body = json.dumps(payload, allow_nan=False, default=str).encode("utf-8")
        self._headers(status, "application/json; charset=utf-8", len(body))
        if self.command != "HEAD":
            self.wfile.write(body)

    def _ok(self, result: Any) -> None:
        self._json(200, {"ok": True, "result": result})

    def _fail(self, status: int, message: str, hint: str | None = None) -> None:
        self._json(status, {"ok": False, "error": {"message": message, "hint": hint}})

    # ------------------------------------------------------------------ security
    def _guard(self, api: bool, state_changing: bool, query: dict) -> bool:
        host = (self.headers.get("Host") or "").strip().lower()
        if host not in self.server.allowed_hosts:
            self._fail(403, "forbidden host", "Open FEMM Studio at the 127.0.0.1 address it printed.")
            return False
        origin = self.headers.get("Origin")
        if origin is not None and origin.strip().lower() not in self.server.allowed_origins:
            self._fail(403, "cross-origin request refused", None)
            return False
        site = (self.headers.get("Sec-Fetch-Site") or "").lower()
        if state_changing and site in ("cross-site", "same-site"):
            self._fail(403, "cross-site request refused", None)
            return False
        if api:
            tok = self.headers.get("X-Studio-Token")
            if tok is None and not state_changing:
                tok = (query.get("token") or [None])[0]
            if not tok or not hmac.compare_digest(str(tok).encode(), self.server.token.encode()):
                self._fail(401, "missing or wrong token",
                           "Open the full address printed by femm-studio (it carries the token).")
                return False
        return True

    def _body(self) -> Any:
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/json":
            raise StudioError("POST bodies must be application/json", "Send JSON.", status=415)
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0 or n > MAX_BODY:
            self._drain()
            raise StudioError("request body too large or without length", None, status=413)
        try:
            raw = self.rfile.read(n) if n else b""
        except OSError as e:
            raise _ClientGone(str(e)) from e
        self._body_done = True
        try:
            body = json.loads(raw.decode("utf-8") or "{}", parse_int=_json_int)
        except OverflowError:
            raise StudioError("a number in the body is too large", "Use a value in the parameter's range.") from None
        except (ValueError, RecursionError):            # not UTF-8, not JSON, too many digits, nested too deeply
            raise StudioError("body is not valid JSON", None) from None
        if body is not None and not isinstance(body, dict):
            raise StudioError("the body must be a JSON object", "Send {name: value}.")
        return body

    # ------------------------------------------------------------------ verbs
    def do_GET(self) -> None:          # noqa: N802
        self._dispatch("GET")

    def do_HEAD(self) -> None:         # noqa: N802
        self._dispatch("HEAD")

    def do_POST(self) -> None:         # noqa: N802
        self._dispatch("POST")

    def do_PUT(self) -> None:          # noqa: N802
        self._dispatch("PUT")

    def do_DELETE(self) -> None:       # noqa: N802
        self._dispatch("DELETE")

    def do_PATCH(self) -> None:        # noqa: N802
        self._dispatch("PATCH")

    def _dispatch(self, method: str) -> None:
        self._replied = False
        try:
            try:
                url = urllib.parse.urlsplit(self.path)
                query = urllib.parse.parse_qs(url.query)
            except ValueError:
                return self._fail(400, "bad request address")
            path = url.path
            api = path.startswith("/api/") or path == "/api"
            state_changing = method not in ("GET", "HEAD")
            if not self._guard(api, state_changing, query):
                return
            if not api:
                if method not in ("GET", "HEAD"):
                    return self._fail(405, "method not allowed")
                return self._static(path)
            parts = [urllib.parse.unquote(p) for p in path.split("/")[2:]]
            self._api(method, parts, query)
        except StudioError as e:
            self._json(e.status, e.payload())
        except _ClientGone:
            self.close_connection = True
        except Exception as e:                       # answer, never crash the server thread
            if self._replied:                        # part of a reply is out: a second one would corrupt its body
                self.close_connection = True
                return
            self._fail(500, f"{type(e).__name__}: {e}", "Unexpected server error; see the console.")

    # ------------------------------------------------------------------ static files
    def _static(self, path: str) -> None:
        name = "index.html" if path in ("/", "/index.html") else (path[len("/static/"):] if path.startswith("/static/")
                                                                    else None)
        if name is None or name not in _static_files():
            return self._fail(404, "not found")
        data = (STATIC_DIR / name).read_bytes()
        self._headers(200, STATIC_TYPES.get(Path(name).suffix, "application/octet-stream"), len(data))
        if self.command != "HEAD":
            self.wfile.write(data)

    # ------------------------------------------------------------------ API
    def _api(self, method: str, parts: list[str], query: dict) -> None:
        st = self.server.studio
        n = len(parts)
        get = method in ("GET", "HEAD")
        if get and parts == ["status"]:
            return self._ok(st.status())
        if get and parts == ["doctor"]:
            return self._ok(st.doctor())
        if get and parts == ["backend"]:
            return self._ok(st.capabilities())
        if get and parts == ["backends"]:
            return self._ok({"active": st.backend.name, "registered": list(backends.REGISTRY)})
        if get and parts == ["templates"]:
            return self._ok(st.catalogue())
        if get and n == 2 and parts[0] == "templates":
            return self._ok(st.describe(parts[1]))
        if method == "POST" and parts == ["validate"]:
            body = self._body() or {}
            try:
                full = st.validate(body.get("template"), body.get("params"))
            except StudioError as e:
                # a validation answer, not a transport error (unless the backend itself is unavailable)
                return self._json(503 if e.status == 503 else 200, e.payload())
            return self._ok({"params": full})
        if method == "POST" and parts == ["preview"]:
            body = self._body() or {}
            return self._ok(st.preview(body.get("template"), body.get("params")))
        if parts[:1] == ["jobs"]:
            if get and n == 1:
                return self._ok({"jobs": st.queue_info()})
            if method == "POST" and n == 1:
                body = self._body() or {}
                return self._ok(st.submit(body.get("template"), body.get("params"), body.get("experiments")))
            if n >= 2 and not _JOB_RE.match(parts[1]):
                raise StudioError("no such job", None, status=404)
            if get and n == 2:
                return self._ok(st.job_view(parts[1]))
            if method == "POST" and n == 3 and parts[2] == "cancel":
                return self._ok(st.cancel(parts[1]))
            if method == "GET" and n == 3 and parts[2] == "events":
                return self._events(parts[1])
            if get and n == 3 and parts[2] == "field":
                return self._bundle(parts[1], "field")
            if get and n == 3 and parts[2] == "tables":
                return self._ok(st.finished(parts[1]).result.get("tables") or {})
            if get and n == 4 and parts[2] == "tables":
                if not _CALC_RE.match(parts[3]):
                    raise StudioError("no such table", None, status=404)
                return self._bundle(parts[1], "table", parts[3])
            if get and n == 3 and parts[2] == "output":
                return self._ok(st.output_data(parts[1]))
            if get and n == 4 and parts[2] == "compare":
                # read-only: both ids are validated job ids of this app; nothing from the request is a path
                if not _JOB_RE.match(parts[3]):
                    raise StudioError("no such job", None, status=404)
                return self._ok(st.compare(parts[3], parts[1]))
            if get and n >= 4 and parts[2] == "files":
                return self._file(parts[1], parts[3:])
        self._fail(404 if method in ("GET", "HEAD", "POST") else 405, "no such endpoint")

    def _resolve(self, job_dir: Path, rel_parts: list[str]) -> Path:
        root = job_dir.resolve()
        if any(p in ("", ".", "..") or "\\" in p or ":" in p or "\x00" in p for p in rel_parts):
            raise StudioError("bad file path", None, status=400)
        try:
            resolved = root.joinpath(*rel_parts).resolve(strict=True)
        except (OSError, RuntimeError):
            raise StudioError("no such file", None, status=404) from None
        if root not in resolved.parents or not resolved.is_file():
            raise StudioError("no such file", None, status=404)
        return resolved

    def _file(self, job_id: str, rel_parts: list[str]) -> None:
        job = self.server.studio.get(job_id)
        resolved = self._resolve(job.dir, rel_parts)
        ctype = FILE_TYPES.get(resolved.suffix.lower())
        if ctype is None:
            raise StudioError("file type not served", None, status=404)
        extra = {}
        if resolved.suffix.lower() in (".csv", ".fem", ".py", ".json", ".hpb") and "download" in self.path:
            extra["Content-Disposition"] = f'attachment; filename="{resolved.name}"'
        self._send_file(job, resolved, ctype, extra, immutable=resolved.suffix.lower() == ".hpb")

    def _bundle(self, job_id: str, kind: str, calc: str | None = None) -> None:
        """The field bundle or one calculation table bundle of a job (paths come from the job's own
        result, never from the request)."""
        st = self.server.studio
        job = st.get(job_id)
        res = job.result or {}
        if kind == "field":
            rel = res.get("field_bundle")
            if rel is None and not job.terminal:
                # written during the field stage: available while the calculations still run
                rel = "field.hpb" if (job.dir / "field.hpb").is_file() else None
        else:
            rel = ((res.get("tables") or {}).get(calc) or {}).get("path")
        if not rel:
            if not job.terminal:
                raise StudioError(f"job {job.id} has no {kind} bundle yet ({job.state})", "Wait for the run to end.",
                                  status=409)
            raise StudioError(f"job {job.id} has no {kind} bundle" + (f" for {calc}" if calc else ""),
                              "See the job's errors.", status=404)
        resolved = self._resolve(job.dir, rel.split("/"))
        self._send_file(job, resolved, BUNDLE_TYPE, {}, immutable=True)

    def _send_file(self, job, path: Path, ctype: str, extra: dict, immutable: bool) -> None:
        """Stream a file. Bundles of a finished job get an ETag (the job's files no longer change) and
        a revalidating cache policy; If-None-Match with that tag answers 304 without a body."""
        cache = "no-store"
        if immutable and job.terminal:
            stat = path.stat()
            tag = hashlib.sha256(f"{job.id}:{path.name}:{stat.st_size}:{stat.st_mtime_ns}".encode()).hexdigest()[:32]
            etag = f'"{tag}"'
            extra = {**extra, "ETag": etag}
            cache = "private, no-cache"
            inm = self.headers.get("If-None-Match")
            if inm is not None and etag in [t.strip() for t in inm.split(",")]:
                self._drain()
                self._headers(304, ctype, None, extra, cache=cache)
                return
        with open(path, "rb") as fh:                 # opened before the headers: a file that cannot be read is a 500
            left = os.fstat(fh.fileno()).st_size
            self._headers(200, ctype, left, extra, cache=cache)
            while left > 0 and self.command != "HEAD":
                buf = fh.read(min(CHUNK, left))      # never more than Content-Length, if the file still grows
                if not buf:
                    break
                self.wfile.write(buf)
                left -= len(buf)

    def _events(self, job_id: str) -> None:
        job = self.server.studio.get(job_id)
        try:
            start = int(self.headers.get("Last-Event-ID", "-1")) + 1
        except ValueError:
            start = 0
        self._headers(200, "text/event-stream; charset=utf-8", None, {"Connection": "close"})
        self.wfile.write(b"retry: 2000\n\n")
        self.wfile.flush()
        i = max(start, 0)
        last_beat = time.time()
        try:
            while True:
                with job.cond:
                    if i >= len(job.events) and not job.terminal:
                        job.cond.wait(timeout=10.0)
                    batch = job.events[i:]
                    done = job.terminal and i + len(batch) >= len(job.events)
                for ev in batch:
                    data = json.dumps(ev, allow_nan=False, default=str)
                    self.wfile.write(f"id: {ev['seq']}\ndata: {data}\n\n".encode())
                    i = ev["seq"] + 1
                if batch:
                    self.wfile.flush()
                    last_beat = time.time()
                elif time.time() - last_beat > 9.0:
                    self.wfile.write(b": keep-alive\n\n")
                    self.wfile.flush()
                    last_beat = time.time()
                if done:
                    self.wfile.write(b"event: end\ndata: {}\n\n")
                    self.wfile.flush()
                    return
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            return


def make_server(studio: Studio, port: int = 0, token: str | None = None, quiet: bool = True) -> StudioHTTPServer:
    return StudioHTTPServer(studio, port, token, quiet)


mimetypes.add_type("text/javascript", ".js")
