"""TCP link to a FEMM 5 engine (femm_headless or femm_gui).

Wire protocol (verified against femm-qt `ipc/tcp_server.cpp` and `pyfemm/femm.py`, build 06Oct2026):

* single client, localhost only, newline-delimited UTF-8 text; default port 48015
* each request line is a Python expression evaluated inside FEMM's embedded MicroPython,
  e.g. ``mi_addnode(1.5,2)`` or ``mo_getpointvalues(0,0)``
* the line is evaluated as ordinary MicroPython source (measured: ``len("a\\b")`` sent with one
  backslash is 2, with two backslashes 3); like pyFEMM, :meth:`FemmLink.raw` doubles every backslash
  before sending, so a backslash typed in a line always arrives as a literal backslash and no escape
  sequence (``\\"``, ``\\x22``, ``\\n``) can be expressed. String arguments are therefore encoded by
  :func:`encode_str`, which refuses ``"`` and control characters instead of escaping them.
* one reply line per request: ``error:<message>`` on failure, otherwise tab-separated values
  (numbers, complex numbers written with ``I``/``i`` for the imaginary unit, or bare strings);
  an empty line means "no return value"

This module speaks that protocol directly, so the suite has no dependency on where pyFEMM is
installed and can add timeouts, multi-instance ports and structured errors.
"""
from __future__ import annotations

import atexit
import math
import os
import re
import select
import socket
import subprocess
import threading
import time
import unicodedata
import weakref
from dataclasses import dataclass, field
from typing import Any, Sequence

from .config import FemmInstall, find_femm

DEFAULT_PORT = 48015
MAX_PORT = 65535
BUSY_HINT = ("The engine is still finishing a call that timed out (a solve keeps running inside FEMM). Wait and "
             "retry the same tool (it answers once that call ends), or call femm_session_close to stop the engine "
             "(unsaved work is lost) and start again.")
PORT_HINT = "Pass a port between 1024 and 65535, or leave port unset so the operating system picks a free one."
ATTACH_HINT = ("Start FEMM first (femm_gui, or femm_headless --port N) and pass its port, or call femm_session_open "
               "without attach to start an engine here.")
LAUNCH_HINT = "Run femm_doctor and act on its FAIL rows (install, executables), then retry femm_session_open."
MAX_TIMEOUT = 1e6         # s; larger values overflow the socket layer
_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_COMPLEX_RE = re.compile(r"^[0-9eE.+\-*Ii ]+$")  # e.g. 1+I*2, I*2.5, -I*3, 1.5+2I


class FemmError(Exception):
    """FEMM answered ``error:<message>`` for a command."""

    def __init__(self, message: str, command: str | None = None):
        super().__init__(message)
        self.message = message
        self.command = command


class FemmLinkError(Exception):
    """Transport problem: nothing listening, connection lost, timeout. ``hint`` (optional) is the next
    action when the message alone does not say it (``tools._common.hint_for`` uses it first)."""

    def __init__(self, message: str = "", hint: str | None = None):
        super().__init__(message)
        self.hint = hint


# ----------------------------------------------------------------------------- encoding

class ArgumentError(ValueError):
    """A value that cannot be sent to FEMM as inert data (the tool envelope reports an input error)."""

    tool_input = True

    def __init__(self, message: str, hint: str | None = None):
        super().__init__(message)
        self.hint = hint


_STR_HINT = ("FEMM names and paths cannot contain a double quote or control characters (newline, tab, NUL, ...); "
             "rename it, e.g. use ' or in instead of \".")


def _unsafe_char(ch: str) -> bool:
    # " would end the literal; control characters (Cc: \n \r \t NUL NEL ...), line/paragraph separators and
    # lone surrogates are refused outright (they either break the one-line protocol or the .fem file format)
    return ch == '"' or unicodedata.category(ch) in ("Cc", "Zl", "Zp", "Cs")


