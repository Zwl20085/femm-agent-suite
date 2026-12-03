"""Solver backends of FEMM Studio and their registry.

A backend is registered by name with a factory; ``make_backend(name)`` builds one. Importing this
package imports no solver library: each backend imports its own lazily.
"""
from __future__ import annotations

from typing import Any, Callable

from .base import Backend


def _femm5(**kw: Any) -> Backend:
    from .femm5 import Femm5Backend

    return Femm5Backend(**kw)


def _mock(**kw: Any) -> Backend:
    from .mock import MockBackend

    return MockBackend(**kw)


REGISTRY: dict[str, Callable[..., Backend]] = {"femm5": _femm5, "mock": _mock}
BACKEND_NAMES = tuple(REGISTRY)


def make_backend(name: str, **kw: Any) -> Backend:
    try:
        factory = REGISTRY[name]
    except KeyError:
        raise ValueError(f"unknown backend {name!r}; registered: {list(REGISTRY)}") from None
    return factory(**kw)


def register(name: str, factory: Callable[..., Backend]) -> None:
    """Add a backend (a plug-in solver) under ``name``."""
    if not name.isidentifier():
        raise ValueError(f"backend name {name!r} must be an identifier")
    REGISTRY[name] = factory
