"""Check the authority's signature on an RFC 3161 token, in this process.

The responder runs the same check in Rust (`emem_rlvr::cms`) before it keeps
a token; this module lets anyone run it again offline. Without it a time
proof shows only that some bytes name a time: anyone can write a TSTInfo.
`verify_token` checks, with the `cryptography` package (the `signing`
extra):

1. the token's fields are what its signed bytes say;
2. the one signer's signed attributes: content-type is id-ct-TSTInfo, and
   message-digest is the digest of the TSTInfo under the signer's digest
   algorithm;
3. a signing-certificate attribute (ESSCertID or ESSCertIDv2) names the
   signer's certificate by its hash;
4. the signature over the signed attributes, with the key of the signer's
   certificate: RSA PKCS #1 v1.5, ECDSA, or Ed25519;
5. the signer's certificate is for time-stamping only (a critical extended
   key usage of id-kp-timeStamping), as openssl requires;
6. a TSA name in the TSTInfo, if there is one, is the signer's name;
7. the certificate chains to a certificate in the CA file you pass, each
   link's signature checked, each issuer a CA, every certificate valid at
   genTime (or at `at`). Every certificate in the CA file is trusted as an
   anchor, root or not (openssl needs `-partial_chain` for that); a root
   the token carries is never trusted unless the CA file holds it.

It does not check revocation (CRL or OCSP), certificate policies or name
constraints. `openssl ts -verify` does not check revocation by default
either.

The result is a `SignatureVerdict`. `ok` is True only when every check above
ran and passed. When a check cannot run here (no `cryptography`, an
algorithm this module does not implement such as RSASSA-PSS or SHA-1), the
state is "not_checked" and `ok` is False: never a pass for a check that did
not run. `verify_with_openssl` shells out to `openssl ts -verify` instead,
only when you call it.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import warnings
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

from . import _der as der
from .anchor import AnchorError, Token, _read_token

__all__ = ["SignatureVerdict", "verify_token", "verify_with_openssl"]

OID_TST_INFO = "1.2.840.113549.1.9.16.1.4"
OID_CONTENT_TYPE = "1.2.840.113549.1.9.3"
OID_MESSAGE_DIGEST = "1.2.840.113549.1.9.4"
OID_SIGNING_CERT = "1.2.840.113549.1.9.16.2.12"
OID_SIGNING_CERT_V2 = "1.2.840.113549.1.9.16.2.47"
OID_KP_TIME_STAMPING = "1.3.6.1.5.5.7.3.8"

_DIGESTS = {
    "2.16.840.1.101.3.4.2.1": "sha256",
    "2.16.840.1.101.3.4.2.2": "sha384",
    "2.16.840.1.101.3.4.2.3": "sha512",
    "2.16.840.1.101.3.4.2.4": "sha224",
}
_WEAK_DIGESTS = {"1.3.14.3.2.26": "sha1", "1.2.840.113549.2.5": "md5"}
_RSA_SIGS = {
    "1.2.840.113549.1.1.1",
    "1.2.840.113549.1.1.11",
    "1.2.840.113549.1.1.12",
    "1.2.840.113549.1.1.13",
    "1.2.840.113549.1.1.14",
}
_EC_SIGS = {
    "1.2.840.10045.2.1",
    "1.2.840.10045.4.3.1",
    "1.2.840.10045.4.3.2",
    "1.2.840.10045.4.3.3",
    "1.2.840.10045.4.3.4",
}
_ED25519 = "1.3.101.112"
_RSA_PSS = "1.2.840.113549.1.1.10"
_MAX_DEPTH = 8


@dataclass(frozen=True)
class SignatureVerdict:
    """The result of checking a token's signature, and never a claim that
    checking happened when it did not.

    state is "verified" (every check ran and passed), "invalid" (a check ran
    and failed) or "not_checked" (a check could not run here)."""

    ok: bool
    state: str
    why: str
    signer: Optional[str] = None
    """The signer certificate's subject, RFC 4514."""
    chain: Tuple[str, ...] = ()
    """Subjects from the signer to the trusted certificate."""
    digest: Optional[str] = None
    signature: Optional[str] = None
    checked_at: Optional[int] = None
    """The instant certificate validity was checked at, Unix seconds."""

    def __bool__(self) -> bool:
        return self.ok


