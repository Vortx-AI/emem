"""Does the in-process check of an authority's signature accept the three
real tokens and refuse every forgery?

The CA files: `tsa-roots.pem` holds DigiCert Trusted Root G4 and USERTrust
RSA Certification Authority, copied from Ubuntu's
/etc/ssl/certs/ca-certificates.crt; `freetsa-cacert.pem` is FreeTSA's root
from https://freetsa.org/files/cacert.pem. See vectors/rlvr/README.md.
"""

from __future__ import annotations

import dataclasses
import os
import pathlib
import shutil

import pytest

try:
    import cryptography  # noqa: F401

    HAVE_CRYPTO = True
except ImportError:  # pragma: no cover
    HAVE_CRYPTO = False

if not HAVE_CRYPTO and os.environ.get("GITHUB_ACTIONS") == "true":
    raise RuntimeError("cryptography is missing in CI, so the TSA signature tests would be skipped")

pytestmark = pytest.mark.skipif(not HAVE_CRYPTO, reason="requires the `signing` extra")

from ememdev.rlvr import _der as der  # noqa: E402
from ememdev.rlvr.anchor import _read_token, parse_response  # noqa: E402
from ememdev.rlvr.tsa import verify_token, verify_with_openssl  # noqa: E402

V = pathlib.Path(__file__).parent / "vectors" / "rlvr"
ROOTS = V / "tsa-roots.pem"
FREETSA_CA = V / "freetsa-cacert.pem"
SYSTEM = pathlib.Path("/etc/ssl/certs/ca-certificates.crt")
ANCHORED = (V / "anchored.txt").read_bytes()

CASES = [
    ("digicert.tsr", ROOTS, "sha256", "RSA PKCS#1 v1.5 with sha256", "DigiCert SHA256 RSA4096 Timestamp Responder 2026 1"),
    ("sectigo.tsr", ROOTS, "sha384", "RSA PKCS#1 v1.5 with sha384", "Sectigo Public Time Stamping Signer R37"),
    ("freetsa.tsr", FREETSA_CA, "sha512", "ECDSA", "www.freetsa.org"),
    ("anchor-3487000.digicert.tsr", ROOTS, "sha256", "RSA PKCS#1 v1.5 with sha256", "Timestamp Responder 2026 1"),
]


def token(name: str):
    return parse_response((V / name).read_bytes())


@pytest.mark.parametrize("name,ca,digest,alg,signer", CASES)
def test_each_real_token_verifies_against_its_ca(name, ca, digest, alg, signer):
    v = verify_token(token(name), ca)
    assert v.ok and v.state == "verified", v.why
    assert bool(v) is True
    assert v.digest == digest
    assert v.signature.startswith(alg)
    assert signer in v.signer
    assert len(v.chain) >= 2
    assert v.checked_at == token(name).gen_time_unix


@pytest.mark.skipif(not SYSTEM.exists(), reason="no system CA bundle at this path")
@pytest.mark.parametrize("name", ["digicert.tsr", "sectigo.tsr", "anchor-3487000.digicert.tsr"])
def test_digicert_and_sectigo_chain_to_the_system_roots(name):
    v = verify_token(token(name), SYSTEM)
    assert v.ok, v.why


@pytest.mark.skipif(not SYSTEM.exists(), reason="no system CA bundle at this path")
def test_freetsa_does_not_chain_to_the_system_roots():
    v = verify_token(token("freetsa.tsr"), SYSTEM)
    assert not v.ok and v.state == "invalid"
    assert "does not chain" in v.why


def test_a_token_does_not_chain_to_another_authority_s_ca():
    v = verify_token(token("digicert.tsr"), FREETSA_CA)
    assert not v.ok and v.state == "invalid"
    v = verify_token(token("freetsa.tsr"), ROOTS)
    assert not v.ok and v.state == "invalid"


def _signature_span(token_der: bytes):
    """(start, end) of the signature octets of the token's one signer."""
    ci = der.expect(token_der, der.SEQUENCE, "")
    ctype = der.expect(ci.content, der.OID, "")
    explicit = der.expect(ctype.rest, 0xA0, "")
    sd = der.expect(explicit.content, der.SEQUENCE, "")
    t = der.read(sd.content)
    for _ in range(2):  # version, digestAlgorithms
        t = der.read(t.rest)
    t = der.read(t.rest)  # past encapContentInfo
    while t.tag != der.SET:
        t = der.read(t.rest)
    si = der.expect(t.content, der.SEQUENCE, "")
    x = der.read(si.content)  # version
    for _ in range(3):  # sid, digestAlgorithm, signedAttrs
        x = der.read(x.rest)
    x = der.read(x.rest)  # signatureAlgorithm
    sig = der.expect(x.rest, der.OCTET_STRING, "")
    return _span(token_der, sig.content)


