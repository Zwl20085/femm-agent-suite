"""Compact profile: every tool a hint, a `next` field or a prompt names is either registered in the compact
profile or the text says how to reach it (femm_call or --profile full). Offline."""
import asyncio
import inspect
import re

import pytest

from femm_agent import server
from femm_agent.sessions import SessionManager
from femm_agent.tools import _common, docs, mesh_solve
from femm_agent.tools import experiments as tool_experiments

NAME = re.compile(r"\bfemm_[a-z0-9_]+")
RECOVERY = {"femm_session_list", "femm_session_close", "femm_set_block_prop"}


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


@pytest.fixture(scope="module")
def profiles(tmp_path_factory):
    full_mcp, full = server.build_server(SessionManager(install=None, default_work_dir=tmp_path_factory.mktemp("f")))
    comp_mcp, comp = server.build_server(SessionManager(install=None, default_work_dir=tmp_path_factory.mktemp("c")),
                                         profile="compact")
    return {"full": (full_mcp, full), "compact": (comp_mcp, comp)}


def _hint_texts():
    """Every hint, next-field and prompt text the server can send, by origin."""
    out = {f"MESSAGE_HINTS[{frag}]": h for frag, h in _common.MESSAGE_HINTS}
    out["hint_for"] = inspect.getsource(_common.hint_for)
    out.update({k: v for k, v in vars(_common).items() if k.endswith("_HINT") and isinstance(v, str)})
    out["next_check"] = inspect.getsource(mesh_solve.next_check)
    out["experiments next"] = inspect.getsource(tool_experiments)
    return out


def test_recovery_tools_are_in_the_compact_profile():
    assert RECOVERY <= server.COMPACT_TOOLS


def test_compact_guidance_marks_unregistered_tools():
    allowed = {"femm_call", "femm_solve"}
    out = {"ok": False, "error": {"message": "x", "hint": "Call femm_set_group first, then femm_solve."},
           "next": "femm_line_integral(...)"}
    got = _common.compact_guidance(out, allowed)
    assert "femm_set_group" in got["error"]["hint"] and _common.COMPACT_TOOL_NOTE_START in got["error"]["hint"]
    assert "femm_solve" not in got["error"]["hint"].split(_common.COMPACT_TOOL_NOTE_START)[1]
    assert _common.COMPACT_TOOL_NOTE_START in got["next"]
    clean = {"ok": False, "error": {"message": "x", "hint": "Call femm_solve."}}
    assert _common.compact_guidance(clean, allowed)["error"]["hint"] == "Call femm_solve."


def test_every_named_tool_is_compact_or_covered(profiles):
    _m, comp = profiles["compact"]
    _m, full = profiles["full"]
    registered_full = set(full.extras["tools"])
    allowed = set(comp.extras["tools"])
    for origin, text in _hint_texts().items():
        names = {n for n in NAME.findall(text) if n in registered_full}
        missing = names - allowed
        if not missing:
            continue
        # the envelope appends the guidance to any hint / next naming these tools
        marked = _common.compact_guidance({"ok": False, "error": {"message": "", "hint": " ".join(sorted(names))}},
                                          allowed)["error"]["hint"]
        for n in missing:
            assert n in marked.split(_common.COMPACT_TOOL_NOTE_START, 1)[1], (origin, n)


def test_compact_tools_are_wrapped_with_the_same_contract(profiles):
    """The compact registrar wraps every tool (to append the guidance) without changing its name,
    docstring, signature or advertised schema."""
    comp_mcp, comp = profiles["compact"]
    full_mcp, full = profiles["full"]
    for name, fn in comp.extras["tools"].items():
        plain = full.extras["tools"][name]
        assert fn.__name__ == plain.__name__ and fn.__doc__ == plain.__doc__
        assert inspect.signature(fn) == inspect.signature(plain)
    schemas_f = {t.name: (getattr(t, "input_schema", None) or t.inputSchema) for t in _run(full_mcp.list_tools())}
    for t in _run(comp_mcp.list_tools()):
        assert (getattr(t, "input_schema", None) or t.inputSchema) == schemas_f[t.name], t.name


def test_compact_tool_reply_carries_the_guidance(profiles):
    """End to end through a registered compact tool: femm_check_rule with an unknown rule is an input error;
    the wrapper appends the guidance when its hint names a tool the profile lacks."""
    _m, comp = profiles["compact"]
    out = comp.extras["tools"]["femm_check_rule"](rule="no_such_rule", args={})
    assert out["ok"] is False
    hint = out["error"]["hint"] or ""
    missing = {n for n in NAME.findall(hint) if n not in comp.extras["tools"]}
    if missing:
        assert _common.COMPACT_TOOL_NOTE_START in hint


def test_prompts_are_profile_aware(profiles):
    comp_mcp, comp = profiles["compact"]
    full_mcp, _ = profiles["full"]
    allowed = set(comp.extras["tools"])
    for name, args in (("build_and_verify_device", {"device_description": "a solenoid"}),
                       ("audit_fem_model", {"path": "m.fem"}),
                       ("port_femm42_script", {"script_path": "a.lua"})):
        text_c = _run(comp_mcp.get_prompt(name, args)).messages[0].content.text
        text_f = _run(full_mcp.get_prompt(name, args)).messages[0].content.text
        assert _common.COMPACT_TOOL_NOTE_START not in text_f
        named = set(NAME.findall(text_f)) & set(profiles["full"][1].extras["tools"])
        missing = named - allowed
        if missing:
            tail = text_c.split(_common.COMPACT_TOOL_NOTE_START, 1)[1]
            assert all(n in tail for n in missing), (name, missing)


def test_registry_functions_in_full_profile_are_unwrapped(profiles):
    _m, full = profiles["full"]
    assert all(not hasattr(fn, "__wrapped__") for fn in full.extras["tools"].values())
