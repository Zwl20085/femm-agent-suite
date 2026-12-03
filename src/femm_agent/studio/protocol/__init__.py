"""The FEMM Studio data protocol: JSON schema (``schema``), binary array bundles (``bundle``) and the
field / table bundle kinds (``fields``). Pure: standard library and numpy, nothing else from the package."""
from .schema import SCHEMA_VERSION, SchemaError

__all__ = ["SCHEMA_VERSION", "SchemaError"]
