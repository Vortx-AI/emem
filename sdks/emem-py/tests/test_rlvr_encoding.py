"""The two encoders the RLVR hashes rest on: serde_json's float text and
ciborium's CBOR.

The emem workspace locks serde_json 1.0.154 (Cargo.lock), which prints an
f64 with the `zmij` 1.0.21 crate, not `ryu`. The two agree on digits and on
when to use an exponent; zmij writes a positive exponent with a plus sign
(1e+16 where ryu writes 1e16). The vectors below come from those crates'
own test suites, cited by name; the vectors marked "layout" are derived
from zmij's `write` function and were not run through Rust here.
"""

from __future__ import annotations

import math
import struct
import sys

import pytest

from ememdev.rlvr import _cbor, _json

# serde_json 1.0.154, tests/test.rs, test_write_f64.
SERDE_JSON = [
    (3.0, "3.0"),
    (3.1, "3.1"),
    (-1.5, "-1.5"),
    (0.5, "0.5"),
    (-sys.float_info.max, "-1.7976931348623157e+308"),
    (sys.float_info.max, "1.7976931348623157e+308"),
    (sys.float_info.epsilon, "2.220446049250313e-16"),
]

# zmij 1.0.21, tests/test.rs (dtoa_test).
ZMIJ = [
    (6.62607015e-34, "6.62607015e-34"),
    (5.444310685350916e14, "544431068535091.6"),
    (5e-324, "5e-324"),
    (1e-323, "1e-323"),
    (1.2e-322, "1.2e-322"),
    (1.24e-322, "1.24e-322"),
    (1.234e-320, "1.234e-320"),
    (1.0, "1.0"),
    (0.0, "0.0"),
    (-0.0, "-0.0"),
    (-4.932096661796888e-226, "-4.932096661796888e-226"),
    (3.439070283483335e35, "3.439070283483335e+35"),
    (6.606854224493745e-17, "6.606854224493745e-17"),
    (6.079537928711555e61, "6.079537928711555e+61"),
    (9.061488e15, "9061488000000000.0"),
]

# Layout: the plain range is a decimal exponent of -5 to 15, as zmij's
# `write` (and ryu's `format64`) choose it; Python's repr differs on every
# line marked "repr:".
LAYOUT = [
    (1e-7, "1e-7"),  # repr: 1e-07
    (1e-6, "1e-6"),  # repr: 1e-06
    (1.5e-10, "1.5e-10"),
    (1e-5, "0.00001"),  # repr: 1e-05
    (1.25e-5, "0.0000125"),  # repr: 1.25e-05
    (0.0001, "0.0001"),
    (0.1, "0.1"),
    (123.456, "123.456"),
    (1e15, "1000000000000000.0"),
    (1234567890123456.8, "1234567890123456.8"),
    (9007199254740992.0, "9007199254740992.0"),
    (1e16, "1e+16"),
    (1.5e16, "1.5e+16"),
    (123456789012345680.0, "1.2345678901234568e+17"),
    (1e100, "1e+100"),
    (-2.5e-8, "-2.5e-8"),  # repr: -2.5e-08
    (272.0, "272.0"),
    (277.25, "277.25"),
]


@pytest.mark.parametrize("x,want", SERDE_JSON + ZMIJ + LAYOUT)
def test_floats_print_as_serde_json_prints_them(x, want):
    assert _json.format_f64(x) == want
    assert float(want) == x, "the text reads back to the same f64"


def test_non_finite_floats_print_as_null():
    for x in (math.nan, math.inf, -math.inf):
        assert _json.format_f64(x) == "null"
        assert _json.dumps([x]) == "[null]"


def test_round_trip_over_many_doubles():
    # Every printed text must read back to the same bits, and must be no
    # longer than repr's digits (both are shortest round-trip).
    import random

    rng = random.Random(20261129)
    for _ in range(20_000):
        bits = rng.getrandbits(64)
        x = struct.unpack(">d", bits.to_bytes(8, "big"))[0]
        if not math.isfinite(x):
            continue
        s = _json.format_f64(x)
        assert struct.pack(">d", float(s)) == struct.pack(">d", x), (x, s)
        digits = lambda t: len(t.lstrip("-").split("e")[0].replace(".", "").strip("0"))  # noqa: E731
        assert digits(s) <= max(digits(repr(x)), 1), (x, s)


def test_strings_escape_as_serde_json_does():
    s = 'a"b\\c\n\t\r\x08\x0c\x01\x1f\x7fé '
    assert _json.quote(s) == '"a\\"b\\\\c\\n\\t\\r\\b\\f\\u0001\\u001f\x7fé "'
    assert _json.dumps({"k": [1, 2.0, "x", None, True]}) == '{"k":[1,2.0,"x",null,true]}'


CBOR_FLOATS = [
    (0.5, "f93800"),
    (280.0, "f95c60"),
    (0.25, "f93400"),
    (1.5, "f93e00"),
    (0.0, "f90000"),
    (-0.0, "f98000"),
    (65504.0, "f97bff"),
    (5.960464477539063e-08, "f90001"),  # 2**-24, the smallest f16 subnormal
    (2.0**-25, "fa33000000"),
    (65520.0, "fa477ff000"),
    (100000.0, "fa47c35000"),
    (3.4028234663852886e38, "fa7f7fffff"),
    (1.8, "fb3ffccccccccccccd"),
    (0.1, "fb3fb999999999999a"),
    (0.9, "fb3feccccccccccccd"),
    (1e300, "fb7e37e43c8800759c"),
    (math.inf, "f97c00"),
    (-math.inf, "f9fc00"),
    (math.nan, "f97e00"),
]


@pytest.mark.parametrize("x,want", CBOR_FLOATS)
def test_cbor_floats_take_the_shortest_lossless_width(x, want):
    assert _cbor.encode(x).hex() == want


CBOR_INTS = [
    (0, "00"),
    (23, "17"),
    (24, "1818"),
    (255, "18ff"),
    (256, "190100"),
    (65535, "19ffff"),
    (65536, "1a00010000"),
    (2**32 - 1, "1affffffff"),
    (2**32, "1b0000000100000000"),
    (2**64 - 1, "1bffffffffffffffff"),
    (-1, "20"),
    (-24, "37"),
    (-25, "3818"),
    (-(2**63), "3b7fffffffffffffff"),
]


@pytest.mark.parametrize("n,want", CBOR_INTS)
def test_cbor_integers_take_the_minimal_head(n, want):
    assert _cbor.encode(n).hex() == want


def test_cbor_maps_keep_their_order():
    # serde writes struct fields in declaration order, never sorted.
    assert _cbor.encode({"v": 1, "a": "x"}).hex() == "a261760161616178"
    assert _cbor.encode({"a": "x", "v": 1}).hex() == "a261616178617601"
    assert _cbor.encode(["a" * 24]).hex() == "817818" + "61" * 24


def test_half_conversion_matches_a_bit_exact_reference():
    # Every f16 converts to the f64 it names and back to itself.
    for h in range(0x10000):
        bits = _cbor.f64_bits_from_f16(h)
        if (h & 0x7C00) == 0x7C00 and (h & 0x3FF):
            continue  # NaN payloads: covered by the canonical NaN case above
        x = struct.unpack(">d", bits.to_bytes(8, "big"))[0]
        assert struct.unpack(">e", h.to_bytes(2, "big"))[0] == x or (x != x)
        assert _cbor.f16_from_f64_bits(bits) == h