def encode_str(s: str) -> str:
    """A double-quoted MicroPython string literal whose extent no content can change.

    Measured on FEMM 5 build 06Oct2026 (docs/femm5-facts.md, "Request line escaping"): the engine
    evaluates the request line as ordinary MicroPython source, and :meth:`FemmLink.raw` doubles every
    backslash before sending. Under that doubling no escape sequence can be expressed, so a ``"`` inside a
    literal cannot be escaped at all: it is refused here, together with control characters. Backslashes
    become ``/`` (FEMM accepts ``/`` as the path separator on every OS); with no backslash and no ``"``
    left, the literal is the same text with or without the doubling (journal replays and exported
    pyFEMM scripts send it undoubled) and ends only at its closing quote. ``'``, ``#``, ``)`` and
    non-ASCII text are inert inside it and round-trip unchanged."""
    if not isinstance(s, str):
        raise TypeError(f"expected str, got {type(s).__name__}")
    bad = sorted({ch for ch in s if _unsafe_char(ch)})
    if bad:
        raise ArgumentError(f"string argument {s[:60]!r} contains characters FEMM cannot take as data: "
                            f"{', '.join(repr(c) for c in bad)}", _STR_HINT)
    return '"' + s.replace("\\", "/") + '"'


def encode_arg(v: Any) -> str:
    """Encode one Python value as a MicroPython literal for the wire.

    Numbers go through ``int``/``float``'s own repr (a subclass's ``__repr__`` never reaches the wire),
    strings through :func:`encode_str` (refuses ``"`` and control characters), lists/tuples recursively.
    NaN and infinities are refused (FEMM has no literal for them)."""
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, int):
        return int.__repr__(int(v))
    if isinstance(v, float):
        if not math.isfinite(v):
            raise ArgumentError(f"{v!r} cannot be sent to FEMM", "Pass a finite number.")
        return float.__repr__(float(v))
    if isinstance(v, complex):
        re_, im = float(v.real), float(v.imag)
        if not (math.isfinite(re_) and math.isfinite(im)):
            raise ArgumentError(f"{v!r} cannot be sent to FEMM", "Pass a finite number.")
        return f"({float.__repr__(re_)}+{float.__repr__(im)}j)" if im >= 0 else \
            f"({float.__repr__(re_)}{float.__repr__(im)}j)"
    if isinstance(v, str):
        return encode_str(v)
    if isinstance(v, (list, tuple)):
        return "[" + ",".join(encode_arg(x) for x in v) + "]"
    if v is None:
        return "None"
    # numpy scalars and other numbers that are not int/float subclasses
    if hasattr(v, "dtype") and getattr(v, "shape", None) == ():
        return encode_arg(v.item())
    raise TypeError(f"cannot encode {type(v).__name__} for FEMM")


def check_timeout(timeout: Any) -> float:
    """``timeout`` in seconds as a usable float. 0 would make the socket non-blocking (the reply is
    then never awaited and the session is lost); negative, NaN and infinite values have no meaning."""
    try:
        t = float(timeout)
    except (TypeError, ValueError):
        t = math.nan
    if not (math.isfinite(t) and t > 0):
        raise ArgumentError(f"timeout must be a positive number of seconds, got {timeout!r}",
                            "Pass timeout > 0, e.g. timeout=600.")
    return min(t, MAX_TIMEOUT)


def build_command(name: str, args: Sequence[Any] = ()) -> str:
    """``build_command('mi_addnode', [1, 2]) -> 'mi_addnode(1,2)'``. Name is validated (no injection)."""
    if not _NAME_RE.match(name):
        raise ValueError(f"invalid FEMM command name: {name!r}")
    return name + "(" + ",".join(encode_arg(a) for a in args) + ")"


# ----------------------------------------------------------------------------- decoding

def _parse_scalar(p: str) -> Any:
    s = p.strip()
    if not s:
        return None
    try:
        if re.fullmatch(r"[+-]?\d+", s):
            return int(s)
        return float(s)
    except ValueError:
        pass
    # FEMM writes complex numbers as 1+I*2, I*2.5, -I*3 (older bindings also accept 1.5+2I)
    if ("I" in s or "i" in s) and _COMPLEX_RE.match(s) and any(ch.isdigit() for ch in s):
        expr = re.sub(r"(\d)\s*[Ii]\b", r"\1*1j", s)      # 2I -> 2*1j
        expr = re.sub(r"[Ii]", "1j", expr)                  # I*2 -> 1j*2
        try:
            v = eval(expr, {"__builtins__": {}}, {})  # charset is restricted by _COMPLEX_RE
            if isinstance(v, (int, float, complex)):
                return complex(v)
        except Exception:
            pass
    low = s.lower()
    if low in ("true", "false"):
        return low == "true"
    return s


