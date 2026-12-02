"""Named FEMM engine sessions. One `FemmLink` per session; the default session is "main"."""
from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import ipc
from .config import FemmInstall, find_femm

PHYSICS_BY_CODE = {0: "magnetics", 1: "electrostatics", 2: "heatflow", 3: "currentflow"}
PHYSICS_BY_EXT = {".fem": "magnetics", ".fee": "electrostatics", ".feh": "heatflow", ".fec": "currentflow"}


@dataclass
class Session:
    name: str
    link: ipc.FemmLink
    work_dir: Path
    physics: str | None = None        # set by newdocument/opendocument
    document: str | None = None       # path of the current document (after save/open)
    solved: bool = False              # a solution has been loaded into the postprocessor
    checked: bool = False             # femm_health_check ran on the loaded solution (reset by every solve/load)
    created: float = field(default_factory=time.time)
    notes: dict[str, Any] = field(default_factory=dict)

    def __setattr__(self, name: str, value: Any) -> None:
        # any change to the loaded solution (solve, load, open, raw calls, experiments) makes the
        # previous femm_health_check stale; only femm_health_check sets checked = True again
        if name == "solved":
            object.__setattr__(self, "checked", False)
        object.__setattr__(self, name, value)

    @property
    def pre(self) -> str:
        """Preprocessor prefix for the current physics: mi / ei / hi / ci."""
        return {"magnetics": "mi", "electrostatics": "ei", "heatflow": "hi", "currentflow": "ci"}[self._need_physics()]

    @property
    def post(self) -> str:
        """Postprocessor prefix for the current physics: mo / eo / ho / co."""
        return {"magnetics": "mo", "electrostatics": "eo", "heatflow": "ho", "currentflow": "co"}[self._need_physics()]

    def _need_physics(self) -> str:
        if self.physics is None:
            raise ipc.FemmError("no document open in this session", command=None)
        return self.physics

    def call(self, name: str, *args: Any, timeout: float | None = None) -> Any:
        return self.link.call(name, *args, timeout=timeout)

    def pre_call(self, cmd: str, *args: Any, timeout: float | None = None) -> Any:
        """`pre_call('addnode', 1, 2)` -> `mi_addnode(1,2)` for the current physics."""
        return self.link.call(f"{self.pre}_{cmd}", *args, timeout=timeout)

    def post_call(self, cmd: str, *args: Any, timeout: float | None = None) -> Any:
        return self.link.call(f"{self.post}_{cmd}", *args, timeout=timeout)

    def info(self) -> dict[str, Any]:
        return {
            "name": self.name, "port": self.link.port, "pid": self.link.pid, "headless": self.link.headless,
            "connected": self.link.connected, "physics": self.physics, "document": self.document,
            "solved": self.solved, "checked": self.checked, "work_dir": str(self.work_dir), "calls": self.link.stats["calls"],
            "errors": self.link.stats["errors"], "uptime_s": round(time.time() - self.created, 1),
        }


class SessionManager:
    """Owns all sessions; `get()` lazily launches the default headless engine."""

    def __init__(self, install: FemmInstall | None = None, default_work_dir: str | Path | None = None):
        self._install = install
        self.sessions: dict[str, Session] = {}
        root = Path(default_work_dir) if default_work_dir else Path(
            os.environ.get("FEMM_AGENT_WORK", Path.home() / "femm-agent-work"))
        self.default_work_dir = root
        # _lock guards the sessions dict (held only for dict operations); one lock per session name
        # serialises opening it, so parallel tool calls on a new session launch ONE engine and other
        # sessions are not blocked while an engine starts
        self._lock = threading.RLock()
        self._opening: dict[str, threading.Lock] = {}
        # one re-entrant lock per session name held for a whole tool call (tools/_common.run_tool), so
        # two tool calls on one session run one after the other at command level; the link lock inside
        # (FemmLink.lock) only keeps each request/reply exchange whole
        self._calls: dict[str, threading.RLock] = {}
        # who holds each call lock: {name: {"tool", "since", "thread", "depth"}} (for the busy message)
        self.holders: dict[str, dict[str, Any]] = {}
        # seconds a tool call waits for its session before answering "busy" (FEMM_AGENT_SESSION_WAIT)
        self.busy_wait = float(os.environ.get("FEMM_AGENT_SESSION_WAIT", "5") or 5)

    def call_lock(self, name: str = "main") -> threading.RLock:
        """The lock that serialises tool calls on session ``name`` (re-entrant: a tool may call tools on
        the same session). Kept per NAME, not per engine, so it survives a session being reopened, and
        never taken by ``close``: closing a session interrupts a call in flight instead of waiting for it."""
        with self._lock:
            lk = self._calls.get(name)
            if lk is None:
                lk = self._calls[name] = threading.RLock()
            return lk

    @property
    def install(self) -> FemmInstall | None:
        if self._install is None:
            self._install = find_femm()
        return self._install

    def _live(self, name: str) -> Session | None:
        with self._lock:
            s = self.sessions.get(name)
            return s if s is not None and s.link.connected else None

    def open(self, name: str = "main", headless: bool = True, port: int | None = None,
             work_dir: str | Path | None = None, attach: bool = False) -> Session:
        s = self._live(name)
        if s is not None:
            return s
        with self._lock:
            gate = self._opening.setdefault(name, threading.Lock())
        with gate:
            s = self._live(name)            # opened by another thread while we waited
            if s is not None:
                return s
            wd = Path(work_dir) if work_dir else self.default_work_dir / name
            wd.mkdir(parents=True, exist_ok=True)
            if attach:
                link = ipc.connect(port=port or ipc.DEFAULT_PORT)
                link.raw("setcurrentdirectory(" + ipc.encode_arg(str(wd).replace("\\", "/")) + ")")
            else:
                link = ipc.launch(self.install, headless=headless, port=port, cwd=str(wd))
            s = Session(name=name, link=link, work_dir=wd)
            with self._lock:
                old = self.sessions.get(name)
                self.sessions[name] = s
            if old is not None and old.link is not link:
                try:
                    old.link.close()        # a disconnected leftover: release its process
                except Exception:
                    pass
            return s

    def get(self, name: str = "main") -> Session:
        s = self._live(name)
        if s is None:
            s = self.open(name)
        return s

    def close(self, name: str = "main") -> bool:
        with self._lock:
            s = self.sessions.pop(name, None)
        if s is None:
            return False
        s.link.close()      # outside the dict lock: may wait for a call in flight on this link
        return True

    def close_all(self) -> None:
        with self._lock:
            names = list(self.sessions)
        for name in names:
            self.close(name)

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            ss = list(self.sessions.values())
        return [s.info() for s in ss]
