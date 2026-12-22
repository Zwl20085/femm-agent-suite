"""The `femm` MCP server: builds the server, the tool context, and registers every tool group."""
from __future__ import annotations

import difflib
import functools
import importlib
import inspect
import json
import logging
import sys
import traceback
from typing import Any, Callable

try:  # mcp >= 2: FastMCP was renamed MCPServer
    from mcp.server.mcpserver import MCPServer as _Server
    MCP_1X = False
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server  # type: ignore[no-redef]
    MCP_1X = True

from .catalog import data_dir
from .sessions import SessionManager
from .tools._common import ToolContext

CORE_GROUPS = ["session", "document", "geometry", "properties", "materials", "mesh_solve", "postproc",
               "scripting", "docs"]
ENGINEERING_GROUPS = ["experiments", "health", "report"]

INSTRUCTIONS = (
    "Drive FEMM 5 (2D finite elements: magnetics, electrostatics, heat flow, current flow). "
    "If your client did not load the femm skills, call femm_guide first. "
    "Loop: 1 femm_status; 2 femm_new_document / femm_open; 3 geometry (femm_problem_define, femm_draw_*); "
    "4 femm_material_load, femm_add_block_label, femm_add_boundary, femm_add_circuit; 5 femm_solve; "
    "6 femm_health_check; 7 femm_point_values / femm_block_integral / femm_circuit_results / femm_experiment_* "
    "-> femm_report. Rules: ok:false is a stop sign - read error.hint and act on it before anything else; "
    "no number is reported before femm_health_check (or an experiment's health_summary) has run on it, and "
    "every FAIL / CHECK and every femm_report doubt is passed on. Lengths are in the problem units, angles "
    "in degrees. femm_call reaches any FEMM command; femm_api_search finds them; femm_doctor diagnoses the "
    "install."
)

# `--profile compact`: a core subset for clients where the full tool list is too heavy. Everything
# else stays reachable through femm_call (validated against the 677-command catalog). The default
# profile is "full" (every tool); README counts and the tests refer to it.
PROFILES = ("full", "compact")
COMPACT_TOOLS = frozenset({
    "femm_status", "femm_doctor", "femm_session_open", "femm_session_list", "femm_session_close",
    "femm_selftest", "femm_star_repo",
    "femm_new_document", "femm_open", "femm_save", "femm_problem_define", "femm_file_summary",
    "femm_draw_polygon", "femm_add_arcs", "femm_geometry_summary", "femm_set_group",
    "femm_add_block_label", "femm_set_block_prop", "femm_add_boundary", "femm_add_circuit",
    "femm_create_mesh",
    "femm_material_search", "femm_material_load",
    "femm_solve", "femm_load_solution",
    "femm_point_values", "femm_block_integral", "femm_circuit_results",
    "femm_call", "femm_run_script",
    "femm_api_search", "femm_api_get", "femm_facts", "femm_guide",
    "femm_experiment_force_vs_position", "femm_experiment_torque_vs_angle", "femm_experiment_cogging",
    "femm_experiment_back_emf", "femm_experiment_inductance", "femm_experiment_ac_sweep",
    "femm_experiment_parametric", "femm_experiment_bh_check", "femm_experiment_torque_vs_slip",
    "femm_experiment_dq_map", "femm_experiment_efficiency_map",
    "femm_build_benchmark", "femm_template_list", "femm_template_describe", "femm_template_build",
    "femm_estimate", "femm_check_rule",
    "femm_health_check", "femm_report", "femm_plot_field",
})
COMPACT_NOTE = (" Compact profile: only a core subset of the femm tools is registered; any other FEMM command "
                "is one femm_call away (find it with femm_api_search), and the skills name tools of the full "
                "profile (start the server without --profile compact to get them). A hint or next step that "
                "names a tool outside this profile says so.")
# Why these beyond the build / solve / check loop: femm_session_list / femm_session_close are what the busy,
# timeout and engine-gone hints tell the agent to call (femm_call cannot close a session);
# femm_set_block_prop and femm_set_group are named by the circuit and moving-part hints; femm_create_mesh by
# the mesh hints; femm_file_summary is the offline first step of the audit prompt. Every other tool a hint,
# a next field or a prompt names gets compact_note's guidance (tests/test_compact_profile.py).

