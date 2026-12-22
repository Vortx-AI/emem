// A local map of what changed at one place between two dates. Every number is read from a file named by its own
// BLAKE3 hash; a file whose hash is wrong is not drawn. No key is in this page: the token routes are open.
import { blake3 } from "https://esm.sh/@noble/hashes@1.8.0/blake3"

const $ = (id) => document.getElementById(id)
const say = (text, bad) => { $("status").textContent = text; $("status").className = bad ? "bad" : "" }

// ---- read and check
const cfg = await (await fetch("data.json")).json()
const API = cfg.api || "https://emem.dev"
const post = async (path, body) => {
  const r = await fetch(API + path, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) })
  const j = await r.json()
  if (!r.ok) throw new Error(j.message || `${path} answered ${r.status}`)
  return j
}
const base32 = (bytes) => {
  let bits = 0, n = 0, out = ""
  for (const b of bytes) {
    n = (n << 8) | b; bits += 8
    while (bits >= 5) { out += "abcdefghijklmnopqrstuvwxyz234567"[(n >> (bits - 5)) & 31]; bits -= 5 }
    n &= (1 << bits) - 1
  }
  return bits ? out + "abcdefghijklmnopqrstuvwxyz234567"[(n << (5 - bits)) & 31] : out
}

/** One band on one date: its signed record, and the grid whose hash the record names. */
async function layer(token) {
  const { derivation: d } = await post("/v1/raster/resolve", { token })
  const cid = d.artifact.artifact_cid
  const r = await fetch(`${API}/v1/artifacts/${cid}`)
  if (!r.ok) throw new Error(`The file ${cid} is no longer stored. Ask for the cube again; the same scene gives the same file.`)
  const buf = await r.arrayBuffer()
  if (base32(blake3(new Uint8Array(buf))) !== cid) throw new Error(`The file for ${token} does not match its hash, so it is not drawn.`)
  const v = new DataView(buf)
  if (new TextDecoder().decode(new Uint8Array(buf, 0, 8)) !== "EMEMGRD1") throw new Error("This is not an emem grid file.")
  const grid = {
    w: v.getUint32(8, true), h: v.getUint32(12, true), epsg: v.getUint32(16, true),
    y0: v.getFloat64(24, true), x0: v.getFloat64(32, true), dy: v.getFloat64(40, true), dx: v.getFloat64(48, true),
    values: new Float32Array(buf, 64),
  }
  const s = d.sources[0]
  return { token, cid, grid, band: d.band, scene: s.id, at: s.captured_at, cloud: s.cloud_cover }
}

/** UTM metres to longitude and latitude (WGS 84, series to e^6; the error is far below a pixel). */
function toLngLat(x, y, epsg) {
  const zone = epsg % 100, south = Math.floor(epsg / 100) === 327
  const a = 6378137, e2 = 0.00669437999014, ep = e2 / (1 - e2), k0 = 0.9996
  const m = (south ? y - 1e7 : y) / k0
  const mu = m / (a * (1 - e2 / 4 - (3 * e2 ** 2) / 64 - (5 * e2 ** 3) / 256))
  const e1 = (1 - Math.sqrt(1 - e2)) / (1 + Math.sqrt(1 - e2))
  const p = mu + ((3 * e1) / 2 - (27 * e1 ** 3) / 32) * Math.sin(2 * mu) + ((21 * e1 ** 2) / 16 - (55 * e1 ** 4) / 32) * Math.sin(4 * mu) + ((151 * e1 ** 3) / 96) * Math.sin(6 * mu)
  const s = Math.sin(p), c = Math.cos(p), t = Math.tan(p) ** 2, C = ep * c * c
  const N = a / Math.sqrt(1 - e2 * s * s), R = (a * (1 - e2)) / (1 - e2 * s * s) ** 1.5, D = (x - 5e5) / (N * k0)
  const lat = p - ((N * Math.tan(p)) / R) * (D ** 2 / 2 - ((5 + 3 * t + 10 * C - 4 * C * C - 9 * ep) * D ** 4) / 24)
  const lng = (D - ((1 + 2 * t + C) * D ** 3) / 6 + ((5 - 2 * C + 28 * t - 3 * C * C + 8 * ep + 24 * t * t) * D ** 5) / 120) / c
  const deg = 180 / Math.PI
  return [zone * 6 - 183 + lng * deg, lat * deg]
}

// ---- the numbers
/** One value per pixel on one date: the band itself, or (a - b) / (a + b) of two bands. */
function measure(layers) {
  const [a, b] = layers.map((l) => l.grid.values)
  return Float32Array.from(a, (v, i) => (b ? (v + b[i] > 0 ? (v - b[i]) / (v + b[i]) : NaN) : v))
}

