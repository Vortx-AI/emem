---
name: emem-field-signals
description: Answers agronomy questions about one farm field with signed evidence from emem. It gets the boundary polygons of the field. It checks for crop-residue burns over a date window (Sentinel-2 NBR and NDTI plus MODIS burned area). It sums actual evapotranspiration over a season (MODIS MOD16). It fetches a true-colour Sentinel-2 picture of the plot. Use when the user asks whether a field burned or how much water a crop used. Also use it for the look of a plot or its edges, when the user wants per-cell fact ids behind the answer.
---

# emem-field-signals

| | |
|---|---|
| Use it when | The user asks about one farm field: its edges, a residue burn, the crop water use, or the look of the plot. |
| You need | The field as a bounding box, a GeoJSON polygon or a list of cell64s. For burn and water, a date window of at most 400 days. Reads need a free emem account: the connection signs you in, and the tools need no key. Verifying a receipt needs no account. |
| You get | Field polygons with a licence, a burn verdict, an evapotranspiration total in mm, or a PNG. The burn, water and series answers also give the fact cids that they used and a signed `receipt`. |
| Calls | `POST /v1/field_boundaries`, `POST /v1/field_burn_scar`, `POST /v1/field_actual_et`, `GET /v1/scene.png`, `POST /v1/field_series`. |

> **Network use.** The commands in this skill send JSON to `https://emem.dev` and receive JSON from it. One step also receives an image. `https://emem.dev` is the service that the MCP server of the plugin connects to. The commands do not execute what they download. This skill ships no scripts. Its commands read no environment variable, key file or other local credential. The only local files that they read are files that an earlier step saved from `https://emem.dev`. This skill writes out every request body. **Use the emem tools.** They go through the signed-in connection and need no key. Use a REST route only when a step says that it has no tool, or when your client has no MCP. The other routes need an account key, and the sandbox of a host can block `https://emem.dev`. Never ask the user to put a key in the chat. When you cannot call a route, leave that step out and say which one.

## Pick the call

Each question is one call.

| Call | Answers | Signed receipt |
|---|---|---|
| `POST /v1/field_boundaries` (MCP `emem_field_boundaries`) | The field polygons inside a bbox or place, from Fields of The World (CC-BY-4.0). | No |
| `POST /v1/field_burn_scar` | Was residue burned between two dates: `burn`, `looks_burnt_or_freshly_worked`, `signal_only`, `no_burn` or `inconclusive`. | Yes |
| `POST /v1/field_actual_et` | Actual evapotranspiration over a window, in mm and m³/ha. | Yes |
| `GET /v1/scene.png?bbox=w,s,e,n` | A true-colour Sentinel-2 crop of the plot at native 10 m, up to 1024 px a side. | No. Response headers name the scene. |
| `POST /v1/field_series` (MCP `emem_field_series`) | An index over the field for each scene: `ndvi`, `ndwi`, `ndmi` (alias `lswi`), `evi`, or Sentinel-1 `vv`, `vh`, `vh_vv`. | Yes |

The MCP server of the plugin lists `emem_field_boundaries` and
`emem_field_series`. If a call answers `No such tool available`, ask the user to
reconnect emem: the connection lists it.

`field_burn_scar` and `field_actual_et` have no tool. They are REST routes
that need an account key. In a chat, answer what you can with
`emem_field_series` and say that these two were not run. The two routes
take the same body:

| Field | Meaning |
|---|---|
| `start`, `end` | Dates as YYYY-MM-DD. Both dates are in the window. The window is at most 400 days. |
| `geometry_geojson` | A GeoJSON Polygon or MultiPolygon, or `{"bbox":[w,s,e,n]}`. |
| `cells` | A list of cell64s. Use this in place of `geometry_geojson`. |
| `budget_ms` | The warm-up budget. The default is 25000 and the maximum is 300000. |
| `max_cells` | Burn scar only. The number of cells to sample. The default is 16, the range is 1 to 64. |

The warm-up fetches facts that the responder does not hold yet. When
the budget ends, the call answers from the stored facts. The warm-up
continues after the answer, so a retry can read more facts.

## Step 1: get the field edges

Send this body to `POST https://emem.dev/v1/field_boundaries`, or call
`emem_field_boundaries` with it:

```json
{"polygon_bbox": {"min_lat": 30.90, "max_lat": 30.903, "min_lng": 75.80, "max_lng": 75.804}, "clean": true}
```

Save the answer as `fields.json`. Then print a summary:

```sh
jq -c '{count, returned, license, overlap_after_m2: .synthesis.overlap_after_m2,
  fields: [.geojson.features[] | {area_m2: .properties.area_m2, centroid: .properties.cell64_centroid}]}' fields.json
```

