# A map of two dates that you can check

This page shows a place on two dates and what changed. It reads signed
Sentinel-2 fields from emem, checks the hash of each file, and draws them
with MapLibre. It has no build step and no key.

```sh
cd examples/two-date-map
python3 -m http.server 8000
```

Open http://localhost:8000. The page needs a network: emem.dev for the data,
unpkg.com for MapLibre, esm.sh for BLAKE3, and openfreemap.org for the map.

| File | Holds |
|---|---|
| `PROMPT.md` | the prompt for Claude Code, Codex or Cursor that builds a page like this for another place |
| `data.json` | the place and one or two `emem:cube:` tokens |
| `index.html`, `app.js` | the page |

## Use your own place

Paste [`PROMPT.md`](PROMPT.md) into your agent, in an empty folder. Change the
first line. Your agent needs the emem MCP server, `https://emem.dev/mcp`, and
you sign in once.

To change only the data here, put your own tokens in `data.json`. One token
shows one band. Two tokens show (first - second) / (first + second). Set
`threshold` to the change that counts.

## What was tested

On 21 December 2026:

- This page ran in Chromium at two sizes with the stored cube in `data.json`:
  near-infrared at Keylong, India, 10 June and 17 July 2026.
- It ran with two bands against a local stand-in server with made-up pixels.
- With one byte of a file changed, it refused to draw and said so.
- Claude Code followed `PROMPT.md` in an empty folder against that stand-in.
  Its page worked in Chromium.

Codex and Cursor were not tested. A run of the prompt against emem.dev was
not made.

## Limits

- Clouds and their shadows are not removed, and they look like change.
- Two dates show a difference, not its cause.
- One request covers at most 512 pixels a side, about 5 km at 10 m.
- The hash proves that the bytes are the ones the record names. It does not
  prove that the reading is right.

Contains modified Copernicus Sentinel data.