async function load() {
  say("Reading the signed records and checking each file")
  const cubes = await Promise.all(cfg.cubes.map((token) => post("/v1/cube/resolve", { token })))
  const slots = cubes[0].member_tokens.map((m) => m.tslot)
  const ends = [slots[0], slots.at(-1)]
  const sides = await Promise.all(ends.map(async (slot) => {
    const layers = await Promise.all(cubes.map((c) => {
      const m = c.member_tokens.find((x) => x.tslot === slot)
      if (!m) throw new Error("The two bands are not from the same dates. Ask for both cubes with the same dates.")
      return layer(m.raster_token)
    }))
    return { layers, day: layers[0].at.slice(0, 10), values: measure(layers) }
  }))
  const shape = (l) => [l.grid.w, l.grid.h, l.grid.epsg, l.grid.x0, l.grid.y0].join()
  if (new Set(sides.flatMap((s) => s.layers.map(shape))).size > 1) throw new Error("The files do not cover the same pixels, so they cannot be compared.")
  return sides
}

// ---- draw
const mix = (stops, t) => {
  const x = Math.min(0.9999, Math.max(0, t)) * (stops.length - 1), i = Math.floor(x)
  return stops[i].map((c, k) => Math.round(c + (stops[i + 1][k] - c) * (x - i)))
}
const PLAIN = [[245, 240, 225], [120, 170, 160], [15, 55, 90]]
const CHANGE = [[166, 61, 0], [247, 246, 241], [11, 92, 173]]
const css = (stops) => `linear-gradient(90deg, ${stops.map((c) => `rgb(${c})`).join()})`

function picture(values, { w, h }, stops, lo, hi, scale) {
  const c = document.createElement("canvas")
  c.width = w * scale; c.height = h * scale
  const g = c.getContext("2d")
  values.forEach((v, i) => {
    if (!Number.isFinite(v)) return
    g.fillStyle = `rgb(${mix(stops, (v - lo) / (hi - lo))})`
    g.fillRect((i % w) * scale, Math.floor(i / w) * scale, scale, scale)
  })
  return c.toDataURL()
}