A result over the MCP wire budget (about 24 KB) comes back slimmed.
The `_emem_truncation` field names what the server left out. To get
every polygon, use the REST route.

`clean: true` resolves overlapping and duplicate polygons. Then
`synthesis.overlap_after_m2` must be 0. A field that touches your bbox
comes back whole, so polygons extend past it. `tile_join` counts the
map-tile parts that were joined and the patches under 500 m² left out. `total_area_m2`
is the area of the whole fields, not of the bbox. Quote `license` and
`attribution` with any map.

On 7 November 2026 this call gave 19 input polygons and 17 output
polygons. It dropped 2 duplicates and resolved an overlap of 165,206 m²
to 0. This answer has no `receipt`. Each polygon has a `polygon_cid`
that identifies its outline.

## Step 2: check for a residue burn

Send this body to `POST https://emem.dev/v1/field_burn_scar`:

```json
{"geometry_geojson": {"bbox": [75.80, 30.90, 75.804, 30.903]}, "start": "2025-10-01", "end": "2025-11-30", "max_cells": 16}
```

Save the answer as `burn.json`. Then print a summary:

```sh
jq -c '{verdict, burn_events, events, observations}' burn.json
```

To check one field and not the full box, put a polygon from Step 1 in
`geometry_geojson` in place of the `bbox`.

The call reads the whole field. It takes every 20 m Sentinel-2 pixel
inside the field on each clear date, through the field series engine.
It signs one series for NBR and one for NDTI. Then it compares each pair
of clear dates. It does this for the field median and for each block of
the field map (`max_cells` sets about how many blocks). It uses three
sensors:

| Sensor | Fires when |
|---|---|
| NBR, (B8A - B12) / (B8A + B12) | The NBR drop (dNBR) is 0.2 or more. A drop alone can also be a harvest. |
| NDTI, (B11 - B12) / (B11 + B12) | The NDTI drop is 0.1 or more. A drop makes a fire likelier, but harvest or ploughing to bare soil can lower it too. |
| `modis.burned_area_monthly` | MCD64A1 marks a burn date in the pair. It is 500 m and monthly. |

The call does not read the stored `indices.ndti` band. That band is a
water turbidity index of B04 and B03 with the same name.

Each pair with a dNBR of 0.1 or more gets a verdict in
`cell_signals[]`, one for the field (`scope: "field"`) and one for each
block (`scope: "block"`). The verdict depends on
the number of sensors that agree: 0 is `no_burn`, 1 is
`single_sensor_signal`, 2 is `likely_burn`, 3 is
`high_confidence_burn`. The call does not compare pairs more
than 30 days apart.

The verdict for the field:

| Verdict | Meaning | What to say |
|---|---|---|
| `burn` | On one pair of dates both Sentinel-2 indices fell, on the field median or on `max(2, 10 %)` of the blocks clear on both dates, and MCD64A1 marks a burn date between them. `events[]` lists each event, with `confirmed: true`. | A burn, with the date and the series tokens. |
| `looks_burnt_or_freshly_worked` | An event of class `likely_burn`, with no MODIS burn date to confirm a fire (`confirmed: false`). Harvest and ploughing can look the same. | "Looks burnt or freshly worked". Never say "burnt". |
| `signal_only` | One sensor fired, but no event passed the test. | A signal for triage. It is not evidence. |
| `no_burn` | No sensor fired, with at least 2 clear dates over the field. | No burn signature found in the window. |
| `inconclusive` | Fewer than 2 clear Sentinel-2 dates over the field, or a series that could not be read. | Not enough clear imagery yet. Never say "no burning". |

`method` states the formulas and the pixels read, and `support` gives
the pixel count. `series` gives the token of each signed series, or the
reason it failed. For `inconclusive`, make the window wider, or retry.
CAMS smoke bands are in `sensors_not_evaluated` with the reason: they
are 0.4° model fields.

Before 14 November 2026 this call sampled 16 cells in the south of the
field. It read the stored `indices.ndti` band, which is a turbidity
index, and the stored `indices.nbr` band, which mixes 10 m and 20 m
pixels. Answers from before that date are not comparable.

## Step 3: get the crop water use

Send this body to `POST https://emem.dev/v1/field_actual_et`:

```json
{"geometry_geojson": {"bbox": [77.03, 32.57, 77.036, 32.573]}, "start": "2026-05-01", "end": "2026-06-30"}
```

Save the answer as `et.json`. Then print a summary:

```sh
jq -c '{verdict, et_mm, et_m3_per_ha, coverage, pixel_m,
  composites: [.composites[] | {composite_start, days_in_window, et_mm, fact_cid}]}' et.json
```

