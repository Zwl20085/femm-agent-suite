"""The ``.hpb`` binary array bundle: a JSON header and raw little-endian arrays, 8-byte aligned.

Layout (byte-exact; docs/dev/studio-protocol.md):

====== ======= ==============================================================================
offset size    content
====== ======= ==============================================================================
0      6       magic ``b"HPBNDL"``
6      2       format version, uint16 little-endian (``FORMAT_VERSION``)
8      4       header length H in bytes, uint32 little-endian (``H <= MAX_HEADER_BYTES``)
12     H       header: UTF-8 JSON object (see below)
12+H   p       zero bytes up to the next multiple of 8 (``data_start``)
data   D       the arrays, in header order, each at ``data_start + offset`` with ``offset % 8 == 0``;
               between two arrays and after the last one, zero bytes up to the next multiple of 8
====== ======= ==============================================================================

The file is exactly ``data_start + D`` bytes, where ``D`` is the header's ``data_bytes``.

Header keys (no others): ``schema_version`` (str), ``kind`` (str), ``meta`` (object),
``arrays`` (list) and ``data_bytes`` (int). Each array entry has exactly ``name``, ``dtype``
(``DTYPES``), ``shape`` (list of int), ``offset`` (relative to ``data_start``), ``nbytes``, ``unit`` and
``quantity`` (str). The layout is canonical: arrays follow each other in header order, each at the
first 8-aligned offset after the previous one, so two writers produce the same bytes for the same
content (goldens and SHA-256 manifests rely on that).

The reader validates everything before it makes a single view, never unpickles, and returns
read-only numpy views on the buffer (no copy). Big-endian and other dtypes are refused on write and
on read.
"""
from __future__ import annotations

import json
import math
import os
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

import numpy as np

from .schema import SCHEMA_VERSION, SchemaError, schema_compatible

MAGIC = b"HPBNDL"
FORMAT_VERSION = 1
PREAMBLE_BYTES = 12
ALIGN = 8
MAX_HEADER_BYTES = 1 << 20           # 1 MiB of JSON: a block table of ~10 000 entries fits comfortably
MAX_ARRAYS = 256
MAX_NDIM = 4
MAX_DIM = 1 << 40
SUFFIX = ".hpb"
MEDIA_TYPE = "application/octet-stream"

# name -> numpy dtype string; exactly the JS typed-array element types (no 64-bit integers, no float16,
# no bool, no complex). Little-endian only; one-byte types have no byte order.
DTYPES: dict[str, str] = {
    "float32": "<f4", "float64": "<f8",
    "int8": "|i1", "uint8": "|u1",
    "int16": "<i2", "uint16": "<u2",
    "int32": "<i4", "uint32": "<u4",
}
_BY_STR = {v: k for k, v in DTYPES.items()}
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]{0,63}\Z")
_KIND = re.compile(r"^[a-z][a-z0-9_]{0,31}\Z")
_HEADER_KEYS = {"schema_version", "kind", "meta", "arrays", "data_bytes"}
_ARRAY_KEYS = {"name", "dtype", "shape", "offset", "nbytes", "unit", "quantity"}


class BundleError(SchemaError):
    """A bundle that cannot be written or read: the message says which rule it breaks."""


@dataclass(frozen=True)
class Array:
    """One array to write: its data and what it measures."""
    name: str
    data: Any
    unit: str = ""
    quantity: str = ""


@dataclass(frozen=True)
class ArraySpec:
    name: str
    dtype: str
    shape: tuple[int, ...]
    offset: int
    nbytes: int
    unit: str
    quantity: str

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "dtype": self.dtype, "shape": list(self.shape), "offset": self.offset,
                "nbytes": self.nbytes, "unit": self.unit, "quantity": self.quantity}


@dataclass(frozen=True)
class Bundle:
    """A decoded bundle: ``arrays`` maps name -> read-only numpy view on the buffer."""
    kind: str
    meta: dict[str, Any]
    specs: tuple[ArraySpec, ...]
    arrays: Mapping[str, np.ndarray] = field(repr=False)
    schema_version: str = SCHEMA_VERSION
    data_start: int = 0

    def spec(self, name: str) -> ArraySpec:
        for s in self.specs:
            if s.name == name:
                return s
        raise KeyError(name)


