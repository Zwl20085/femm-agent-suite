"""Field and table bundles: the two kinds of ``.hpb`` the GUI fetches from a job.

* ``field``: one solved field on a triangle mesh. Arrays (``schema.FIELD_ARRAYS``): ``nodes`` float32
  [n, 2] in model length units, ``triangles`` uint32 [m, 3] (0-based node indices), ``A`` float32 [n]
  (nodal potential, Wb/m; optional), ``B`` float32 [m, 2] (element-constant flux density, T), ``block``
  int32 [m] (index into ``meta.blocks``, -1 for none). ``meta`` is a :class:`FieldSetMeta`.
* ``table``: one calculation table. Array ``data`` float64 [rows, cols] (NaN for a cell that holds no
  number); ``meta`` = {name, title, columns [{name, unit, quantity}], source, synthetic}, plus (schema 1.2)
  ``text_columns`` {column: {categories, codes}} for the text cells, or ``text_columns_absent`` (the reason).

Pure: numpy and the protocol modules only.
"""
from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from typing import Any, Iterable, Sequence

import numpy as np

from . import bundle
from .schema import FIELD_ARRAYS, Block, Column, FieldSetMeta, SchemaError

FIELD_UNITS = {"nodes": ("", "position"), "triangles": ("", "connectivity"), "A": ("Wb/m", "magnetic vector potential"),
               "B": ("T", "magnetic flux density"), "block": ("", "block index")}


def b_stats(B: np.ndarray) -> tuple[float, float]:
    """(max, 99th percentile) of |B| over elements, 0.0 for an empty mesh."""
    if len(B) == 0:
        return 0.0, 0.0
    mag = np.hypot(B[:, 0].astype(np.float64), B[:, 1].astype(np.float64))
    return float(mag.max()), float(np.percentile(mag, 99))


def _check_field_arrays(arrs: dict[str, np.ndarray], n_blocks: int) -> None:
    for name, (dtype, tail, required) in FIELD_ARRAYS.items():
        a = arrs.get(name)
        if a is None:
            if required:
                raise SchemaError(f"field bundle: array {name!r} is required")
            continue
        if a.dtype != np.dtype(bundle.DTYPES[dtype]):
            raise SchemaError(f"field bundle: {name} must be {dtype}, got {a.dtype}")
        if a.ndim != 1 + len(tail) or tuple(a.shape[1:]) != tail:
            raise SchemaError(f"field bundle: {name} must have shape [*, {', '.join(map(str, tail))}]".replace(", ]", "]"))
    extra = set(arrs) - set(FIELD_ARRAYS)
    if extra:
        raise SchemaError(f"field bundle: unknown arrays {sorted(extra)}")
    n, m = len(arrs["nodes"]), len(arrs["triangles"])
    if "A" in arrs and len(arrs["A"]) != n:
        raise SchemaError(f"field bundle: A has {len(arrs['A'])} values for {n} nodes")
    if len(arrs["B"]) != m or len(arrs["block"]) != m:
        raise SchemaError(f"field bundle: B / block must have one row per triangle ({m})")
    if m and int(arrs["triangles"].max()) >= n:
        raise SchemaError("field bundle: a triangle refers to a node index beyond the node table")
    if m and (int(arrs["block"].min()) < -1 or int(arrs["block"].max()) >= n_blocks):
        raise SchemaError(f"field bundle: block index outside -1 .. {n_blocks - 1}")
    for name in ("nodes", "A", "B"):
        if name in arrs and not np.isfinite(arrs[name]).all():
            raise SchemaError(f"field bundle: {name} has NaN or infinite values")


def field_arrays(nodes: Any, triangles: Any, B: Any, block: Any, A: Any = None) -> dict[str, np.ndarray]:
    """Cast to the field bundle's dtypes (float32 / uint32 / int32, little-endian, C order)."""
    out = {"nodes": np.ascontiguousarray(nodes, dtype="<f4"), "triangles": np.ascontiguousarray(triangles, dtype="<u4"),
           "B": np.ascontiguousarray(B, dtype="<f4"), "block": np.ascontiguousarray(block, dtype="<i4")}
    if A is not None:
        out["A"] = np.ascontiguousarray(A, dtype="<f4")
    return out


