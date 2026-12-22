"""Scripting tools: generic validated command passthrough, one-line eval, multi-line scripts
(in-process or batch), legacy Lua 4 scripts, the call journal and export to a pyFEMM script."""
from __future__ import annotations

import ast
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field

from .. import catalog, ipc
from ..sessions import PHYSICS_BY_CODE, PHYSICS_BY_EXT, Session
from ._common import ToolContext, ToolInputError, as_list, bounded_value, envelope, jsonable, run_tool, unique_stamp, write_new
from .document import output_path

_SOL_EXT = {".ans": "magnetics", ".res": "electrostatics", ".anh": "heatflow", ".anc": "currentflow"}
_PRE_PHYS = {"mi": "magnetics", "ei": "electrostatics", "hi": "heatflow", "ci": "currentflow"}
_INTERNAL = re.compile(r"^(1\+1|setcurrentdirectory\(.*\)|quit\(\)|globals\(\)\.(pop|get)\(.*\)"
                       r"|repr\(globals\(\)\.get\(.*\)\))$")


# What femm-lua.bat does (build 06Oct2026): set FEMM_DIR to its own folder, then run
#   lua4.exe -e "dofile([[<bin>\femm.lua]]); _femm_port=<port>; openfemm(<0|1>)" -f script.lua args...
# femm_run_lua does the same without cmd.exe when the installed .bat still has that shape, so no
# argument can reach a shell. These fragments identify the shape.
_BAT_SHAPE = ('set "LUA4=%~dp0lua4.exe"', 'set "FEMMLUA=%~dp0femm.lua"', "dofile([[%FEMMLUA%]])",
              "_femm_port=%~2; ", "openfemm(%MODE%)", '"%LUA4%" -e "!PREAMBLE!" -f!ARGS!')
# characters cmd.exe (with delayed expansion, as in femm-lua.bat) gives a meaning to
_CMD_SPECIAL = set('&|<>^%!"()\r\n')


def lua_command(bin_dir: Path, script: Path, args: list[str], port: int, headless: bool,
                windows: bool | None = None) -> tuple[list[str], dict[str, str] | None]:
    """The argv (never a shell string) and environment that run ``script`` with FEMM 5's Lua 4 runner.

    Windows: lua4.exe directly, with the preamble femm-lua.bat would build, when the .bat matches the
    known shape; otherwise ``cmd /c femm-lua.bat`` after refusing every character cmd.exe treats
    specially. POSIX: the ``femm-lua`` launcher with an argument list (no shell)."""
    windows = (os.name == "nt") if windows is None else windows
    bat, sh = bin_dir / "femm-lua.bat", bin_dir / "femm-lua"
    args = [str(a) for a in args]
    for a in args:
        if "\x00" in a:
            raise ToolInputError("a Lua argument contains a NUL character", "Pass plain text arguments.")
    if windows and bat.is_file():
        lua4, femm_lua = bin_dir / "lua4.exe", bin_dir / "femm.lua"
        try:
            text = bat.read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        if lua4.is_file() and femm_lua.is_file() and all(f in text for f in _BAT_SHAPE) \
                and "]]" not in str(femm_lua):
            preamble = f"dofile([[{femm_lua}]]); _femm_port={int(port)}; openfemm({1 if headless else 0})"
            env = dict(os.environ)
            env["FEMM_DIR"] = str(bin_dir.resolve())
            return [str(lua4), "-e", preamble, "-f", str(script)] + args, env
        bad = sorted({c for v in [str(script)] + args for c in v if c in _CMD_SPECIAL})
        if bad:
            raise ToolInputError(
                f"femm-lua.bat goes through cmd.exe, which would interpret {''.join(bad)!r} in the script path "
                "or arguments", "Rename the script or pass arguments without & | < > ^ % ! \" ( ) or line "
                "breaks (e.g. write them to a file the script reads).")
        opts = (["-h"] if headless else []) + ["-p", str(int(port)), str(script)] + args
        return ["cmd", "/d", "/c", str(bat)] + opts, None
    if sh.is_file():
        opts = (["-h"] if headless else []) + ["-p", str(int(port)), str(script)] + args
        return [str(sh)] + opts, None
    raise ToolInputError("femm-lua launcher not found in the FEMM bin folder",
                         "This FEMM 5 build has no Lua 4 runner; port the script to MicroPython (femm_run_script).")


