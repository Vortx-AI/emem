"""Score simple forecasters on every pack, estimate how many independent
cases the tasks hold, and write SET.json and CARD.md.

Usage: python baselines.py <work dir> <packs dir>

Every reward here comes from the packs through ememdev, not from the build.
"""
import json, sys
from pathlib import Path

import numpy as np
from ememdev.rlvr.pack import Pack

from build import LIMITS, SOURCES, compact

SPLITS = ("train", "valid", "test")
NAMES = {"train": "train", "valid": "development", "test": "held-out"}


def features(o, ref):
    seen = [r["value"] for r in o["context"] if r["value"] is not None]
    mid = ref.value[3]
    return (np.mean(seen[-5:]) - mid if seen else 0.0, np.mean(seen) - mid if seen else 0.0, seen[-1] if seen else None)


def load(packs, where):
    rows, items = [], []
    for folder in packs:
        p = Pack(folder)
        for c in p.task_ids():
            o, ref = p.observation(c), p.reference(c)
            near, month, last = features(o, ref)
            s = where[o["cell"]]
            rows.append({"split": o["split"], "day": o["target"] // 86_400, "lat": s["lat"], "lon": s["lon"], "region": s["region"], "y": p.outcome(c),
                         "q": ref.value, "near": near, "month": month, "last": last})
            items.append((p, c))
        p._files.pop("facts.parquet", None)  # not needed to compute a reward
    return rows, items


def n_effective(rows, x):
    """n^2 / sum of correlations. The correlation of `x` is averaged over
    pairs in bins of distance and days apart, and taken as 0 beyond 3000 km or
    15 days and where the bin average is negative."""
    lat, lon = (np.radians([r[k] for r in rows]) for k in ("lat", "lon"))
    day = np.array([r["day"] for r in rows])
    z = (x - x.mean()) / x.std()
    v = np.stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)], 1)
    dedges, tedges = np.array([1, 250, 500, 1000, 1500, 2000, 3000]), np.array([0, 1, 2, 3, 5, 8, 16])
    total, count, n = np.zeros((7, 6)), np.zeros((7, 6)), len(rows)
    for a in range(0, n, 500):
        km = 6371.0088 * np.arccos(np.clip(v[a:a + 500] @ v.T, -1, 1))
        lag = np.abs(day[a:a + 500, None] - day[None])
        zz = z[a:a + 500, None] * z[None]
        i, j = np.digitize(km, dedges), np.digitize(lag, tedges) - 1
        good = (i < 7) & (j < 6)
        good[np.arange(len(km)), np.arange(a, a + len(km))] = False
        np.add.at(total, (i[good], j[good]), zz[good])
        np.add.at(count, (i[good], j[good]), 1)
    rho = np.clip(np.divide(total, count, out=np.zeros_like(total), where=count > 50), 0, 1)
    return n * n / (n + (rho * count).sum()), rho


def interval(rows, r, draws=2000):
    """A 95 % range for the mean, resampling whole 10-day blocks of dates."""
    blk = np.array([row["day"] // 10 for row in rows])
    ids = np.unique(blk)
    sums, ns = np.array([r[blk == b].sum() for b in ids]), np.array([(blk == b).sum() for b in ids])
    pick = np.random.default_rng(0).integers(0, len(ids), (draws, len(ids)))
    return np.percentile(sums[pick].sum(1) / ns[pick].sum(1), [2.5, 97.5])


def main(work, root):
    index = json.loads((work / "packs.json").read_text())
    where = {}
    from cells import cell64
    stations = json.loads((work / "stations.json").read_text())
    for s in stations:
        where[cell64(s["lat"], s["lon"])] = s
    data = {s: load([root / p["folder"] for p in index["packs"] if p["split"] == s], where) for s in SPLITS}
    tr = data["train"][0]
    lastly = lambda r: 0.0 if r["last"] is None else r["last"] - r["q"][3]
    a = np.array([[lastly(r), r["near"], r["month"], 1.0] for r in tr])
    w = np.linalg.lstsq(a, np.array([r["y"] - r["q"][3] for r in tr]), rcond=None)[0]

    def fitted(r, width):
        mid = r["q"][3] + w[0] * lastly(r) + w[1] * r["near"] + w[2] * r["month"] + w[3]
        return [float(mid + width * (q - r["q"][3])) for q in r["q"]]

    reward = lambda split, f: np.array([p.reward(c, {"quantiles": [float(v) for v in f(r)]}).reward for (p, c), r in zip(data[split][1], data[split][0])])
    widths = np.arange(0.5, 1.21, 0.05)
    width = float(max(widths, key=lambda k: reward("train", lambda r: fitted(r, k)).mean()))
    persist = lambda r: [r["last"]] * 7 if r["last"] is not None else r["q"]
    policies = {
        "climatology": ("the usual weather: same dates, ten years before (the reference, so 0 by definition)", lambda r: r["q"]),
        "persistence": ("the newest reading a forecaster could hold, at every level", persist),
        "persistence_spread": ("the same reading, with the usual spread around it", lambda r: [r["last"] + q - r["q"][3] for q in r["q"]] if r["last"] is not None else r["q"]),
        "fitted": ("a supervised least-squares shift of the usual weather, fitted on the train split alone", lambda r: fitted(r, width)),
    }
    out, scale = {}, index["scale"]
    for s in SPLITS:
        rows = data[s][0]
        anom = np.array([r["y"] - r["q"][3] for r in rows])
        ref_score = np.array([p.by_task[c]["reference_score"] for p, c in data[s][1]])
        n1, _ = n_effective(rows, anom)
        res = {"tasks": sum(p["tasks"] for p in index["packs"] if p["split"] == s), "with_outcome": len(rows),
               "stations": sum(x["split"] == s for x in stations), "climatology_score_c": round(float(ref_score.mean()), 3),
               "effective_n_outcome": round(n1), "baselines": {}}
        for name, (_, f) in policies.items():
            r = reward(s, f)
            res["baselines"][name] = {"mean_reward": round(float(r.mean()), 4), "ci95": [round(float(x), 4) for x in interval(rows, r)],
                                      "at_floor": int((r <= -10).sum())}
            if name in ("fitted", "persistence"):
                res["baselines"][name]["effective_n"] = round(n_effective(rows, r)[0])
        res["regions"] = {k: int(sum(r["region"] == k for r in rows)) for k in sorted({r["region"] for r in rows})}
        out[s] = res
        print(s, json.dumps(res), flush=True)
    doc = {
        "v": "emem.practice_pack.v1", "name": "emem open practice pack, daily maximum temperature, December 2026", "reward_scale_c": scale,
        "limits": LIMITS, "sources": SOURCES, "source_files": json.loads((root / index["packs"][0]["folder"] / "manifest.json").read_text())["source_files"],
        "fitted": {"last": round(float(w[0]), 5), "near": round(float(w[1]), 5), "month": round(float(w[2]), 5), "shift_c": round(float(w[3]), 5), "width": round(width, 2)},
        "baseline_means": {k: v[0] for k, v in policies.items()}, "splits": out, "packs": index["packs"],
        "stations": [{k: s[k] for k in ("id", "name", "state", "area", "lat", "lon", "elevation_m", "region", "split", "complete")} for s in stations],
    }
    (root / "SET.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (work / "results.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:3]))
