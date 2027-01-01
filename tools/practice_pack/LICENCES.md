# Licences of the practice pack's data

All pages were read on 22 December 2026.

## Used: GHCN-Daily, U.S. government sources only

- **Data:** Global Historical Climatology Network - Daily, NOAA National Centers for Environmental Information. The 15 year files 2012 to 2026
  from `https://www.ncei.noaa.gov/pub/data/ghcn/daily/by_year/`. Each pack's `manifest.json` lists their sizes and hashes.
- **Source page:** https://registry.opendata.aws/noaa-ghcn/ (NOAA Open Data Dissemination, NODD)
- **Its words:** "NOAA data disseminated through NODD is made available under the Creative Commons 1.0 Universal Public Domain Dedication
  (CC0-1.0) license, which is well-known and internationally recognized. There are no restrictions on the use of the data."
- **And:** "This license is applicable to each of the NOAA datasets made available by NODD. NOAA requests attribution for the use or
  dissemination of unaltered NOAA data. However, it is not permissible to state or imply endorsement by or affiliation with NOAA. If you
  modify NOAA data, you may not state or imply that it is original, unaltered NOAA data."
- **Same bytes:** the NODD copy of the 2022 file has the same BLAKE3 as the one read from NCEI. The 2013 file has the same length. The other
  13 were not compared.
- **What we changed:** we chose stations and rows, turned tenths of a degree into degrees, and built tasks. The pack says so and does not
  present itself as NOAA data.

## Left out of GHCN-Daily, by its own source flag

GHCN-Daily marks each value with the network it came from. We keep a value only when the flag names a U.S. government network
(0, 1, 6, 7, A, B, D, d, K, M, R, T, W, X, Z in NOAA's `readme.txt`). NOAA's CC0 line covers the whole data set, but the terms of some
networks behind it say something narrower, so we could not confirm open reuse for them:

| Flag | Network | Its own words | Source page |
|---|---|---|---|
| S, 2 | Global Summary of the Day and its successor | "for non-U.S. locations' data, the data or any derived product shall not be provided to other users or be used for the re-export of commercial services" | https://www.ncei.noaa.gov/data/global-summary-of-the-day/doc/readme.txt |
| E | European Climate Assessment and Dataset | "Part of the dataset is freely available for non-commercial research and education" | https://www.ecad.eu/dailydata/index.php |
| C | Environment and Climate Change Canada | "Redistribution must occur so that any other party must agree to the same redistribution restrictions" | https://climate.weather.gc.ca/prods_servs/attachment1_e.html |
| a | Australian Bureau of Meteorology | "Not all its content is licensed for use in the same way." No open licence found for this feed. | https://www.bom.gov.au/copyright |
| all others | national services, volunteers, regional centres | not checked, so not used | |

The cost is coverage: almost every GHCN-Daily station outside the United States has one of these flags.

## Not used: ERA5

The Copernicus catalogue gives `reanalysis-era5-single-levels-timeseries` as CC-BY-4.0
(https://cds.climate.copernicus.eu/api/catalogue/v1/collections/reanalysis-era5-single-levels-timeseries). It would allow a worldwide pack.
Reading it needs a Climate Data Store key, which this build did not have.

## Not used: Open-Meteo

Its free API is for non-commercial use only.