_STATE_CALL = re.compile(
    r"newdocument\(\s*(?P<new>\d)"
    r"|(?:opendocument|open)\(\s*[\"'](?P<open>[^\"']+)[\"']"
    r"|\b(?P<load>[mehc]i)_loadsolution\("
    r"|\b[mehc]i_saveas\(\s*[\"'](?P<save>[^\"']+)[\"']"
    r"|\b(?P<probdef>[mehc]i_probdef)\("
    r"|\b(?P<postclose>[mehc]o_close)\(\s*\)"
    r"|\b(?P<close>[mehc]i_close)\(\s*\)")


def track_state(s: Session, line: str, failed: bool = False) -> bool:
    """Keep the session's physics / document / solved flags right after raw calls (femm_call / eval /
    scripts), reading the state-changing commands in the order they appear. ``failed``: the script stopped
    with an error somewhere, so a solution it was to load is not taken as loaded. Returns True when the
    text holds such a command."""
    seen = False
    for m in _STATE_CALL.finditer(line):
        seen = True
        if m["new"] is not None:
            s.physics, s.document, s.solved = PHYSICS_BY_CODE.get(int(m["new"]), s.physics), None, False
            s.notes.pop("axi", None)
        elif m["open"] is not None:
            ext = Path(m["open"]).suffix.lower()
            if ext in PHYSICS_BY_EXT:
                s.physics, s.document, s.solved = PHYSICS_BY_EXT[ext], m["open"], False
                s.notes.pop("axi", None)
            elif ext in _SOL_EXT:
                s.physics, s.solved = _SOL_EXT[ext], True
                s.notes.pop("axi", None)
        elif m["load"] is not None:
            s.physics, s.solved = _PRE_PHYS[m["load"]], True
        elif m["save"] is not None:
            s.document = m["save"]
        elif m["probdef"] is not None:
            s.notes.pop("axi", None)
        elif m["postclose"] is not None:
            s.solved = False
        else:                                       # xi_close: the document is gone, and its solution with it
            s.physics, s.document, s.solved = None, None, False
    if failed and seen:
        s.solved = False
    return seen


def _child_options() -> dict[str, Any]:
    """subprocess.run options shared by the script runners. stdin is closed: the MCP server's own stdin is
    the JSON-RPC stream, and a child that inherited it could swallow requests or wait on it for ever. UTF-8
    with replacement: the locale codec (cp936, cp1252 ...) fails on the engine's output."""
    kw: dict[str, Any] = {"stdin": subprocess.DEVNULL, "capture_output": True, "text": True, "encoding": "utf-8",
                          "errors": "replace"}
    if os.name == "nt":
        kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return kw


def _find_script(path: str, roots: list[Path], kind: str) -> Path:
    """An existing script: absolute, or relative to one of ``roots`` (work dirs), else to the server's cwd."""
    given = Path(path).expanduser()
    tried = [given] if given.is_absolute() else [r / given for r in roots] + [Path.cwd() / given]
    for p in tried:
        if p.is_file():
            return p.resolve()
    raise ToolInputError(f"script not found: {tried[0].as_posix()}",
                         f"Pass an existing {kind} path; relative paths resolve against the session work dir "
                         "(femm_session_list).")


def literal(v: Any) -> Any:
    """FEMM replies with the repr of lists/tuples/dicts as one string; turn those back into data."""
    if isinstance(v, str) and v[:1] in "[({'\"" and v[-1:] in "])}'\"":
        try:
            return ast.literal_eval(v)
        except Exception:
            return v
    return v