class _Invalid(Exception):
    pass


class _NotChecked(Exception):
    pass


def _not_checked(why: str, **kw: Any) -> SignatureVerdict:
    return SignatureVerdict(False, "not_checked", why + "; the signature was not checked", **kw)


@dataclass
class _Cert:
    der: bytes
    obj: Any
    issuer_raw: bytes
    subject_raw: bytes
    serial_raw: bytes


def _tbs_names(cert_der: bytes) -> Tuple[bytes, bytes, bytes]:
    """The raw issuer, subject and serial of a certificate, read with the
    strict reader so names compare as their exact DER."""
    cert = der.expect(cert_der, der.SEQUENCE, "Certificate")
    tbs = der.expect(cert.content, der.SEQUENCE, "tbsCertificate")
    t = der.read(tbs.content)
    if t.tag == 0xA0:
        t = der.read(t.rest)
    if t.tag != der.INTEGER:
        raise AnchorError.Der("tbsCertificate: no serialNumber")
    serial = t
    sigalg = der.expect(serial.rest, der.SEQUENCE, "signature")
    issuer = der.expect(sigalg.rest, der.SEQUENCE, "issuer")
    validity = der.expect(issuer.rest, der.SEQUENCE, "validity")
    subject = der.expect(validity.rest, der.SEQUENCE, "subject")
    return der.raw(sigalg.rest, issuer), der.raw(validity.rest, subject), serial.content


def _load_cert(x509: Any, cert_der: bytes) -> Optional[_Cert]:
    try:
        with warnings.catch_warnings():
            # A system bundle can hold a root with a non-positive serial,
            # which cryptography warns about; it is not one we chain to here.
            warnings.simplefilter("ignore")
            obj = x509.load_der_x509_certificate(cert_der)
        issuer_raw, subject_raw, serial_raw = _tbs_names(cert_der)
    except Exception:
        return None
    return _Cert(cert_der, obj, issuer_raw, subject_raw, serial_raw)


def _load_ca_file(x509: Any, ca_file: Union[str, "os.PathLike[str]"]) -> List[_Cert]:
    with open(ca_file, "rb") as fh:
        data = fh.read()
    blocks = re.findall(rb"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----", data, re.S)
    out: List[_Cert] = []
    if not blocks:
        c = _load_cert(x509, data)
        return [c] if c else []
    from cryptography.hazmat.primitives.serialization import Encoding

    for b in blocks:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                obj = x509.load_pem_x509_certificate(b)
        except Exception:
            continue
        c = _load_cert(x509, obj.public_bytes(Encoding.DER))
        if c:
            out.append(c)
    return out


def _elements(content: bytes) -> List[Tuple[der.Tlv, bytes]]:
    out = []
    rest = content
    while rest:
        t = der.read(rest)
        out.append((t, der.raw(rest, t)))
        rest = t.rest
    return out


def _attributes(content: bytes) -> Dict[str, List[bytes]]:
    attrs: Dict[str, List[bytes]] = {}
    for t, _ in _elements(content):
        if t.tag != der.SEQUENCE:
            raise _Invalid("a signed attribute is not a SEQUENCE")
        oid = der.expect(t.content, der.OID, "attrType")
        values = der.expect(oid.rest, der.SET, "attrValues")
        name = der.oid_text(oid.content)
        if name in attrs:
            raise _Invalid(f"the signed attribute {name} appears twice")
        attrs[name] = [r for _, r in _elements(values.content)]
    return attrs


def _one(attrs: Dict[str, List[bytes]], oid: str, what: str) -> Optional[bytes]:
    v = attrs.get(oid)
    if v is None:
        return None
    if len(v) != 1:
        raise _Invalid(f"the {what} attribute holds {len(v)} values, not one")
    return v[0]


