# The open practice pack

The scripts that built [practice-pack-2026-12](https://huggingface.co/datasets/ememdev/practice-pack-2026-12), tag `v1`: past forecast
tasks from NOAA GHCN-Daily. They are kept as they were on the day of publication, 22 December 2026, so that you can build the pack again.
No emem node is called, and no account is needed.

```
fetch.py     read the 15 year files from NOAA, one at a time (2.6 GB, about 5 minutes)
stations.py  choose stations and splits by a fixed rule
build.py     write 24 packs in the emem.rlvr.pack.v1 format
baselines.py reward simple forecasters; write SET.json
sign.py      sign the index notes and SET.json with one Ed25519 key
finish.py    write CARD.md and the archives
check.py, example.py, LICENCES.md   ship with the pack
```

## Build it again

Needs Python 3.10 or later, about 2 GB of disk, and `ghcnd-stations.txt` and `ghcnd-inventory.txt` from
<https://www.ncei.noaa.gov/pub/data/ghcn/daily/> in `src`:

```
pip install "ememdev[signing]==2.5.0" pyarrow==27.0.0 numpy
mkdir ghcn work packs
python fetch.py src ghcn
python stations.py src ghcn work
python build.py work ghcn packs
python baselines.py work packs
```

Compare the `pack` line of each `packs/*/manifest.json` with the published one: it is the root over the four data files of a pack.

We did this on 1 January 2027, from the NOAA files we kept on 22 December. All 24 packs came out byte for byte the same, apart from the
signatures, which need our key. With the published signatures put back in, all 25 archives had the hashes in the published `SHA256SUMS`.
That run used Python 3.12, pyarrow 27.0.0, numpy 2.5.5 and ememdev 2.5.4, not 2.5.0 as above. It did not run `fetch.py` again.

NOAA changes its year files as late values come in. Files that you fetch today are not the ones of 22 December, so your roots can differ. Each
published `manifest.json` lists the size and the hashes of the files we read, under `source_files`.

## Check the published one

`check.py` needs only the downloaded packs and the public key:

```
python check.py . mswpofqc55jyhnzns7d2azwg3gw3xp2js44mqelmu4ip4glvj7pq
```

`sign.py` takes a key of your own. A pack that you sign is yours, not emem's.