def write_field(path: str | os.PathLike, arrays: dict[str, np.ndarray], meta: FieldSetMeta) -> int:
    """Validate and write a field bundle; returns the bytes written."""
    meta.validate()
    _check_field_arrays(arrays, len(meta.blocks))
    if meta.n_nodes != len(arrays["nodes"]) or meta.n_elements != len(arrays["triangles"]):
        raise SchemaError("field bundle: meta n_nodes / n_elements do not match the arrays")
    if "A" not in arrays and "A" not in meta.absent:
        raise SchemaError("field bundle: A is absent but meta.absent does not say why")
    order = [k for k in ("nodes", "triangles", "A", "B", "block") if k in arrays]
    return bundle.write(path, "field", meta.to_dict(),
                        [bundle.Array(k, arrays[k], *FIELD_UNITS[k]) for k in order])


@dataclass(frozen=True)
class FieldBundle:
    meta: FieldSetMeta
    arrays: dict[str, np.ndarray]


def read_field(path_or_bytes: Any, mmap: bool = False) -> FieldBundle:
    """Read a field bundle and check it is one (kind, arrays, meta, index ranges)."""
    b = bundle.read(path_or_bytes, mmap=mmap) if isinstance(path_or_bytes, (str, os.PathLike)) else bundle.decode(path_or_bytes)
    if b.kind != "field":
        raise SchemaError(f"expected a field bundle, got kind {b.kind!r}")
    meta = FieldSetMeta.from_dict(b.meta)
    arrays = dict(b.arrays)
    _check_field_arrays(arrays, len(meta.blocks))
    return FieldBundle(meta, arrays)


# Text cells kept in a table bundle's meta (schema 1.2): their compact UTF-8 JSON is at most half of
# bundle.MAX_HEADER_BYTES (1 MiB), which leaves the other half for the rest of the header (columns, title).
MAX_TEXT_JSON_BYTES = 512 * 1024
MAX_TEXT_LENGTH = 200


def _is_number(v: Any) -> bool:
    """A finite real number, numpy scalars included (np.int64 and np.float32 are not int / float)."""
    if isinstance(v, (bool, np.bool_)) or not isinstance(v, (int, float, np.integer, np.floating)):
        return False
    try:
        return math.isfinite(float(v))
    except OverflowError:                              # an int beyond the float range
        return False