def _ess_matches(value: bytes, signer: _Cert, v2: bool) -> Optional[str]:
    """Why the first certificate id of a signing-certificate attribute does
    not name the signer, or None when it does."""
    seq = der.expect(value, der.SEQUENCE, "SigningCertificate")
    certs = der.expect(seq.content, der.SEQUENCE, "certs")
    if not certs.content:
        return "names no certificate"
    first = der.expect(certs.content, der.SEQUENCE, "ESSCertID")
    rest = first.content
    hash_name = "sha1"
    if v2:
        hash_name = "sha256"
        t = der.read(rest)
        if t.tag == der.SEQUENCE:
            alg = der.expect(t.content, der.OID, "hashAlgorithm")
            oid = der.oid_text(alg.content)
            if oid in _DIGESTS:
                hash_name = _DIGESTS[oid]
            elif oid in _WEAK_DIGESTS:
                hash_name = _WEAK_DIGESTS[oid]
            else:
                raise _NotChecked(f"the signing certificate is named by a hash this verifier does not know ({oid})")
            rest = t.rest
    cert_hash = der.expect(rest, der.OCTET_STRING, "certHash")
    if cert_hash.content != hashlib.new(hash_name, signer.der).digest():
        return f"names another certificate (its {hash_name} differs)"
    if cert_hash.rest:
        issuer_serial = der.expect(cert_hash.rest, der.SEQUENCE, "issuerSerial")
        names = der.expect(issuer_serial.content, der.SEQUENCE, "issuer")
        serial = der.expect(names.rest, der.INTEGER, "serialNumber")
        if int.from_bytes(serial.content, "big", signed=True) != int.from_bytes(
            signer.serial_raw, "big", signed=True
        ):
            return "names another serial number"
        for t, _ in _elements(names.content):
            if t.tag == 0xA4:
                name = der.expect(t.content, der.SEQUENCE, "directoryName")
                if der.raw(t.content, name) != signer.issuer_raw:
                    return "names another issuer"
    return None


def _ext(cert: Any, oid: Any) -> Any:
    from cryptography import x509

    try:
        return cert.extensions.get_extension_for_oid(oid)
    except x509.ExtensionNotFound:
        return None


def _unknown_critical(cert: Any) -> Optional[str]:
    from cryptography import x509

    for e in cert.extensions:
        if e.critical and isinstance(e.value, x509.UnrecognizedExtension):
            return e.oid.dotted_string
    return None


def _check_signer_usage(cert: Any) -> None:
    from cryptography.x509.oid import ExtensionOID

    eku = _ext(cert, ExtensionOID.EXTENDED_KEY_USAGE)
    if eku is None:
        raise _Invalid("the signer's certificate has no extended key usage, so it is not for time-stamping")
    purposes = [p.dotted_string for p in eku.value]
    if purposes != [OID_KP_TIME_STAMPING]:
        raise _Invalid(f"the signer's certificate is for {purposes}, not time-stamping alone")
    if not eku.critical:
        raise _Invalid("the signer's extended key usage is not critical, as RFC 3161 requires")
    ku = _ext(cert, ExtensionOID.KEY_USAGE)
    if ku is not None:
        k = ku.value
        others = [
            k.key_encipherment,
            k.data_encipherment,
            k.key_agreement,
            k.key_cert_sign,
            k.crl_sign,
        ]
        if any(others) or not (k.digital_signature or k.content_commitment):
            raise _Invalid("the signer's key usage allows more than signing")
    unknown = _unknown_critical(cert)
    if unknown:
        raise _Invalid(f"the signer's certificate has a critical extension this verifier does not know ({unknown})")


def _ts(dt: Any) -> int:
    import datetime as _dt

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_dt.timezone.utc)
    return int(dt.timestamp())


def _valid_at(cert: Any, at: int) -> bool:
    nb = getattr(cert, "not_valid_before_utc", None) or cert.not_valid_before
    na = getattr(cert, "not_valid_after_utc", None) or cert.not_valid_after
    return _ts(nb) <= at <= _ts(na)


