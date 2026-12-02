"""A minimal PNG writer (RGB or RGBA, 8 bit) with zlib from the standard library, for backends that
draw a field map without matplotlib (the mock)."""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

import numpy as np

# 9-stop perceptual ramp (viridis key colours, sRGB 0-255), interpolated linearly
_RAMP = np.array([[68, 1, 84], [72, 40, 120], [62, 74, 137], [49, 104, 142], [38, 130, 142],
                  [31, 158, 137], [53, 183, 121], [109, 205, 89], [253, 231, 37]], dtype=np.float64)


def colormap(v: np.ndarray) -> np.ndarray:
    """Values in [0, 1] -> uint8 RGB."""
    v = np.clip(np.nan_to_num(v, nan=0.0), 0.0, 1.0) * (len(_RAMP) - 1)
    i = np.minimum(v.astype(np.int64), len(_RAMP) - 2)
    f = (v - i)[..., None]
    return np.round(_RAMP[i] * (1 - f) + _RAMP[i + 1] * f).astype(np.uint8)


def _chunk(tag: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def write_png(path: str | Path, rgb: np.ndarray) -> Path:
    """Write an (h, w, 3) or (h, w, 4) uint8 image."""
    img = np.ascontiguousarray(rgb, dtype=np.uint8)
    h, w, c = img.shape
    if c not in (3, 4):
        raise ValueError("write_png needs 3 (RGB) or 4 (RGBA) channels")
    raw = b"".join(b"\x00" + img[y].tobytes() for y in range(h))
    png = (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6 if c == 4 else 2, 0, 0, 0))
           + _chunk(b"IDAT", zlib.compress(raw, 6)) + _chunk(b"IEND", b""))
    p = Path(path)
    p.write_bytes(png)
    return p