def _align(n: int) -> int:
    return (n + ALIGN - 1) // ALIGN * ALIGN


def _dumps(obj: Any) -> str:
    try:
        return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    except ValueError as e:
        raise BundleError(f"bundle header is not finite JSON: {e}") from None
    except TypeError as e:
        raise BundleError(f"bundle header is not JSON: {e}") from None


def _prepare(arrays: Iterable[Array]) -> list[tuple[Array, np.ndarray, str]]:
    out = []
    names = set()
    for a in arrays:
        if not isinstance(a, Array):
            raise BundleError("arrays must be femm_agent.studio.protocol.bundle.Array items")
        if not isinstance(a.name, str) or not _NAME.match(a.name):
            raise BundleError(f"bad array name {a.name!r}: letters, digits, '_' and '.', at most 64")
        if a.name in names:
            raise BundleError(f"duplicate array name {a.name!r}")
        names.add(a.name)
        if not isinstance(a.unit, str) or not isinstance(a.quantity, str):
            raise BundleError(f"{a.name}: unit and quantity must be strings")
        arr = a.data if isinstance(a.data, np.ndarray) else None
        if arr is None:
            raise BundleError(f"{a.name}: data must be a numpy array (got {type(a.data).__name__})")
        name = _BY_STR.get(arr.dtype.str)
        if name is None:
            raise BundleError(f"{a.name}: dtype {arr.dtype.str} is not allowed; use one of "
                              f"{sorted(DTYPES)} in little-endian byte order")
        if arr.ndim < 1 or arr.ndim > MAX_NDIM:
            raise BundleError(f"{a.name}: {arr.ndim} dimensions; 1 to {MAX_NDIM} are allowed")
        out.append((a, np.ascontiguousarray(arr), name))
    if len(out) > MAX_ARRAYS:
        raise BundleError(f"{len(out)} arrays; at most {MAX_ARRAYS}")
    return out


def _layout(kind: str, meta: Mapping[str, Any], arrays: Iterable[Array]) -> tuple[bytes, list[np.ndarray], list[int]]:
    """(preamble + header + padding, contiguous arrays, padding after each array)."""
    if not isinstance(kind, str) or not _KIND.match(kind):
        raise BundleError(f"bad bundle kind {kind!r}: lower-case letters, digits and '_'")
    if not isinstance(meta, Mapping):
        raise BundleError("meta must be a JSON object")
    prepared = _prepare(arrays)
    specs, datas, pads = [], [], []
    off = 0
    for a, arr, dname in prepared:
        nbytes = int(arr.nbytes)
        specs.append(ArraySpec(a.name, dname, tuple(int(s) for s in arr.shape), off, nbytes, a.unit, a.quantity))
        datas.append(arr)
        end = off + nbytes
        pads.append(_align(end) - end)
        off = _align(end)
    header = {"schema_version": SCHEMA_VERSION, "kind": kind, "meta": dict(meta),
              "arrays": [s.to_dict() for s in specs], "data_bytes": off}
    text = _dumps(header).encode("utf-8")
    if len(text) > MAX_HEADER_BYTES:
        raise BundleError(f"bundle header is {len(text)} bytes; at most {MAX_HEADER_BYTES}")
    head = MAGIC + struct.pack("<HI", FORMAT_VERSION, len(text)) + text
    head += b"\x00" * (_align(len(head)) - len(head))
    return head, datas, pads


def encode(kind: str, meta: Mapping[str, Any], arrays: Iterable[Array]) -> bytes:
    """The bundle as bytes (for small bundles and tests; ``write`` streams large ones to disk)."""
    head, datas, pads = _layout(kind, meta, arrays)
    out = bytearray(head)
    for arr, pad in zip(datas, pads):
        out += arr.reshape(-1).view(np.uint8).data
        out += b"\x00" * pad
    return bytes(out)


