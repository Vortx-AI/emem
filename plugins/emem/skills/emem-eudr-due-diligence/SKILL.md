---
name: emem-eudr-due-diligence
description: Produces a signed, Annex II shaped Due Diligence Statement under the EU Deforestation Regulation (EU 2023/1115) for one or more production plots. It says what it proves and what it leaves to the operator. It checks each plot against the JRC GFC2020 forest baseline and the Hansen Global Forest Change loss year at the 2020-12-31 cut-off. It cross-checks JRC TMF and grades how well the inputs support the verdict. Use when someone asks if a cocoa, coffee, soy, palm, rubber, cattle or wood plot is deforestation-free. Also use it for per-cell evidence for an Article 12 record.
---

# emem-eudr-due-diligence

| | |
|---|---|
| Use it when | A supplier, importer or auditor asks if a plot of an EUDR commodity is deforestation-free, or needs per-cell evidence for an Article 12 record. |
| You need | For each plot: a GeoJSON geometry, the country of production (ISO 3166-1 alpha-3), the HS code and the quantity in kg. Reads need a free emem account: the connection signs you in, and the tools need no key. Verifying a receipt needs no account. |
| You get | A verdict for each plot and for the statement, a TRACES NT shaped envelope, one signed fact for each plot (or for each cell on the sampled method), and an Ed25519 receipt. |
| Calls | `POST /v1/eudr_dds` (MCP `emem_eudr_dds`). To warm a cold plot first: `POST /v1/locate`, `POST /v1/recall`. |

> **Network use.** The commands in this skill send JSON to `https://emem.dev` and receive JSON from it. `https://emem.dev` is the service that the MCP server of the plugin connects to. The commands do not execute what they download. This skill ships no scripts. Its commands read no environment variable, key file or other local credential. The only local files that they read are files that an earlier step saved from `https://emem.dev`. **Use the emem tools.** They go through the signed-in connection and need no key. Use a REST route only when a step says that it has no tool, or when your client has no MCP. These answer without an account: the receipt check, the schema and content by its cid. The other routes need an account key, and the sandbox of a host can block `https://emem.dev`. Never ask the user to put a key in the chat. When you cannot call a route, leave that step out and say which one.

The endpoint tests each plot against the forest definition of the
Regulation: 10 % canopy, 0.5 ha and 5 m. It returns a signed envelope
that an operator can keep as evidence. It covers the geolocation and
deforestation parts of Annex II.

It does not cover legality (Article 9(1)(b)) or forest degradation
(Article 2(7)). The response says so in `legality_disclaimer` and
`degradation_disclaimer`. Give both to the user.

## Step 1: warm a cold plot

A cold plot can take minutes. It can also fail with
`source_fetch_failed`, which names the slow tile. To prevent this, read
the forest bands on one cell of the plot first.

Get the cell64 of the plot point. Send this body to
`POST https://emem.dev/v1/locate` and read `cell64` in the answer:

```json
{"lat": 6.8276, "lng": -5.5471}
```

This returned `defi.zb44d.zaedf.bujI` on 7 November 2026. Read the
three forest bands at that cell. Send this body to
`POST https://emem.dev/v1/recall`:

```json
{"cell": "defi.zb44d.zaedf.bujI", "bands": ["jrc_gfc2020.forest_2020", "forest_change.lossyear", "forest_change.treecover2000"]}
```

For each entry of `facts[]` in the answer, read `band`, `value` and
`unit`.

On 7 November 2026 it returned `jrc_gfc2020.forest_2020` 0,
`forest_change.lossyear` 0 and `forest_change.treecover2000` 20. The MCP
tools `emem_locate` and `emem_recall` take the same bodies.

For a Point, the statement samples one cell in a box that reaches
0.0001 degrees on each side of the point. That cell can be a neighbour
of the cell from `locate`. On 7 November 2026 the statement read
`defi.zb44d.zae9f.bujI`. The warm-up still helps, because it loads the
source tiles, and neighbour cells share them.

## Step 2: send the request

Send this body to `POST https://emem.dev/v1/eudr_dds` and save the
answer as `dds.json`:

```json
{
  "operator": {"name": "Example Cocoa Importer"},
  "plots": [{
    "plot_id": "CIV-001",
    "geometry_geojson": {"type": "Point", "coordinates": [-5.5471, 6.8276]},
    "country_of_production": "CIV",
    "commodity_hs": "180100",
    "quantity_kg": 1200
  }]
}
```

Allow up to 300 s for a cold plot. After step 1, this call answered in
less than 1 s on 7 November 2026.

Over MCP, call `emem_eudr_dds` with the same body. The plugin's MCP
server lists this tool. A long call over MCP can use a `task` param and poll `tasks/get`.

