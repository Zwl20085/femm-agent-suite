"""Shared plumbing for every tool group: the envelope, hints, and the tool context."""
from __future__ import annotations

import itertools
import json
import math
import os
import re
import sys
import threading
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..ipc import FemmError, FemmLinkError
from ..sessions import Session, SessionManager


@dataclass
class ToolContext:
    sessions: SessionManager
    repo_data: Path                    # the package's data/ folder (commands.json, materials/*.json)
    extras: dict = field(default_factory=dict)   # server-wide registry (tool groups loaded etc.)

    def session(self, name: str = "main") -> Session:
        return self.sessions.get(name)


# The canonical loop, shared by femm_status (next_steps) and the server INSTRUCTIONS.
NEXT_STEPS: tuple[str, ...] = (
    "1. femm_status (install found? first-run note?)",
    "2. femm_session_open (optional) -> femm_new_document(physics=...) or femm_open(path)",
    "3. geometry: femm_problem_define, femm_draw_rectangle / femm_draw_polygon / femm_add_nodes + femm_add_segments",
    "4. materials, labels, boundaries: femm_material_load, femm_add_block_label, femm_add_boundary, femm_add_circuit",
    "5. femm_create_mesh (optional) -> femm_solve",
    "6. femm_health_check (magnetics; femm_check_rule otherwise) - ok:false or verdict FAIL is a stop sign",
    "7. post-process and report: femm_point_values / femm_block_integral / femm_circuit_results / experiments "
    "-> femm_report (relay its doubts)",
)

# message fragment (lower case) -> next action. First match wins; used for ToolInputError without an
# explicit hint, for unrecognised FEMM errors and for plain ValueErrors from the engineering layer.
SESSION_BUSY_HINT = ("Another tool call is still running on this session (a solve or a sweep can take minutes). "
                     "Retry when it has finished (femm_session_list shows the sessions), use another session name "
                     "for independent work, or call femm_session_close to stop it (unsaved work is lost).")
TIMEOUT_HINT = ("The call timed out: retry femm_solve(timeout=<2x the current value> s); if it times out again "
                "check femm_session_list for a stuck engine and femm_session_close it.")

MESSAGE_HINTS: tuple[tuple[str, str], ...] = (
    ("is busy with", SESSION_BUSY_HINT),
    ("still busy with an earlier call that timed out",
     "The engine is still finishing a call that timed out (a solve keeps running inside FEMM). Wait and retry the "
     "same tool (it answers once that call ends), or call femm_session_close to stop the engine (unsaved work is "
     "lost) and start again."),
    ("no circuits", "Add one with femm_add_circuit(name=...), then put coil labels in it with "
                    "femm_set_block_prop(x=, y=, material=, circuit=<name>, turns=<N>)."),
    ("needs gap_boundary", "Pass gap_boundary=<name of the periodic air-gap boundary from "
                           "femm_geometry_summary().boundaries>, or use method='rotate'."),
    ("no boundary named", "List them: femm_geometry_summary() and read result.boundaries; pass one of "
                          "those names exactly."),
    ("not a (anti)periodic air gap", "Pick the boundary of type 'periodic air gap' / 'antiperiodic air gap' in "
                                     "femm_geometry_summary().boundaries, or use method='rotate'."),
    ("method must be", "Use method='rotate' (rotate the rotor groups and re-mesh) or method='age' "
                       "(with gap_boundary=<air-gap boundary name>)."),
    ("no objects in group", "Use a group listed in the message (femm_geometry_summary().groups), or tag the "
                            "moving parts first with femm_set_group."),
    ("circuit not in the model", "Use a circuit listed in the message, or create it with femm_add_circuit."),
    ("steps must be", "Pass steps >= 1 (>= 3 for the virtual-work check)."),
    ("dx and dy cannot both be zero", "Pass a non-zero step, e.g. dy=0.25 (problem units per step)."),
    ("setup command", "Only preprocessor commands (mi_*, ei_*, hi_*, ci_*) are allowed in case.commands; "
                      "use outputs=[...] for post-processing."),
    ("unknown point quantity", "Use quantity B, Bx, By, H, Hx, Hy, A, mu or J (or a raw field name such as Js)."),
    ("unknown output kind", "Use kind point, block, circuit, gap, line or expr."),
    ("element count mismatch", "Re-solve with femm_solve, then repeat the call."),
    ("magnetics (.fem) document", "Open or create a magnetics model: femm_new_document(physics='magnetics') "
                                  "or femm_open(path), or build one with femm_template_build(name) / femm_build_benchmark(kind)."),
    ("exactly one of poles", "Give exactly one of poles (number of poles, 2p, preferred) or pole_pairs (p)."),
    ("currents must", "Pass currents as a list of non-zero amps, e.g. currents=[1, 2, 5, 10]."),
)
DEFAULT_INPUT_HINT = "Check the arguments against the tool description (units, list shapes, names)."