def write(path: str | os.PathLike, kind: str, meta: Mapping[str, Any], arrays: Iterable[Array]) -> int:
    """Write a bundle to ``path`` (atomically: a temporary file in the same folder, then replace).
    Returns the number of bytes written."""
    head, datas, pads = _layout(kind, meta, arrays)
    p = Path(path)
    tmp = p.with_name(p.name + ".part")
    n = 0
    try:
        with open(tmp, "wb") as fh:
            fh.write(head)
            n += len(head)
            for arr, pad in zip(datas, pads):
                if arr.nbytes:
                    fh.write(arr.reshape(-1).view(np.uint8).data)
                    n += arr.nbytes
                if pad:
                    fh.write(b"\x00" * pad)
                    n += pad
        os.replace(tmp, p)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    return n


def _no_constants(name: str) -> Any:
    raise BundleError(f"bundle header contains {name}, which is not JSON")


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise BundleError(f"bundle header repeats the key {k!r}")
        out[k] = v
    return out


def _int(v: Any, what: str, lo: int = 0, hi: int | None = None) -> int:
    if isinstance(v, bool) or not isinstance(v, int):
        raise BundleError(f"{what} must be an integer")
    if v < lo or (hi is not None and v > hi):
        raise BundleError(f"{what} = {v} is outside {lo} .. {hi}")
    return v


