"""Build the open practice packs from stations.py's output, offline.

Usage: python build.py <work dir> <ghcn dir> <out dir>

Each pack is an `emem.rlvr.pack.v1` folder that the published ememdev
package reads and checks. The same inputs give the same bytes. The packs are
unsigned until sign.py signs their index notes.
"""
import datetime as dt
import hashlib, io, json, sys
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from ememdev.rlvr import _cbor
from ememdev.rlvr.baseline import reference as make_reference, shift_years
from ememdev.rlvr.deck import Deck
from ememdev.rlvr.pack import COLUMNS, TREE_FILES, _leaf, tree_root
from ememdev.rlvr.score import score
from ememdev.rlvr.task import Form, Reading, Reference, RewardRule
from ememdev.rlvr._common import b32, blake3

from cells import cell64

READER, BAND = "ghcn_daily_by_year@1", "ghcn.tmax"
DAY, LATENCY, CONTEXT_DAYS = 86_400, 86_400, 30
SEED = 20261222
# The lock is 12:00 UTC on the day before the window, the UTC date of the target.
LEAD_H = 12
# split -> (first task day, 62-day packs, tasks a day)
PLAN = {"train": ("2022-03-01", 12, 8), "valid": ("2024-05-20", 6, 4), "test": ("2025-08-01", 6, 6)}
LEVELS = (0.05, 0.1, 0.25, 0.5, 0.75, 0.9, 0.95)
LATENCY_BASIS = (
    "Assumed, for practice: one day after the 12:00 UTC label. By then the station's observation day has ended at every station here, so a person "
    "at the station could know the value. It is not when NOAA published it: in the year file published on 22 December 2026 the newest value was "
    "4 days old at the median station and 6 or more at one in four. A live forecaster who waits for GHCN-Daily holds older readings."
)
REVISIONS = (
    "NOAA replaces near-real-time values with archive values, and flags can change later. The pack holds the values the files hold now, "
    "which a forecaster at the lock could have seen in an earlier form."
)
LIMITS = [
    "Practice only. Every outcome is a public past value, and a model may have seen it in training. A good result here does not show real "
    "skill. Only sealed forecasts of outcomes that do not exist yet show that.",
    "United States and U.S.-run Pacific and Caribbean stations only. Other countries' values in GHCN-Daily come mostly from sources whose own "
    "terms are non-commercial, so they are left out.",
    "One question: the next day's maximum temperature. Skill on it says nothing about other quantities.",
    "The readings end two days before the target date, as a person at the station could know them. NOAA publishes them later, so a gain here "
    "does not carry over to a live task on this source.",
    "An early-morning observer files the afternoon before under the date, so for some stations much of the target day lies just after the lock.",
    "Neighbouring stations and near days share the same weather, so the tasks are far fewer independent cases than their count. Use the "
    "effective sample sizes in CARD.md.",
    "Stations were kept for complete records over 2012 to 2026, which includes the task dates, so gaps are rarer than in live use.",
    "In emem's own studies, training on these rewards has not yet beaten ordinary supervised training.",
    "A signature shows that the files are the ones emem published. It does not show that a thermometer was right.",
]
SPLIT_RULE = (
    "By the task's lock: train when the lock is before valid_from, valid when it is at or after valid_from and before test_from, test when it "
    "is at or after test_from. The splits also share no station: each has its own, in whole 5 by 8 degree blocks."
)
EMBARGO_RULE = "At least 62 days lie between the last outcome of one split and the first lock of the next, more than a context reaches back."
SOURCES = [{
    "name": "Global Historical Climatology Network - Daily (GHCN-Daily), NOAA National Centers for Environmental Information",
    "role": "the values: daily maximum air temperature read at a named station, only rows whose source flag names a U.S. government network",
    "license": "https://creativecommons.org/publicdomain/zero/1.0/",
    "license_name": "CC0 1.0, as NOAA Open Data Dissemination states for GHCN-Daily (read 22 December 2026)",
    "attribution": "Menne, M.J., I. Durre, B. Korzeniewski, S. McNeill, K. Thomas, X. Yin, S. Anthony, R. Ray, R.S. Vose, B.E. Gleason and "
                   "T.G. Houston (2012): Global Historical Climatology Network - Daily (GHCN-Daily), Version 3. NOAA National Climatic Data "
                   "Center. doi:10.7289/V5D21VHZ. NOAA does not endorse this pack; the selection, unit conversion and tasks are emem's.",
    "url": "https://registry.opendata.aws/noaa-ghcn/",
}]


