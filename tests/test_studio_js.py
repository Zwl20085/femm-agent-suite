"""Runs the JavaScript tests in tests/js with `node --test` (no npm packages); skipped without node."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.integration
def test_node_tests_pass():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    files = sorted(str(p) for p in (ROOT / "tests" / "js").glob("*.test.js"))
    assert files, "no JS tests found"
    r = subprocess.run([node, "--test", *files], cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=300)     # node writes UTF-8 whatever the locale
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-4000:]
