"""The Studio imports and runs without the MCP SDK and without FEMM 5: in a fresh interpreter where
``import mcp`` raises ImportError and FEMM detection finds nothing, the FEMM 5 backend reports itself
unavailable (doctor, status, 503 on preview) and a mock job runs end to end; nothing loads ``mcp``."""
import json
import subprocess
import sys
import textwrap

import pytest

pytestmark = pytest.mark.integration

SCRIPT = textwrap.dedent(r"""
    import sys, json, time, tempfile
    sys.modules["mcp"] = None                 # any import of mcp (or a submodule) now fails
    try:
        import mcp  # noqa
        raise SystemExit("mcp was importable: the block did not work")
    except ImportError:
        pass
    from femm_agent import config
    config.find_femm = lambda: None           # no FEMM 5 on this machine, whatever is installed
    import femm_agent.studio, femm_agent.studio.app, femm_agent.studio.server, femm_agent.studio.backends.femm5
    from femm_agent.studio.app import Studio
    from femm_agent.studio.backends import make_backend
    out = {}
    fb = make_backend("femm5")
    out["femm5_available"] = fb.available()
    out["femm5_doctor_has_checks"] = bool(fb.doctor()["checks"])
    st5 = Studio(tempfile.mkdtemp(), backend=fb)
    out["femm5_status_available"] = st5.status()["available"]
    try:
        st5.preview("spm", {})
    except Exception as e:
        out["femm5_preview_error"] = [type(e).__name__, getattr(e, "status", None)]
    st5.shutdown()
    st = Studio(tempfile.mkdtemp(), backend=make_backend("mock", build_delay=0, solve_delay=0, step_delay=0))
    jid = st.submit("mock_spm", {"mesh_elements": 2000}, [{"id": "cogging"}])["job"]["id"]
    t0 = time.time()
    while not st.get(jid).terminal and time.time() - t0 < 60:
        time.sleep(0.05)
    r = st.get(jid).result
    out["mock_state"] = st.get(jid).state
    out["mock_bundle"] = r["field_bundle"]
    out["mock_tables"] = sorted(r["tables"])
    out["cli_backends"] = femm_agent.studio._parser().parse_args(["--backend", "mock"]).backend
    out["mcp_loaded"] = sys.modules.get("mcp", "absent") is not None
    st.shutdown()
    print(json.dumps(out))
""")


def test_mock_runs_without_mcp_or_femm():
    r = subprocess.run([sys.executable, "-c", SCRIPT], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out == {"femm5_available": False, "femm5_doctor_has_checks": True, "femm5_status_available": False,
                   "femm5_preview_error": ["StudioError", 503], "mock_state": "done", "mock_bundle": "field.hpb",
                   "mock_tables": ["cogging"], "cli_backends": "mock", "mcp_loaded": False}
