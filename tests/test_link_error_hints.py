"""Hints for transport errors: a busy engine, a timeout and an invalid port each get their own next action,
not "the engine is gone" (offline)."""
from femm_agent.ipc import FemmLinkError
from femm_agent.tools._common import envelope, hint_for


def _hint(msg, **kw):
    return hint_for(FemmLinkError(msg, **kw))


def test_busy_with_a_timed_out_call_is_not_engine_gone():
    h = _hint("FEMM is still busy with an earlier call that timed out; 1+1 not sent (waited 600.0 s)")
    assert "gone" not in h.lower()
    assert "retry" in h.lower() and "femm_session_close" in h


def test_busy_hint_found_without_the_attribute_too():
    # MESSAGE_HINTS carries it, so errors.md (generated) documents it and it works for any raiser
    from femm_agent.tools._common import message_hint
    assert "femm_session_close" in message_hint("FEMM is still busy with an earlier call that timed out; x")


def test_timeout_gets_the_timeout_hint():
    h = _hint("FEMM did not answer within 600.0 s: mi_analyze(1)")
    assert "timed out" in h and "gone" not in h.lower()


def test_explicit_hint_on_the_error_wins():
    assert _hint("port 70000 is outside 1..65535", hint="Pass a port between 1024 and 65535.") == \
        "Pass a port between 1024 and 65535."


def test_lost_connection_is_still_engine_gone():
    assert "gone" in _hint("connection to FEMM lost (engine exited?)").lower()


def test_envelope_carries_the_busy_hint():
    def busy():
        raise FemmLinkError("FEMM is still busy with an earlier call that timed out; x not sent (waited 5 s)")
    out = envelope(busy)
    assert out["ok"] is False and "femm_session_close" in out["error"]["hint"]


def test_ipc_busy_hint_is_the_table_entry():
    from femm_agent import ipc
    from femm_agent.tools._common import message_hint
    assert ipc.BUSY_HINT == message_hint("still busy with an earlier call that timed out")