If a plot does not pass, or the statement is larger than one MCP reply
(about 24 KB), the statement comes in parts:

1. The first reply starts with the result. It lists every plot, failing
   plots first, with the reason and the token of the signed fact. It
   also says why the statement cannot be filed. Tell the user this first.
2. To read the statement itself, call `emem_eudr_dds` with the `next`
   value of the reply, without `plots`. Repeat until `next` is null. Each
   plot in the list names its part, so you can read one plot only.
3. If the reply says that the check still runs, call the tool with its
   `next` value. Do not send the plots again.

A part is not the statement. The server keeps the parts for 6 hours.

### Fields for each plot

| Field | Required | Value |
|---|---|---|
| `plot_id` | yes | Your own id for the plot. |
| `geometry_geojson` | yes | A Polygon for a plot of more than 4 ha, or for cattle. A Point for a plot of 4 ha or less (Article 2(28)). The endpoint also takes `{"bbox":[w,s,e,n]}`. |
| `country_of_production` | yes | ISO 3166-1 alpha-3, for example `CIV`. |
| `commodity_hs` | yes | HS-6 or longer. The endpoint checks it against Annex I. |
| `quantity_kg` | yes | The quantity in kg. |
| `request_visual_evidence` | no | `true` adds a Sentinel-2 NDVI and Sentinel-1 backscatter timeline for each year, with scene links. It adds upstream reads that can take minutes. |
| `plot_salt` | no | 32 hex characters. Signed facts carry `plot_commitment`, a salted hash of `plot_id`, never the id. Without it, the responder derives a stable salt from the id with a key only it holds. The answer returns the salt to you only. |

### Fields at the top level

| Field | Default | Value |
|---|---|---|
| `operator` | none | `{"name": ...}` for the envelope. |
| `cut_off_date` | `2020-12-31` | The deforestation cut-off. |
| `forest_baseline_override` | JRC with Hansen | `jrc_gfc2020_v4`, `hansen_only` or `both`. The endpoint still takes `jrc_gfc2020_v3`. |
| `method` | `raster` | `raster` reads every 10 m pixel of a polygon or bbox plot and signs one fact for the plot. When the JRC map does not answer, it counts 30 m Hansen pixels and `method_note` says so. `sampled` reads sampled cells and signs a fact for each cell and band. It stays for one release. |
| `forest_rule` | `jrc_only` | `jrc_only` takes forest from the JRC GFC2020 map, with Hansen only where JRC has no reading. `jrc_or_hansen` is the old rule (JRC or Hansen tree cover). |
| `max_cells_per_plot` | from the polygon area | The sample size for each plot on the `sampled` method. |
| `per_cell_detail` | `rows` | `rows` puts the per-cell rows in the response. `anchor` leaves them out and keeps `per_cell_rows_cid`. |
| `per_cell_offset` | none | Pages the per-cell rows. See step 4. |

The request schema is `EudrDdsReq` in the OpenAPI document at
`GET https://emem.dev/openapi.json`. The response schema is at
`GET https://emem.dev/v1/schemas/eudr_dds.json`.

## Step 3: read the response

```sh
jq '{verdict: .due_diligence_statement.verdict,
     signable: .traces_nt_envelope.statementOfComplianceSignable,
     review_required: .traces_nt_envelope.statementOfComplianceReviewRequired,
     baseline: .forest_baseline, datasets: .forest_baseline_dataset,
     plots: [.per_plot_results[] | {plot_id, verdict, failing_area_ha,
             support: .verdict_support.level, limits: .verdict_support.limits,
             tmf: .tmf_cross_check | {agreement, review_required, post_cutoff_loss}}]}' dds.json
```

### Plot verdicts

| Verdict | Meaning |
|---|---|
| `pass` | The maps show no forest loss after the cut-off on forest that stood at the cut-off. It is not a finding of compliance. |
| `fail` | Forest loss after the cut-off, over at least 0.5 ha. |
| `review` | Loss after the cut-off, over at least 0.5 ha, on land the JRC map calls non-forest. The map is not binding: confirm the land was in farm use before 2021. Do not file until then. |
| `not_in_scope` | The forest loss on the land came at or before the cut-off, so the land was not forest at the cut-off. |
| `indeterminate` | The inputs do not decide the verdict. |
| `below_mmu` | The failing area is less than the 0.5 ha floor. It counts as compliant. |

With `method: "raster"`, `plot_fact_token` names the one signed fact
that holds the plot's counts and areas. Put it in the Article 12 record.
`tools/verifiers/emem-eudr-due-diligence/verify_plot.py` in the emem
repository checks it against the plot's GeoJSON and recounts every pixel.
With `method: "sampled"`, `per_cell_verdicts` gives the signed fact cids
behind each cell.

