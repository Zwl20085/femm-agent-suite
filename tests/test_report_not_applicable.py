"""femm_report's health section honours not_applicable: given explicitly, or reused from the last
femm_health_check on the same model; refused before FEMM when malformed. Offline (fake engine)."""
import pytest

from femm_agent import diagnostics
from femm_agent.server import build_server
from test_server_tools import FakeEngine, FakeSessions, tool

NA = {"outer_boundary_far_enough": "the A = 0 circle is the return conductor"}


@pytest.fixture()
def solved(tmp_path, monkeypatch):
    eng = FakeEngine()
    mcp, ctx = build_server(FakeSessions(eng, tmp_path))
    calls: list[dict] = []

    def fake_run(link, path, checks=None, **kw):
        calls.append({"path": path, **kw})
        na = diagnostics.check_not_applicable(kw.get("not_applicable"))
        rule = {"name": "outer_boundary_far_enough", "ok": False, "value": 0.3, "message": "B at the boundary 30 %"}
        out = diagnostics._apply_not_applicable([rule], na)
        return {"checks": out, "summary": {"verdict": "CHECK" if na else "FAIL"}, "facts": {}}

    monkeypatch.setattr(diagnostics, "run", fake_run)
    tool(ctx, "femm_new_document", physics="magnetics")
    assert tool(ctx, "femm_solve")["ok"]
    yield ctx, calls
    ctx.sessions.close_all()


def _doubts(r):
    assert r["ok"], r
    return r["result"]["doubts"]


def test_report_without_map_lists_the_rule_as_failing(solved):
    ctx, calls = solved
    r = tool(ctx, "femm_report", include=["health"])
    assert calls[-1]["not_applicable"] == {}
    assert r["result"]["health_not_applicable"] == {"map": {}, "source": "none"}
    assert any("outer_boundary_far_enough" in d for d in _doubts(r))


def test_report_takes_an_explicit_map(solved):
    ctx, calls = solved
    r = tool(ctx, "femm_report", include=["health"], not_applicable=NA)
    assert calls[-1]["not_applicable"] == NA
    assert r["result"]["health_not_applicable"]["source"] == "argument"
    assert not any("failing rules" in d for d in _doubts(r))


def test_report_reuses_the_last_health_check_map_on_the_same_model(solved):
    ctx, calls = solved
    assert tool(ctx, "femm_health_check", not_applicable=NA)["ok"]
    r = tool(ctx, "femm_report", include=["health"])
    assert calls[-1]["not_applicable"] == NA
    assert r["result"]["health_not_applicable"] == {"map": NA, "source": "last femm_health_check on this model"}
    assert not any("failing rules" in d for d in _doubts(r))
    # an explicit {} overrides the remembered map
    tool(ctx, "femm_report", include=["health"], not_applicable={})
    assert calls[-1]["not_applicable"] == {}
    # a later health check without a map replaces it
    tool(ctx, "femm_health_check")
    tool(ctx, "femm_report", include=["health"])
    assert calls[-1]["not_applicable"] == {}


def test_remembered_map_is_not_carried_to_another_model(solved):
    ctx, calls = solved
    tool(ctx, "femm_health_check", not_applicable=NA)
    s = ctx.sessions.get("main")
    s.document = s.document + ".other.fem"
    r = tool(ctx, "femm_report", include=["health"])
    assert calls[-1]["not_applicable"] == {} and r["result"]["health_not_applicable"]["source"] == "none"


def test_malformed_map_is_an_input_error_before_femm(solved):
    ctx, calls = solved
    n = len(calls)
    r = tool(ctx, "femm_report", not_applicable={"no_such_rule": "x"})
    assert r["ok"] is False and "unknown health rule" in r["error"]["message"] and r["error"]["hint"]
    assert len(calls) == n