# FEMM sends at most 255 bytes of the text of a list or dict (docs/femm5-facts.md), without a mark; a string it
# sends whole. A little lower: the reply is stripped, and a cut can fall inside a character.
_CUT_BYTES = 250


def _maybe_cut(v: Any) -> bool:
    return isinstance(v, str) and len(v.encode("utf-8")) >= _CUT_BYTES


def global_value(link: ipc.FemmLink, name: str) -> Any:
    """The value of a global of the engine, complete: a reply long enough to have been cut is asked for again
    as ``repr(...)``, a string (reading a global twice has no side effect)."""
    v = link.eval(f"globals().get({name!r})")
    if _maybe_cut(v):
        whole = link.eval(f"repr(globals().get({name!r}))")
        if isinstance(whole, str) and len(whole) >= len(v):
            v = whole
    return literal(v)


def _scripts_dir(s: Session) -> Path:
    d = s.work_dir / "scripts"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _truncation_note(link: Any) -> str:
    dropped = int(getattr(link, "journal_dropped", 0) or 0)
    return (f"the journal is capped at {link.journal_limit} lines and {dropped} later command(s) were not recorded, "
            "so it stops before the end of the session and does not reproduce it (long experiment sweeps fill it; "
            "export before running them, or raise the session link's journal_limit)")


def journal_to_pyfemm(lines: list[str], headless: bool = True, femm_dir: str | None = None) -> str:
    """Turn raw wire lines into a standalone pyFEMM script. pyFEMM finds the engine only through
    FEMM_DIR (verified), so the detected bin folder is set as a default."""
    out = ["# Generated by FEMM Agent Suite (femm_export_pyfemm_script) from the session journal.",
           "# Re-run with the pyFEMM that ships with FEMM 5:  python this_file.py",
           "# (pyfemm lives in <FEMM install>/pyfemm; add it to PYTHONPATH or pip install it.)",
           "import os",
           f"os.environ.setdefault('FEMM_DIR', {femm_dir!r})  # pyFEMM needs this to find femm_headless"
           if femm_dir else "# set FEMM_DIR to the FEMM 5 bin folder if pyFEMM cannot find the engine",
           "import femm",
           "from femm import *  # lets exec()'d in-process scripts run unchanged", "",
           f"femm.openfemm({1 if headless else 0})"]
    call = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\((.*)\)$")
    for ln in lines:
        t = ln.strip()
        if _INTERNAL.match(t):
            continue
        if t.startswith("#!"):
            out.append("# refused by FEMM, skipped: " + t[2:].strip())
            continue
        m = call.match(t)
        if m and m.group(1) == "exec":
            out.append(t + "  # in-process script run by femm_run_script")
        elif m:
            out.append(f"femm.{m.group(1)}({m.group(2)})")
        else:
            out.append(f"# not a plain call (femm_eval expression), kept as a comment: {t}")
    out += ["", "femm.closefemm()", ""]
    return "\n".join(out)


