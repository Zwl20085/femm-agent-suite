"""JSON helpers shared by the app and the backends (pure)."""
from __future__ import annotations

import math
from typing import Any


def jsonable(x: Any) -> Any:
    """Plain JSON: dict keys as strings, tuples as lists, complex as {re, im}, NaN / inf as None,
    numpy values through ``tolist``, anything else as its string."""
    if isinstance(x, dict):
        return {str(k): jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [jsonable(v) for v in x]
    if isinstance(x, complex):
        return {"re": jsonable(x.real), "im": jsonable(x.imag)}
    if isinstance(x, float) and (math.isnan(x) or math.isinf(x)):
        return None
    if hasattr(x, "tolist"):
        return jsonable(x.tolist())
    if isinstance(x, (str, int, float, bool)) or x is None:
        return x
    return str(x)


def public_meta(meta: dict) -> dict:
    """Builder metadata safe to send to the page (no file paths)."""
    return jsonable({k: v for k, v in meta.items() if k not in ("path",)})
