"""The anchored message, the RFC 3161 request, and the strict response reader.

Ports of `crates/emem-rlvr/tests/anchor_vectors.rs` and the unit tests of
`anchor.rs` and `der.rs`. The three responses, from DigiCert, Sectigo and
FreeTSA, stamp the SHA-256 of `vectors/rlvr/anchored.txt` and were requested
on 2026-11-29 with `openssl ts -query -data anchored.txt -sha256 -cert
-no_nonce`.
"""

from __future__ import annotations

import pathlib

import pytest

from ememdev.rlvr import _der as der
from ememdev.rlvr.anchor import (
    AnchorError,
    check,
    days_from_civil,
    generalized_time_unix,
    imprint,
    message,
    parse_response,
    request,
)

V = pathlib.Path(__file__).parent / "vectors" / "rlvr"
ANCHORED = (V / "anchored.txt").read_bytes()


def stamped() -> bytes:
    return imprint(ANCHORED)


def test_the_anchored_message_holds_no_clock_of_ours():
    assert message("cuwnemt7abc", 1_234_567, "rootb32") == (
        "emem.anchor.v1\nlog cuwnemt7abc\nsize 1234567\nroot rootb32\n"
    )


def test_version_2_adds_the_sha256_twin_as_rust_writes_it():
    from ememdev.rlvr.anchor import message_v2

    # The same bytes crates/emem-rlvr/src/anchor.rs pins in
    # version_2_adds_the_twin_and_leaves_version_1_alone.
    assert message_v2("cuwnemt7abc", 1_234_567, "rootb32", bytes(32), "emem.dev/v1/log/sha256") == (
        "emem.anchor.v2\nlog cuwnemt7abc\nsize 1234567\nroot rootb32\n"
        "sha256 AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=\norigin emem.dev/v1/log/sha256\n"
    )


def test_the_request_is_byte_identical_to_openssl():
    openssl = (
        "30390201013031300d060960864801650304020105000420"
        "fa76222206c351c00fbc216de9b7bbf62b23b9c77cf81ef5cd9a7e2de0a19958"
        "0101ff"
    )
    assert request(stamped()).hex() == openssl


def test_a_nonce_is_a_positive_minimal_integer():
    r = request(stamped(), 0x80)
    assert r[-7:] == bytes([0x02, 0x02, 0x00, 0x80, 0x01, 0x01, 0xFF])
    assert r[1] == len(r) - 2


CASES = [
    ("digicert.tsr", "2.16.840.1.114412.7.1", "4c98774c8e71100c55c5678105df2ac7"),
    ("sectigo.tsr", "1.3.6.1.4.1.6449.2.1.1", "2bab6ed74cfc72588c0cced12b2d917a51ee161f"),
    ("freetsa.tsr", "1.2.3.4.1", "0acfc8cf"),
]


@pytest.mark.parametrize("name,policy,serial", CASES)
def test_each_authority_s_token_reads_back_its_time_and_our_hash(name, policy, serial):
    resp = (V / name).read_bytes()
    t = parse_response(resp)
    assert t.status == 0
    assert t.policy == policy
    assert t.hash_alg == "2.16.840.1.101.3.4.2.1"
    assert t.imprint == stamped()
    assert t.serial.hex().lstrip("0") == serial.lstrip("0")
    # openssl ts -reply -text: "Time stamp: Nov 29 12:36:37 2026 GMT".
    assert t.gen_time_unix == 1_795_955_797, t.gen_time
    assert t.nonce is None
    check(t, stamped(), None)
    assert resp.endswith(t.token_der)
    assert t.token_der[0] == 0x30


def test_a_token_for_other_bytes_or_without_our_nonce_is_refused():
    t = parse_response((V / "digicert.tsr").read_bytes())
    with pytest.raises(AnchorError.WrongImprint):
        check(t, imprint(b"other"), None)
    with pytest.raises(AnchorError.WrongNonce):
        check(t, stamped(), 7)
    import dataclasses

    with pytest.raises(AnchorError.WrongHash) as e:
        check(dataclasses.replace(t, hash_alg="1.3.14.3.2.26"), stamped(), None)
    assert str(e.value) == "the token stamps with 1.3.14.3.2.26, not sha256"