# MCP tool annotations (hints for the client's permission UI). Read-only: neither the model, the solution
# nor a user file changes. Destructive (the protocol's default, so it is not repeated in tools/list): runs
# arbitrary code or commands, discards work, or can replace an existing file with another model. Everything
# else adds to or edits the open model, or writes result files to the work dir: destructiveHint false.
READ_ONLY_TOOLS = frozenset({
    "femm_status", "femm_doctor", "femm_session_list", "femm_problem_info",
    "femm_api_search", "femm_api_get", "femm_manual_section", "femm_examples_list", "femm_facts", "femm_guide",
    "femm_material_search", "femm_material_get", "femm_units_convert", "femm_check_rule", "femm_compare_results",
    "femm_template_list", "femm_template_describe",
    "femm_point_values", "femm_block_integral", "femm_line_integral", "femm_circuit_results", "femm_field_stats",
})
DESTRUCTIVE_TOOLS = frozenset({
    "femm_call", "femm_eval", "femm_run_script", "femm_run_lua",
    "femm_delete_selected", "femm_close_document", "femm_session_close", "femm_save",
    "femm_build_benchmark", "femm_template_build",
})

log = logging.getLogger("femm_agent")


def _annotations(name: str) -> Any:
    """ToolAnnotations of one tool (None: the protocol defaults, i.e. may be destructive)."""
    if name in DESTRUCTIVE_TOOLS:
        return None
    from mcp.types import ToolAnnotations

    hint = {"readOnlyHint": True} if name in READ_ONLY_TOOLS else {"destructiveHint": False}
    return ToolAnnotations.model_validate(hint)


def _strip_titles(schema: Any) -> Any:
    """A JSON schema without pydantic's generated ``title`` keys (``"title": "Check Version"`` per
    property, ``"femm_statusArguments"`` at the top): they repeat the parameter name and carry nothing for
    the caller. ``"default": null`` (a parameter outside ``required`` is optional) and
    ``"additionalProperties": true`` (the JSON Schema default) go too. Property NAMES are
    never touched (femm_report has a parameter called ``title``)."""
    if isinstance(schema, list):
        return [_strip_titles(x) for x in schema]
    if not isinstance(schema, dict):
        return schema

    out = {}
    for k, v in schema.items():
        if k == "title" and isinstance(v, str):
            continue
        if (k == "default" and v is None) or (k == "additionalProperties" and v is True):
            continue
        if k in ("properties", "$defs", "definitions") and isinstance(v, dict):
            out[k] = {name: _strip_titles(s) for name, s in v.items()}
        else:
            out[k] = _strip_titles(v)
    return out


class _LeanToolList:
    """The MCP server with a leaner ``tools/list``: descriptions dedented (``inspect.cleandoc``) and the
    generated schema titles dropped (``anyOf`` with null is kept as every FastMCP / MCPServer emits it). Only the advertised list changes: argument validation still uses
    the full schema each tool was registered with. ``list_tools`` is a public method on both mcp 2.x
    MCPServer and 1.x FastMCP, and both serve ``tools/list`` through it. Mixed in front of the server class
    in :func:`_make_server`."""

    async def list_tools(self) -> list[Any]:
        tools = await super().list_tools()  # type: ignore[misc]
        out = []
        for t in tools:
            field = "input_schema" if "input_schema" in type(t).model_fields else "inputSchema"
            upd = {field: _strip_titles(getattr(t, field))}
            if t.description:
                upd["description"] = inspect.cleandoc(t.description)
            out.append(t.model_copy(update=upd))
        return out

    async def call_tool(self, name: str, arguments: dict[str, Any], *args: Any, **kwargs: Any) -> Any:
        """``tools/call`` with the suite's contract at the protocol boundary: arguments that do not fit the
        schema, unknown argument names and unknown tools answer with the same ``ok: false`` envelope as every
        other error (the SDK would send raw validation text, and silently drop a misspelt optional argument),
        and experiment steps become MCP progress notifications when the client asked for them."""
        params: dict[str, tuple[str, ...]] = getattr(self, "femm_params", {})
        context = args[0] if args else kwargs.get("context")
        refused = _refused_arguments(name, arguments or {}, params, getattr(self, "femm_known", None))
        if refused is not None:
            return _error_result(refused)
        try:
            with _progress_to(context):
                return await super().call_tool(name, arguments, *args, **kwargs)  # type: ignore[misc]
        except Exception as e:
            details = getattr(e.__cause__, "errors", None)
            if type(e).__name__ != "ToolError" or not callable(details) or name not in params:
                raise
            return _error_result(_schema_error(name, arguments or {}, details(), params[name]))