COMPACT_TOOL_NOTE_START = " (not in the compact profile: "
_TOOL_NAME = re.compile(r"\bfemm_[a-z0-9_]+")


def compact_note(text: str, allowed: set[str] | frozenset[str], known: set[str] | None = None) -> str:
    """``text`` plus, when it names femm_* tools outside ``allowed`` (the tools registered in the compact
    profile), one note naming them and how to reach them. ``known`` (all tool names of the full profile)
    keeps non-tool words such as femm_agent out of the note."""
    if not isinstance(text, str) or COMPACT_TOOL_NOTE_START in text:
        return text
    missing = sorted({n for n in _TOOL_NAME.findall(text) if n not in allowed and (known is None or n in known)})
    if not missing:
        return text
    return (text + COMPACT_TOOL_NOTE_START + ", ".join(missing) + ": reach the FEMM command with femm_call "
            "(femm_api_search finds it), or restart the server with --profile full)")


def compact_guidance(out: Any, allowed: set[str] | frozenset[str], known: set[str] | None = None) -> Any:
    """A tool reply with :func:`compact_note` applied to its error hint and its ``next`` fields (top level
    and in ``result``). Used by the compact profile's registrar; other replies pass through unchanged."""
    if not isinstance(out, dict):
        return out
    err = out.get("error")
    if isinstance(err, dict) and isinstance(err.get("hint"), str):
        err["hint"] = compact_note(err["hint"], allowed, known)
    if isinstance(out.get("next"), str):
        out["next"] = compact_note(out["next"], allowed, known)
    res = out.get("result")
    if isinstance(res, dict) and isinstance(res.get("next"), str):
        res["next"] = compact_note(res["next"], allowed, known)
    return out


def message_hint(message: str) -> str | None:
    """Next-action hint for a known error message fragment, else None."""
    low = message.lower()
    for frag, hint in MESSAGE_HINTS:
        if frag in low:
            return hint
    return None


class ToolInputError(Exception):
    """Bad input or wrong state detected by a tool before FEMM is called; carries the hint.
    Without an explicit hint the message is looked up in MESSAGE_HINTS."""

    def __init__(self, message: str, hint: str | None = None):
        super().__init__(message)
        self.hint = hint or message_hint(message) or DEFAULT_INPUT_HINT


def number(v: Any, what: str, *, gt: float | None = None, ge: float | None = None, lt: float | None = None,
           le: float | None = None) -> float:
    """``v`` as a finite float inside the given bounds, else a ToolInputError that states them."""
    try:
        x = math.nan if isinstance(v, bool) else float(v)
    except (TypeError, ValueError):
        x = math.nan
    bounds = [f"{op} {b:g}" for op, b in ((">", gt), (">=", ge), ("<", lt), ("<=", le)) if b is not None]
    want = "a finite number" + (" " + " and ".join(bounds) if bounds else "")
    if not math.isfinite(x) or (gt is not None and x <= gt) or (ge is not None and x < ge) \
            or (lt is not None and x >= lt) or (le is not None and x > le):
        raise ToolInputError(f"{what} must be {want}, got {v!r}", f"Pass {what} as {want}.")
    return x