def _is_ca(c: _Cert, below: int) -> Optional[str]:
    """Why `c` cannot issue a certificate with `below` CA certificates under
    it, or None when it can."""
    from cryptography import x509
    from cryptography.x509.oid import ExtensionOID

    cert = c.obj
    try:
        bc = _ext(cert, ExtensionOID.BASIC_CONSTRAINTS)
        ku = _ext(cert, ExtensionOID.KEY_USAGE)
        unknown = _unknown_critical(cert)
    except Exception as e:
        return f"its extensions do not parse ({type(e).__name__})"
    if bc is None:
        if not (cert.version == x509.Version.v1 and c.issuer_raw == c.subject_raw):
            return "it is not a CA (no basic constraints)"
    else:
        if not bc.value.ca:
            return "it is not a CA"
        if bc.value.path_length is not None and below > bc.value.path_length:
            return "the path is longer than its path length allows"
    if ku is not None and not ku.value.key_cert_sign:
        return "its key usage does not allow signing certificates"
    if unknown:
        return f"it has a critical extension this verifier does not know ({unknown})"
    return None


def _issued_by(child: _Cert, parent: _Cert) -> bool:
    if child.issuer_raw != parent.subject_raw and child.obj.issuer != parent.obj.subject:
        return False
    try:
        child.obj.verify_directly_issued_by(parent.obj)
        return True
    except Exception:
        return False


def _chain(leaf: _Cert, pool: Sequence[_Cert], anchors: Sequence[_Cert], at: int, why: List[str]) -> Optional[List[_Cert]]:
    anchor_ders = {a.der for a in anchors}

    def walk(c: _Cert, depth: int, used: Tuple[bytes, ...]) -> Optional[List[_Cert]]:
        if not _valid_at(c.obj, at):
            why.append(f"{c.obj.subject.rfc4514_string()} is not valid at {at}")
            return None
        if depth >= _MAX_DEPTH:
            why.append("the chain is too long")
            return None
        # An issuer of `c` has `depth` CA certificates between it and the
        # signer: every one in the pool is non-self-issued (see below).
        for a in anchors:
            if a.der == c.der or not _issued_by(c, a):
                continue
            reason = _is_ca(a, depth)
            if reason:
                why.append(f"{a.obj.subject.rfc4514_string()}: {reason}")
                continue
            if not _valid_at(a.obj, at):
                why.append(f"{a.obj.subject.rfc4514_string()} is not valid at {at}")
                continue
            return [c, a]
        for p in pool:
            if p.der in used or p.der == c.der or p.der in anchor_ders:
                continue
            if p.issuer_raw == p.subject_raw:
                continue  # a root that is not in the CA file is no anchor
            if not _issued_by(c, p):
                continue
            reason = _is_ca(p, depth)
            if reason:
                why.append(f"{p.obj.subject.rfc4514_string()}: {reason}")
                continue
            sub = walk(p, depth + 1, used + (p.der,))
            if sub:
                return [c] + sub
        return None

    if leaf.der in anchor_ders:
        return [leaf]
    return walk(leaf, 0, (leaf.der,))


def verify_token(token: Token, ca_file: Union[str, "os.PathLike[str]"], *, at: Optional[int] = None) -> SignatureVerdict:
    """Check the authority's signature on `token` (from
    `anchor.parse_response`) and its certificate chain to a certificate in
    `ca_file` (PEM, one or more certificates). Certificates must be valid at
    `at` (Unix seconds), by default the token's genTime. Never raises."""
    try:
        from cryptography import x509
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa
    except Exception:
        return _not_checked("the `cryptography` package is not installed (pip install 'ememdev[signing]')")
    if not hasattr(x509.Certificate, "verify_directly_issued_by"):
        return _not_checked("this `cryptography` is older than 40 and cannot check a certificate's issuer")
    if not isinstance(token, Token):
        return _not_checked("pass the Token that anchor.parse_response returned")
    when = token.gen_time_unix if at is None else int(at)
    try:
        anchors = _load_ca_file(x509, ca_file)
    except OSError as e:
        return _not_checked(f"cannot read the CA file ({e})")
    if not anchors:
        return _not_checked("the CA file holds no certificate this verifier can read")
    try:
        return _verify(token, anchors, when, x509, InvalidSignature, hashes, ec, ed25519, padding, rsa)
    except _NotChecked as e:
        return _not_checked(str(e), checked_at=when)
    except _Invalid as e:
        return SignatureVerdict(False, "invalid", str(e), checked_at=when)
    except AnchorError as e:
        return SignatureVerdict(False, "invalid", f"the token is not well-formed: {e}", checked_at=when)


