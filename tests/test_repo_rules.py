"""Repository rules that a test can check (AGENTS.md): no personal paths in tracked files, the
pytest markers exist and the default run excludes live and timing tests."""
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.unit

# a Windows or POSIX home folder with a user name in it (C:\Users\<name>, /home/<name>, /Users/<name>)
PERSONAL = re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+[A-Za-z0-9._-]+|/home/[a-z0-9._-]+/|/Users/[A-Za-z0-9._-]+/")


def _tracked() -> list[Path]:
    try:
        out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    return [ROOT / line for line in out.splitlines() if line]


def test_no_personal_paths_in_tracked_files():
    bad = []
    for p in _tracked():
        if p.suffix in (".hpb", ".png", ".gif") or not p.is_file():
            continue
        text = p.read_text(encoding="utf-8", errors="replace")
        for m in PERSONAL.finditer(text):
            bad.append(f"{p.relative_to(ROOT)}: {m.group(0)}")
    assert bad == []


def test_pattern_catches_a_personal_path():
    user = "some" + "one"                       # built here so this file does not match itself
    assert PERSONAL.search("C:\\" + "Users\\" + user + "\\x") and PERSONAL.search("/" + "home/" + user + "/x")
    assert not PERSONAL.search("C:\\femm-qt\\bin")


def test_markers_and_default_selection():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    for m in ("unit:", "integration:", "live:", "timing:"):
        assert m in text
    assert 'addopts = "-m \\"not live and not timing\\""' in text
