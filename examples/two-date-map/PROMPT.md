Build a local web map that shows what changed at Gobind Sagar, India between 15 May 2026 and 15 October 2026. I care about water.

Get the data from the emem MCP server. If its tools are not connected, stop and tell me to add https://emem.dev/mcp and sign in. Do not invent a value, and do not put a key in the page.

Get the data:
1. Call emem_locate with the place. Take a box of about 3 km a side around the point it returns. A side can be 5 km at most.
2. Call emem_band_cube two times with that box and both dates in observed_on: once with band s2.B03 (green), once with s2.B08 (near-infrared). For plants, use s2.B08 and s2.B04 (red) in place of these.
3. Save the two emem:cube: tokens in data.json with the place name. If the scenes are not from the dates I asked for, use what came back and tell me.

Write index.html and app.js in plain JavaScript with no build step. Use MapLibre GL JS 5 and the open style https://tiles.openfreemap.org/styles/liberty. Keep the map credits visible. The page reads the data itself from these routes. They need no key and allow any origin:
- POST https://emem.dev/v1/cube/resolve with {"token": "<cube token>"} gives member_tokens, one for each date, each with tslot, raster_token and artifact_cid.
- POST https://emem.dev/v1/raster/resolve with {"token": "<raster token>"} gives derivation.sources[0] (id, captured_at, cloud_cover for the whole scene in percent) and derivation.artifact.artifact_cid.
- GET https://emem.dev/v1/artifacts/<artifact_cid> gives the pixels as bytes.

A pixel file is little-endian. Bytes 0 to 7 hold EMEMGRD1. Then u32 width at 8, u32 height at 12, u32 EPSG code at 16, f64 y of the first row's centre at 24, f64 x of the first column's centre at 32, f64 row step at 40, f64 column step at 48. From byte 64 come width x height f32 values, first row in the north. NaN means no data. x and y are UTM metres in that EPSG code, so convert the corners to longitude and latitude.

Before you draw a file, compute its BLAKE3 hash in the browser (for example with https://esm.sh/@noble/hashes@1.8.0/blake3) and write the 32 bytes in lowercase base32 with no padding. If the result is not the artifact_cid, do not draw the file, and say so on the page.

Show:
- the index (first band - second band) / (first band + second band) for each date, and the later date minus the earlier one, with a switch between the three and a colour key;
- the share of pixels that rose or fell by more than 0.2;
- for the pixel I click: both values, the change, and its row and column in the file;
- for each file: the scene date, the cloud cover, the token, a link to the bytes, and whether the hash matched;
- a note that clouds and shadows are not removed and look like change, that two dates do not show a cause, and "Contains modified Copernicus Sentinel data".

Then serve the folder on localhost, open the page, and fix what does not work. Tell me the address, the scene dates you got, what changed in one sentence with its numbers, and what you could not check.