def day_of(s):
    return (dt.date.fromisoformat(s) - dt.date(1970, 1, 1)).days


def iso(t):
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def compact(v):
    return json.dumps(v, separators=(",", ":"), ensure_ascii=False)


class Store:
    """The chosen stations' values, and the fact of each station day."""

    def __init__(self, work, ghcn):
        z = np.load(work / "values.npz")
        self.raw, self.flags, self.obs, self.ok, self.d0 = z["raw"], z["flags"], z["obs"], z["ok"], int(z["d0"])
        self.stations = json.loads((work / "stations.json").read_text())
        for i, s in enumerate(self.stations):
            s["row"], s["cell"] = i, cell64(s["lat"], s["lon"])
        self.by_cell = {s["cell"]: s for s in self.stations}
        if len(self.by_cell) != len(self.stations):
            raise SystemExit("two stations share a cell")
        self.files = json.loads((ghcn / "files.json").read_text())

    def value(self, s, day):
        i, d = s["row"], day - self.d0
        return int(self.raw[i, d]) / 10 if self.ok[i, d] else None

    def fact(self, s, day):
        """The canonical CBOR of one station day: a value, or an absence that says why."""
        i, d = s["row"], day - self.d0
        date = dt.date.fromordinal(day + dt.date(1970, 1, 1).toordinal()).isoformat()
        m, q, src = (chr(c) if c else "" for c in self.flags[i, d])
        raw = int(self.raw[i, d])
        f = {"cell": s["cell"], "band": BAND, "tslot": day * 24 + 12, "reader": READER,
             "source": {"file": f"by_year/{date[:4]}.csv.gz", "blake3": self.files[date[:4]]["blake3_b32"]},
             "row": None if raw == -9999 else {"station": s["id"], "date": date, "tenths_c": raw, "m": m, "q": q, "s": src}}
        if self.ok[i, d]:
            f.update(kind="primary", value=raw / 10, unit="degC")
        else:
            why = "no TMAX row for the date" if raw == -9999 else f"quality flag {q}" if q else f"measurement flag {m}" if m not in ("", "H") else f"source flag {src} is not in the open list"
            f.update(kind="absence", reason=why)
        return _cbor.encode(f)


def slots(t):
    """The hours a task reads: context, reference and outcome, as a node reads them."""
    hod = t.centre() % DAY
    newest = t.lock - LATENCY
    last = newest - (newest - hod) % DAY
    ctx = [last - i * DAY for i in reversed(range(CONTEXT_DAYS))]
    ref = [shift_years(t.centre(), -k) + d * DAY for k in range(1, 11) for d in range(-7, 8)]
    return ctx, ref, [t.resolution.target]


def deck_for(store, split, scale):
    cells = [s["cell"] for s in store.stations if s["split"] == split]
    return Deck(v=2, family="ghcn.tmax.station_day.12h", band=BAND, reader=READER, cells=cells, per_day=PLAN[split][2], target_hour=12,
                half_window_s=43_200, lead_hours=LEAD_H, form=Form.quantiles(LEVELS), reference=Reference.climatology(10, 7), scale=scale,
                seed=SEED, reward=RewardRule("rlvr_reward@2", -10.0))


def table(name, rows):
    kinds = {"lock": "i", "window_start": "i", "window_end": "i", "target": "i?", "newest_admissible": "i", "task_cbor": "b", "cbor": "b",
             "outcome": "f?", "outcome_valid": "i?", "reference_score": "f?", "valid": "i", "available": "i", "admitted": "t", "value": "f?"}
    maybe = {"place_id", "place", "outcome_fact", "reference_forecast_json"}
    types = {"i": pa.int64(), "f": pa.float64(), "b": pa.binary(), "t": pa.bool_(), "s": pa.string()}
    fields, cols = [], []
    for j, c in enumerate(COLUMNS[name]):
        k = kinds.get(c, "s")
        fields.append(pa.field(c, types[k[0]], nullable=k.endswith("?") or c in maybe))
        cols.append(pa.array([r[j] for r in rows], types[k[0]]))
    buf = io.BytesIO()
    # Flat columns, PLAIN, no compression, version 1 pages: what ememdev reads with the standard library.
    pq.write_table(pa.Table.from_arrays(cols, schema=pa.schema(fields)), buf, use_dictionary=False, compression="none", write_statistics=False,
                   data_page_version="1.0", version="1.0", store_schema=False, column_encoding=None, row_group_size=1 << 20)
    return buf.getvalue()