### Other fields

| Field | What it tells you |
|---|---|
| `forest_baseline_dataset` | The name, version and source of each dataset that the endpoint read. Quote the versions from this field. |
| `forest_baseline` | The JRC version that the facts came from, for example `jrc_gfc2020_v4`. The fact derivations carry it too (`jrc_gfc2020_v4_pixel@1`). |
| `tmf_cross_check` | The JRC TMF deforestation year on each cell, compared with Hansen after the cut-off: `both`, `hansen_only`, `tmf_only`, `neither` and `agreement`. It does not change the verdict. A `tmf_only` loss sets `review_required: true`, because TMF often sees a clearance that started as degradation and that Hansen misses. |
| `verdict_support.level` | `strong`, `moderate` or `weak`. It shows how complete the inputs are. It is not a calibrated probability. Each shortfall is in `limits`. |
| `sampling_caveat` | Present for a Point plot. It says that one cell, about 9.5 m, stands for a plot of up to 4 ha. |
| `traces_nt_envelope` | The TRACES NT shaped statement. `ddsReferenceNumber` is an emem placeholder. TRACES NT issues the real number. |

These inputs set `verdict_support.level` (`verdict_support` in
`lib.rs`):

| Input | `strong` | `weak` |
|---|---|---|
| Cells with both the JRC baseline and the Hansen loss year | 95 % or more | less than 80 % |
| TMF agreement with Hansen, where TMF reads | 90 % or more | less than 70 % |
| Cells within 2 points of the 10 % canopy threshold | 10 % or less | more than 30 % |
| Sample spacing, for a plot of 0.5 ha or more | 71 m or less | more than 141 m |

A value between the two columns gives `moderate`. Three more cases give
`moderate`:

- The plot has one sample cell, for example a Point.
- The plot is less than 0.5 ha.
- TMF read no cell, and the plot is within 30 degrees of the equator.

### When the endpoint holds the statement for review

The endpoint holds the statement for review when one of these is true:

- A plot has `tmf_cross_check.review_required: true`.
- A plot has `verdict_support.level` `weak`.
- The JRC baseline was not available. `forest_baseline_computed` is then
  `hansen_only_jrc_unavailable`.
- The verdict is `pass` and JRC did not answer for some cells.

When Hansen alone decided part of the area, `forest_baseline_computed`
is `jrc_gfc2020+hansen_fill`, and `baseline_note` gives the share.

`statement_of_compliance_signable` at the top level and
`statementOfComplianceSignable` in the envelope use one rule, so they
always agree. Each is true only when the overall verdict is `pass` and
the endpoint does not hold the statement for review.

`statement_of_compliance_held_because` (in the envelope:
`statementOfComplianceHeldBecause`) lists each cause that applies. It is
empty when the statement is signable.

| Cause | Reason |
|---|---|
| `verdict_<label>` | The overall verdict is not `pass`. |
| `tmf_cross_check_review_required` | TMF saw a loss that Hansen did not see. |
| `verdict_support_weak` | One plot has `weak` support. |
| `jrc_baseline_unavailable_hansen_only` | JRC did not answer for some or all plots or cells of a `pass`. Hansen alone decided them. |
| `cut_off_date_not_2020_12_31` | The request named a cut-off year other than 2020. The declaration is about 31 December 2020 only. |
| `losses_below_mmu_add_up` | Losses below 0.5 ha on plots that touch are 0.5 ha or more together. |
| `plot_not_read_in_full` | A polygon or box plot was sampled (`method: "sampled"`, or the fallback `method_note` explains) with fewer than all its cells and fewer than one cell for each 100 m². `plot_read_in_full` in the plot says which. A Point plot is not held for this. |
| `producer_country_not_iso3166` | The producer country of a plot (`producer_country`, or else `country_of_production`) is empty or is not an ISO 3166 country. The entry is not changed. |

### Result on 7 November 2026