def _verify(token: Token, anchors: List[_Cert], at: int, x509: Any, InvalidSignature: Any, hashes: Any, ec: Any, ed25519: Any, padding: Any, rsa: Any) -> SignatureVerdict:
    data = bytes(token.token_der)
    if _read_token(data, token.status) != token:
        raise _Invalid("the token's fields are not what its signed bytes say")

    ci = der.expect(data, der.SEQUENCE, "TimeStampToken")
    ctype = der.expect(ci.content, der.OID, "contentType")
    explicit = der.expect(ctype.rest, der.CTX0_CONSTRUCTED, "content [0]")
    sd = der.expect(explicit.content, der.SEQUENCE, "SignedData")
    version = der.expect(sd.content, der.INTEGER, "SignedData.version")
    digests = der.expect(version.rest, der.SET, "digestAlgorithms")
    encap = der.expect(digests.rest, der.SEQUENCE, "encapContentInfo")
    etype = der.expect(encap.content, der.OID, "eContentType")
    econtent = der.expect(etype.rest, der.CTX0_CONSTRUCTED, "eContent [0]")
    tst_der = der.expect(econtent.content, der.OCTET_STRING, "eContent").content

    pool: List[_Cert] = []
    t = der.read(encap.rest)
    if t.tag == 0xA0:
        for c, raw in _elements(t.content):
            if c.tag == der.SEQUENCE:
                loaded = _load_cert(x509, raw)
                if loaded:
                    pool.append(loaded)
        t = der.read(t.rest)
    if t.tag == 0xA1:
        t = der.read(t.rest)
    if t.tag != der.SET:
        raise _Invalid("the SignedData has no signerInfos")
    signers = _elements(t.content)
    if len(signers) != 1:
        raise _Invalid(f"a time-stamp token has exactly one signer; this one has {len(signers)}")
    si = der.expect(signers[0][1], der.SEQUENCE, "SignerInfo")
    si_version = der.expect(si.content, der.INTEGER, "SignerInfo.version")
    sid = der.read(si_version.rest)
    by_name: Optional[Tuple[bytes, bytes]] = None
    by_ski: Optional[bytes] = None
    if sid.tag == der.SEQUENCE:
        issuer = der.expect(sid.content, der.SEQUENCE, "issuer")
        serial = der.expect(issuer.rest, der.INTEGER, "serialNumber")
        by_name = (der.raw(sid.content, issuer), serial.content)
    elif sid.tag == 0x80:
        by_ski = sid.content
    else:
        raise _Invalid("the signer is named in a form CMS does not define")
    dig = der.expect(sid.rest, der.SEQUENCE, "digestAlgorithm")
    dig_oid = der.oid_text(der.expect(dig.content, der.OID, "digestAlgorithm").content)
    attrs_tlv = der.read(dig.rest)
    if attrs_tlv.tag != der.CTX0_CONSTRUCTED:
        raise _Invalid("the signer has no signed attributes, which RFC 3161 requires")
    signed_attrs = b"\x31" + der.raw(dig.rest, attrs_tlv)[1:]
    sigalg = der.expect(attrs_tlv.rest, der.SEQUENCE, "signatureAlgorithm")
    sig_oid = der.oid_text(der.expect(sigalg.content, der.OID, "signatureAlgorithm").content)
    signature = der.expect(sigalg.rest, der.OCTET_STRING, "signature").content

    if dig_oid in _WEAK_DIGESTS:
        raise _NotChecked(f"the signer digests with {_WEAK_DIGESTS[dig_oid]}, which this verifier does not accept")
    if dig_oid not in _DIGESTS:
        raise _NotChecked(f"the signer digests with {dig_oid}, which this verifier does not know")
    dig_name = _DIGESTS[dig_oid]

    attrs = _attributes(attrs_tlv.content)
    ct = _one(attrs, OID_CONTENT_TYPE, "content-type")
    if ct is None:
        raise _Invalid("the signed attributes carry no content-type")
    if der.oid_text(der.expect(ct, der.OID, "content-type").content) != OID_TST_INFO:
        raise _Invalid("the signed content-type is not id-ct-TSTInfo")
    md = _one(attrs, OID_MESSAGE_DIGEST, "message-digest")
    if md is None:
        raise _Invalid("the signed attributes carry no message-digest")
    if der.expect(md, der.OCTET_STRING, "message-digest").content != hashlib.new(dig_name, tst_der).digest():
        raise _Invalid(f"the signed message-digest is not the {dig_name} of the TSTInfo")

    candidates = pool + list(anchors)
    signer: Optional[_Cert] = None
    for c in candidates:
        if by_name is not None:
            if c.issuer_raw == by_name[0] and int.from_bytes(c.serial_raw, "big", signed=True) == int.from_bytes(
                by_name[1], "big", signed=True
            ):
                signer = c
                break
        else:
            from cryptography.x509.oid import ExtensionOID

            ski = _ext(c.obj, ExtensionOID.SUBJECT_KEY_IDENTIFIER)
            if ski is not None and ski.value.digest == by_ski:
                signer = c
                break
    if signer is None:
        raise _Invalid("the token does not carry the signer's certificate")
    signer_name = signer.obj.subject.rfc4514_string()

    ess = [(OID_SIGNING_CERT_V2, True), (OID_SIGNING_CERT, False)]
    present = [(oid, v2) for oid, v2 in ess if oid in attrs]
    if not present:
        raise _Invalid("no signing-certificate attribute names the signer's certificate")
    for oid, v2 in present:
        value = _one(attrs, oid, "signing-certificate")
        why = _ess_matches(value, signer, v2)  # type: ignore[arg-type]
        if why:
            raise _Invalid(f"the signing-certificate attribute {why}")

    hash_obj = {"sha256": hashes.SHA256, "sha384": hashes.SHA384, "sha512": hashes.SHA512, "sha224": hashes.SHA224}[dig_name]()
    key = signer.obj.public_key()
    try:
        if sig_oid in _RSA_SIGS:
            if not isinstance(key, rsa.RSAPublicKey):
                raise _Invalid("an RSA signature from a certificate whose key is not RSA")
            key.verify(signature, signed_attrs, padding.PKCS1v15(), hash_obj)
            sig_name = f"RSA PKCS#1 v1.5 with {dig_name}"
        elif sig_oid in _EC_SIGS:
            if not isinstance(key, ec.EllipticCurvePublicKey):
                raise _Invalid("an ECDSA signature from a certificate whose key is not EC")
            key.verify(signature, signed_attrs, ec.ECDSA(hash_obj))
            sig_name = f"ECDSA {key.curve.name} with {dig_name}"
        elif sig_oid == _ED25519:
            if not isinstance(key, ed25519.Ed25519PublicKey):
                raise _Invalid("an Ed25519 signature from a certificate whose key is not Ed25519")
            key.verify(signature, signed_attrs)
            sig_name = "Ed25519"
        elif sig_oid == _RSA_PSS:
            raise _NotChecked("the signature is RSASSA-PSS, which this verifier does not implement")
        else:
            raise _NotChecked(f"the signature algorithm {sig_oid} is one this verifier does not know")
    except InvalidSignature:
        raise _Invalid(f"the signature does not verify with the key of {signer_name}") from None

    _check_signer_usage(signer.obj)
    _check_tst(tst_der, signer)

    why: List[str] = []
    chain = _chain(signer, pool, anchors, at, why)
    if chain is None:
        detail = f" ({why[0]})" if why else ""
        raise _Invalid(f"{signer_name} does not chain to a certificate in the CA file{detail}")
    return SignatureVerdict(
        True,
        "verified",
        "the signed attributes bind the TSTInfo, the signature verifies with the signer's key, "
        "and the signer's certificate chains to the CA file",
        signer=signer_name,
        chain=tuple(c.obj.subject.rfc4514_string() for c in chain),
        digest=dig_name,
        signature=sig_name,
        checked_at=at,
    )