def parse_reply(line: str) -> Any:
    """Turn a reply line into Python values: scalar, list, or None for an empty reply."""
    if line == "":
        return None
    parts = [p for p in line.split("\t") if p.strip() != ""]
    values = [_parse_scalar(p) for p in parts]
    if len(values) == 1:
        return values[0]
    return values


def _number_token(t: str) -> int | float:
    # exactly _parse_scalar for a token that is a real number: int when it matches [+-]?\d+ (\d is
    # str.isdecimal), else float(); anything else raises ValueError
    s = t.strip()
    body = s[1:] if s[:1] in ("+", "-") else s
    if body.isdecimal():
        return int(s)
    return float(s)


def parse_number_list(line: str) -> list | None:
    """:func:`parse_reply` for an all-real reply, as a list (ints stay ints, as there) and without
    the per-token regex; None when any token is not a real number (then use :func:`parse_reply`)."""
    if not line or not line.strip():
        return []
    parts = line.split("\t")
    if not parts[-1].strip():
        parts.pop()            # trailing tab; any other empty token raises below -> slow path skips it
    try:
        return list(map(_number_token, parts))
    except ValueError:
        return None


def parse_real_array(line: str):
    """Fast path for bulk replies (``mo_getallb`` & co.): a tab-separated reply whose every token is
    a real number -> 1-D float64 numpy array; None when any token is not (complex ``1+I*2`` of a
    time-harmonic solution, text, an empty token), so the caller falls back to :func:`parse_reply`.

    Each token goes through Python's own ``float()``, the conversion the slow path ends in
    (``as_float(int(t))`` or ``as_float(float(t))``; the two agree for every int below 2**53 and are
    both correctly rounded above), so the values are bit-identical; tests/live/test_live_core_reliability.py checks
    that on real FEMM replies. Several times faster because there is no per-token regex, no
    intermediate int / complex objects and no second conversion. An empty reply gives an empty
    array (the slow path gave an empty list)."""
    import numpy as np

    if not line or not line.strip():
        return np.zeros(0)
    parts = line.split("\t")
    if not parts[-1].strip():
        parts.pop()                    # a trailing tab (the slow path skips empty tokens too)
    try:
        arr = np.fromiter(map(float, parts), dtype=float, count=len(parts))
    except ValueError:
        return None
    neg0 = np.flatnonzero((arr == 0) & np.signbit(arr))
    for i in neg0:                     # "-0" is int 0 on the slow path, so +0.0 there ("-0.0" stays -0.0)
        s = parts[i].strip()
        if s[1:].isdecimal():
            arr[i] = 0.0
    return arr


# ----------------------------------------------------------------------------- link

