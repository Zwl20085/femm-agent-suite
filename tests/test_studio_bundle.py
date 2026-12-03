"""The .hpb bundle codec: round trips, the canonical layout, and every malformed bundle refused."""
import json
import struct

import numpy as np
import pytest

from femm_agent.studio.protocol import bundle
from femm_agent.studio.protocol.bundle import Array, BundleError

pytestmark = pytest.mark.unit


def sample() -> list[Array]:
    return [Array("a", np.arange(5, dtype="<f4") / 3, "T", "B"),
            Array("i", np.arange(6, dtype="<u4").reshape(2, 3)),
            Array("z", np.zeros((0, 2), dtype="<f8")),
            Array("s", np.array([-1, 2, -3], dtype="<i2")),
            Array("u", np.array([255, 0], dtype="|u1"))]


def forge(header: dict, data: bytes, hlen: int | None = None, version: int = 1, magic: bytes = bundle.MAGIC,
          pad: bytes | None = None) -> bytes:
    """A bundle with an arbitrary header (no validation): preamble, header, padding, data."""
    text = json.dumps(header, separators=(",", ":")).encode()
    head = magic + struct.pack("<HI", version, len(text) if hlen is None else hlen) + text
    n = (len(head) + 7) // 8 * 8 - len(head)
    return head + (pad if pad is not None else b"\x00" * n) + data


