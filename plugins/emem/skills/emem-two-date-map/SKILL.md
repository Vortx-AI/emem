---
name: emem-two-date-map
description: Builds a small local web map of one place on two dates, with what changed between them, from signed emem satellite fields. Use when the user wants a running map, a before-and-after view, or a page that shows change in water or plants, and wants each value to be checkable. Writes plain HTML and JavaScript that reads emem's open token routes, checks the hash of each file before it draws it, and holds no key. Calls go through your signed-in emem connection.
---

# emem-two-date-map

| | |
|---|---|
| Use it when | The user wants a map that runs on their machine and shows what changed at a place between two dates. |
| You need | A place, two dates, and an interest: water or plants. The MCP connection signs you in. |
| You get | A folder with a page, a script and `data.json`. The page needs no key. |
| Calls | `emem_locate` once, `emem_band_cube` twice. The page then reads `POST /v1/cube/resolve`, `POST /v1/raster/resolve` and `GET /v1/artifacts/{cid}`. |

> **Network use.** The MCP calls go to `https://emem.dev` through your signed-in connection. The page you write reads three open routes there with no key. It also loads MapLibre GL JS, a BLAKE3 library and map tiles from their public hosts: tell the user which. This skill ships no code. It reads no local credential.

## Step 1: get the two fields

1. Call `emem_locate` with the place. Use the point in `selected`.
2. Make a box around it. About 3 km a side is a good start. At 10 m a
   pixel the limit is 512 pixels a side, about 5 km.
3. Call `emem_band_cube` two times, with the same box and the same two
   dates in `observed_on`:

| Interest | First call | Second call | Index |
|---|---|---|---|
| Water | `s2.B03` | `s2.B08` | (B03 - B08) / (B03 + B08) |
| Plants | `s2.B08` | `s2.B04` | (B08 - B04) / (B08 + B04) |

4. Save the two `tokens.cube` values and the place name in `data.json`.

Each call stores a signed record and uses one field call of the user's
plan. Do not repeat a call that worked. A member gives its own scene date
and `requested_date_distance_days`. If a scene is not from the date that
the user asked for, say so. If the call says that the dates gave one
scene, ask for dates that are further apart.

If the emem tools are not connected, stop and say how to connect them. Do
not make up a value.

## Step 2: write the page

The page does this work itself, so the user can read how each number was
made:

1. Send each cube token to `/v1/cube/resolve`. `member_tokens` has one
   entry for each date, with `tslot` and `raster_token`.
2. Send each raster token to `/v1/raster/resolve`. Read
   `derivation.sources[0]` for the scene, its time and its cloud cover,
   and `derivation.artifact.artifact_cid` for the file.
3. Get `/v1/artifacts/<artifact_cid>`. Compute its BLAKE3 hash and write
   the 32 bytes in lowercase base32 with no padding. If the result is not
   the `artifact_cid`, do not draw the file, and say so on the page.
4. Read the grid.

| Bytes | Value, little-endian |
|---|---|
| 0 to 7 | the text `EMEMGRD1` |
| 8, 12, 16 | u32: width, height, EPSG code |
| 24, 32 | f64: y of the first row's centre, x of the first column's centre |
| 40, 48 | f64: row step, column step |
| 64 onward | f32 values, first row in the north. NaN is no data |

5. Check that all grids have the same size, origin and EPSG code. Convert
   the outer corners from UTM metres to longitude and latitude. The header
   gives pixel centres, so the edge is half a pixel further out.
6. Compute the index for each date, and the later minus the earlier. Over
   dark water or shade a band value can be below 0. Count it as 0 in the
   index, so that the index stays between -1 and 1. Show how many pixels
   that was. If both values are 0 or below, the pixel has no index.

Ask the user first whether the page may load the map library MapLibre GL JS
from unpkg.com. Load exactly this version, and keep the `integrity` hashes:
a browser then refuses any other file.

```html
<link rel="stylesheet" href="https://unpkg.com/maplibre-gl@5.24.2/dist/maplibre-gl.css" integrity="sha384-uTttxo/aOKbdE5RlD/SPzSDoDmNvGlUYPjONi2MN/b7c9HPSvW07OIuyP7uL6jxK" crossorigin="anonymous">
<script src="https://unpkg.com/maplibre-gl@5.24.2/dist/maplibre-gl.js" integrity="sha384-X6kbdejl82fAIaiA17OIV7LfhWyT6rQvwuUjE6h1+vcrMM+DMjVkzy6lgHDrNksF" crossorigin="anonymous"></script>
```

If the user says no, draw the two dates on a canvas without a base map.
With MapLibre, use an open style, for example
`https://tiles.openfreemap.org/styles/liberty`, and keep its credits.

Show a switch between the two dates and the change, a colour key, the
share of pixels that changed by more than a stated amount, and for the
chosen pixel both values, the change, and its row and column. For each
file show the scene date, the cloud cover, the token, a link to the bytes
and the result of the hash check.

For water, show these two first: the share of pixels with an index above 0
on each date, and the share that crossed 0 in each direction. Above 0
usually means open water.

Put these three lines on the page:

- Clouds and their shadows are not removed, and they look like change.
- Two dates show a difference, not its cause.
- Contains modified Copernicus Sentinel data.



## Step 3: check it

Serve the folder on localhost and open the page. Click a pixel, and use
the switch. Then change one byte of a file and confirm that the page
refuses to draw it. If you have no browser, say that you did not see the
page.

Tell the user the address, the scene dates, one sentence on what changed
with its numbers, and what you could not check.

## Mistakes to avoid

| Mistake | Why it is wrong |
|---|---|
| Calling the scene cloud cover the cloud cover of the area | It is one number for a scene about 110 km wide. |
| Calling a lower water index a loss of water | Over open water the index can fall a lot and stay above 0. Look at the pixels that crossed 0. |
| Saying why something changed | Two dates do not show a cause. |
| Reading band values as an index | The files hold scaled reflectance. An index needs two bands. |
| Putting an API key in the page | The page does not need one, and anyone who opens it could read it. |
| Saying that the hash proves the reading | It proves that these are the bytes that the record names. |

For one raster, a cloud-free composite or a set of rasters, use
[`emem-field-tokens`](../emem-field-tokens/SKILL.md).

## How this was tested

On 21 December 2026 Claude Code followed these steps as one prompt in an
empty folder. The server was a local stand-in with made-up pixels and
correct hashes. The page worked in Chromium with no error, and refused an
altered file. The finished example also ran against emem.dev with a stored
Sentinel-2 cube. On 29 December 2026 Claude Code followed the prompt of
that example, not this skill, on live data from emem.dev. The page worked
in Chromium and refused altered files. Codex and Cursor were not tested.