def _check_tst(tst_der: bytes, signer: _Cert) -> None:
    tst = der.expect(tst_der, der.SEQUENCE, "TSTInfo")
    version = der.expect(tst.content, der.INTEGER, "TSTInfo.version")
    if version.content != b"\x01":
        raise _Invalid("the TSTInfo is not version 1")
    rest = version.rest
    for _ in range(5):  # policy, messageImprint, serialNumber, genTime
        if not rest:
            break
        t = der.read(rest)
        rest = t.rest
        if t.tag == der.GENERALIZED_TIME:
            break
    while rest:
        t = der.read(rest)
        rest = t.rest
        if t.tag != 0xA0:
            continue
        name = der.read(t.content)
        if name.tag != 0xA4:
            raise _NotChecked("the token names its authority in a form this verifier does not compare")
        dn = der.expect(name.content, der.SEQUENCE, "directoryName")
        dn_raw = der.raw(name.content, dn)
        if dn_raw == signer.subject_raw:
            return
        from cryptography.x509 import DirectoryName, SubjectAlternativeName

        try:
            san = signer.obj.extensions.get_extension_for_class(SubjectAlternativeName).value
            for gn in san:
                if isinstance(gn, DirectoryName) and gn.value.public_bytes() == dn_raw:
                    return
        except Exception:
            pass
        raise _Invalid("the TSTInfo names an authority other than the signer")


