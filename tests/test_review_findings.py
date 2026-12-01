"""Offline tests for the 0.3.0 review findings 2-10 (finding 1 is in test_security.py). Each test
names its finding; each failed on the code before the fix."""
import time

import pytest

from femm_agent import templates

INT_PARAMS = [(t.name, q.name, q.max) for t in templates.TEMPLATES.values() for q in t.params if q.type == "int"]


# ----------------------------------------------------------------------------- finding 2: bounded counts

def test_f2_huge_slot_count_is_refused_at_once():
    t0 = time.perf_counter()
    with pytest.raises(templates.TemplateInputError) as ei:
        templates.validate("ipm", {"slots": 3e6})
    assert time.perf_counter() - t0 < 0.5 and "out of range" in str(ei.value)


@pytest.mark.parametrize("name,param,mx", INT_PARAMS)
def test_f2_every_count_has_a_maximum(name, param, mx):
    assert mx is not None
    with pytest.raises(templates.TemplateInputError) as ei:
        templates.validate(name, {param: int(mx) + 1})
    assert "out of range" in str(ei.value) and param in str(ei.value)


@pytest.mark.parametrize("name", [n for n, t in templates.TEMPLATES.items()
                                  if any(q.name == "slots" for q in t.params)])
def test_f2_validation_at_the_cap_is_fast(name):
    worst = 0.0
    for kw in ({"slots": 1000}, {"slots": 999, "poles": 6}, {"poles": 1000},
               {"slots": 996, "poles": 166}):
        t0 = time.perf_counter()
        try:
            templates.validate(name, kw)
        except templates.TemplateInputError:
            pass
        worst = max(worst, time.perf_counter() - t0)
    assert worst < 0.5, worst