On 7 November 2026 this call gave `verdict: "complete"`, `et_mm: 148.04`,
`et_m3_per_ha: 1480.38` and `coverage: 1.0`. It used eight 8-day
composites, each with its `fact_cid`. The last composite counts 5 of
its 8 days.

| Verdict | Meaning |
|---|---|
| `complete` | Composites cover 90 % or more of the window. |
| `partial` | Composites cover less than 90 %. The sum counts only the covered days. It does not extrapolate. |
| `no_valid_composite` | Every date was read, and there is no composite. MOD16 gives this for urban, water and barren pixels, and for dates that it has not published yet. |
| `timed_out` | MODIS did not finish in `budget_ms`. This says nothing about the field. Ask again in a few minutes. |
| `read_failed` | The MODIS source failed. This says nothing about the field. Ask again later. |

The value is MOD16A2 at one 463 m pixel over the field centre. A field
smaller than the pixel shares it with its neighbours. The value is the
water that the field evaporated and transpired. It is not the
irrigation applied.

## Step 4: look at the plot

No MCP tool returns this picture. Send a GET to this URL and save the
answer as `plot.png`:

```text
https://emem.dev/v1/scene.png?bbox=75.80,30.90,75.804,30.903&datetime=2025-10-01/2025-10-31&max_cloud=30
```

Read the response headers `x-emem-scene-item-id`,
`x-emem-scene-datetime` and `x-emem-scene-cloud-cover`.

The PNG is a Sentinel-2 pass over the box at native 10 m. The
`x-emem-scene-item-id`, `x-emem-scene-datetime` and
`x-emem-scene-cloud-cover` headers name the scene. On 7 November 2026
this call gave a 39 x 34 px PNG from scene
`S2C_MSIL2A_20251028T053951_R005_T43REQ_20251028T084920`, 1.96 % cloud.

| Parameter | Meaning |
|---|---|
| `datetime` | An ISO-8601 interval such as `2025-10-01/2025-10-31`. |
| `at` | One date. The search looks back 7 days from it. |
| `max_cloud` | The highest scene cloud cover in percent. The default is 20. |

Without `datetime`, `at` or `max_cloud`, the responder searches recent
scenes and widens the search step by step. On 7 November 2026 that
default search for this box failed with HTTP 502
`scene_upstream_failed` ("no valid red pixels"). If you get this
error, set `datetime` and `max_cloud`.

If every search misses, the answer is HTTP 404 `no_clear_scene` with
the searches tried. The picture is a view, not a signed artifact. For
pixels that a third party can hash again, use
[`emem-field-tokens`](../emem-field-tokens/SKILL.md).

## Step 5: get an index for each scene

The signed record is public, in the open log and to anyone who holds the
token. With `geometry` it holds the outline as you sent it. With `fields` it
holds the exact box round the fields, each `id`, and a fingerprint of each
outline. Do not send an outline that must stay private.

Send this body to `POST https://emem.dev/v1/field_series`:

```json
{"bbox": [75.80, 30.90, 75.804, 30.903], "index": "ndvi", "start_date": "2025-10-01", "end_date": "2025-10-31"}
```

Save the answer as `series.json`. Then print one line for each scene:

```sh
jq -c '.rows[] | {date, mean, clear_fraction, quality, scene, scene_cloud_cover}' series.json
```

On 7 November 2026 this call gave 6 rows. The first row was
2025-10-08, mean NDVI 0.523, `clear_fraction` 1.0.

| Option | Meaning |
|---|---|
| `geometry` or `bbox` | The field. |
| `orbit` | Radar only. The relative orbit to read. Radar reads one orbit. |
| `fields: [{id, geometry}]` | Up to 500 fields in one window of at most 512 px a side. The answer adds a `suspect` column and `suspect_dates`. |
| `inner_buffer_m` | Drops pixels near the field edge. |
| `min_support_px` | The fewest pixels that a scene needs, 4 to 30. |

Radar rows have no `clear_fraction`. Their `mean` is the dB of the
mean linear power, with `se_db`, `pixel_enl`, `below_nesz_share` and
`bright_rejected`. On optical indices, a scene that both time
neighbours refute gets `quality: "suspect"` and a `scene_check`. The
trend does not use it.

## Verify and cite

The burn, water and series answers carry a `receipt` over the fact
cids that they used. Check it with
[`emem-verify-receipt`](../emem-verify-receipt/SKILL.md). Cite the
per-cell or per-composite `fact_cid` values, not the verdict alone.
`POST /v1/memory_bundle {"fact_cids":[...]}` collapses many cids into
one token, but it stores a record on the responder. For an EUDR
deforestation check on the same plot, see
[`emem-eudr-due-diligence`](../emem-eudr-due-diligence/SKILL.md).
