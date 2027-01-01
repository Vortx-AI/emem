"""Choose the stations and their splits, by a rule fixed before any forecast
is made. Reads fetch.py's output; writes `stations.json` and `values.npz`.

Usage: python stations.py <src dir> <ghcn dir> <out dir>

The source rule. A value counts only when GHCN-Daily's own source flag names
a United States government network (OPEN_SOURCES). Most values outside the
United States carry flag S or E: the Global Summary of the Day, whose readme
limits non-U.S. data to non-commercial use, and the European Climate
Assessment, whose policy is non-commercial. They are left out.
"""
import gzip, json, math, sys
from collections import Counter
from datetime import date
from pathlib import Path

import numpy as np
from blake3 import blake3

OPEN_SOURCES = "0167ABDdKMRTWXZ"
D0, D1 = date(2012, 1, 1).toordinal(), date(2026, 12, 31).toordinal()
EPOCH = date(1970, 1, 1).toordinal()
# The days the packs read, first reference day to last outcome.
USED = (date(2012, 2, 1).toordinal(), date(2026, 8, 31).toordinal())
MIN_COMPLETE = 0.90
MAX_FLAGGED = 0.01
SPACING_KM = 100.0
SHARE = {"train": 0.60, "valid": 0.15, "test": 0.25}
# The countries (FIPS codes in the station id) whose stations U.S. agencies run or report.
AREAS = {"US": "United States", "RQ": "Puerto Rico", "VQ": "U.S. Virgin Islands", "GQ": "Guam", "CQ": "Northern Mariana Islands",
         "AQ": "American Samoa", "WQ": "Wake Island", "FM": "Micronesia", "RM": "Marshall Islands", "PS": "Palau"}


def judge(raw, m, q, s) -> bool:
    """`ghcn_daily@1`'s rule, and the source rule above."""
    return q == "" and m in ("", "H") and -950 <= raw <= 650 and s in OPEN_SOURCES and s != ""


def km(a, b):
    p1, p2 = math.radians(a["lat"]), math.radians(b["lat"])
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(b["lon"] - a["lon"]) / 2) ** 2
    return 2 * 6371.0088 * math.asin(min(1, math.sqrt(h)))


def region(s):
    if s["area"] != "United States":
        return "tropical islands"
    if s["state"] == "HI":
        return "tropical islands"
    if s["state"] == "AK":
        return "Alaska"
    if s["lon"] < -103:
        return "western mountains and deserts"
    return "central plains" if s["lon"] < -90 else "eastern lowlands"


def main(src: Path, ghcn: Path, out: Path) -> None:
    meta = {}
    for line in (src / "ghcnd-stations.txt").open():
        if line[:2] in AREAS:
            meta[line[:11]] = {"id": line[:11], "lat": float(line[12:20]), "lon": float(line[21:30]), "elevation_m": float(line[31:37]),
                               "state": line[38:40].strip(), "name": line[41:71].strip(), "area": AREAS[line[:2]]}
    ids, n = {}, D1 - D0 + 1
    raw = np.full((6500, n), -9999, np.int16)
    flags = np.zeros((6500, n, 3), np.uint8)
    obs = np.full((6500, n), -1, np.int16)
    for f in sorted(ghcn.glob("*.tmax.csv.gz")):
        for line in gzip.open(f, "rt"):
            if line[:2] not in AREAS:
                continue
            p = line.rstrip("\n").split(",")
            i = ids.setdefault(p[0], len(ids))
            d = date(int(p[1][:4]), int(p[1][4:6]), int(p[1][6:])).toordinal() - D0
            raw[i, d] = int(p[3])
            flags[i, d] = [ord(x) if x else 0 for x in p[4:7]]
            if p[7]:
                obs[i, d] = int(p[7])
    names = sorted(ids, key=ids.get)
    raw, flags, obs = raw[: len(ids)], flags[: len(ids)], obs[: len(ids)]
    have = raw > -9999
    src_ok = np.isin(flags[:, :, 2], [ord(c) for c in OPEN_SOURCES])
    ok = have & (flags[:, :, 1] == 0) & np.isin(flags[:, :, 0], [0, ord("H")]) & (raw >= -950) & (raw <= 650) & src_ok
    a, b = USED[0] - D0, USED[1] - D0 + 1
    complete = ok[:, a:b].mean(1)
    flagged = (have & (flags[:, :, 1] != 0))[:, a:b].sum(1) / np.maximum(1, have[:, a:b].sum(1))
    print(len(names), "U.S.-run stations read;", int((complete >= MIN_COMPLETE).sum()), "complete")
    pool = [i for i in range(len(names)) if complete[i] >= MIN_COMPLETE and flagged[i] <= MAX_FLAGGED and names[i] in meta]
    # A fixed random order, then keep a station only when none kept is nearer than SPACING_KM.
    pool.sort(key=lambda i: blake3(b"emem practice pack 2026-12-22 " + names[i].encode()).digest())
    kept, rows = [], []
    for i in pool:
        s = meta[names[i]]
        if any(km(s, t) < SPACING_KM for t in kept):
            continue
        kept.append(s)
        rows.append(i)
        s["complete"], s["flagged"] = round(float(complete[i]), 4), round(float(flagged[i]), 5)
        s["region"] = region(s)
        s["block"] = f"{math.floor(s['lat'] / 5) * 5:+03d}{math.floor(s['lon'] / 8) * 8:+04d}"
    # Whole 5 by 8 degree blocks go to one split, region by region.
    for r in sorted({s["region"] for s in kept}):
        here = [s for s in kept if s["region"] == r]
        size = Counter(s["block"] for s in here)
        got = Counter()
        for blk in sorted(size, key=lambda k: (-size[k], blake3(f"split {r} {k}".encode()).digest())):
            name = min(SHARE, key=lambda k: got[k] / SHARE[k])
            got[name] += size[blk]
            for s in here:
                if s["block"] == blk:
                    s["split"] = name
    now = date(2026, 12, 22).toordinal() - D0  # the day NOAA published the files read (Last-Modified)
    lag = []
    for s, i in zip(kept, rows):
        last = int(np.nonzero(have[i])[0].max())
        s["newest_day_lag"] = now - last
        lag.append(now - last)
    print("kept", len(kept), Counter(s["split"] for s in kept))
    for r in sorted({s["region"] for s in kept}):
        print(" ", r, dict(Counter(s["split"] for s in kept if s["region"] == r)))
    print("lag days: median", np.median(lag), "p75", np.percentile(lag, 75), "p90", np.percentile(lag, 90), "max", max(lag))
    for x in ("valid", "test"):
        d = [min(km(s, t) for t in kept if t["split"] == "train") for s in kept if s["split"] == x]
        print(x, "nearest train station km: min", round(min(d)), "median", round(float(np.median(d))))
    print("tmax source flags", {chr(k) if k else "": int(v) for k, v in zip(*np.unique(flags[rows][:, a:b, 2][ok[rows][:, a:b]], return_counts=True))})
    out.mkdir(parents=True, exist_ok=True)
    (out / "stations.json").write_text(json.dumps(kept, indent=1))
    np.savez_compressed(out / "values.npz", raw=raw[rows], flags=flags[rows], obs=obs[rows], ok=ok[rows], d0=D0 - EPOCH)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:4]))