@dataclass
class FemmLink:
    """One TCP connection to one FEMM engine. Create via :func:`connect` or :func:`launch`."""

    host: str = "127.0.0.1"
    port: int = DEFAULT_PORT
    sock: socket.socket | None = None
    proc: subprocess.Popen | None = None
    headless: bool = True
    default_timeout: float | None = 600.0
    stats: dict = field(default_factory=lambda: {"calls": 0, "errors": 0, "seconds": 0.0})
    journal: list[str] = field(default_factory=list)
    journal_limit: int = 5000

    # -- lifecycle -------------------------------------------------------------------------
    @property
    def connected(self) -> bool:
        return self.sock is not None

    @property
    def pid(self) -> int | None:
        return self.proc.pid if self.proc else None

    # A link is used by one request/reply exchange at a time: ``lock`` (re-entrant, so code holding it
    # may call raw / close itself) is held for the whole send + receive + journal update. Parallel tool
    # calls on one session therefore queue here instead of interleaving bytes on the socket.
    lock: Any = field(default_factory=threading.RLock, repr=False, compare=False)
    journal_dropped: int = 0          # lines not recorded because the journal reached journal_limit
    _stale_replies: int = field(default=0, repr=False, compare=False)   # replies owed after a timeout

    def close(self, quit_engine: bool = True, wait_lock: float = 10.0) -> None:
        """Quit the engine (``quit_engine``) and drop the connection. If another thread is inside a call
        on this link and does not finish within ``wait_lock`` seconds, the engine is stopped hard
        (process killed when we launched it, socket shut down) so that call fails at once."""
        got = self.lock.acquire(timeout=wait_lock) if wait_lock is not None else self.lock.acquire()
        if not got:
            self._hard_stop()
            got = self.lock.acquire(timeout=wait_lock if wait_lock is not None else -1)
        try:
            if self.sock is not None:
                if quit_engine and got:
                    try:
                        self.raw("quit()", expect_reply=False, timeout=5)
                    except Exception:
                        pass
                try:
                    if self.sock is not None:
                        self.sock.close()
                finally:
                    self.sock = None
            if self.proc is not None:
                try:
                    self.proc.wait(timeout=5)
                except Exception:
                    try:
                        self.proc.kill()
                    except Exception:
                        pass
                self.proc = None
                _untrack(self)
        finally:
            if got:
                self.lock.release()

    def _hard_stop(self) -> None:
        """Stop without the lock (another thread is blocked in recv): kill our engine, shut the socket."""
        if self.proc is not None:
            try:
                self.proc.kill()
            except Exception:
                pass
        s = self.sock
        if s is not None:
            try:
                s.shutdown(socket.SHUT_RDWR)
            except Exception:
                pass

    # -- transport -------------------------------------------------------------------------
    RECV_SIZE = 65536
    DRAIN_GRACE = 0.05      # s to wait for the rest of a multi-line reply that may still be in flight
    # s to wait after a single-line reply of at least RECV_SIZE bytes. 0 = the non-blocking read only:
    # FEMM writes a reply at once, and on build 06Oct2026 the non-blocking read caught the tail of a
    # 65535-byte first line in 600 of 600 tries, while any wait costs a whole Windows timer tick
    # (about 15 ms per bulk reply measured with 5 ms asked).
    LARGE_GRACE = 0.0

    def _recv_reply(self, drain: bool = True) -> bytes:
        """Bytes of one reply, up to and including its terminating newline (lock held).

        Every reply ends with ``\\n``; a reply whose value is a string containing newlines (measured:
        ``"a"+chr(10)+"b"`` comes back as ``a\\nb\\n``) is one reply with several lines, and the
        protocol has no length prefix. Chunks are collected in a list and only the NEW chunk is
        searched (the old ``buf += chunk`` / ``b"\\n" in buf`` loop was quadratic in the reply size).
        Receiving stops when a chunk ENDS with a newline. Then, with ``drain``, whatever else is
        already in the socket buffer is consumed (a zero-timeout select, and a non-blocking read only
        when it reports data: about 7 us per call; nothing can be queued for a later call, since only
        one request is outstanding). When the reply may continue, the drain
        also waits up to ``DRAIN_GRACE`` (50 ms) for fragments still in flight after a reply that
        already has several lines. A first line of exactly 65535 bytes plus its newline fills a whole
        receive and looks complete; its tail is picked up by the non-blocking read (``LARGE_GRACE``).
        Single-line replies - every ordinary command and every bulk getter - never wait. A tail that
        arrives later, after a segment boundary that falls exactly on an embedded newline, cannot be
        told from the next reply (no length prefix); FEMM's own getters never return such strings."""
        parts: list[bytes] = []
        while True:
            chunk = self.sock.recv(self.RECV_SIZE)
            if not chunk:
                self.sock = None
                raise FemmLinkError("connection to FEMM lost (engine exited?)")
            parts.append(chunk)
            if chunk.endswith(b"\n"):
                break
        data = parts[0] if len(parts) == 1 else b"".join(parts)
        if drain:
            if data.count(b"\n", 0, len(data) - 1):
                grace = self.DRAIN_GRACE
            elif len(data) >= self.RECV_SIZE:
                grace = self.LARGE_GRACE          # 0: non-blocking, see above
            else:
                grace = 0.0
            if grace > 0 or select.select([self.sock], [], [], 0)[0]:   # one poll, no exception, when idle
                self._drain_tail(grace)
        return data

    def _drain_tail(self, grace: float) -> None:
        """Consume bytes already received (``grace`` 0: non-blocking) or arriving within ``grace`` s
        of the last fragment (each fragment restarts the wait)."""
        old = self.sock.gettimeout()
        self.sock.settimeout(grace)
        try:
            while True:
                chunk = self.sock.recv(self.RECV_SIZE)
                if not chunk:
                    break
        except (socket.timeout, BlockingIOError, InterruptedError):
            pass
        finally:
            if self.sock is not None:
                self.sock.settimeout(old)

    def raw_text(self, line: str, timeout: float | None = None) -> str:
        """Send one raw command line and return its reply line as text (``error:`` replies raise
        :class:`FemmError`). The first line of the reply is returned, as before; ``\\r`` stripped.
        The whole exchange runs under ``lock``."""
        if "\n" in line or "\r" in line:
            raise ValueError("a FEMM command must be a single line")
        payload = (line.replace("\\", "\\\\") + "\n").encode("utf-8")
        wait = None if timeout is None else check_timeout(timeout)
        with self.lock:
            if self.sock is None:
                raise FemmLinkError("not connected to FEMM")
            self.sock.settimeout(self.default_timeout if wait is None else wait)
            if self._stale_replies:
                self._skip_stale(line)
            t0 = time.time()
            try:
                try:
                    self.sock.sendall(payload)
                except socket.timeout as e:     # part of the line may be sent: the stream is unusable now
                    sock, self.sock = self.sock, None
                    sock.close()
                    raise FemmLinkError(f"FEMM stopped reading while a command was sent: {line[:80]}") from e
                try:
                    data = self._recv_reply()
                except socket.timeout:
                    self._stale_replies += 1      # its reply may still come: skip it before the next call
                    raise
            except socket.timeout as e:
                raise FemmLinkError(f"FEMM did not answer within {self.sock.gettimeout()} s: {line[:80]}") from e
            except OSError as e:
                self.sock = None
                raise FemmLinkError(f"socket error talking to FEMM: {e}") from e
            finally:
                self.stats["calls"] += 1
                self.stats["seconds"] += time.time() - t0
                if len(self.journal) < self.journal_limit:
                    self.journal.append(line)
                else:
                    self.journal_dropped += 1
            reply = data[: data.index(b"\n")].decode("utf-8", errors="replace").rstrip("\r")
            if reply.startswith("error:"):
                self.stats["errors"] += 1
                if self.journal and self.journal[-1] == line:   # mark refused commands (replay skips them)
                    self.journal[-1] = f"#! {line}  # FEMM error: {reply[6:].strip()[:120]}"
                raise FemmError(reply[6:].strip(), command=line)
            return reply

    def _skip_stale(self, line: str) -> None:
        """Read and drop the replies of earlier calls that timed out (lock held), so this call's reply
        is not taken for theirs. The engine evaluates one request at a time, so this waits no longer
        than the new call would have waited anyway."""
        try:
            while self._stale_replies:
                # no drain between owed replies: the next one may already be in the buffer
                self._recv_reply(drain=self._stale_replies == 1)
                self._stale_replies -= 1
        except socket.timeout as e:
            raise FemmLinkError(f"FEMM is still busy with an earlier call that timed out; {line[:80]} not sent "
                                f"(waited {self.sock.gettimeout()} s)", hint=BUSY_HINT) from e
        except OSError as e:
            self.sock = None
            raise FemmLinkError(f"socket error talking to FEMM: {e}") from e

    def raw(self, line: str, expect_reply: bool = True, timeout: float | None = None) -> Any:
        """Send one raw command line (already-formed MicroPython expression) and parse the reply."""
        reply = self.raw_text(line, timeout=timeout)
        if not expect_reply:
            return None
        return parse_reply(reply)

    def call_text(self, name: str, *args: Any, timeout: float | None = None) -> str:
        """Like :meth:`call` but returns the reply line unparsed (for :func:`parse_real_array`)."""
        return self.raw_text(build_command(name, args), timeout=timeout)

    def call(self, name: str, *args: Any, timeout: float | None = None) -> Any:
        """Call a FEMM command by name: ``link.call('mi_probdef', 0, 'millimeters', 'planar', 1e-8, 10, 30)``."""
        return self.raw(build_command(name, args), timeout=timeout)

    def eval(self, expression: str, timeout: float | None = None) -> Any:
        """Evaluate one line of MicroPython inside FEMM and return its value (power-user path)."""
        return self.raw(expression, timeout=timeout)

    def ping(self) -> bool:
        try:
            self.raw("1+1", timeout=5)
            return True
        except Exception:
            return False