def parse_header(buf: Any) -> tuple[dict[str, Any], tuple[ArraySpec, ...], int]:
    """Validate the preamble, header and layout of a bundle in ``buf`` (bytes-like, the whole file).
    Returns (header, specs, data_start). Raises BundleError on the first rule broken."""
    mv = memoryview(buf).cast("B")
    size = mv.nbytes
    if size < PREAMBLE_BYTES:
        raise BundleError(f"{size} bytes: too short for a bundle")
    if bytes(mv[:6]) != MAGIC:
        raise BundleError("not a FEMM Studio bundle (bad magic)")
    version, hlen = struct.unpack("<HI", bytes(mv[6:12]))
    if version != FORMAT_VERSION:
        raise BundleError(f"bundle format version {version}; this reader understands {FORMAT_VERSION}")
    if hlen > MAX_HEADER_BYTES:
        raise BundleError(f"bundle header length {hlen} exceeds {MAX_HEADER_BYTES}")
    if PREAMBLE_BYTES + hlen > size:
        raise BundleError("bundle header runs past the end of the file")
    try:
        text = bytes(mv[PREAMBLE_BYTES:PREAMBLE_BYTES + hlen]).decode("utf-8")
        header = json.loads(text, parse_constant=_no_constants, object_pairs_hook=_no_duplicates)
    except UnicodeDecodeError:
        raise BundleError("bundle header is not UTF-8") from None
    except json.JSONDecodeError as e:
        raise BundleError(f"bundle header is not JSON: {e.msg}") from None
    except (RecursionError, ValueError) as e:          # nested too deeply; an integer over the digit limit
        if isinstance(e, BundleError):
            raise
        raise BundleError(f"bundle header is not readable JSON ({type(e).__name__})") from None
    if not isinstance(header, dict) or set(header) != _HEADER_KEYS:
        got = sorted(header) if isinstance(header, dict) else type(header).__name__
        raise BundleError(f"bundle header must have exactly the keys {sorted(_HEADER_KEYS)}; got {got}")
    sv = header["schema_version"]
    if not isinstance(sv, str) or not schema_compatible(sv):
        raise BundleError(f"schema version {sv!r} is not compatible with {SCHEMA_VERSION}")
    if not isinstance(header["kind"], str) or not _KIND.match(header["kind"]):
        raise BundleError(f"bad bundle kind {header['kind']!r}")
    if not isinstance(header["meta"], dict):
        raise BundleError("bundle meta must be a JSON object")
    data_start = _align(PREAMBLE_BYTES + hlen)
    if data_start > size:
        raise BundleError("bundle header padding runs past the end of the file")
    if any(mv[PREAMBLE_BYTES + hlen:data_start]):
        raise BundleError("bundle header padding is not zero")
    data_bytes = _int(header["data_bytes"], "data_bytes")
    if data_start + data_bytes != size:
        raise BundleError(f"file is {size} bytes; the header says {data_start + data_bytes}")
    arrays = header["arrays"]
    if not isinstance(arrays, list) or len(arrays) > MAX_ARRAYS:
        raise BundleError(f"arrays must be a list of at most {MAX_ARRAYS} entries")
    specs = []
    names = set()
    expect = 0
    for i, a in enumerate(arrays):
        if not isinstance(a, dict) or set(a) != _ARRAY_KEYS:
            raise BundleError(f"arrays[{i}] must have exactly the keys {sorted(_ARRAY_KEYS)}")
        name = a["name"]
        if not isinstance(name, str) or not _NAME.match(name) or name in names:
            raise BundleError(f"arrays[{i}]: bad or repeated name {name!r}")
        names.add(name)
        if not isinstance(a["dtype"], str) or a["dtype"] not in DTYPES:
            raise BundleError(f"{name}: dtype {a['dtype']!r} is not one of {sorted(DTYPES)}")
        shape = a["shape"]
        if not isinstance(shape, list) or not 1 <= len(shape) <= MAX_NDIM:
            raise BundleError(f"{name}: shape must be a list of 1 to {MAX_NDIM} integers")
        dims = tuple(_int(d, f"{name}.shape", 0, MAX_DIM) for d in shape)
        itemsize = np.dtype(DTYPES[a["dtype"]]).itemsize
        nbytes = _int(a["nbytes"], f"{name}.nbytes")
        if nbytes != math.prod(dims) * itemsize:
            raise BundleError(f"{name}: nbytes {nbytes} does not match shape {list(dims)} of {a['dtype']}")
        offset = _int(a["offset"], f"{name}.offset")
        if offset != expect:
            raise BundleError(f"{name}: offset {offset}; the canonical layout puts it at {expect} "
                              "(arrays in header order, 8-aligned, no overlap, no gap)")
        if offset + nbytes > data_bytes:
            raise BundleError(f"{name}: bytes {offset}..{offset + nbytes} run past data_bytes {data_bytes}")
        if not isinstance(a["unit"], str) or not isinstance(a["quantity"], str):
            raise BundleError(f"{name}: unit and quantity must be strings")
        specs.append(ArraySpec(name, a["dtype"], dims, offset, nbytes, a["unit"], a["quantity"]))
        end = offset + nbytes
        if any(mv[data_start + end:data_start + _align(end)]):
            raise BundleError(f"{name}: padding after the array is not zero")
        expect = _align(end)
    if expect != data_bytes:
        raise BundleError(f"data_bytes {data_bytes} does not match the arrays ({expect})")
    return header, tuple(specs), data_start


def decode(buf: Any) -> Bundle:
    """Decode a whole bundle held in ``buf`` (bytes, bytearray, memoryview, mmap or uint8 array).
    The arrays are read-only views on ``buf``: keep ``buf`` alive as long as they are used."""
    header, specs, data_start = parse_header(buf)
    arrays: dict[str, np.ndarray] = {}
    for s in specs:
        count = math.prod(s.shape)
        a = np.frombuffer(buf, dtype=np.dtype(DTYPES[s.dtype]), count=count, offset=data_start + s.offset)
        a = a.reshape(s.shape)
        if a.flags.writeable:
            a = a.view()
            a.flags.writeable = False
        arrays[s.name] = a
    return Bundle(kind=header["kind"], meta=header["meta"], specs=specs, arrays=arrays,
                  schema_version=header["schema_version"], data_start=data_start)


def read(path: str | os.PathLike, mmap: bool = False) -> Bundle:
    """Read and validate a bundle file. ``mmap=True`` maps the file read-only (no copy of the arrays;
    on Windows the file stays open while the arrays live)."""
    if mmap:
        buf = np.memmap(path, dtype=np.uint8, mode="r")
    else:
        buf = Path(path).read_bytes()
    return decode(buf)