The Point plot in step 2 (cocoa, Côte d'Ivoire) returned this at
01:06 UTC. A second call at 03:31 UTC returned the same values:

```json
{"verdict": "pass", "signable": true, "review_required": false,
 "baseline": "jrc_gfc2020_v4",
 "datasets": [{"name": "JRC Global Forest Cover 2020", "version": "V4"},
              {"name": "Hansen Global Forest Change", "version": "v1.13 (2025)"}],
 "plots": [{"plot_id": "CIV-001", "verdict": "pass", "failing_area_ha": 0.0,
            "support": "moderate",
            "limits": [{"severity": "qualifies", "why": "one point sample: a clearance elsewhere on the plot is not seen"},
                       {"severity": "qualifies", "why": "the plot is 0.01 ha, under the 0.5 ha minimum mapping unit (Art. 2(4)), so no clearance of that size fits in it and none can fall between samples"}],
            "tmf": {"agreement": 1.0, "review_required": false,
                    "post_cutoff_loss": {"both": 0, "hansen_only": 0, "neither": 1, "tmf_only": 0}}}]}
```

The one cell read `jrc_forest_2020` 0, `hansen_treecover_2000` 20,
`hansen_lossyear` 0 and `jrc_tmf_deforestation_year` 0, with four fact
cids. The receipt signs five fact cids and verified. The `datasets`
lines above leave out the `source` URLs.

On 28 September 2026 the same plot first failed with
`source_fetch_failed` on a cold Hansen tile. A later call then answered
with support `strong`, while TMF read no cell. The code now lowers the
level to `moderate` for one sample cell and for an unread TMF in the
tropics.

## Step 4: verify and keep the evidence

The response has a signed `receipt` over the per-cell fact cids. On a
large plot the receipt signs only the first cids, sorted by cid. The
response then shows `receipt_fact_cids_capped` and
`receipt_fact_cids_total`.

Verify the receipt on the server. Build the body from the saved
answer:

```sh
jq -c '{receipt}' dds.json > verify_req.json
```

Send `verify_req.json` as the body of
`POST https://emem.dev/v1/verify_receipt`. Read `valid`,
`signature_valid` and `merkle_proof_valid` in the answer.

On 7 November 2026 all three were `true`. To verify offline, without
trust in the responder, use
[`emem-verify-receipt`](../emem-verify-receipt/SKILL.md).

The responder stores the facts of every sampled cell, also the cells
that the response does not show. `facts_computed` and `facts_persisted`
give the counts, for each plot and in total. Each fact cid in the
response resolves at `GET https://emem.dev/v1/facts/<cid>`, and so does
each cid behind `per_cell_rows_cid`.

### Per-cell rows

These rows exist on the `sampled` method only.

- `per_cell_detail: "anchor"` leaves out `per_cell_verdicts` and keeps
  `per_cell_rows_cid`. Ask again with `rows` to get the rows.
- Send `per_cell_offset` to page the rows in canonical order, one inline
  cap at a time. Follow `per_cell_next_offset` until it is `null`.
- `per_cell_rows_cid` is a BLAKE3 hex over one line for each sampled
  cell: `<cell>|<verdict>|<fact_cids joined by ,>` and a newline. Use
  the number in `verdict` (for example `1`), not the text in `label`.
  The joined pages give the same hash. On 7 November 2026 the hash of
  the one row in step 3 matched `per_cell_rows_cid`. The receipt does
  not sign this hash, but it signs the fact cids in it.
- `sampled_polygon_fraction` is the coverage (sampled area over polygon
  area). Do not use the number of rows as coverage.
- Without `per_cell_offset`, the rows over the cap are a sample: failing
  cells first, then the first of the other cells.

Keep the fact cids in the operator's record. To give them as one token,
`POST /v1/memory_bundle {"fact_cids":[...]}` returns an `emem:bundle:`
token. That call stores a record on the responder. For a lab
certificate or a land title in the same file, see
[`emem-document-evidence`](../emem-document-evidence/SKILL.md).

## Failures

| Response | Cause | What to do |
|---|---|---|
| `source_fetch_failed` | An upstream tile was slow or cold. The error names it. | Do step 1, then send the request again. |
| `review_required: true` | TMF saw a loss that Hansen did not see. | Read `tmf_cross_check.review_cells`. A person must look at those cells. |
| `verdict_support.level` `weak` | An input is incomplete. | Read `limits`. Send a Polygon or a larger `max_cells_per_plot`. |
| `annex_i_warnings` not empty | The HS code is not in Annex I. The endpoint still computes the verdict, but EUDR does not cover that commodity. | Check `commodity_hs`. |
| Plot `verdict` `indeterminate` with no cells | The geometry did not parse. | Check `geometry_geojson`. |

## What to tell the user

- The verdict, the `verdict_support.level` of each plot, and its
  `limits`.
- If the statement needs review, say why. Use `tmf_cross_check.review_cells`.
- For a Point plot: one cell, about 9.5 m, stands for a plot of up to
  4 ha. The `sampling_caveat` field says so.
- The statement does not assess legality or degradation.
- The obligations apply from 30 December 2026 for large and medium
  operators. The same date applies to micro and small operators for timber
  products that the EU Timber Regulation covered. For other micro and small
  operators they apply from 30 June 2027 (`regulation_status_note`).
  The cut-off date does not change.