def require_items(v: Any, what: str, example: str) -> list:
    """``v`` as a non-empty list; an empty one would silently do nothing."""
    items = as_list(v)
    if not items:
        raise ToolInputError(f"{what} is empty: nothing to do", f"Pass at least one entry, e.g. {what}={example}.")
    return items


def file_stem(name: str, what: str = "name") -> str:
    """A plain file stem (no folder part): used where a tool writes inside a fixed folder."""
    if not name.strip() or re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or name.strip(". ") == "":
        raise ToolInputError(f"{what} must be a plain file name without folders, got {name!r}",
                             f"Pass {what} such as 'run_1' (no / \\\\ : * ? \" < > |).")
    return name


_STAMP_COUNT = itertools.count(1)


def unique_stamp() -> str:
    """``<ms since 1970>_<pid>_<n>`` for the name of a file this server writes: sorts by time, and never repeats.
    The clock alone does: two calls within one tick (about 15 ms on Windows) would share, and overwrite, a file."""
    return f"{time.time_ns() // 1_000_000}_{os.getpid()}_{next(_STAMP_COUNT)}"


def write_new(p: Path, text: str) -> Path:
    """Write a file that must not exist yet (a script about to be run): a clash is an error, never an overwrite."""
    with open(p, "x", encoding="utf-8") as f:
        f.write(text)
    return p


MAX_INLINE_VALUES = 2000      # numbers / items in one reply value; more goes to a file
MAX_INLINE_CHARS = 20_000