def resolved(t, store, s, out):
    v = store.value(s, out[0] // DAY)
    return t.resolve([Reading(out[0], v)] if v is not None else [])


def reference(t, store, s, ref):
    return make_reference(t, [Reading(h, v) for h in ref if (v := store.value(s, h // DAY)) is not None])


def climatology_scale(store):
    """The mean climatology score over the train tasks: the unit of the reward, from train alone."""
    deck, got = deck_for(store, "train", 1.0), []
    start, n, _ = PLAN["train"]
    for day in range(day_of(start), day_of(start) + 62 * n):
        for t in deck.tasks_for_day(day):
            s = store.by_cell[t.cell]
            _, ref, out = slots(t)
            y, r = resolved(t, store, s, out), reference(t, store, s, ref)
            if y is not None and r is not None:
                got.append(score(t, r, y))
    return round(sum(got) / len(got), 2), len(got)


def build_pack(store, deck, name, split, first, bounds, out):
    tasks, readings, facts, counts = [], [], {}, {"void": 0, "no_reference": 0, "admitted": 0}
    for day in range(first, first + 62):
        for t in deck.tasks_for_day(day):
            t.validate()
            s, cid = store.by_cell[t.cell], t.cid()
            ctx, ref, outcome = slots(t)
            for role, hours in (("context", ctx), ("reference", ref), ("outcome", outcome)):
                for h in hours:
                    key = (t.cell, h)
                    if key not in facts:
                        raw = store.fact(s, h // DAY)
                        facts[key] = (b32(blake3(raw)), raw)
                    ok = h + LATENCY <= t.lock
                    counts["admitted"] += ok
                    readings.append((cid, role, h, h + LATENCY, ok, store.value(s, h // DAY), facts[key][0]))
            y, r = resolved(t, store, s, outcome), reference(t, store, s, ref)
            status = "void" if y is None else "no_reference" if r is None else "resolved"
            if status != "resolved":
                counts[status] += 1
            tasks.append((
                cid, name, deck.cid(), iso(day * DAY)[:10], s["id"], f"{s['name'].title()}, {s['state'] or s['area']}", t.cell, BAND, READER,
                t.lock, t.window[0], t.window[1], t.resolution.target, t.lock - LATENCY, compact(t.form.to_value()),
                compact(t.reference.to_value()), compact(t.to_value()), t.canonical_cbor(), status, y,
                None if y is None else outcome[0], None if y is None else facts[(t.cell, outcome[0])][0],
                None if r is None else compact(r.to_value()), score(t, r, y) if status == "resolved" else None, split))
    frows = sorted((cid, cell, BAND, h, raw) for (cell, h), (cid, raw) in facts.items())
    counts.update(tasks=len(tasks), readings=len(readings), facts=len(frows), stations=len({t[6] for t in tasks}))
    blobs = {"tasks.parquet": table("tasks.parquet", tasks), "readings.parquet": table("readings.parquet", readings),
             "facts.parquet": table("facts.parquet", frows)}
    span = f"{iso(first * DAY)[:10]} to {iso((first + 61) * DAY)[:10]}"
    blobs["croissant.json"] = json.dumps(card(name, deck, span, first + 61, blobs, bounds), indent=1, ensure_ascii=False).encode()
    root = b32(tree_root([_leaf(n, 0, len(blobs[n]), blake3(blobs[n])) for n in TREE_FILES]))
    rows = [f"| {n} | {n} | 0 | {len(blobs[n])} | {b32(blake3(blobs[n]))} |" for n in TREE_FILES]
    total = sum(map(len, blobs.values()))
    note = "\n".join([
        "---", "emem: pointer.v1", f"source: emem.rlvr.pack.v1, deck {name} ({deck.cid()}), tasks for {span}, open practice pack",
        f"bytes: {total}", "chunks: 4 of 4 hashed", f"root: {root}", "---", "", f"# Practice pack: {name}, {span}", "",
        f"{len(tasks)} tasks ({counts['void']} void), {len(readings)} readings, {len(frows)} facts. Each row is one file of the pack: its name, "
        "offset 0, its length and its BLAKE3.", "", "| what | url (· is the source) | offset | length | blake3 |", "|---|---|---|---|---|", *rows, ""])
    manifest = {
        "v": "emem.rlvr.pack.v1", "complete": True, "pack": root, "deck": name, "deck_cid": deck.cid(), "deck_json": deck.to_value(),
        "from": span[:10], "to": span[-10:], "counts": counts, "bytes": total,
        "files": [{"name": n, "bytes": len(blobs[n]), "blake3_b32": b32(blake3(blobs[n])), "sha256_hex": hashlib.sha256(blobs[n]).hexdigest(), "row": i} for i, n in enumerate(TREE_FILES)],
        "index": {"url": "index.md"},
        "bound": {"as_of": "each task's lock", "reader": READER, "latency_s": LATENCY, "latency_basis": LATENCY_BASIS, "revisions": REVISIONS},
        "context": {"days": CONTEXT_DAYS, "hour": "12:00 UTC of the station's date, the label a daily value is filed at"},
        "split": {"rule": SPLIT_RULE, "embargo": EMBARGO_RULE, "valid_from": iso(bounds[0]), "test_from": iso(bounds[1])},
        "reward": {"recipe": "rlvr_reward@2", "formula": "max(-10, (S_ref - S) / scale), S twice the mean pinball loss over seven levels, S_ref the climatology's",
                   "scale": deck.scale, "offline": "ememdev.rlvr.pack.Pack(path).reward(task, forecast)"},
        "sources": SOURCES, "source_files": store.files, "limits": LIMITS,
        "built": {"by": "tools/practice_pack/build.py, offline, from the NOAA files named in source_files; no emem node made these bytes"},
    }
    folder = out / f"{split}-{span[:10]}"
    folder.mkdir(parents=True, exist_ok=True)
    for n, b in blobs.items():
        (folder / n).write_bytes(b)
    (folder / "index.md").write_text(note, encoding="utf-8")
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"folder": folder.name, "root": root, "split": split, "from": span[:10], "to": span[-10:], "bytes": total, **counts}


def card(name, deck, span, last, blobs, bounds):
    sample = json.loads((Path(__file__).with_name("croissant_fields.json")).read_text())
    sets = sample["recordSet"]
    sets[0]["description"] = f"{SPLIT_RULE} {EMBARGO_RULE} valid_from {iso(bounds[0])}, test_from {iso(bounds[1])}."
    return {
        "@context": sample["@context"], "@type": "sc:Dataset", "conformsTo": "http://mlcommons.org/croissant/1.1",
        "name": f"emem practice pack: {name} {span}",
        "description": f"Past forecast tasks: the daily maximum temperature at a named U.S.-run weather station, seven quantiles, fixed at 12:00 UTC on the day before. {' '.join(LIMITS)}",
        "license": "https://creativecommons.org/publicdomain/zero/1.0/", "usageInfo": SOURCES, "creditText": SOURCES[0]["attribution"],
        "url": "https://emem.dev/train-and-evaluate", "version": "1.0.0", "datePublished": iso(last * DAY + 43_200 + LATENCY)[:10],
        "creator": {"@type": "sc:Organization", "name": "emem"}, "citeAs": f"emem practice pack, deck {name} ({deck.cid()}), {span}.",
        "isLiveDataset": False,
        "distribution": [{"@type": "cr:FileObject", "@id": n, "name": n, "contentUrl": n, "contentSize": f"{len(b)} B",
                          "encodingFormat": "application/x-parquet", "sha256": hashlib.sha256(b).hexdigest()} for n, b in blobs.items()],
        "recordSet": sets,
    }


def main(work, ghcn, out):
    store = Store(work, ghcn)
    scale, n = climatology_scale(store)
    print("scale", scale, "from", n, "train tasks", flush=True)
    lock = lambda s: day_of(PLAN[s][0]) * DAY - LEAD_H * 3_600
    bounds, packs = (lock("valid"), lock("test")), []
    for split, (start, count, _) in PLAN.items():
        name = f"ghcn-tmax-nextday-practice-{split}"
        deck = deck_for(store, split, scale)
        for k in range(count):
            packs.append(build_pack(store, deck, name, split, day_of(start) + 62 * k, bounds, out))
            print(compact(packs[-1]), flush=True)
    (work / "packs.json").write_text(json.dumps({"scale": scale, "scale_from_train_tasks": n, "packs": packs}, indent=1))


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:4]))
