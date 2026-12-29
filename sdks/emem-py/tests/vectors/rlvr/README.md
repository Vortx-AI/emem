# RLVR test vectors

These files are the inputs of `tests/test_rlvr_*.py`. They are copies of the
vectors of the Rust crate `crates/emem-rlvr/tests/vectors/`, plus three CA
files for the signature check.

| file | source |
|---|---|
| `golden.json` | Written by `crates/emem-rlvr/tests/golden.rs`. |
| `golden_limits.json` | Written by `tests/test_rlvr_limits.py`; Rust reads it in `crates/emem-rlvr/tests/golden_limits.rs`. |
| `statement.json` | Written by `crates/emem-rlvr/tests/statement.rs`. |
| `anchored.txt` | The bytes the three responses below stamp. |
| `digicert.tsr`, `sectigo.tsr`, `freetsa.tsr` | RFC 3161 responses for the SHA-256 of `anchored.txt`, requested on 2026-11-29 with `openssl ts -query -data anchored.txt -sha256 -cert -no_nonce`. |
| `proof-12345.json` | `GET /v1/log/inclusion?leaf_index=12345` and `GET /v1/log/consistency?first=3487000&second=3487332` on emem.dev, 2026-11-29. |
| `anchor-3487000.txt` | The anchored message for log size 3,487,000. |
| `anchor-3487000.digicert.tsr` | DigiCert's response for `anchor-3487000.txt`. |
| `freetsa-cacert.pem` | FreeTSA's root certificate. |
| `tsa-roots.pem` | Two roots from a system CA bundle. |

## CA files

`freetsa-cacert.pem` was downloaded on 2026-11-29 from
https://freetsa.org/files/cacert.pem, over HTTPS. It is the self-signed
root `O=Free TSA, OU=Root CA, CN=www.freetsa.org`, valid from 2016-03-13 to
2041-03-07.

- SHA-256 of the file: `2151b61137ffa86bf664691ba67e7da0b19f98c758e3d228d5d8ebf27e044438`
- SHA-256 fingerprint of the certificate:
  `A6:37:9E:7C:EC:C0:5F:AA:3C:BF:07:60:13:D7:45:E3:27:BB:BA:A3:8C:0B:9A:F2:24:69:D4:70:1D:18:AA:BC`

`tsa-roots.pem` holds two certificates copied on 2026-11-29 from
`/etc/ssl/certs/ca-certificates.crt` on Ubuntu (the Mozilla root store).
The DigiCert and Sectigo tokens chain to them. They are pinned here so the
tests do not depend on the bundle of the machine they run on:

| certificate | SHA-256 fingerprint of the DER |
|---|---|
| `CN=DigiCert Trusted Root G4, OU=www.digicert.com, O=DigiCert Inc, C=US` | `552f7bdcf1a7af9e6ce672017f4f12abf77240c78e761ac203d1d9d20ac89988` |
| `CN=USERTrust RSA Certification Authority, O=The USERTRUST Network, L=Jersey City, ST=New Jersey, C=US` | `e793c9b02fd8aa13e21c31228accb08119643b749c898964b1746d46c3d4cbd2` |

`openssl ts -verify` accepted each token against the same CA files before
they were kept: DigiCert and Sectigo with `-CAfile
/etc/ssl/certs/ca-certificates.crt`, FreeTSA with `-CAfile
freetsa-cacert.pem`.

`result-public.json` is the proof part of a result emem.dev served for its own
house forecast on 25 December 2026 (`GET /v1/rlvr/result/<task>/<key>`).

`batch.json` holds three batches of private commitments (0, 1 and 500 of
them) with the paths of the first and the last. `tests/test_rlvr_batch.py`
builds it without the Rust code; `crates/emem-rlvr/tests/batch_vector.rs`
must reach the same bytes. Its random bytes are a fixed stream, for the
vector only.