def _refused_arguments(name: str, arguments: dict[str, Any], params: dict[str, tuple[str, ...]],
                       known: set[str] | None) -> dict[str, Any] | None:
    """The error envelope for an unknown tool or misspelt argument names, else None. ``session`` on a tool
    that needs none, names starting with ``_`` and anything sent to a tool without parameters (some
    clients add a dummy argument there) are let through and ignored, as the SDK does."""
    if not params:
        return None
    if name not in params:
        near = difflib.get_close_matches(name, list(params), n=3, cutoff=0.6)
        hint = (f"Closest: {', '.join(near)}. " if near else "") + "tools/list has every name."
        if known and name in known:
            hint = (f"{name} is not in the compact profile: reach the FEMM command with femm_call (femm_api_search "
                    "finds it), or restart the server with --profile full.")
        return {"ok": False, "error": {"message": f"unknown tool {name!r}", "hint": hint}}
    names = params[name]
    extra = [a for a in arguments if a not in names and a != "session" and not a.startswith("_")]
    if not extra or not names:
        return None
    parts = []
    for a in extra:
        near = difflib.get_close_matches(a, names, n=1, cutoff=0.6)
        parts.append(f"{a!r}" + (f" (did you mean {near[0]!r}?)" if near else ""))
    return {"ok": False, **({"session": arguments.get("session", "main")} if "session" in names else {}),
            "error": {"message": f"{name} has no argument {', '.join(parts)}; nothing was run",
                      "hint": f"Arguments of {name}: {', '.join(names)}."}}


def _schema_error(name: str, arguments: dict[str, Any], errors: list[dict[str, Any]],
                  names: tuple[str, ...]) -> dict[str, Any]:
    """The error envelope for arguments that fail the tool's schema: one line per problem."""
    lines: list[str] = []
    for err in errors:
        where = ".".join(str(p) for p in err.get("loc", ()))
        got = "" if err.get("type") == "missing" else f" (got {repr(err.get('input'))[:80]})"
        lines.append(f"{where}: {err.get('msg')}{got}")
    shown = "; ".join(lines[:5]) + (f"; and {len(lines) - 5} more" if len(lines) > 5 else "")
    return {"ok": False, **({"session": str(arguments.get("session", "main"))} if "session" in names else {}),
            "error": {"message": f"invalid arguments for {name}: {shown}",
                      "hint": f"Correct those arguments and call {name} again (arguments: {', '.join(names)}); "
                              "nothing was run."}}


def _error_result(env: dict[str, Any]) -> Any:
    """``env`` as an ``isError`` tool result. mcp 1.x FastMCP before 1.19 cannot return a CallToolResult (its
    low-level server would list the model's fields as content blocks); there the envelope travels as the text of
    an exception, which every 1.x low-level server sends as exactly this result."""
    if MCP_1X:
        from mcp.server.fastmcp.exceptions import ToolError

        raise ToolError(json.dumps(env, indent=2))
    from mcp.types import CallToolResult

    return CallToolResult.model_validate({"content": [{"type": "text", "text": json.dumps(env, indent=2)}],
                                          "isError": True})


