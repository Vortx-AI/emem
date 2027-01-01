"""Write CARD.md from SET.json, copy the helper files in, and make one
archive a pack plus a small bundle for the set files.

Usage: python finish.py <packs dir> <archives dir>     (after sign.py)
"""
import gzip, hashlib, io, json, shutil, sys, tarfile
from pathlib import Path

HERE = Path(__file__).parent
WORDS = {"train": "train", "valid": "development", "test": "held-out"}


def card(d):
    s, packs = d["splits"], d["packs"]
    span = lambda k: (min(p["from"] for p in packs if p["split"] == k), max(p["to"] for p in packs if p["split"] == k))
    out = [f"# {d['name'][0].upper()}{d['name'][1:]}", "",
           "Past forecast tasks with signed outcomes. A model sees a station's readings up to a fixed moment, gives seven quantiles of the daily "
           "maximum temperature for the next day, and earns a reward you can compute again offline. No account, no network, no model judge.", "",
           "**This is for practice and pipeline tests.** The outcomes are public past values, so a model may have seen them. Only sealed forecasts "
           "of outcomes that do not exist yet show real skill.", "", "## What is in it", "",
           "| Split | Task dates | Stations | Tasks | With an outcome | Independent cases, about |", "|---|---|---|---|---|---|"]
    for k in WORDS:
        a, b = span(k)
        out.append(f"| {WORDS[k]} (`{k}`) | {a} to {b} | {s[k]['stations']} | {s[k]['tasks']:,} | {s[k]['with_outcome']:,} | {s[k]['effective_n_outcome']:,} |")
    out += ["", f"{len(packs)} packs, {len(d['stations'])} stations, {sum(p['readings'] for p in packs):,} readings, {sum(p['facts'] for p in packs):,} facts, "
            f"{sum(p['bytes'] for p in packs) / 1e6:,.0f} MB unpacked. No station is in two splits, and at least 62 days lie between splits.", "",
            "The last column estimates how many independent cases the tasks hold: nearby stations and near days share the same weather. It uses the "
            "measured correlation of the outcomes, up to 3,000 km and 15 days apart. Use it, not the task count, when you compare two models.", "",
            "## Tasks by region", "", "| Region | " + " | ".join(WORDS.values()) + " |", "|---|---|---|---|"]
    for r in s["train"]["regions"]:
        out.append(f"| {r} | " + " | ".join(str(s[k]["regions"].get(r, 0)) for k in WORDS) + " |")
    out += ["", "## Baselines", "", f"Reward = max(-10, (S_ref - S) / {d['reward_scale_c']}), where S is twice the mean pinball loss in degrees C and S_ref is the "
            "score of the usual weather. Above 0 beats the usual weather. Brackets hold a 95 % range from resampling 10-day blocks.", "",
            "| Forecaster | " + " | ".join(WORDS.values()) + " |", "|---|---|---|---|"]
    for n, what in d["baseline_means"].items():
        cells = []
        for k in WORDS:
            b = s[k]["baselines"][n]
            cells.append(f"{b['mean_reward']:.3f}" + ("" if n == "climatology" else f" [{b['ci95'][0]:.3f}, {b['ci95'][1]:.3f}]"))
        out.append(f"| `{n}`: {what} | " + " | ".join(cells) + " |")
    out += ["", "The usual weather scores " + ", ".join(f"{s[k]['climatology_score_c']} C on {WORDS[k]}" for k in WORDS) + ".", "",
            "## What it cannot show", ""] + [f"- {x}" for x in d["limits"]] + [
            "- The task was changed once, on 22 December 2026, after a first build: with readings about ten days old, no baseline beat the usual "
            "weather. The change was chosen on the train and development splits, but the first build's held-out baselines had been seen.", "",
            "## Check it", "", "```", 'pip install "ememdev[signing]==2.5.0"', "python check.py . <the public key you pinned>", "```", "",
            "`example.py` evolves a three-number forecaster on the rewards alone: `python example.py .`", "", "## Source and licence", "",
            "NOAA GHCN-Daily, CC0 1.0. NOAA does not endorse this pack. `LICENCES.md` has the source's words and what was left out.", ""]
    return "\n".join(out)


def archive(path, files):
    """The same files give the same archive."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as t:
        for name, f in files:
            i = tarfile.TarInfo(name)
            i.size, i.mode = f.stat().st_size, 0o644
            with f.open("rb") as h:
                t.addfile(i, h)
    with open(path, "wb") as f, gzip.GzipFile("", "wb", 6, f, 0) as z:
        z.write(raw.getbuffer())
    return hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_size


def main(root, out):
    doc = json.loads((root / "SET.json").read_text())
    (root / "CARD.md").write_text(card(doc), encoding="utf-8")
    for n in ("LICENCES.md", "check.py", "example.py"):
        shutil.copy(HERE / n, root / n)
    out.mkdir(parents=True, exist_ok=True)
    sums, total = [], 0
    todo = [("practice-pack-set", [(n, root / n) for n in ("SET.json", "SET.sig.json", "CARD.md", "LICENCES.md", "check.py", "example.py")])]
    todo += [(p["folder"], [(f"{p['folder']}/{f.name}", f) for f in sorted((root / p["folder"]).iterdir())]) for p in doc["packs"]]
    for name, files in todo:
        h, n = archive(out / f"{name}.tar.gz", files)
        sums.append(f"{h}  {name}.tar.gz")
        total += n
    (out / "SHA256SUMS").write_text("\n".join(sums) + "\n")
    print(len(sums), "archives,", f"{total / 1e6:.1f} MB")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