def test_a_cut_or_refused_response_fails_cleanly():
    full = (V / "sectigo.tsr").read_bytes()
    for cut in (0, 1, 2, 10, len(full) // 2, len(full) - 1):
        with pytest.raises(AnchorError):
            parse_response(full[:cut])
    with pytest.raises(AnchorError.Refused) as e:
        parse_response(bytes([0x30, 0x05, 0x30, 0x03, 0x02, 0x01, 0x02]))
    assert e.value == AnchorError.Refused(2)
    assert str(e.value) == "the authority refused the request (PKIStatus 2)"
    with pytest.raises(AnchorError.NotATimeStamp):
        parse_response(bytes([0x30, 0x05, 0x30, 0x03, 0x02, 0x01, 0x00]))
    # Granted with modifications (status 1) is still read.
    with pytest.raises(AnchorError.NotATimeStamp):
        parse_response(bytes([0x30, 0x05, 0x30, 0x03, 0x02, 0x01, 0x01]))


def _with_outer_length_form(resp: bytes) -> bytes:
    """The same response with its outer length rewritten in a longer form."""
    t = der.read(resp)
    n = len(t.content)
    return bytes([0x30, 0x84]) + n.to_bytes(4, "big") + t.content


def test_ber_forms_are_refused_in_a_real_response():
    full = (V / "digicert.tsr").read_bytes()
    assert parse_response(full).gen_time_unix == 1_795_955_797
    with pytest.raises(AnchorError.Der) as e:
        parse_response(_with_outer_length_form(full))
    assert e.value.why == "length not minimal"
    indefinite = bytes([0x30, 0x80]) + der.read(full).content + b"\x00\x00"
    with pytest.raises(AnchorError.Der) as e:
        parse_response(indefinite)
    assert e.value.why == "indefinite length"
    with pytest.raises(AnchorError.Der) as e:
        parse_response(bytes([0x3F]) + full[1:])
    assert e.value.why == "high tag number"


def test_a_reader_refuses_what_der_forbids():
    for bad, why in [
        (bytes([0x30, 0x80, 0x00, 0x00]), "indefinite length"),
        (bytes([0x30, 0x05, 0x01]), "length past end"),
        (bytes([0x30, 0x81, 0x05, 1, 2, 3, 4, 5]), "length not minimal"),
        (bytes([0x30, 0x82, 0x00, 0x80]) + bytes(0x80), "length not minimal"),
        (bytes([0x30, 0x85, 0, 0, 0, 0, 1]), "length too long"),
        (bytes([0x1F, 0x01, 0x00]), "high tag number"),
        (b"", "empty input"),
        (bytes([0x30]), "no length"),
    ]:
        with pytest.raises(AnchorError.Der) as e:
            der.read(bad)
        assert e.value.why == why, bad.hex()
    t = der.read(bytes([0x04, 0x02, 0xAA, 0xBB, 0x05, 0x00]))
    assert (t.tag, t.content, t.rest) == (0x04, bytes([0xAA, 0xBB]), bytes([0x05, 0x00]))
    with pytest.raises(AnchorError.Der) as e:
        der.expect(bytes([0x31, 0x00]), 0x30, "thing")
    assert e.value.why == "thing: tag 0x31, expected 0x30"


def test_oids_read_as_dotted_text():
    assert der.oid_text(bytes([0x60, 0x86, 0x48, 0x01, 0x65, 0x03, 0x04, 0x02, 0x01])) == "2.16.840.1.101.3.4.2.1"
    assert (
        der.oid_text(bytes([0x2A, 0x86, 0x48, 0x86, 0xF7, 0x0D, 0x01, 0x09, 0x10, 0x01, 0x04]))
        == "1.2.840.113549.1.9.16.1.4"
    )
    assert der.oid_text(bytes([0x2A, 0x03, 0x04, 0x01])) == "1.2.3.4.1"
    assert der.oid_text(bytes([0x27])) == "0.39"
    assert der.oid_text(bytes([0x50])) == "2.0"
    for bad in (bytes([0x2A, 0x86]), b"", bytes([0x2A, 0x80, 0x01])):
        with pytest.raises(AnchorError.Der):
            der.oid_text(bad)
    with pytest.raises(AnchorError.Der) as e:
        der.oid_text(bytes([0xFF] * 10 + [0x01]))
    assert e.value.why == "OID arc too large"


def test_integers_are_minimal_and_never_negative():
    assert der.uint_content(0) == bytes([0])
    assert der.uint_content(0x7F) == bytes([0x7F])
    assert der.uint_content(0x80) == bytes([0, 0x80])
    assert der.uint_content(0x0100) == bytes([0x01, 0x00])
    assert der.uint_content(2**64 - 1) == bytes([0] + [0xFF] * 8)


def test_status_integers_out_of_range_are_refused():
    for status, why in [
        (b"", "INTEGER out of range"),
        (bytes([0x80]), "negative INTEGER"),
        (bytes([1] * 9), "INTEGER out of range"),
        (bytes([1] * 10), "INTEGER out of range"),
    ]:
        inner = bytes([0x02, len(status)]) + status
        info = bytes([0x30, len(inner)]) + inner
        resp = bytes([0x30, len(info)]) + info
        with pytest.raises(AnchorError.Der) as e:
            parse_response(resp)
        assert e.value.why == why


def test_generalized_time_reads_to_unix_seconds():
    # date -u -d '2026-11-29 12:36:37' +%s
    assert generalized_time_unix("20261129123637Z") == 1_795_955_797
    assert generalized_time_unix("20261129123637.5Z") == 1_795_955_797
    assert generalized_time_unix("19700101000000Z") == 0
    assert generalized_time_unix("20240229235959Z") == 1_709_251_199
    for bad in (
        "20261129123637",
        "20261329123637Z",
        "20230229000000Z",
        "2026112912363Z",
        "20261129123637.Z",
        "20261129123637+0100",
        "20261129123660Z",
        "2026112912363xZ",
        "20261129123637.5aZ",
    ):
        with pytest.raises(AnchorError.BadTime):
            generalized_time_unix(bad)
    assert str(AnchorError.BadTime("x\n")) == 'unreadable genTime "x\\n"'


def test_days_from_civil_matches_the_epoch():
    assert days_from_civil(1970, 1, 1) == 0
    assert days_from_civil(1969, 12, 31) == -1
    assert days_from_civil(2000, 3, 1) == 11_017
    assert days_from_civil(2026, 12, 5) == 20_792