def _progress_to(context: Any) -> Any:
    """Context manager: while a tool runs, each experiment step (experiments_core.progress) is sent as an MCP
    progress notification. The SDK sends nothing when the request carries no progress token, and a failed
    notification never disturbs the experiment. Without a request context: a no-op."""
    import contextlib

    if context is None or not hasattr(context, "report_progress"):
        return contextlib.nullcontext()
    from . import experiments_core

    def on_event(event: dict) -> None:
        if "step" not in event:
            return
        try:
            import anyio.from_thread

            total = event.get("total")
            anyio.from_thread.run(context.report_progress, float(event["step"]), float(total) if total else None,
                                  f"{event.get('experiment')}: step {event['step']}" + (f" of {total}" if total else ""))
        except Exception as e:
            log.debug("progress notification not sent: %s", e)

    return experiments_core.progress(on_event)


class _Registrar:
    """Wraps the MCP server so each `@mcp.tool()` is also recorded (name -> function, group)."""

    def __init__(self, server: Any, registry: dict[str, Callable[..., Any]], group: str, groups: dict[str, list[str]],
                 allow: frozenset[str] | None = None, known: set[str] | None = None):
        self._server = server
        self._known = known             # every tool name of the full profile (for the compact guidance)
        self._registry = registry
        self._group = group
        self._groups = groups
        self._allow = allow             # None: every tool; else only these names are registered

    def tool(self, *args: Any, **kwargs: Any) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        def wrap(fn: Callable[..., Any]) -> Callable[..., Any]:
            name = kwargs.get("name") or (args[0] if args and isinstance(args[0], str) else fn.__name__)
            if self._allow is not None and name not in self._allow:
                return fn               # not in this profile: neither registered nor recorded
            if self._allow is not None:
                fn = _with_compact_guidance(fn, self._allow, self._known)
            self._registry[name] = fn
            self._groups.setdefault(self._group, []).append(name)
            self._server.femm_params[name] = tuple(inspect.signature(fn).parameters)
            kw = {"annotations": _annotations(name), **kwargs}
            self._server.tool(*args, **kw)(_protocol_safe(fn))
            return fn
        return wrap

    def __getattr__(self, item: str) -> Any:
        return getattr(self._server, item)


def _protocol_safe(fn: Callable[..., Any]) -> Callable[..., Any]:
    """What the MCP server calls: the tool with its reply made strict JSON (``json_safe``; the places that held
    NaN or infinity are listed in ``non_finite``) and any exception that got past the envelope turned into one
    (the SDK would answer a bare "Error executing tool", without message or hint)."""
    from .tools._common import envelope, json_safe

    @functools.wraps(fn)
    def tool(*args: Any, **kwargs: Any) -> Any:
        try:
            out = fn(*args, **kwargs)
        except Exception as e:
            log.exception("%s raised outside its envelope", fn.__name__)
            err = e

            def again() -> Any:
                raise err
            out = envelope(again)
        bad: list[str] = []
        safe = json_safe(out, bad)
        if bad and isinstance(safe, dict):
            safe["non_finite"] = bad[:10]
        return safe
    # evaluated here, in the globals of the tool's own module: mcp 1.x up to 1.20 evaluates the annotations in the
    # wrapper's globals (names such as Field are missing there), and up to 1.13 it cannot read string annotations
    tool.__signature__ = inspect.signature(fn, eval_str=True)  # type: ignore[attr-defined]
    return tool


def _with_compact_guidance(fn: Callable[..., Any], allow: frozenset[str], known: set[str] | None) -> Callable[..., Any]:
    """The tool with ``_common.compact_guidance`` applied to its reply. functools.wraps keeps name, doc and
    ``__wrapped__``, so ``inspect.signature(..., eval_str=True)`` (the MCP schema) resolves the original's
    annotations in the original's module: the advertised schema is unchanged."""
    from .tools._common import compact_guidance

    @functools.wraps(fn)
    def tool(*args: Any, **kwargs: Any) -> Any:
        return compact_guidance(fn(*args, **kwargs), allow, known)
    return tool


def _server_class() -> type:
    return type("FemmServer", (_LeanToolList, _Server), {})