def text_columns(names: Sequence[str], rows: Sequence[Sequence[Any]]) -> tuple[dict[str, dict[str, list]], str | None]:
    """The text cells of a table as ``{column name: {"categories": [text, ...], "codes": [int per row]}}``: a code is
    the index of the row's text in ``categories`` (first appearance order), -1 where the cell holds no text.
    Only columns with at least one text cell are listed. Returns (text columns, reason they were left out or None):
    when a text is longer than MAX_TEXT_LENGTH characters or the whole takes more than MAX_TEXT_JSON_BYTES of JSON,
    all are left out and the reason says why (absent means absent)."""
    out: dict[str, dict[str, list]] = {}
    for j, name in enumerate(names):
        cats: dict[str, int] = {}
        codes = []
        for r in rows:
            v = r[j] if j < len(r) else None
            if isinstance(v, str):
                if len(v) > MAX_TEXT_LENGTH:
                    return {}, f"a text cell of column {name!r} is longer than {MAX_TEXT_LENGTH} characters"
                codes.append(cats.setdefault(v, len(cats)))
            else:
                codes.append(-1)
        if cats:
            out[name] = {"categories": list(cats), "codes": codes}
    size = len(json.dumps(out, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    if size > MAX_TEXT_JSON_BYTES:
        return {}, f"the text cells take {size} bytes of JSON, more than the {MAX_TEXT_JSON_BYTES} a header may spend"
    return out, None


def check_text_columns(meta: dict[str, Any], columns: Sequence[Column], data: np.ndarray) -> dict[str, dict[str, list]]:
    """Validate a table bundle's ``meta.text_columns`` against its columns and data; {} when there is none."""
    tc = meta.get("text_columns")
    if tc is None:
        return {}
    if not isinstance(tc, dict):
        raise SchemaError("table bundle: text_columns must be an object")
    names = [c.name for c in columns]
    for name, t in tc.items():
        if name not in names:
            raise SchemaError(f"table bundle: text column {name!r} is not a column")
        if not isinstance(t, dict) or set(t) != {"categories", "codes"}:
            raise SchemaError(f"table bundle: text column {name!r} must be {{categories, codes}}")
        cats, codes = t["categories"], t["codes"]
        if not isinstance(cats, list) or not all(isinstance(c, str) for c in cats) or len(set(cats)) != len(cats):
            raise SchemaError(f"table bundle: text column {name!r}: categories must be distinct strings")
        if not isinstance(codes, list) or len(codes) != data.shape[0]:
            raise SchemaError(f"table bundle: text column {name!r}: one code per row ({data.shape[0]})")
        j = names.index(name)
        for i, c in enumerate(codes):
            if isinstance(c, bool) or not isinstance(c, int) or not -1 <= c < len(cats):
                raise SchemaError(f"table bundle: text column {name!r}: code {c!r} of row {i} is not -1 .. {len(cats) - 1}")
            if c >= 0 and not math.isnan(data[i, j]):
                raise SchemaError(f"table bundle: text column {name!r}: row {i} has both a text and a number")
    return tc


def write_table(path: str | os.PathLike, name: str, title: str, columns: Sequence[Column], rows: Iterable[Sequence[Any]],
                source: str, synthetic: bool) -> tuple[int, int, int]:
    """Write a calculation table bundle with every row; cells that are not finite numbers become NaN, and the text
    cells are kept in ``meta.text_columns`` (:func:`text_columns`). Returns (bytes, rows, cols)."""
    cols = [c if isinstance(c, Column) else Column.from_dict(c) for c in columns]
    data = np.full((0, len(cols)), np.nan)
    rows = list(rows)
    if rows:
        data = np.full((len(rows), len(cols)), np.nan, dtype="<f8")
        for i, r in enumerate(rows):
            for j in range(min(len(r), len(cols))):
                if _is_number(r[j]):
                    data[i, j] = float(r[j])
    data = np.ascontiguousarray(data, dtype="<f8")
    meta: dict[str, Any] = {"name": name, "title": title, "columns": [c.to_dict() for c in cols], "source": source,
                            "synthetic": bool(synthetic)}
    text, why = text_columns([c.name for c in cols], rows)
    if text:
        meta["text_columns"] = text
    if why:
        meta["text_columns_absent"] = why
    n = bundle.write(path, "table", meta, [bundle.Array("data", data, "", "table")])
    return n, int(data.shape[0]), int(data.shape[1])


@dataclass(frozen=True)
class TableBundle:
    name: str
    title: str
    columns: tuple[Column, ...]
    data: np.ndarray
    meta: dict[str, Any]
    text: dict[str, list[str | None]]        # 1.2: {column: text per row, None where the cell holds none}


def read_table(path_or_bytes: Any) -> TableBundle:
    b = bundle.read(path_or_bytes) if isinstance(path_or_bytes, (str, os.PathLike)) else bundle.decode(path_or_bytes)
    if b.kind != "table" or [s.name for s in b.specs] != ["data"]:
        raise SchemaError(f"expected a table bundle with one array 'data', got kind {b.kind!r}")
    cols = tuple(Column.from_dict(c, f"columns[{i}]") for i, c in enumerate(b.meta.get("columns") or []))
    data = b.arrays["data"]
    if data.dtype != np.dtype("<f8") or data.ndim != 2 or data.shape[1] != len(cols):
        raise SchemaError("table bundle: data must be float64 [rows, len(columns)]")
    tc = check_text_columns(b.meta, cols, data)
    text = {k: [v["categories"][c] if c >= 0 else None for c in v["codes"]] for k, v in tc.items()}
    return TableBundle(str(b.meta.get("name")), str(b.meta.get("title")), cols, data, b.meta, text)


def block_table(blocks: Iterable[dict[str, Any]]) -> tuple[Block, ...]:
    return tuple(Block.from_dict(b, f"blocks[{i}]") for i, b in enumerate(blocks))
