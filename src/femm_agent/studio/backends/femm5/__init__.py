"""FEMM 5 backend: an adapter over the rest of femm_agent (templates, ipc, experiments, diagnostics).

The femm_agent modules are imported lazily, inside the methods, so importing the backend registry (and
running the mock backend) loads no FEMM-driving code; ``available()`` is False when FEMM 5 is not
found and ``doctor()`` then says what was tried. The offers and the preview geometry are the Studio's
own pure modules ``femm_agent.studio.offers`` and ``femm_agent.studio.geometry``.
"""
from .backend import Femm5Backend, Femm5Session

__all__ = ["Femm5Backend", "Femm5Session"]