def register(mcp, ctx: ToolContext) -> None:
    @mcp.tool()
    def femm_call(command: str, args: list[Any] | None = None, session: str = "main") -> dict:
        """Call any FEMM 5 scripting command by name with positional `args`, e.g.
        femm_call('mi_makeABC', [7, 50, 0, 0, 0]) or femm_call('mo_getgapb', ['AGE', 15]).
        The call is sent even when the command catalog finds fault with it (arity, types, unknown name,
        pyFEMM-only helpers such as mo_getb that the engine lacks): read `warnings`. Strings are quoted for
        you (a double quote or control character is refused; '\\' becomes '/'). Complex arguments: use
        femm_eval, [re, im] is NOT converted here. A reply above 2000 values is cut and written in full to
        `value_truncated.file`. Use femm_api_search to find commands."""
        def run(s: Session):
            a = as_list(args)
            warnings = catalog.validate_args(command, a)
            entry = catalog.get(command)
            ro = catalog.is_read_only(command)
            try:
                v = s.call(command, *a)
            except ipc.FemmError as e:
                if warnings:
                    raise ToolInputError(f"{e.message} (command: {e.command})",
                                         "Catalog warnings: " + " | ".join(warnings)) from e
                raise
            track_state(s, ipc.build_command(command, a))
            value, cut = bounded_value(s, jsonable(v), command)
            out: dict[str, Any] = {"command": ipc.build_command(command, a)[:300], "value": value}
            if cut:
                out["value_truncated"] = cut
            if warnings:
                out["warnings"] = warnings
            if entry is not None:
                out["returns"] = entry.get("returns")
                out["read_only"] = ro
            return out
        return run_tool(ctx, session, run)

    @mcp.tool()
    def femm_eval(expression: Annotated[str, Field(description="One line of MicroPython (no newline).")], session: str = "main") -> dict:
        """Evaluate ONE LINE of MicroPython inside FEMM and return its value (tab-separated reply
        parsed to numbers/lists). Statements return null; expressions return their value. A
        newline is rejected: for multi-line code use femm_run_script. Examples:
        'mo_getpointvalues(0,0)[1]', 'mi_getboundingbox()', '[mo_getgapb("AGE",a)[0] for a in range(0,90,10)]'.
        Variables persist between calls in the same session."""
        def run(s: Session):
            if "\n" in expression or "\r" in expression:
                raise ToolInputError("expression must be a single line", "Use femm_run_script(code=...) for multi-line code.")
            if not expression.strip():
                raise ToolInputError("expression is empty", "Pass one line of MicroPython, e.g. 'mi_getboundingbox()'.")
            v = s.link.eval(expression)
            track_state(s, expression)
            data = literal(v)
            value, cut = bounded_value(s, jsonable(data), "eval")
            out = {"value": value, **({"value_truncated": cut} if cut else {})}
            if isinstance(data, str) and data[:1] in ("[", "(", "{") and _maybe_cut(data) and len(data) <= 255:
                out["warning"] = ("incomplete: FEMM sends only the first 255 characters of a list or dict. Evaluate "
                                  "repr(<expression>) instead, or use femm_run_script, to get all of it")
            return out
        return run_tool(ctx, session, run)

    @mcp.tool()
    def femm_run_script(code: str | None = None, path: str | None = None, mode: str = "inprocess",
                        result_var: str = "result", args: list[str] | None = None, timeout: Annotated[float, Field(description="Seconds before the script is abandoned.")] = 600.0,
                        session: str = "main") -> dict:
        """Run a multi-line MicroPython script with FEMM's commands as globals (mi_addnode(...) etc.,
        no `femm.` prefix). Give `code` or `path` (.py).
        mode=inprocess (default): written to <work_dir>/scripts and executed inside this session's
          engine with exec(open(p).read()): it sees and changes the session's
          model; set a global `result` (or `result_var`) to return a value; print() output is NOT
          captured (the engine's stdout is discarded).
        mode=batch: runs `femm_headless --port <free> -run script.py args...` as a separate engine
          (fresh state, exits at the end); returns stdout, stderr and exit code (1 on a script
          error, with the message in stderr). Use for long independent jobs or sys.argv-driven scripts."""
        def run_inprocess(s: Session):
            limit = ipc.check_timeout(timeout)
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", result_var):
                raise ToolInputError("result_var must be an identifier", "Use e.g. result_var='result'.")
            if path:
                p = _find_script(path, [s.work_dir], ".py")
                text = p.read_text(encoding="utf-8", errors="replace")
            elif code:
                text = code
                p = write_new(_scripts_dir(s) / f"script_{unique_stamp()}.py", code)
            else:
                raise ToolInputError("give code or path", "Pass code='...' or path='script.py'.")
            t0 = time.time()
            # clear a stale result first so we don't report the previous script's value
            s.link.eval(f"globals().pop({result_var!r}, None)")
            try:
                s.link.eval(f"exec(open({ipc.encode_arg(p.resolve().as_posix())}).read())", timeout=limit)
            except Exception:
                track_state(s, text, failed=True)       # what ran before the error did change the session
                raise
            track_state(s, text)
            value, cut = bounded_value(s, jsonable(global_value(s.link, result_var)), result_var)
            return {"script": p.resolve().as_posix(), "mode": "inprocess", "seconds": round(time.time() - t0, 3),
                    result_var: value, **({"value_truncated": cut} if cut else {})}

        if mode == "inprocess":
            return run_tool(ctx, session, run_inprocess)

        def run_batch():
            inst = ctx.sessions.install
            if inst is None:
                raise ipc.FemmLinkError("FEMM 5 not found. Install it or set FEMM_DIR.")
            limit = ipc.check_timeout(timeout)
            wd = ctx.sessions.default_work_dir / "batch"
            wd.mkdir(parents=True, exist_ok=True)
            if path:
                live = ctx.sessions.sessions.get(session)
                p = _find_script(path, [live.work_dir if live else ctx.sessions.default_work_dir / session], ".py")
            elif code:
                p = write_new(wd / f"batch_{unique_stamp()}.py", code)      # the folder all sessions share
            else:
                raise ToolInputError("give code or path", "Pass code='...' or path='script.py'.")
            exe = inst.bin_dir / ("femm_headless.exe" if os.name == "nt" else "femm_headless")
            if not exe.is_file():
                exe = inst.headless
            port = ipc.pick_free_port()      # OS-picked: scanning up from a fixed port gave parallel jobs the same one
            cmd = [str(exe), "--port", str(port), "-run", str(p)] + [str(a) for a in as_list(args)]
            t0 = time.time()
            try:
                r = subprocess.run(cmd, timeout=limit, cwd=str(p.parent), **_child_options())
            except subprocess.TimeoutExpired as e:
                raise ToolInputError(f"batch script exceeded {timeout} s",
                                     f"Retry femm_run_script(mode='batch', timeout={2 * timeout:g}) (2x the current value), "
                                     "or split the job into shorter scripts.") from e
            err_lines = [ln for ln in (r.stderr or "").splitlines()
                         if not ln.startswith(("FEMM headless engine", "IPC: listening", "Executing:", "Script complete"))]
            return {"script": p.as_posix(), "mode": "batch", "exit_code": r.returncode, "ok_script": r.returncode == 0,
                    "stdout": (r.stdout or "")[-20000:], "stderr": "\n".join(err_lines)[-5000:],
                    "seconds": round(time.time() - t0, 3), "cwd": p.parent.as_posix()}

        if mode == "batch":
            return envelope(run_batch)
        def bad_mode():
            raise ToolInputError(f"unknown mode {mode!r}", "Use mode='inprocess' or mode='batch'.")
        return envelope(bad_mode)

    @mcp.tool()
    def femm_run_lua(path: Annotated[str, Field(description="The .lua script to run.")], args: list[str] | None = None, headless: Annotated[bool, Field(description="Run femm-lua without a window (-h).")] = True, timeout: Annotated[float, Field(description="Seconds before the run is abandoned.")] = 600.0) -> dict:
        """Run a legacy FEMM 4.2 Lua script unchanged with FEMM 5's bundled Lua 4 interpreter
        (what bin/femm-lua.bat runs, `femm-lua -h -p <free port> script.lua args`, started without a
        shell so `args` reach the script as plain strings). It spawns its own engine (not a session)
        and exits when done. Returns stdout/stderr/exit code. To port a Lua script permanently,
        rewrite it with femm_run_script (MicroPython) instead."""
        def run():
            inst = ctx.sessions.install
            if inst is None:
                raise ipc.FemmLinkError("FEMM 5 not found. Install it or set FEMM_DIR.")
            limit = ipc.check_timeout(timeout)
            p = _find_script(path, [ctx.sessions.default_work_dir / "main", ctx.sessions.default_work_dir], ".lua")
            port = ipc.pick_free_port()
            cmd, env = lua_command(inst.bin_dir, p, as_list(args), port, headless)
            t0 = time.time()
            try:
                r = subprocess.run(cmd, timeout=limit, cwd=str(p.parent), env=env, **_child_options())
            except subprocess.TimeoutExpired as e:
                raise ToolInputError(f"Lua script exceeded {timeout} s",
                                     f"Retry femm_run_lua(path, timeout={2 * timeout:g}) (2x the current value); the "
                                     "script may loop or wait for input (it gets none) - run it by hand once to see.") from e
            return {"script": p.as_posix(), "exit_code": r.returncode, "stdout": (r.stdout or "")[-20000:],
                    "stderr": (r.stderr or "")[-5000:], "seconds": round(time.time() - t0, 3)}
        return envelope(run)

    @mcp.tool()
    def femm_journal(limit: int = 200, save: bool = False, session: str = "main") -> dict:
        """The raw command lines this session sent to FEMM (most recent `limit`, 0 = all), i.e. exactly what
        the engine executed; commands FEMM refused are prefixed '#! ' with the error. save=True also writes the full journal as a replayable in-process
        script (<work_dir>/scripts/journal.py: run it with femm_run_script(path=...)).
        Internal pings are filtered out. Use femm_export_pyfemm_script for a standalone file."""
        def run(s: Session):
            if limit < 0:
                raise ToolInputError(f"limit must be >= 0, got {limit}", "Pass limit=200, or 0 for every line.")
            lines = [ln for ln in s.link.journal if not _INTERNAL.match(ln.strip())]
            out: dict[str, Any] = {"total": len(lines), "lines": lines[-limit:] if limit else lines}
            if len(s.link.journal) >= s.link.journal_limit:
                out["truncated"] = _truncation_note(s.link)
            if save:
                p = _scripts_dir(s) / "journal.py"
                p.write_text("# FEMM Agent Suite session journal (in-process MicroPython)\n" + "\n".join(lines) + "\n",
                             encoding="utf-8")
                out["file"] = p.as_posix()
            return out
        return run_tool(ctx, session, run)

    @mcp.tool()
    def femm_export_pyfemm_script(path: str | None = None, headless: Annotated[bool, Field(description="Write femm.openfemm(1) (no window) instead of openfemm(0).")] = True, session: str = "main") -> dict:
        """Write the session journal as a standalone pyFEMM script (import femm; femm.openfemm(1);
        femm.mi_...(); femm.closefemm()) so the user can re-run the whole model without the agent.
        Default path: <work_dir>/scripts/<session>_pyfemm.py. femm_eval expressions that are not
        plain calls are kept as comments."""
        def run(s: Session):
            p = output_path(s, path) if path else _scripts_dir(s) / f"{s.name}_pyfemm.py"
            if p.suffix.lower() != ".py":
                if p.suffix:
                    raise ToolInputError(f"{p.name} is not a .py file name", "The export is a Python script: pass a .py path.")
                p = p.with_name(p.name + ".py")
            lines = [ln for ln in s.link.journal if not _INTERNAL.match(ln.strip())]
            inst = ctx.sessions.install
            text = journal_to_pyfemm(lines, headless, str(inst.bin_dir) if inst else None)
            truncated = len(s.link.journal) >= s.link.journal_limit
            if truncated:   # never hand out a cut-off journal as if it reproduced the session
                note = _truncation_note(s.link)
                text = f"# WARNING: INCOMPLETE. {note}\n" + text + f"\n# WARNING: INCOMPLETE. {note}\n"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
            res = {"file": p.resolve().as_posix(), "calls": len(lines), "preview": text.splitlines()[:15]}
            if truncated:
                res["truncated"] = _truncation_note(s.link)
            return res
        return run_tool(ctx, session, run)