def _make_server(instructions: str = INSTRUCTIONS) -> Any:
    """The MCP server with serverInfo.version = femm_agent.__version__ in the initialize handshake.
    mcp >= 2 (MCPServer) takes ``version=``; mcp 1.x FastMCP has no such parameter, so there the version is set on its low-level server (``_mcp_server``,
    whose ``version`` the handshake reports) when that attribute exists, else left empty."""
    from . import __version__

    try:
        return _server_class()("femm", instructions=instructions, version=__version__)
    except TypeError:          # mcp 1.x FastMCP: no version parameter
        server = _server_class()("femm", instructions=instructions)
        low = getattr(server, "_mcp_server", None)
        if low is not None and hasattr(low, "version"):
            low.version = __version__
        return server


def build_server(sessions: SessionManager | None = None, include_engineering: bool = True,
                 profile: str = "full") -> tuple[Any, ToolContext]:
    """Create the server and context and register every available tool group.
    Engineering groups are optional: a missing or broken module is logged and skipped.
    ``profile``: "full" (every tool, the default) or "compact" (:data:`COMPACT_TOOLS`)."""
    if profile not in PROFILES:
        raise ValueError(f"unknown profile {profile!r}; use one of {PROFILES}")
    allow = COMPACT_TOOLS if profile == "compact" else None
    mcp = _make_server(INSTRUCTIONS + (COMPACT_NOTE if allow is not None else ""))
    mcp.femm_params = {}
    ctx =ToolContext(sessions=sessions or SessionManager(), repo_data=data_dir())
    registry: dict[str, Callable[..., Any]] = {}
    groups: dict[str, list[str]] = {}
    skipped: dict[str, str] = {}
    ctx.extras["tools"] = registry
    ctx.extras["groups"] = groups
    ctx.extras["skipped_groups"] = skipped
    ctx.extras["profile"] = profile
    ctx.extras["compact_allow"] = allow
    known = _full_tool_names() if allow is not None else None
    ctx.extras["known_tools"] = known
    mcp.femm_known = known
    for g in CORE_GROUPS + (ENGINEERING_GROUPS if include_engineering else []):
        try:
            mod = importlib.import_module(f".tools.{g}", __package__)
        except ModuleNotFoundError as e:
            if g in CORE_GROUPS:
                raise
            skipped[g] = f"not installed: {e}"
            continue
        except Exception as e:
            if g in CORE_GROUPS:
                raise
            skipped[g] = f"import failed: {type(e).__name__}: {e}"
            log.warning("tool group %s failed to import:\n%s", g, traceback.format_exc())
            continue
        reg = getattr(mod, "register", None)
        if reg is None:
            skipped[g] = "no register(mcp, ctx)"
            continue
        try:
            reg(_Registrar(mcp, registry, g, groups, allow, known), ctx)
        except Exception as e:
            if g in CORE_GROUPS:
                raise
            skipped[g] = f"register failed: {type(e).__name__}: {e}"
            log.warning("tool group %s failed to register:\n%s", g, traceback.format_exc())
    return mcp, ctx


_FULL_NAMES: set[str] | None = None


def _full_tool_names() -> set[str]:
    """Every tool name of the full profile (registered once on a throwaway server, cached)."""
    global _FULL_NAMES
    if _FULL_NAMES is None:
        import tempfile

        _m, full = build_server(SessionManager(install=None, default_work_dir=tempfile.gettempdir()))
        _FULL_NAMES = set(full.extras["tools"])
    return _FULL_NAMES


def parse_profile(argv: list[str]) -> str:
    """``--profile full|compact`` (or ``--profile=compact``) from the command line; default "full"."""
    for i, a in enumerate(argv):
        if a == "--profile":
            return argv[i + 1] if i + 1 < len(argv) else ""      # "": main() names the valid ones
        if a.startswith("--profile="):
            return a.split("=", 1)[1]
    return "full"


def main(argv: list[str] | None = None) -> None:
    """``femm-mcp [--profile full|compact]``: the MCP stdio server."""
    argv = sys.argv[1:] if argv is None else argv
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
    profile = parse_profile(argv)
    if profile not in PROFILES:
        sys.exit(f"femm-mcp: unknown --profile {profile!r}; use one of {list(PROFILES)}")
    mcp, ctx = build_server(profile=profile)
    try:
        mcp.run()
    finally:
        ctx.sessions.close_all()


if __name__ == "__main__":
    main()