# ----------------------------------------------------------------------------- factories

def _try_connect(host: str, port: int, timeout: float) -> socket.socket | None:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    s.settimeout(timeout)
    try:
        s.connect((host, port))
        s.settimeout(None)
        return s
    except OSError:
        s.close()
        return None


def _check_port(port: Any) -> int:
    try:
        p = int(port)
    except (TypeError, ValueError):
        raise FemmLinkError(f"port must be an integer, got {port!r}", hint=PORT_HINT) from None
    if not 0 < p <= MAX_PORT:
        raise FemmLinkError(f"port {p} is outside 1..{MAX_PORT}", hint=PORT_HINT)
    return p


def port_is_free(port: int, host: str = "127.0.0.1") -> bool:
    """True when ``host:port`` can be bound now. A bind test answers at once (about 30 us); the
    former connect test waited out its 0.2 s timeout for every free port on Windows, where a
    connect to a closed loopback port is retried instead of refused (measured: 41 s for 200 ports)."""
    port = _check_port(port)
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind((host, port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def os_free_port(host: str = "127.0.0.1") -> int:
    """A loopback port the OS reports free right now (bind to port 0)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return int(s.getsockname()[1])


def pick_free_port(start: int | None = None, count: int = 200) -> int:
    """A free TCP port for a new engine: the first free one in ``start .. start + count - 1`` when
    ``start`` is given (unchanged semantics), else one chosen by the OS. Another process can still
    take the port before the engine binds it; :func:`launch` with ``port=0`` (or None) retries
    once on a fresh port when that happens."""
    if start is None:
        return os_free_port()
    first = _check_port(start)
    last = min(first + max(int(count), 1) - 1, MAX_PORT)        # the range is clamped at 65535
    for p in range(first, last + 1):
        if port_is_free(p):
            return p
    raise FemmLinkError(f"no free TCP port in {first}..{last} for a new FEMM instance",
                        hint="Close unused sessions (femm_session_list / femm_session_close) or leave port unset "
                             "so the operating system picks one.")


# ----------------------------------------------------------------------------- engine lifetime

class _PortTaken(FemmLinkError):
    """The engine could not have the port it was started on (another process holds it)."""


_LAUNCHED: "weakref.WeakValueDictionary[int, FemmLink]" = weakref.WeakValueDictionary()  # id -> link
_JOB: Any = None            # Windows job object handle (kill-on-close), created on first launch
_JOB_LOCK = threading.Lock()


def _windows_job():
    """One job object per Python process with JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE. Its handle is
    never closed by us, so the kernel closes it when this process ends, however it ends
    (TerminateProcess included), and kills every engine assigned to it. None if unavailable."""
    global _JOB
    with _JOB_LOCK:
        if _JOB is not None:
            return _JOB or None
        _JOB = False
        try:
            import ctypes
            from ctypes import wintypes

            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CreateJobObjectW.restype = wintypes.HANDLE
            k32.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
            k32.SetInformationJobObject.restype = wintypes.BOOL
            k32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)

            class IO_COUNTERS(ctypes.Structure):
                _fields_ = [(n, ctypes.c_ulonglong) for n in ("ReadOperationCount", "WriteOperationCount",
                                                             "OtherOperationCount", "ReadTransferCount",
                                                             "WriteTransferCount", "OtherTransferCount")]

            class BASIC(ctypes.Structure):
                _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                            ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                            ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                            ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                            ("SchedulingClass", wintypes.DWORD)]

            class EXTENDED(ctypes.Structure):
                _fields_ = [("BasicLimitInformation", BASIC), ("IoInfo", IO_COUNTERS),
                            ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                            ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

            job = k32.CreateJobObjectW(None, None)
            if not job:
                return None
            info = EXTENDED()
            info.BasicLimitInformation.LimitFlags = 0x2000          # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):  # Extended info
                k32.CloseHandle(job)
                return None
            _JOB = job
            return job
        except Exception:
            return None


def _assign_to_job(proc: subprocess.Popen) -> bool:
    """Put a freshly started engine into the kill-on-close job (Windows). False when not possible."""
    if os.name != "nt":
        return False
    job = _windows_job()
    if not job:
        return False
    try:
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.AssignProcessToJobObject.restype = wintypes.BOOL
        k32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
        return bool(k32.AssignProcessToJobObject(job, int(proc._handle)))
    except Exception:
        return False


def _track(link: "FemmLink") -> None:
    _LAUNCHED[id(link)] = link


def _untrack(link: "FemmLink") -> None:
    if _LAUNCHED.get(id(link)) is link:
        _LAUNCHED.pop(id(link), None)


@atexit.register
def _close_launched() -> None:
    """Normal interpreter exit: quit every engine this process launched (never attached ones)."""
    for link in list(_LAUNCHED.values()):
        try:
            link.close(wait_lock=1.0)
        except Exception:
            pass


def connect(port: int = DEFAULT_PORT, host: str = "127.0.0.1", timeout: float = 2.0) -> FemmLink:
    """Attach to an engine that is already listening (e.g. a femm_gui the user opened)."""
    port = _check_port(port)
    s = _try_connect(host, port, timeout)
    if s is None:
        raise FemmLinkError(f"no FEMM engine listening on {host}:{port}", hint=ATTACH_HINT)
    link = FemmLink(host=host, port=port, sock=s, proc=None)
    try:        # short timeout: a listener that is not FEMM never answers (the default would wait 600 s)
        link.raw("setcurrentdirectory(" + encode_arg(os.getcwd().replace("\\", "/")) + ")", timeout=15.0)
    except (FemmError, FemmLinkError) as e:
        link.close(quit_engine=False, wait_lock=1.0)
        raise FemmLinkError(f"the listener on {host}:{port} did not answer as a free FEMM engine: {e}",
                            hint=ATTACH_HINT) from e
    return link


_LAUNCH_LOCK = threading.Lock()     # port choice + start + handshake, one launch at a time in this process
AUTO_PORT_ATTEMPTS = 3              # an auto-picked port is tried this many times (fresh port each time)


def launch(install: FemmInstall | None = None, headless: bool = True, port: int | None = None,
           cwd: str | None = None, startup_timeout: float = 30.0) -> FemmLink:
    """Start femm_headless (or femm_gui) on a free port and connect to it.

    ``port=None`` or ``0``: a port chosen by the operating system (auto). FEMM's own default, 48015,
    is left alone: a batch run (``femm_headless -run``) and a femm_gui the user opens listen there,
    and two servers starting at once both found it free. An explicit port is used as given (error
    when it is taken).

    Launches are serialised in this process (``_LAUNCH_LOCK`` covers port choice, start and the
    first exchange), so parallel threads never start two engines on one port. With an auto port,
    any failure before the engine answered its first request (it exited, never listened, the
    connection was reset or refused, another client was first) is retried on a fresh port, up to
    ``AUTO_PORT_ATTEMPTS`` tries. Only a process this call started is ever killed (after a failed
    start); an engine the connection reached that is not ours only loses that connection.

    Engine lifetime: a headless engine started here is closed at normal interpreter exit (atexit)
    and, on Windows, belongs to a kill-on-close job object, so it dies with this process even when
    the process is killed hard (TerminateProcess). Engines reached with :func:`connect` are never
    touched. On macOS / Linux a hard-killed parent leaves the engine running until it has a client
    that disconnects (see docs/femm5-facts.md)."""
    install = install or find_femm()
    if install is None:
        raise FemmLinkError("FEMM 5 not found. Install it (https://www.femm.info) or set FEMM_DIR to its bin folder.")
    exe = install.headless if headless else (install.gui or install.headless)
    auto = port is None or port == 0
    with _LAUNCH_LOCK:
        if not auto:
            port = _check_port(port)
            if not port_is_free(port):
                raise FemmLinkError(f"port {port} is already in use",
                                    hint="Pick another port, or leave port unset so the operating system picks one.")
            try:
                return _launch_on(exe, headless, port, cwd, startup_timeout)
            except _PortTaken as e:
                raise FemmLinkError(f"port {port} was taken by another process while {exe.name} started ({e})",
                                    hint="Pick another port, or leave port unset.") from None
        last: Exception | None = None
        for _ in range(AUTO_PORT_ATTEMPTS):
            try:
                return _launch_on(exe, headless, os_free_port(), cwd, startup_timeout)
            except _PortTaken as e:
                last = e
        raise FemmLinkError(f"{exe.name} could not be started on a free port after {AUTO_PORT_ATTEMPTS} tries: {last}",
                            hint=LAUNCH_HINT)


def _launch_on(exe, headless: bool, port: int, cwd: str | None, startup_timeout: float) -> FemmLink:
    """One start on ``port``. Raises ``_PortTaken`` for any failure that a fresh port may cure."""
    kwargs: dict[str, Any] = dict(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.Popen([str(exe), "--port", str(port)], cwd=cwd or None, **kwargs)
    except OSError as e:
        raise FemmLinkError(f"{exe} could not be started: {e}", hint=LAUNCH_HINT) from e
    if headless:
        _assign_to_job(proc)
    deadline = time.time() + startup_timeout
    sock = None
    while time.time() < deadline:
        if proc.poll() is not None:
            if not port_is_free(port):
                raise _PortTaken(f"{exe.name} exited with code {proc.returncode}; port {port} is held by another process")
            raise FemmLinkError(f"{exe.name} exited immediately with code {proc.returncode}", hint=LAUNCH_HINT)
        # short attempts: on Windows a connect to a port nobody listens on yet is retried, not refused,
        # so each failed attempt costs its whole timeout; a listening engine accepts in well under 1 ms
        t_try = time.time()
        sock = _try_connect("127.0.0.1", port, 0.05)
        if sock is not None:
            break
        if time.time() - t_try < 0.02:       # refused at once (POSIX): do not spin
            time.sleep(0.02)
    if sock is None:
        _kill_own(proc)                       # ours, and it never accepted anybody
        raise FemmLinkError(f"{exe.name} started but never listened on port {port}", hint=LAUNCH_HINT)
    link = FemmLink(host="127.0.0.1", port=port, sock=sock, proc=proc, headless=headless)
    try:
        # a fresh engine answers at once; a short timeout keeps a non-FEMM listener on the port from
        # hanging the launch (measured: an engine whose port is held exits with code 1, and a connect
        # made just before it exits reaches the holder, which never answers)
        _handshake(link, proc, "setcurrentdirectory(" + encode_arg((cwd or os.getcwd()).replace("\\", "/")) + ")", 15.0)
    except (FemmError, FemmLinkError) as e:
        # reset / refused / "already connected to another client" / no answer: the connection reached an
        # engine that is not ours (ours lost the port; measured: an engine started on a port another femm
        # engine holds keeps running unbound, one on a port a plain socket holds exits with code 1).
        # Only our socket is closed on that engine, and only the process this call started is killed
        # (left alive it would linger unbound until this process exits).
        link.proc = None
        link.close(quit_engine=False, wait_lock=1.0)
        _kill_own(proc)
        raise _PortTaken(f"no answer from {exe.name} on port {port}: {e}") from None
    if headless:
        _track(link)
    return link


def _handshake(link: FemmLink, proc, line: str, timeout: float) -> None:
    """The first exchange on a fresh connection: like ``link.raw(line)``, but while it waits it also
    watches the process we started, so a connection that reached another listener (our engine
    exited because the port was held) fails within 0.1 s of that exit instead of after ``timeout``."""
    deadline = time.time() + timeout
    old = link.sock.gettimeout()
    with link.lock:
        link.sock.settimeout(0.1)
        try:
            link.sock.sendall((line.replace("\\", "\\\\") + "\n").encode("utf-8"))
            link.journal.append(line)
            link.stats["calls"] += 1
            while True:
                try:
                    data = link._recv_reply()
                    break
                except socket.timeout:
                    if proc.poll() is not None:
                        raise FemmLinkError("the engine exited before answering: the connection reached another "
                                            "listener on its port") from None
                    if time.time() > deadline:
                        raise FemmLinkError(f"FEMM did not answer within {timeout} s: {line[:80]}") from None
        except OSError as e:
            raise FemmLinkError(f"socket error talking to FEMM: {e}") from e
        finally:
            if link.sock is not None:
                link.sock.settimeout(old)
    reply = data[: data.index(b"\n")].decode("utf-8", errors="replace").rstrip("\r")
    if reply.startswith("error:"):
        raise FemmError(reply[6:].strip(), command=line)


def _kill_own(proc: subprocess.Popen) -> None:
    try:
        proc.kill()
        proc.wait(timeout=5)
    except Exception:
        pass