def _span(whole: bytes, part: bytes):
    start = whole.find(part)
    assert start >= 0 and whole.find(part, start + 1) < 0, "the part occurs once"
    return start, start + len(part)


@pytest.mark.parametrize("name,ca", [("digicert.tsr", ROOTS), ("sectigo.tsr", ROOTS), ("freetsa.tsr", FREETSA_CA)])
def test_a_flipped_signature_byte_is_refused(name, ca):
    t = token(name)
    start, end = _signature_span(t.token_der)
    for at in (start, (start + end) // 2, end - 1):
        bad = bytearray(t.token_der)
        bad[at] ^= 0x01
        v = verify_token(dataclasses.replace(t, token_der=bytes(bad)), ca)
        assert not v.ok and v.state == "invalid", v.why
        assert "signature does not verify" in v.why


def _tst_span(token_der: bytes):
    ci = der.expect(token_der, der.SEQUENCE, "")
    ctype = der.expect(ci.content, der.OID, "")
    explicit = der.expect(ctype.rest, 0xA0, "")
    sd = der.expect(explicit.content, der.SEQUENCE, "")
    version = der.read(sd.content)
    digests = der.read(version.rest)
    encap = der.expect(digests.rest, der.SEQUENCE, "")
    etype = der.read(encap.content)
    econtent = der.read(etype.rest)
    octets = der.expect(econtent.content, der.OCTET_STRING, "")
    return _span(token_der, octets.content)


def test_a_changed_tstinfo_is_refused_even_with_matching_fields():
    t = token("digicert.tsr")
    start, end = _tst_span(t.token_der)
    tst = t.token_der[start:end]
    # Move genTime one second later: the fields still parse, and a Token read
    # from the changed bytes agrees with them, so only the signed digest can
    # catch it.
    i = tst.index(b"20261129123637Z")
    forged = bytearray(t.token_der)
    forged[start + i + 13] = ord("8")
    forged_token = _read_token(bytes(forged), 0)
    assert forged_token.gen_time_unix == t.gen_time_unix + 1
    v = verify_token(forged_token, ROOTS)
    assert not v.ok and v.state == "invalid"
    assert "message-digest" in v.why


def test_doctored_fields_are_refused():
    t = token("digicert.tsr")
    for change in (
        {"gen_time_unix": t.gen_time_unix - 3_600},
        {"imprint": bytes(32)},
        {"policy": "1.2.3"},
        {"nonce": b"\x01"},
    ):
        v = verify_token(dataclasses.replace(t, **change), ROOTS)
        assert not v.ok and v.state == "invalid", change
        assert "fields are not what its signed bytes say" in v.why


def test_certificates_must_be_valid_at_the_time_checked():
    t = token("digicert.tsr")
    v = verify_token(t, ROOTS, at=946_684_800)  # 2000-01-01
    assert not v.ok and v.state == "invalid"
    assert "not valid at" in v.why
    assert verify_token(t, ROOTS, at=t.gen_time_unix + 86_400).ok


def test_a_missing_or_empty_ca_file_is_not_a_pass(tmp_path):
    t = token("digicert.tsr")
    v = verify_token(t, tmp_path / "missing.pem")
    assert not v.ok and v.state == "not_checked"
    empty = tmp_path / "empty.pem"
    empty.write_text("")
    v = verify_token(t, empty)
    assert not v.ok and v.state == "not_checked"
    assert "was not checked" in v.why


def test_the_token_itself_is_never_trusted_for_its_own_root(tmp_path):
    # FreeTSA's token carries FreeTSA's root. A CA file without it must not
    # pass because the token brought the root along.
    unrelated = tmp_path / "roots.pem"
    unrelated.write_bytes(ROOTS.read_bytes())
    v = verify_token(token("freetsa.tsr"), unrelated)
    assert not v.ok


HAVE_OPENSSL = shutil.which("openssl") is not None


@pytest.mark.skipif(not HAVE_OPENSSL, reason="no openssl executable")
@pytest.mark.parametrize("name,ca", [("digicert.tsr", ROOTS), ("sectigo.tsr", ROOTS), ("freetsa.tsr", FREETSA_CA)])
def test_the_openssl_fallback_agrees(name, ca):
    t = token(name)
    assert verify_with_openssl(t, ANCHORED, ca).ok
    assert verify_with_openssl((V / name).read_bytes(), ANCHORED, ca).ok
    v = verify_with_openssl(t, b"other bytes", ca)
    assert not v.ok and v.state == "invalid"


def test_the_openssl_fallback_without_openssl_is_not_a_pass():
    v = verify_with_openssl(token("digicert.tsr"), ANCHORED, ROOTS, openssl="no-such-openssl-binary")
    assert not v.ok and v.state == "not_checked"
