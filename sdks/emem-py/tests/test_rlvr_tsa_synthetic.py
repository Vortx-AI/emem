"""Controls for the rules the three real tokens cannot exercise.

A real authority's token passes every rule, so a rule that never runs would
pass those tests too. Here a throwaway CA issues a time-stamping certificate
and the test builds tokens that break one rule each. The first test is the
control: the same builder with nothing broken must verify, or every refusal
below proves nothing.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import os

import pytest

try:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    HAVE_CRYPTO = True
except ImportError:  # pragma: no cover
    HAVE_CRYPTO = False

if not HAVE_CRYPTO and os.environ.get("GITHUB_ACTIONS") == "true":
    raise RuntimeError("cryptography is missing in CI, so the TSA rule controls would be skipped")

pytestmark = pytest.mark.skipif(not HAVE_CRYPTO, reason="requires the `signing` extra")

from ememdev.rlvr import _der as der  # noqa: E402
from ememdev.rlvr.anchor import imprint, parse_response  # noqa: E402
from ememdev.rlvr.tsa import verify_token  # noqa: E402

GEN_TIME = "20261129123637Z"
NOW = dt.datetime(2026, 11, 29, 12, 0, 0, tzinfo=dt.timezone.utc)


def tlv(tag: int, content: bytes) -> bytes:
    out = bytearray()
    der.push_tlv(out, tag, content)
    return bytes(out)


def seq(*parts: bytes) -> bytes:
    return tlv(0x30, b"".join(parts))


def set_(*parts: bytes) -> bytes:
    return tlv(0x31, b"".join(parts))


def oid(dotted: str) -> bytes:
    arcs = [int(a) for a in dotted.split(".")]
    body = bytearray([40 * arcs[0] + arcs[1]])
    for a in arcs[2:]:
        chunk = [a & 0x7F]
        a >>= 7
        while a:
            chunk.append(0x80 | (a & 0x7F))
            a >>= 7
        body += bytes(reversed(chunk))
    return tlv(0x06, bytes(body))


def integer(n: int) -> bytes:
    length = max(1, (n.bit_length() + 8) // 8)
    return tlv(0x02, n.to_bytes(length, "big", signed=True))


def alg(dotted: str) -> bytes:
    return seq(oid(dotted), b"\x05\x00")


SHA256 = "2.16.840.1.101.3.4.2.1"
SHA1 = "1.3.14.3.2.26"
ECDSA_SHA256 = "1.2.840.10045.4.3.2"
RSA_PSS = "1.2.840.113549.1.1.10"


def name(cn: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def make_ca(cn="Test Root", ca=True):
    key = ec.generate_private_key(ec.SECP256R1())
    cert = (
        x509.CertificateBuilder()
        .subject_name(name(cn))
        .issuer_name(name(cn))
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(NOW - dt.timedelta(days=30))
        .not_valid_after(NOW + dt.timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True
        )
        .sign(key, hashes.SHA256())
    )
    return key, cert


def make_tsa(ca_key, ca_cert, *, eku=(ExtendedKeyUsageOID.TIME_STAMPING,), eku_critical=True, cn="Test TSA"):
    key = ec.generate_private_key(ec.SECP256R1())
    b = (
        x509.CertificateBuilder()
        .subject_name(name(cn))
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(NOW - dt.timedelta(days=1))
        .not_valid_after(NOW + dt.timedelta(days=365))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
    )
    if eku is not None:
        b = b.add_extension(x509.ExtendedKeyUsage(list(eku)), critical=eku_critical)
    return key, b.sign(ca_key, hashes.SHA256())


def der_of(cert) -> bytes:
    from cryptography.hazmat.primitives.serialization import Encoding

    return cert.public_bytes(Encoding.DER)


def build(
    tsa_key,
    tsa_cert,
    chain_certs,
    *,
    data=b"anchored bytes",
    tsa_name=None,
    digest=SHA256,
    sig_alg=ECDSA_SHA256,
    content_type="1.2.840.113549.1.9.16.1.4",
    ess="v2",
    ess_cert=None,
    signers=1,
):
    """A TimeStampResp, broken in the one way the arguments say."""
    hashed = imprint(data)
    tst_fields = [
        integer(1),
        oid("1.2.3.4.1"),
        seq(alg(SHA256), tlv(0x04, hashed)),
        integer(12345),
        tlv(0x18, GEN_TIME.encode()),
    ]
    if tsa_name is not None:
        tst_fields.append(tlv(0xA0, tlv(0xA4, tsa_name.public_bytes())))
    tst = seq(*tst_fields)
    dname = {SHA256: "sha256", SHA1: "sha1"}[digest]
    attrs = [
        seq(oid("1.2.840.113549.1.9.3"), set_(oid(content_type))),
        seq(oid("1.2.840.113549.1.9.4"), set_(tlv(0x04, hashlib.new(dname, tst).digest()))),
    ]
    named = der_of(ess_cert or tsa_cert)
    if ess == "v2":
        ess_id = seq(tlv(0x04, hashlib.sha256(named).digest()))
        attrs.append(seq(oid("1.2.840.113549.1.9.16.2.47"), set_(seq(seq(ess_id)))))
    elif ess == "v1":
        ess_id = seq(tlv(0x04, hashlib.sha1(named).digest()))
        attrs.append(seq(oid("1.2.840.113549.1.9.16.2.12"), set_(seq(seq(ess_id)))))
    signed_attrs = b"".join(attrs)
    to_sign = set_(signed_attrs)
    sig_hash = hashes.SHA256() if digest == SHA256 else hashes.SHA1()
    signature = tsa_key.sign(to_sign, ec.ECDSA(sig_hash))
    sid = seq(tsa_cert.issuer.public_bytes(), integer(tsa_cert.serial_number))
    signer_info = seq(
        integer(1),
        sid,
        alg(digest),
        tlv(0xA0, signed_attrs),
        seq(oid(sig_alg)),
        tlv(0x04, signature),
    )
    certs = tlv(0xA0, b"".join(der_of(c) for c in [tsa_cert, *chain_certs]))
    signed_data = seq(
        integer(3),
        set_(alg(digest)),
        seq(oid("1.2.840.113549.1.9.16.1.4"), tlv(0xA0, tlv(0x04, tst))),
        certs,
        set_(*([signer_info] * signers)),
    )
    content_info = seq(oid("1.2.840.113549.1.7.2"), tlv(0xA0, signed_data))
    return seq(seq(integer(0)), content_info)


@pytest.fixture(scope="module")
def pki(tmp_path_factory):
    ca_key, ca_cert = make_ca()
    tsa_key, tsa_cert = make_tsa(ca_key, ca_cert)
    d = tmp_path_factory.mktemp("pki")
    ca_file = d / "ca.pem"
    from cryptography.hazmat.primitives.serialization import Encoding

    ca_file.write_bytes(ca_cert.public_bytes(Encoding.PEM))
    return {"ca_key": ca_key, "ca_cert": ca_cert, "tsa_key": tsa_key, "tsa_cert": tsa_cert, "ca_file": ca_file}


def check(resp: bytes, ca_file):
    return verify_token(parse_response(resp), ca_file)


def test_control_a_well_formed_token_verifies(pki):
    v = check(build(pki["tsa_key"], pki["tsa_cert"], []), pki["ca_file"])
    assert v.ok, v.why
    assert v.chain == ("CN=Test TSA", "CN=Test Root")
    v = check(build(pki["tsa_key"], pki["tsa_cert"], [], tsa_name=pki["tsa_cert"].subject), pki["ca_file"])
    assert v.ok, v.why
    v = check(build(pki["tsa_key"], pki["tsa_cert"], [], ess="v1"), pki["ca_file"])
    assert v.ok, v.why


def test_a_tsa_name_of_someone_else_is_refused(pki):
    v = check(build(pki["tsa_key"], pki["tsa_cert"], [], tsa_name=name("Someone Else")), pki["ca_file"])
    assert v.state == "invalid" and "authority other than the signer" in v.why


def test_a_certificate_not_for_time_stamping_is_refused(pki):
    for kw in (
        {"eku": None},
        {"eku_critical": False},
        {"eku": (ExtendedKeyUsageOID.TIME_STAMPING, ExtendedKeyUsageOID.SERVER_AUTH)},
        {"eku": (ExtendedKeyUsageOID.CODE_SIGNING,)},
    ):
        key, cert = make_tsa(pki["ca_key"], pki["ca_cert"], **kw)
        v = check(build(key, cert, []), pki["ca_file"])
        assert v.state == "invalid", kw
        assert "time-stamping" in v.why or "not critical" in v.why, v.why


def test_the_signing_certificate_attribute_is_required_and_checked(pki):
    v = check(build(pki["tsa_key"], pki["tsa_cert"], [], ess=None), pki["ca_file"])
    assert v.state == "invalid" and "signing-certificate" in v.why
    v = check(build(pki["tsa_key"], pki["tsa_cert"], [], ess_cert=pki["ca_cert"]), pki["ca_file"])
    assert v.state == "invalid" and "names another certificate" in v.why
    v = check(build(pki["tsa_key"], pki["tsa_cert"], [], ess="v1", ess_cert=pki["ca_cert"]), pki["ca_file"])
    assert v.state == "invalid" and "names another certificate" in v.why


def test_a_wrong_content_type_is_refused(pki):
    v = check(build(pki["tsa_key"], pki["tsa_cert"], [], content_type="1.2.840.113549.1.7.1"), pki["ca_file"])
    assert v.state == "invalid" and "content-type" in v.why


def test_a_token_has_exactly_one_signer(pki):
    v = check(build(pki["tsa_key"], pki["tsa_cert"], [], signers=2), pki["ca_file"])
    assert v.state == "invalid" and "exactly one signer" in v.why


def test_a_signer_key_from_outside_the_ca_is_refused(pki):
    other_key, other_ca = make_ca("Other Root")
    key, cert = make_tsa(other_key, other_ca)
    v = check(build(key, cert, [other_ca]), pki["ca_file"])
    assert v.state == "invalid" and "does not chain" in v.why


def test_an_issuer_that_is_not_a_ca_breaks_the_chain(pki):
    mid_key = ec.generate_private_key(ec.SECP256R1())
    mid = (
        x509.CertificateBuilder()
        .subject_name(name("Not A CA"))
        .issuer_name(pki["ca_cert"].subject)
        .public_key(mid_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(NOW - dt.timedelta(days=1))
        .not_valid_after(NOW + dt.timedelta(days=365))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(pki["ca_key"], hashes.SHA256())
    )
    key, cert = make_tsa(mid_key, mid)
    v = check(build(key, cert, [mid]), pki["ca_file"])
    assert v.state == "invalid" and "does not chain" in v.why
    assert "not a CA" in v.why


def test_sha1_and_pss_are_not_checked_and_never_pass(pki):
    v = check(build(pki["tsa_key"], pki["tsa_cert"], [], digest=SHA1), pki["ca_file"])
    assert not v.ok and v.state == "not_checked" and "sha1" in v.why
    v = check(build(pki["tsa_key"], pki["tsa_cert"], [], sig_alg=RSA_PSS), pki["ca_file"])
    assert not v.ok and v.state == "not_checked" and "RSASSA-PSS" in v.why