try {
  const [a, b] = await load()
  const { grid } = a.layers[0]
  const { w, h, x0, y0, dx, dy, epsg } = grid
  const diff = b.values.map((v, i) => v - a.values[i])
  const digits = cfg.cubes.length === 2 ? 2 : 0
  const fmt = (v) => (Number.isFinite(v) ? v.toLocaleString("en", { minimumFractionDigits: digits, maximumFractionDigits: digits }) : "no data")
  const signed = (v) => (v > 0 ? "+" : "") + fmt(v)

  $("title").textContent = `What changed at ${cfg.place}?`
  $("dates").textContent = `${cfg.measure}, ${a.day} and ${b.day}`

  const all = [...a.values, ...b.values].filter(Number.isFinite).sort((p, q) => p - q)
  const lo = all[Math.floor(all.length * 0.02)], hi = all[Math.floor(all.length * 0.98)]
  const size = diff.filter(Number.isFinite).map(Math.abs).sort()
  const most = size[Math.floor(size.length * 0.98)] || 1
  const scale = Math.max(1, Math.floor(1024 / Math.max(w, h)))
  const views = [
    { name: "Change", url: picture(diff, grid, CHANGE, -most, most, scale), stops: CHANGE, ends: [`${fmt(-most)} lower`, `${signed(most)} higher`] },
    { name: a.day, url: picture(a.values, grid, PLAIN, lo, hi, scale), stops: PLAIN, ends: [fmt(lo), fmt(hi)] },
    { name: b.day, url: picture(b.values, grid, PLAIN, lo, hi, scale), stops: PLAIN, ends: [fmt(lo), fmt(hi)] },
  ]

  // The header names pixel centres, so the picture's edge is half a pixel further out.
  const at = (col, row) => toLngLat(x0 + col * dx, y0 + row * dy, epsg)
  const box = [at(-0.5, -0.5), at(w - 0.5, -0.5), at(w - 0.5, h - 0.5), at(-0.5, h - 0.5)]
  const map = new maplibregl.Map({
    container: "map", style: "https://tiles.openfreemap.org/styles/liberty",
    bounds: [box[3], box[1]], fitBoundsOptions: { padding: 40 },
  })
  map.addControl(new maplibregl.NavigationControl())
  map.addControl(new maplibregl.ScaleControl())
  window.map = map
  const mark = new maplibregl.Marker({ color: "#17181c" }).setLngLat(at(w >> 1, h >> 1)).addTo(map)
  let shown = views[0]
  map.on("load", () => {
    map.addSource("field", { type: "image", url: shown.url, coordinates: box })
    map.addLayer({ id: "field", type: "raster", source: "field", paint: { "raster-resampling": "nearest", "raster-opacity": 0.85, "raster-fade-duration": 0 } })
  })
  const show = (v) => {
    shown = v
    map.getSource("field")?.updateImage({ url: v.url, coordinates: box })
    $("ramp").style.background = css(v.stops)
    $("lo").textContent = v.ends[0]; $("hi").textContent = v.ends[1]
  }
  views.forEach((v, i) => {
    const label = document.createElement("label")
    label.innerHTML = `<input type="radio" name="view" ${i ? "" : "checked"}>`
    label.append(v.name)
    label.firstChild.addEventListener("change", () => show(v))
    $("views").append(label)
  })
  show(shown)

  const limit = cfg.threshold ?? most / 2
  const good = diff.filter(Number.isFinite), count = (f) => good.filter(f).length
  const share = (n) => `${((100 * n) / good.length).toFixed(1)}%`
  $("summary").textContent = `${share(count((d) => d > limit))} of the pixels went up by more than ${fmt(limit)}, and ${share(count((d) => d < -limit))} went down by more than that. ${good.length.toLocaleString("en")} of ${diff.length.toLocaleString("en")} pixels have data on both dates.`

  // ---- one pixel, with the way to check it
  let col = w >> 1, row = h >> 1
  const row2 = (dl, k, v) => { const t = document.createElement("dt"), d = document.createElement("dd"); t.textContent = k; d.textContent = v; dl.append(t, d) }
  function pick(c, r) {
    col = Math.min(w - 1, Math.max(0, c)); row = Math.min(h - 1, Math.max(0, r))
    const i = row * w + col, [lng, lat] = at(col, row), dl = document.createElement("dl")
    row2(dl, "Place", `${lat.toFixed(5)}, ${lng.toFixed(5)}`)
    for (const s of [a, b]) row2(dl, s.day, fmt(s.values[i]) + (s.layers[1] ? ` (${s.layers.map((l) => `${l.band} ${l.grid.values[i]}`).join(", ")})` : ""))
    row2(dl, "Change", signed(diff[i]))
    row2(dl, "In the file", `row ${row}, column ${col}`)
    $("pixel").replaceChildren(dl)
    mark.setLngLat([lng, lat])
  }
  pick(col, row)
  map.on("click", ({ lngLat }) => {
    // The picture is a small, nearly straight-sided shape: walk to the nearest pixel centre.
    let best = [0, 0, Infinity]
    const k = Math.cos((lngLat.lat * Math.PI) / 180)
    for (let r = 0; r < h; r++) for (let c = 0; c < w; c++) {
      const [x, y] = at(c, r), d = ((x - lngLat.lng) * k) ** 2 + (y - lngLat.lat) ** 2
      if (d < best[2]) best = [c, r, d]
    }
    // A click further than one pixel from every centre is outside the area.
    if (Math.sqrt(best[2]) * 111320 <= Math.abs(dx)) pick(best[0], best[1])
  })
  document.addEventListener("keydown", (e) => {
    const step = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key]
    if (!step || e.target.matches("input") || $("map").contains(e.target)) return
    e.preventDefault(); pick(col + step[0], row + step[1])
  })

  for (const s of [a, b]) for (const l of s.layers) {
    const li = document.createElement("li")
    li.innerHTML = `<span class="ok">Hash matches.</span> <span></span><br><code></code><br><a target="_blank" rel="noopener">Raw file</a>`
    li.children[1].textContent = `${l.band}, Sentinel-2, ${l.at.slice(0, 16).replace("T", " ")} UTC, ${l.cloud == null ? "cloud cover not stated" : `${l.cloud.toFixed(0)}% cloud over the whole scene`}.`
    li.querySelector("code").textContent = l.token
    li.querySelector("a").href = `${API}/v1/artifacts/${l.cid}`
    $("sources").append(li)
  }
  $("limits").textContent = "Clouds and their shadows are not removed here, and they look like change. Two dates show a difference, not its cause. The hash proves that these are the bytes the record names, not that the reading is right. Contains modified Copernicus Sentinel data."
  $("ready").hidden = false
  say("")
} catch (e) {
  $("dates").textContent = ""
  say(e.message, true)
}
