"""Read the GHCN-Daily year files from NOAA NCEI, one at a time, and keep the
TMAX rows of candidate stations.

Usage: python fetch.py <src dir with ghcnd-inventory.txt> <out dir>

Each year file is streamed once, hashed whole (BLAKE3 and SHA-256), and only
its TMAX rows for candidate stations are written to disk. `files.json` holds
the URL, size, Last-Modified and hashes, so anyone who downloads the same
file can re-read every value the pack holds.
"""
import csv, gzip, hashlib, io, json, sys, time, urllib.request
from pathlib import Path

from blake3 import blake3

BASE = "https://www.ncei.noaa.gov/pub/data/ghcn/daily/by_year"
FIRST, LAST = 2012, 2026


class Tee(io.RawIOBase):
    """The download, hashed as it is read."""

    def __init__(self, r):
        self.r, self.b3, self.sha, self.n = r, blake3(), hashlib.sha256(), 0

    def readable(self):
        return True

    def readinto(self, b):
        d = self.r.read(len(b))
        self.b3.update(d), self.sha.update(d)
        self.n += len(d)
        b[: len(d)] = d
        return len(d)


def candidates(inventory: Path) -> set:
    """Stations whose TMAX record starts by 2012 and reaches 2026."""
    out = set()
    for line in inventory.open():
        if line[31:35] == "TMAX" and int(line[36:40]) <= FIRST and int(line[41:45]) >= LAST:
            out.add(line[:11])
    return out


def main(src: Path, out: Path) -> None:
    keep = candidates(src / "ghcnd-inventory.txt")
    print(len(keep), "candidate stations", flush=True)
    index = out / "files.json"
    done = json.loads(index.read_text()) if index.exists() else {}
    for year in range(FIRST, LAST + 1):
        if str(year) in done:
            continue
        url = f"{BASE}/{year}.csv.gz"
        t0, rows = time.time(), 0
        with urllib.request.urlopen(url, timeout=120) as r:
            tee = Tee(r)
            tmp = out / f"{year}.part"
            with gzip.open(io.BufferedReader(tee, 1 << 20), "rt") as f, gzip.open(tmp, "wt", 4) as g:
                for line in f:
                    if line[12 + 8:12 + 14] == ",TMAX," and line[:11] in keep:
                        g.write(line)
                        rows += 1
            while tee.r.read(1 << 20):
                raise SystemExit(f"{url}: bytes after the gzip stream")
            want = int(r.headers["Content-Length"])
            if tee.n != want:
                raise SystemExit(f"{url}: read {tee.n} bytes of {want}")
            tmp.rename(out / f"{year}.tmax.csv.gz")
            done[str(year)] = {
                "url": url, "bytes": tee.n, "last_modified": r.headers["Last-Modified"],
                "blake3_b32": __import__("base64").b32encode(tee.b3.digest()).decode().rstrip("=").lower(),
                "sha256_hex": tee.sha.hexdigest(), "tmax_rows_kept": rows,
                "read_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
        index.write_text(json.dumps(done, indent=1))
        print(year, rows, f"{time.time() - t0:.0f}s", flush=True)
        time.sleep(5)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