def verify_with_openssl(
    token: Union[Token, bytes],
    data: bytes,
    ca_file: Union[str, "os.PathLike[str]"],
    *,
    openssl: str = "openssl",
    untrusted: Optional[Union[str, "os.PathLike[str]"]] = None,
    timeout: float = 60.0,
) -> SignatureVerdict:
    """Run `openssl ts -verify -data <data> -CAfile <ca_file>` on a Token or
    on the bytes of a whole TimeStampResp. openssl also checks the imprint
    against `data`, and checks certificate validity at the current time, not
    at genTime. Runs only when called; never raises."""
    exe = shutil.which(openssl)
    if exe is None:
        return _not_checked(f"no {openssl} executable on PATH")
    with tempfile.TemporaryDirectory() as tmp:
        data_path = os.path.join(tmp, "data")
        in_path = os.path.join(tmp, "in")
        with open(data_path, "wb") as fh:
            fh.write(bytes(data))
        with open(in_path, "wb") as fh:
            fh.write(bytes(token.token_der if isinstance(token, Token) else token))
        args = [exe, "ts", "-verify", "-data", data_path, "-in", in_path, "-CAfile", os.fspath(ca_file)]
        if isinstance(token, Token):
            args.append("-token_in")
        if untrusted is not None:
            args += ["-untrusted", os.fspath(untrusted)]
        try:
            p = subprocess.run(args, capture_output=True, timeout=timeout, check=False)
        except (OSError, subprocess.TimeoutExpired) as e:
            return _not_checked(f"openssl did not run ({e})")
    out = (p.stdout + b"\n" + p.stderr).decode("utf-8", "replace")
    if p.returncode == 0 and "Verification: OK" in out:
        return SignatureVerdict(True, "verified", "openssl ts -verify: Verification: OK")
    tail = " ".join(line.strip() for line in out.strip().splitlines()[-3:])
    return SignatureVerdict(False, "invalid", f"openssl ts -verify refused the token: {tail}")