def _leaves(v: Any) -> int:
    if isinstance(v, (list, tuple, set, frozenset)):
        return sum(_leaves(x) for x in v)
    if isinstance(v, dict):
        return sum(_leaves(x) for x in v.values())
    return 1 + (len(v) // 10 if isinstance(v, str) else 0)


def _head(v: Any, n: int) -> Any:
    if isinstance(v, (list, tuple, set, frozenset)):
        return [_head(x, 10) for x in list(v)[:n]]
    if isinstance(v, dict):
        return {k: _head(x, 10) for k, x in list(v.items())[:n]}
    return v[:1000] if isinstance(v, str) else v


def bounded_value(s: Session, value: Any, label: str) -> tuple[Any, dict[str, Any] | None]:
    """(value, None) when it is small enough for a reply, else (its first entries, a note naming the
    file under <work_dir>/arrays that holds all of it). Bulk arrays never enter an MCP reply."""
    n = _leaves(value)
    if n <= MAX_INLINE_VALUES:
        return value, None
    d = s.work_dir / "arrays"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{re.sub(r'[^A-Za-z0-9_-]+', '_', label)[:40] or 'value'}_{unique_stamp()}.json"
    bad: list[str] = []
    write_new(p, json.dumps(json_safe(value, bad), allow_nan=False))
    size = len(value) if isinstance(value, (list, tuple, set, frozenset, dict, str)) else 1
    note = {"non_finite": f"{len(bad)} NaN / infinity written as null"} if bad else {}
    return _head(value, 100), {**note, "file": p.as_posix(), "total_length": size,
                               "note": "too large for a reply: only the first entries are shown, the file has all "
                                       "of them (femm_mesh_arrays and femm_field_stats summarise mesh data)"}


def require_document(s: Session) -> str:
    """Return the session physics or raise a ToolInputError with the right hint."""
    if s.physics is None:
        raise ToolInputError("no document is open in this session",
                             "Call femm_new_document(physics=...) or femm_open(path) first.")
    return s.physics


def require_solution(s: Session) -> str:
    ph = require_document(s)
    if not s.solved:
        raise ToolInputError("no solution is loaded in the post-processor",
                             "Call femm_solve (or femm_load_solution if the model was already solved) first.")
    return ph


def _require(ctx: "ToolContext", s: Session, need: str | None) -> None:
    """The document / solution check of run_tool. When this session has none but another one does, the
    hint names it: a forgotten ``session=`` argument is the usual cause."""
    if need is None:
        return
    try:
        (require_document if need == "document" else require_solution)(s)
    except ToolInputError as e:
        others = [o.name for o in list(ctx.sessions.sessions.values())
                  if o is not s and o.physics and o.link is not None and o.link.connected
                  and (need == "document" or o.solved)]
        if others:
            e.hint += f" Session(s) that have one: {', '.join(repr(n) for n in others)}: pass session=<name>."
        raise


def run_tool(ctx: "ToolContext", session: str, fn: Callable[[Session], Any], need: str | None = None,
             **extra: Any) -> dict[str, Any]:
    """Envelope + session acquisition: launches the session lazily *inside* the envelope so a missing
    FEMM install comes back as ``ok: false`` with an install hint. `need` is None, "document" or
    "solution".

    The whole call holds the session's call lock (``SessionManager.call_lock``): two tool calls on one
    session run one after the other, calls on different sessions run concurrently, and a tool that calls
    another tool on the same session in the same thread re-enters. Lock order is always call lock ->
    link lock (``FemmLink.lock``, taken per exchange inside); nothing takes them the other way round.
    A call waits at most ``SessionManager.busy_wait`` seconds (``FEMM_AGENT_SESSION_WAIT``, default 5)
    and then answers ``ok: false`` "session ... is busy with <tool> for N s" instead of holding a worker
    thread behind a long solve. Status tools (femm_status, femm_session_list, femm_session_close,
    femm_doctor) do not go through here and never wait."""
    holder: dict[str, Session] = {}

    def inner() -> Any:
        s = ctx.session(session)
        holder["s"] = s
        _require(ctx, s, need)
        return fn(s)

    sm = ctx.sessions
    lock = sm.call_lock(session)
    tool = sys._getframe(1).f_code.co_name           # the calling tool function (for the busy message)
    t0 = time.time()
    if not lock.acquire(timeout=max(float(sm.busy_wait), 0.0)):
        h = sm.holders.get(session) or {}
        busy_for = time.time() - h.get("since", t0)
        return {"ok": False, "session": session,
                "error": {"message": f"session {session!r} is busy with {h.get('tool', 'another call')} for "
                                     f"{busy_for:.0f} s (waited {time.time() - t0:.1f} s)",
                          "hint": SESSION_BUSY_HINT},
                "seconds": round(time.time() - t0, 3), **extra}
    me = threading.get_ident()
    try:
        h = sm.holders.get(session)
        if h is not None and h.get("thread") == me:
            h["depth"] += 1                              # re-entered by a tool calling a tool
        else:
            sm.holders[session] = {"tool": tool, "since": time.time(), "thread": me, "depth": 1}
        out = envelope(inner, None, **extra)
        s = holder.get("s")
        if not out["ok"] and s is not None:
            err = out.get("error", {})
            if isinstance(err, dict) and err.get("command") is not None:   # re-derive with session state
                err["hint"] = hint_for(FemmError(err["message"], err.get("command")), s)
    finally:
        h = sm.holders.get(session)
        if h is not None and h.get("thread") == me:
            h["depth"] -= 1
            if h["depth"] <= 0:
                sm.holders.pop(session, None)
        lock.release()
    out = {"ok": out["ok"], "session": session, **{k: v for k, v in out.items() if k != "ok"}}
    return out


def as_complex(v: Any) -> Any:
    """Accept 1.5, [re, im], {"re":..,"im":..} or "1+2j"; return float or complex."""
    if v is None:
        return 0
    if isinstance(v, (int, float, complex)) and not isinstance(v, bool):
        return v
    try:
        z = None
        if isinstance(v, (list, tuple)) and len(v) == 2:
            z = complex(float(v[0]), float(v[1]))
        elif isinstance(v, dict) and "re" in v:
            z = complex(float(v.get("re", 0)), float(v.get("im", 0)))
        elif isinstance(v, str):
            z = complex(v.replace(" ", "").replace("i", "j").replace("I", "j"))
        if z is not None:
            return z if z.imag else z.real
    except (TypeError, ValueError):
        pass                    # reported below with the accepted forms
    raise ToolInputError(f"cannot read {v!r} as a number or complex", "Use a number, [re, im] or \"1+2j\".")


def jsonable(v: Any) -> Any:
    """Make FEMM replies JSON-safe: complex -> {"re", "im"} (or a float if purely real), dict keys -> strings."""
    if isinstance(v, complex):
        return {"re": v.real, "im": v.imag} if v.imag else v.real
    if isinstance(v, (list, tuple)):
        return [jsonable(x) for x in v]
    if isinstance(v, dict):
        return {k if isinstance(k, str) else str(k): jsonable(x) for k, x in v.items()}
    return v


def json_safe(v: Any, bad: list[str] | None = None, path: str = "") -> Any:
    """``v`` as strict JSON data for the MCP reply: numpy values, complex numbers and paths converted, and
    NaN / infinity (no JSON literal) replaced by null, their location appended to ``bad``."""
    if v is None or isinstance(v, (str, bool, int)):
        return v
    if isinstance(v, float):
        if math.isfinite(v):
            return float(v)
        if bad is not None:
            bad.append(f"{path} = {float(v)}")
        return None
    if isinstance(v, complex):
        return json_safe({"re": v.real, "im": v.imag} if v.imag else v.real, bad, path)
    if isinstance(v, dict):
        return {k if isinstance(k, str) else str(k): json_safe(x, bad, f"{path}.{k}" if path else str(k))
                for k, x in v.items()}
    if isinstance(v, (list, tuple, set, frozenset)):
        return [json_safe(x, bad, f"{path}[{i}]") for i, x in enumerate(v)]
    if isinstance(v, Path):
        return v.as_posix()
    if hasattr(v, "dtype") and hasattr(v, "tolist"):
        return json_safe(v.tolist(), bad, path)
    return str(v)


def as_list(v: Any) -> list:
    if v is None:
        return []
    if isinstance(v, list):
        return v
    if isinstance(v, tuple):
        return list(v)
    return [v]


def hint_for(err: Exception, session: Session | None = None) -> str:
    """Translate a FEMM error message into the next action the agent should take."""
    msg = str(err)
    low = msg.lower()
    if isinstance(err, FemmLinkError):
        if getattr(err, "hint", None):
            return err.hint
        if "not found" in low:
            return "Install FEMM 5 from https://www.femm.info or set FEMM_DIR to its bin folder, then call femm_status."
        table = message_hint(msg)
        if table:
            return table
        if "did not answer" in low:
            return TIMEOUT_HINT
        return "The engine is gone. Call femm_session_open to start a new one (unsaved work is lost)."
    if "materials library" in low:
        return "Material name not in the FEMM 5 library (names changed since 4.2). Call femm_material_search with a partial name."
    if "name '" in low and "isn't defined" in low or "not defined" in low:
        if session is not None and session.physics is None:
            return "No document is open. Call femm_new_document or femm_open first."
        named = re.search(r"name '(([mehc])([io])_\w*)'", msg)
        if named:
            cmd, family, phase = named.groups()
            own = {"magnetics": "m", "electrostatics": "e", "heatflow": "h", "currentflow": "c"}.get(
                getattr(session, "physics", None) or "")
            if own and family != own:
                return (f"{cmd} is not a {session.physics} command: this session's commands start with {own}i_ / {own}o_ "
                        "(femm_api_search finds them), or open a document of the other physics.")
            if phase == "i" or (session is not None and session.solved):
                return f"Check the command name: femm_api_search({cmd[3:]!r}) lists the closest ones."
        elif "name '" in low and session is not None:
            return ("That name is defined neither by FEMM nor by this session. Check the spelling (femm_api_search for "
                    "commands); script variables exist only after the line that sets them ran.")
        if "o_" in low[:12] or (session is not None and not session.solved):
            return "Postprocessor commands exist only after a solution is loaded. Call femm_solve (or femm_load_solution) first."
        return "Check the command name with femm_api_search."
    if "input in focus" in low or "output in focus" in low:
        return "That document was closed. Call femm_new_document or femm_open (pre-processor) or femm_solve/femm_load_solution (post-processor)."
    if "no results file" in low:
        return "This model has no solution file yet. Call femm_solve."
    if "must be saved" in low:
        return "Save first with femm_save(path) (femm_solve and femm_create_mesh save automatically)."
    if "no contour" in low:
        return "Pass contour points to femm_line_integral / femm_make_plot (at least two [x, y] points)."
    if "no document" in low:
        return "Call femm_new_document(physics=...) or femm_open(path) first."
    if "could not open" in low or "no such file" in low or "cannot open" in low:
        return "Check the path (use forward slashes, absolute paths) and that the file was saved with femm_save."
    if "no material assigned" in low:
        return ("A closed region has no block label. Add one with femm_add_block_label (use material '<No Mesh>' "
                "for holes and for the annulus of an air-gap element); femm_geometry_summary lists label counts.")
    if "mesh" in low or "triang" in low or "tangle" in low:
        return "Meshing failed: look for overlapping segments, unclosed regions or labels outside regions (femm_geometry_summary helps)."
    if "did not answer" in low or "timeout" in low:
        return TIMEOUT_HINT
    table = message_hint(msg)
    if table:
        return table
    return "Look the command up with femm_api_get(name) to check its arguments, then retry with corrected values."


def envelope(fn: Callable[[], Any], session: Session | None = None, **extra: Any) -> dict[str, Any]:
    """Run `fn` and wrap it in the standard tool envelope."""
    t0 = time.time()
    out: dict[str, Any] = {"ok": True}
    if session is not None:
        out["session"] = session.name
    try:
        out["result"] = fn()
    except (FemmError, FemmLinkError) as e:
        out["ok"] = False
        out["error"] = {"message": str(e), "hint": hint_for(e, session)}
        if isinstance(e, FemmError) and e.command:
            out["error"]["command"] = e.command
    except ToolInputError as e:
        out["ok"] = False
        out["error"] = {"message": str(e), "hint": e.hint}
    except ValueError as e:
        if not getattr(e, "tool_input", False):   # plain ValueError: programming/argument error below
            out["ok"] = False
            out["error"] = {"message": f"{type(e).__name__}: {e}",
                            "hint": getattr(e, "hint", None) or message_hint(str(e))
                            or "Check the argument types and units in the tool description.",
                            "trace": traceback.format_exc(limit=3)}
        else:                                       # input error raised by a pure engineering module
            out["ok"] = False
            out["error"] = {"message": str(e), "hint": getattr(e, "hint", None) or message_hint(str(e))
                            or DEFAULT_INPUT_HINT}
    except OSError as e:
        out["ok"] = False
        out["error"] = {"message": f"{type(e).__name__}: {e}",
                        "hint": message_hint(str(e)) or "File access failed: check that the folder exists and is "
                        "writable and that no other program has the file open, or pass another path.",
                        "trace": traceback.format_exc(limit=3)}
    except Exception as e:  # programming or input error: still answer, never crash the server
        out["ok"] = False
        out["error"] = {"message": f"{type(e).__name__}: {e}",
                        "hint": getattr(e, "hint", None) or message_hint(str(e))
                        or "Check the argument types and units in the tool description.",
                        "trace": traceback.format_exc(limit=3)}
    out["seconds"] = round(time.time() - t0, 3)
    out.update(extra)
    return out


def record_estimate(ctx: ToolContext, session: str, rec: dict) -> None:
    """Keep an estimate comparison for femm_report: in the open session's notes, else (session not
    started yet) in ctx.extras["estimates_pending"][session], merged when the report is built."""
    s = ctx.sessions.sessions.get(session)
    if s is not None:
        s.notes.setdefault("estimates", []).append(rec)
    else:
        ctx.extras.setdefault("estimates_pending", {}).setdefault(session, []).append(rec)


def session_estimates(ctx: ToolContext, s: Session) -> list[dict]:
    return list(s.notes.get("estimates", [])) + list(ctx.extras.get("estimates_pending", {}).get(s.name, []))
