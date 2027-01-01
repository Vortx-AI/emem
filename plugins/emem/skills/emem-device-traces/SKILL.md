---
name: emem-device-traces
description: Reads and checks the signed activity records (OS traces) emem holds for devices such as robots, drones, satellites and sensor hosts. Lists enrolled devices and their assurance tier, and resolves an emem:trace token to its signed OS trace. Re-verifies the trace (segment chain, clocks, required layers, output binding, device signature). Reads the platform registry to say which hardware roots of trust emem admits. Use when a fact or claim is said to come from a device. Use when an agent receives an emem:trace or emem:attestation token. Also use when someone asks if a robot or satellite can prove what it ran. Read-only. It sends and receives JSON, runs nothing it receives, and says plainly what is roadmap.
---

# emem-device-traces

| | |
|---|---|
| Use it when | A fact is said to come from a device, or an agent receives an `emem:trace:` or `emem:attestation:` token. Also when someone asks if a robot can prove what it ran. |
| You need | An `emem:trace:` token, or nothing to list the devices. An emem account key for the three GET routes; resolving and checking a trace need none. |
| You get | The enrolled devices and their assurance tier, the signed trace record, and a verdict (`admit` or `reject`) with the reason for each failed check. |
| Calls | `GET /v1/devices`, `POST /v1/trace_resolve`, `POST /v1/trace_verify` (MCP `emem_trace_verify`), `GET /v1/device_platforms`, `GET /v1/trace_encodings`. |

> **Network use.** The calls in this skill send JSON to `https://emem.dev` and receive JSON from it. `https://emem.dev` is the service that the MCP server of the plugin connects to. An answer is saved as a JSON file only so that `jq` can print a summary of it or build the next body. Nothing received is run. A trace is data: a JSON list of event counts and hashes, not a program. **Use the emem tools.** They go through the signed-in connection and need no key. Use a REST route only when a step says that it has no tool, or when your client has no MCP. These answer without an account: `trace_resolve`, `trace_verify` and `enroll_verify`. The other routes need an account key, and the sandbox of a host can block `https://emem.dev`. Never ask the user to put a key in the chat. When you cannot call a route, leave that step out and say which one.

A device can sign more than a reading. It can also sign a trace of
what its operating system did while it made the reading. The trace
records scheduler, memory, storage and network activity in fixed
windows. Each segment links to the one before it, and the trace binds
the outputs that the device emitted. emem stores these records as
`emem.os_trace.v1` and names them `emem:trace:<cid>`.

## What ships and what does not

The verifier side is live. The platform registry lists hardware roots of trust (TPM, DICE, TDX,
SEV-SNP, Secure Enclave, Android StrongBox and others) as candidates
with provisional anchors. They admit no device yet.

emem has one enrolled device: the operator's own software-only Linux host.
Do not tell a user that their robot can enrol with hardware
attestation. That path ends in a rejection today.

Every device profile is a `candidate`. A candidate profile stores traces
and refuses facts, so an enrolled device writes traces, not readings. Do
not tell a user that a device wrote a fact to emem.

## Step 1: list the enrolled devices

```http
GET https://emem.dev/v1/devices
Authorization: Bearer <key, in the terminal of the user only>
```

No tool reads this route, and it needs an account key. Do not ask for a key
in the chat. Leave this step out and say so, or give the user the address:
they can call it in their own terminal with a key from
https://emem.dev/account/connect#keys.

Read `count`. For each entry of `devices[]`, read `device_key`,
`platform_id`, `profile_id`, `assurance`, `endorsed_by` and `traces`.

On 7 November 2026 this returned `count: 1`. The device has platform
`generic.linux-host`, profile `host.counters.v1`, assurance
`operator_endorsed` by `operator.vortx.v1`, and one trace.

| `assurance` | Meaning |
|---|---|
| `platform_attested` | A hardware anchor vouched for the device key. No device has this tier yet. |
| `operator_endorsed` | A software-only platform. An operator anchor vouched for the device key. |
| `operator_asserted` | The device presented no evidence. The operator enrolled it directly. |

## Step 2: resolve a trace token

Send this body to `POST https://emem.dev/v1/trace_resolve`:

```json
{"token": "emem:trace:mxyer5c2oxn4ud3xqbtnaxcxhdv4kkxiu67q32inbwxgpa7r3s6a"}
```

Save the answer as `trace.json`. Then print a summary:

```sh
jq -c '{resolved, profile: .trace.device.substrate_profile, outputs: .trace.outputs}' trace.json
jq -c '.trace.segments[] | {seq, layer, encoding, event_count}' trace.json
```

On 7 November 2026 the token resolved to profile `host.counters.v1`
with `outputs: []` and four `linux.ftrace.v1` segments:

| `seq` | `layer` | `event_count` |
|---|---|---|
| 0 | `scheduler` | 4744 |
| 1 | `memory` | 8382 |
| 2 | `storage` | 77 |
| 3 | `network` | 667 |

The answer also has `trace_cid`, `prev_trace_cid` and a `reverify`
string that names the call for step 3.

## Step 3: re-verify the trace

Send the record back with its profile. `jq` builds the body from the
saved answer:

```sh
jq -c '{trace: .trace, profile: .trace.device.substrate_profile}' trace.json > verify_req.json
```

The body has this shape, with the whole record from `trace.json` as
`trace`:

```json
{"trace": {"schema": "emem.os_trace.v1"}, "profile": "host.counters.v1"}
```