def forge_text(text: str, data: bytes) -> bytes:
    """A bundle whose header is exactly ``text``."""
    raw = text.encode()
    head = bundle.MAGIC + struct.pack("<HI", 1, len(raw)) + raw
    return head + b"\x00" * ((len(head) + 7) // 8 * 8 - len(head)) + data


def header_and_data(raw: bytes) -> tuple[dict, bytes]:
    hlen = struct.unpack("<I", raw[8:12])[0]
    start = (12 + hlen + 7) // 8 * 8
    return json.loads(raw[12:12 + hlen]), raw[start:]


# ============================================================================= round trips

def test_round_trip_all_dtypes_and_shapes(tmp_path):
    arrs = [Array(f"x{k}", (np.arange(7) - 3).astype(dt)) for k, dt in enumerate(bundle.DTYPES.values())]
    arrs.append(Array("cube", np.arange(24, dtype="<f8").reshape(2, 3, 4), "m", "length"))
    raw = bundle.encode("field", {"note": "x", "n": 3}, arrs)
    b = bundle.decode(raw)
    assert b.kind == "field" and b.meta == {"note": "x", "n": 3}
    for a in arrs:
        got = b.arrays[a.name]
        assert got.dtype == a.data.dtype and got.shape == a.data.shape
        np.testing.assert_array_equal(got, a.data)
        assert not got.flags.writeable                                  # views are read-only
    assert b.spec("cube").unit == "m" and b.spec("cube").quantity == "length"
    p = tmp_path / "x.hpb"
    n = bundle.write(p, "field", {"note": "x", "n": 3}, arrs)
    assert n == len(raw) and p.read_bytes() == raw                    # file and bytes writers agree
    for mm in (False, True):
        r = bundle.read(p, mmap=mm)
        np.testing.assert_array_equal(r.arrays["cube"], arrs[-1].data)
        del r


def test_layout_is_canonical_and_aligned():
    raw = bundle.encode("table", {}, sample())
    b = bundle.decode(raw)
    assert b.data_start % 8 == 0 and len(raw) % 8 == 0
    expect = 0
    for s in b.specs:
        assert s.offset == expect and (b.data_start + s.offset) % 8 == 0
        expect = (s.offset + s.nbytes + 7) // 8 * 8
    assert raw[:6] == b"HPBNDL" and struct.unpack("<H", raw[6:8])[0] == 1
    # the array bytes sit where the header says, little-endian
    a = b.spec("a")
    assert raw[b.data_start + a.offset:b.data_start + a.offset + a.nbytes] == (np.arange(5, dtype="<f4") / 3).tobytes()


def test_zero_copy_views_share_the_buffer():
    raw = bytearray(bundle.encode("table", {}, sample()))
    b = bundle.decode(raw)
    s = b.spec("u")
    raw[b.data_start + s.offset] = 7                                  # the view sees the buffer change
    assert b.arrays["u"][0] == 7


@pytest.mark.parametrize("data", [np.arange(3, dtype=">f4"), np.arange(3, dtype=np.int64), np.arange(3, dtype=np.float16),
                                  np.array([True, False]), np.arange(3) * 1j, np.array(["a"], dtype=object),
                                  np.arange(3, dtype=np.uint64)])
def test_writer_refuses_odd_and_big_endian_dtypes(data):
    with pytest.raises(BundleError, match="not allowed"):
        bundle.encode("field", {}, [Array("a", data)])


@pytest.mark.parametrize("arrays,match", [
    ([Array("a", np.zeros((), dtype="<f4"))], "dimensions"),
    ([Array("a", np.zeros((1, 1, 1, 1, 1), dtype="<f4"))], "dimensions"),
    ([Array("1bad", np.zeros(2, dtype="<f4"))], "bad array name"),
    ([Array("a" * 65, np.zeros(2, dtype="<f4"))], "bad array name"),
    ([Array("a", np.zeros(2, dtype="<f4")), Array("a", np.zeros(2, dtype="<f4"))], "duplicate"),
    ([Array("a", [1.0, 2.0])], "numpy array"),
])
def test_writer_refuses_bad_arrays(arrays, match):
    with pytest.raises(BundleError, match=match):
        bundle.encode("field", {}, arrays)


def test_writer_refuses_bad_kind_and_meta():
    with pytest.raises(BundleError, match="kind"):
        bundle.encode("Field", {}, [])
    with pytest.raises(BundleError, match="finite JSON"):
        bundle.encode("field", {"x": float("nan")}, [])
    with pytest.raises(BundleError, match="not JSON"):
        bundle.encode("field", {"x": object()}, [])


def test_failed_write_leaves_no_file(tmp_path):
    p = tmp_path / "x.hpb"
    with pytest.raises(BundleError):
        bundle.write(p, "field", {}, [Array("a", np.zeros(2, dtype=np.int64))])
    assert not p.exists() and not (tmp_path / "x.hpb.part").exists()


# ============================================================================= malformed input

GOOD = bundle.encode("field", {"m": 1}, [Array("a", np.arange(4, dtype="<f4")), Array("b", np.arange(3, dtype="<u2"))])
H, D = header_and_data(GOOD)


def mutated(**changes) -> dict:
    h = json.loads(json.dumps(H))
    for k, v in changes.items():
        h[k] = v
    return h


def arr_mut(i: int, **changes) -> dict:
    h = json.loads(json.dumps(H))
    h["arrays"][i].update(changes)
    return h


MALFORMED = {
    "empty": b"",
    "short": GOOD[:11],
    "bad magic": b"HPBNDX" + GOOD[6:],
    "version 2": forge(H, D, version=2),
    "header length above the cap": forge(H, D, hlen=bundle.MAX_HEADER_BYTES + 1),
    "header past the end": GOOD[:12] + GOOD[12:40],
    "header not utf-8": b"HPBNDL" + struct.pack("<HI", 1, 8) + b"\xff\xfe{}    " + b"\x00" * 4,
    "header not json": b"HPBNDL" + struct.pack("<HI", 1, 4) + b"{,}x" + b"\x00" * 0,
    "NaN in header": forge(mutated(meta={"x": float("nan")}), D),
    "header is a list": forge([1, 2], b""),
    "missing key": forge({k: v for k, v in H.items() if k != "meta"}, D),
    "extra key": forge({**H, "extra": 1}, D),
    "schema major 2": forge(mutated(schema_version="2.0"), D),
    "schema not a string": forge(mutated(schema_version=1), D),
    "bad kind": forge(mutated(kind="Field!"), D),
    "meta not an object": forge(mutated(meta=[1]), D),
    "header padding not zero": None,                       # built by padded_header_case()
    "truncated data": GOOD[:-8],
    "trailing bytes": GOOD + b"\x00" * 8,
    "data_bytes negative": forge(mutated(data_bytes=-8), D),
    "data_bytes a float": forge(mutated(data_bytes=24.0), D),
    "arrays not a list": forge(mutated(arrays={}), D),
    "too many arrays": forge(mutated(arrays=[H["arrays"][0]] * (bundle.MAX_ARRAYS + 1)), D),
    "array extra key": forge(arr_mut(0, extra=1), D),
    "array bad name": forge(arr_mut(1, name="a"), D),
    "dtype int64": forge(arr_mut(0, dtype="int64"), D),
    "dtype big-endian": forge(arr_mut(0, dtype=">f4"), D),
    "shape not a list": forge(arr_mut(0, shape=4), D),
    "shape negative": forge(arr_mut(0, shape=[-4]), D),
    "shape too deep": forge(arr_mut(0, shape=[1, 1, 1, 1, 4]), D),
    "nbytes mismatch": forge(arr_mut(0, nbytes=12), D),
    "overlapping offset": forge(arr_mut(1, offset=8), D),
    "gap before an array": forge({**arr_mut(1, offset=24), "data_bytes": H["data_bytes"] + 8}, D + b"\x00" * 8),
    "unaligned offset": forge(arr_mut(1, offset=17), D),
    "array past data_bytes": forge(arr_mut(1, shape=[300], nbytes=600), D),
    "unit not a string": forge(arr_mut(0, unit=None), D),
    "padding after array not zero": forge(H, D[:22] + b"\x05" + D[23:]),
    "duplicate header key": forge_text(json.dumps(H, separators=(",", ":")).replace('"kind":"field"',
                                                                                     '"kind":"field","kind":"field"'), D),
}


def padded_header_case() -> bytes:
    """A valid bundle whose header needs padding, with one padding byte set to 1."""
    for n in range(8):
        h = mutated(meta={"m": 1, "p": "x" * n})
        text = json.dumps(h, separators=(",", ":"))
        if (12 + len(text)) % 8:
            raw = bytearray(forge(h, D))
            bundle.decode(bytes(raw))                       # valid before the change
            raw[12 + len(text)] = 1
            return bytes(raw)
    raise AssertionError("no padded header found")


MALFORMED["header padding not zero"] = padded_header_case()


# the rule each case must be refused by (so a case cannot pass by tripping over another rule)
REASON = {
    "empty": "too short", "short": "too short", "bad magic": "bad magic", "version 2": "format version 2",
    "header length above the cap": "exceeds", "header past the end": "past the end",
    "header not utf-8": "not UTF-8", "header not json": "not JSON", "NaN in header": "NaN",
    "header is a list": "exactly the keys", "missing key": "exactly the keys", "extra key": "exactly the keys",
    "schema major 2": "not compatible", "schema not a string": "not compatible", "bad kind": "bad bundle kind",
    "meta not an object": "meta must be", "header padding not zero": "header padding is not zero",
    "truncated data": "the header says", "trailing bytes": "the header says",
    "data_bytes negative": "data_bytes", "data_bytes a float": "data_bytes must be an integer",
    "arrays not a list": "arrays must be a list", "too many arrays": "arrays must be a list",
    "array extra key": "exactly the keys", "array bad name": "bad or repeated name", "dtype int64": "not one of",
    "dtype big-endian": "not one of", "shape not a list": "shape must be", "shape negative": "shape",
    "shape too deep": "shape must be", "nbytes mismatch": "does not match shape",
    "overlapping offset": "canonical layout", "gap before an array": "canonical layout",
    "unaligned offset": "canonical layout", "array past data_bytes": "run past data_bytes",
    "unit not a string": "unit and quantity", "padding after array not zero": "padding after the array",
    "duplicate header key": "repeats the key",
}


def test_every_malformed_case_has_a_reason():
    assert set(REASON) == set(MALFORMED)


@pytest.mark.parametrize("name", sorted(MALFORMED))
def test_malformed_bundle_is_refused(name):
    with pytest.raises(BundleError, match=REASON[name]):
        bundle.decode(MALFORMED[name])


def test_the_forger_builds_a_valid_bundle_when_unchanged():
    """Guards the malformed cases above: with no change, forge() reproduces a bundle the reader accepts,
    so each case fails for the one thing it changes."""
    assert forge(H, D) == GOOD
    bundle.decode(forge(H, D))


def test_reader_header_size_cap_constant():
    assert bundle.MAX_HEADER_BYTES == 1 << 20
