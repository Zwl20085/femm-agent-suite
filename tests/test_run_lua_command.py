"""femm_run_lua builds its command without a shell: lua4.exe directly when femm-lua.bat has the known
shape, else cmd.exe only after refusing its metacharacters; POSIX uses an argument list. Offline."""
from pathlib import Path

import pytest

from femm_agent.tools._common import ToolInputError
from femm_agent.tools.scripting import _BAT_SHAPE, lua_command

HOSTILE = "& echo pwned > x.txt"


def _bin(tmp_path: Path, bat_text: str | None = None, posix: bool = False) -> Path:
    b = tmp_path / "bin"
    b.mkdir()
    if posix:
        (b / "femm-lua").write_text("#!/bin/sh\n")
        return b
    (b / "femm-lua.bat").write_text(bat_text if bat_text is not None else "\n".join(_BAT_SHAPE))
    (b / "lua4.exe").write_bytes(b"")
    (b / "femm.lua").write_text("")
    return b


def test_known_bat_runs_lua4_directly(tmp_path):
    b = _bin(tmp_path)
    script = tmp_path / "with space" / "s.lua"
    cmd, env = lua_command(b, script, ["plain", HOSTILE], 48100, True, windows=True)
    assert cmd[0] == str(b / "lua4.exe") and "cmd" not in cmd
    assert cmd[1] == "-e" and cmd[2] == f"dofile([[{b / 'femm.lua'}]]); _femm_port=48100; openfemm(1)"
    assert cmd[3:] == ["-f", str(script), "plain", HOSTILE]           # each argument one argv entry
    assert env["FEMM_DIR"] == str(b.resolve())
    cmd, _ = lua_command(b, script, [], 48101, False, windows=True)
    assert cmd[2].endswith("openfemm(0)")


def test_unknown_bat_shape_refuses_cmd_metacharacters(tmp_path):
    b = _bin(tmp_path, bat_text="@echo off\nsomething else\n")
    script = tmp_path / "s.lua"
    for bad in (HOSTILE, "a|b", "50%", "!v!", 'say "hi"', "(x)", "line\nbreak"):
        with pytest.raises(ToolInputError) as e:
            lua_command(b, script, [bad], 48100, True, windows=True)
        assert "cmd.exe" in str(e.value) and e.value.hint
    with pytest.raises(ToolInputError):
        lua_command(b, tmp_path / "a&b.lua", [], 48100, True, windows=True)
    cmd, env = lua_command(b, script, ["plain arg", "x=1"], 48100, True, windows=True)
    assert cmd[:4] == ["cmd", "/d", "/c", str(b / "femm-lua.bat")] and env is None
    assert cmd[4:] == ["-h", "-p", "48100", str(script), "plain arg", "x=1"]


def test_posix_launcher_gets_an_argument_list(tmp_path):
    b = _bin(tmp_path, posix=True)
    cmd, env = lua_command(b, tmp_path / "s.lua", [HOSTILE], 48100, False, windows=False)
    assert cmd == [str(b / "femm-lua"), "-p", "48100", str(tmp_path / "s.lua"), HOSTILE] and env is None


def test_missing_launcher_and_nul(tmp_path):
    (tmp_path / "bin").mkdir()
    with pytest.raises(ToolInputError, match="launcher not found"):
        lua_command(tmp_path / "bin", tmp_path / "s.lua", [], 48100, True, windows=True)
    b = _bin(tmp_path / "x") if (tmp_path / "x").mkdir() is None else None
    with pytest.raises(ToolInputError, match="NUL"):
        lua_command(b, tmp_path / "s.lua", ["a\x00b"], 48100, True, windows=True)