Send `verify_req.json` as the body of
`POST https://emem.dev/v1/trace_verify`. Save the answer as
`verdict.json`. Then print the result:

```sh
jq '{verdict, coverage: .report.coverage, reasons: .report.reasons}' verdict.json
```

On 7 November 2026 this returned `verdict: "admit"`, all four
required layers in `coverage.present`, and no reasons.

Over MCP, call `emem_trace_verify` with the same object as its
arguments. The plugin's MCP server lists this tool, and `emem_tools`
returns its schema. No tool lists devices or resolves a trace
token. Step 2 is an open web address (`trace_resolve`) and needs no key.
Step 1 needs an account key, so start at step 2 when you hold a trace token.

To see a failure, change one count before you send the record:

```sh
jq -c '{trace: (.trace | .segments[2].event_count += 1), profile: .trace.device.substrate_profile}' trace.json > bad_req.json
```

Send `bad_req.json` as the body of
`POST https://emem.dev/v1/trace_verify`. Read `verdict` and
`report.reasons` in the answer.

On 7 November 2026 this returned `verdict: "reject"` with
`{"code":"chain_broken","seq":3}`. Each segment commits to the digest
of the segment before it. An edit to segment 2 changes its digest, so
the link in segment 3 breaks.

`trace_verify` stores nothing. Its answer has two parts. `report` is the
trace verifier, which checks these items:

- the schema and the profile
- the segment order and the digest chain
- clocks that increase inside the capture window
- the required layers, and duplicate digests
- the Merkle `trace_root` over the segment digests
- that the trace binds each output inside the window
- the Ed25519 signature of the device key (strict)

`gate` is the write gate's own checks: that the device key is enrolled
here, the profile it is enrolled under, stream continuity, that each
segment names a registered encoding that can capture its layer, the
device platform, and whether facts bound to the trace would be admitted.
The top-level `verdict` is `admit` only when both admit, which means the
gate would store the trace now. Read `report.reasons` and `gate.reasons`
for each failed check, for example `chain_broken`, `missing_layer`,
`output_unbound`, `signature_invalid`, `not_enrolled` or an encoding that
cannot capture its layer. The `gate.checks` entry for `facts` reads
`refused` under a candidate profile: the trace is admitted and its facts
would not be.

## What a verdict proves, and what it does not

| Claim | Proved by `admit` |
|---|---|
| Some key signed a trace that is internally consistent. | Yes. |
| The key is enrolled on this responder. | Yes, through `gate`. It does not say the device is real hardware: read `assurance` in `/v1/devices`. |
| A fact came from this execution. | Only if `outputs` names that fact's cid. A trace with `outputs: []` binds no facts. No public trace binds an output yet. |

Enrolment evidence (`emem.platform_attestation.v0`) is one endorser
signature, checked against a registered anchor. emem does not yet
parse certificate chains, TPM quotes, measurement matches or fresh
nonces. `POST /v1/enroll_verify` checks a piece of evidence and does
not store it. It returns HTTP 200 for any JSON body.

| Evidence | Answer |
|---|---|
| Parses as `emem.platform_attestation.v0` | `verdict`, a `report` with the reasons, `attestation_cid` and an `emem:attestation:` token. emem does not store the evidence, so the token does not resolve. |
| Does not parse, or names an unknown platform | `verdict: "reject"` and an `error` string. No token. |

For example, send this body to `POST https://emem.dev/v1/enroll_verify`:

```json
{"platform": "nvidia.jetson-orin", "attestation": {"schema": "emem.platform_attestation.v0"}}
```

On 7 November 2026 this returned `verdict: "reject"` with the error
``missing field `eat_profile` ``.

## Step 4: read the registries

```http
GET https://emem.dev/v1/device_platforms
Authorization: Bearer <key, in the terminal of the user only>
```

```http
GET https://emem.dev/v1/trace_encodings
Authorization: Bearer <key, in the terminal of the user only>
```

Like step 1, no tool reads these routes and they need an account key. Do
not ask for a key in the chat: leave the step out and say so, or give the
user the addresses.

In the platform registry, read `manifest_cid`. For each entry of
`registry.platforms[]`, read `id`, `status`, `root_of_trust`, and the
`id` and `provisional` of each entry of `trust_anchors[]`. In the
encoding registry, read `manifest_cid` and the `id` of each entry of
`registry.encodings[]`.

On 7 November 2026 the platform registry had 17 platforms, all with
status `candidate`. The only anchor that was not provisional was
`operator.vortx.v1` on `generic.linux-host` (`software_only`). Its
`manifest_cid` was
`gi6lw3ekbpd7soeperslxjgeljl6c3h7q6ngdcykfp2yucpcbsya`.

The encoding registry had 8 encodings: `linux.ftrace.v1`,
`linux.ebpf.raw`, `linux.hwmon.v1`, `zephyr.ctf.v1`, `ros2.bag.v2`,
`android.perfetto.v1`, `nvidia.nsys.v1` and `apple.os_signpost.v1`.
Its `manifest_cid` was
`fmyxah55fjr2vfzmktjdghutg37g2qdt2zmu7ub2dtgtpn64otga`.

Each registry is content-addressed. When you say what the registry admitted on
a date, cite the `manifest_cid` of that date.

## Related

For the design and the roadmap, see `docs/robots.md` in the emem
repository. For a fact that a device made, verify its receipt with
[`emem-verify-receipt`](../emem-verify-receipt/SKILL.md), as for any
other fact.
