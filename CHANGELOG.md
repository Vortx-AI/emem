# Changelog

emem follows the [Keep a Changelog](https://keepachangelog.com/) format.
CIDs are content-addressed; minor version bumps may roll bands /
algorithms / sources manifests, but old facts under old CIDs continue
to verify. 

## [Unreleased]

### Plugins 2.5.9: the tool names of `/mcp` since 2 January 2027

- Since release 7.9.35 each account tool on `/mcp` does one operation, so a client can let an agent read without letting it delete. `emem_files`, `emem_org`, `emem_watch`, `emem_pack` and `emem_web` are now tools such as `emem_files_read` and `emem_files_remove`. The old five names no longer run on `/mcp`.
- The skills and the README use the new names. `/mcp` lists 104 tools.
- All plugins and `server.json` carry the number 2.5.9.

### Plugins 2.5.8: nothing is fetched, installed or run

- No skill points an agent at a program of ours to download and run. The links to the reference verifiers, to the finished map example and to the guard's self-host procedure are out of the skills. The programs themselves are still in the repository.
- No skill says to install emem-signer. It says that the signer is optional and asks you.
- emem-signer names a missing `cryptography` package and gives no command. Its README has the command, at version 50.0.1.
- The two-date map asks before it loads MapLibre GL JS, and pins its version and hash. The example page pins them too.
- The plugin lint refuses each of these from now on.
- All plugins and `server.json` carry the number 2.5.8.

### Plugins 2.5.7: the signer takes its key under the name the Claude directory asks for

- emem-signer reads its key and its role from `CLAUDE_PLUGIN_OPTION_SIGNING_SEED_HEX` and `CLAUDE_PLUGIN_OPTION_SIGNING_ROLE`. The Claude plugin directory asks for this form of name for every option that a plugin hands to its server. The key that you saved in Claude Code stays. If you start the signer yourself, use the new names: it no longer reads `EMEM_SIGNING_SEED_HEX` and `EMEM_SIGNING_ROLE`.
- The signer's manifest has no `network` field any more, because the directory does not know that field. The signer still makes no network calls.
- `emem-urban` says that the two GHSL band rows need a node built in December 2026 or later.
- All plugins and `server.json` carry the number 2.5.7.

### emem-signer 2.5.4, the Claude Code plugin alone

- Security: in every earlier version, `signer_sign_digest` signed any 32 bytes. That included the digest that authorises deleting every note under your key. It now needs `body_hash_hex` from the same refusal, and signs only the digest of a derivation. **If you have the signer, update it:** run `claude plugin marketplace update emem`, then `claude plugin update emem-signer@emem`. Your key stays.
- `base` must be a `file_cid` or `absent`. The two signing tools are no longer marked read-only. A witness key follows its role for derivations too.
- A bad request no longer ends the signer. Text is read as UTF-8 on every platform: where Python has another default, an accented letter gave a signature that did not match the note.
- When Python has no `cryptography` package, the signer gives one command that puts it in the plugin's own folder. It works where a plain `pip install` is blocked.
- The README, the licence file and the listing fields are ready for the Claude plugin directory.

### Stricter receipt checks, and two new ones, 1 January 2027

- Many values are signed as 32-bit numbers, and an answer may print such a number in full (3539.042236328125) or in its shortest form (3539.0422). `verify_facts` (Python), `verifyFacts` (JavaScript) and `tools/verifiers/emem-verify-receipt/verify.py` take both forms now, and no other number, however near.
- New: `tools/verifiers/emem-table/verify_table.py` computes the readings of `/v1/table_read` again from a Parquet footer. `tools/verifiers/emem-rlvr-episode/verify_transcript.py` checks the transcript of an RLVR episode.
- New: `tools/verifiers/standard-tools/recipes.sh` makes the main checks with curl, jq, openssl and b3sum, and no code of ours. Two public root certificates for the time stamps lie beside it.
- `verify_log.py` also reads the checkpoint and the inclusion proof of the SHA-256 twin of the log.
- `tools/verifiers/test_refusals.py` gives the checks wrong input and wants a refusal each time.

### Clients: ememdev 2.5.4, @vortxai/emem 2.5.4 and emem-langmem 2.5.2

These are the numbers in this repository. PyPI and npm can still have the version before.

- ememdev: `Pack.prompt(cite=True)` and `Pack.asked` ask only for readings that have a value. A prompt made with another `last` needs the same `last` in `Pack.asked`. The reward rule is unchanged.
- ememdev: the last turn of a desk run has `info["valid"]`, and `Episode.no_answer()` gives the reason when it is false. `ememdev.rlvr.settle` holds second versions of the desk pays, in which a run without an answer is paid less than any answer. The first versions stay the default, and pays by two versions are not to be compared.
- ememdev: in a replay, a task that was lost because the reads of the episode or of the plan were spent, or because the server failed, counts 0, as an abstention does. It counted the floor.
- emem-langmem: a note too large for one MCP reply is read from its own address and checked against its `file_cid`. `mget` gave `None` for it, as for a key that does not exist.
- emem-langmem: a private note too large for one MCP reply is read whole, from the text block or with `resources/read`, and checked against its `file_cid`.
- emem-langmem: `async with` and `await store.aclose()` close both clients. `close()` also closes the async client when no event loop runs.
- emem-langmem: bytes that are not text come back as the same bytes. A value that an older version wrote stays base64 text.

### Plugins 2.5.6: tools first, and no key in the chat

- The 20 skills use the tools of your signed-in connection. None asks you to put an API key in the chat. A step that has no tool is left out and named, or you get the address to call in your own terminal.
- `signer_sign_digest` in the signing skill takes the two values that emem-signer needs since 2.5.4.
- The plugin README says what `/mcp` does today: 64 tools, and after an OAuth sign-in only these run. It said 38, and that every tool runs by name.
- The reference and tools pages said that reads need no account. That holds for a node you run, not for emem.dev.
- emem-signer has the same number as the other plugins. Its code is that of 2.5.4.

### Plugins: one number everywhere

- The Claude Code, Codex and Gemini manifests, the marketplace file and `server.json` say 2.5.6. `scripts/version_surfaces.py` holds them to one number.
- The skills say what emem.dev answers today. The lab report skill gives unchecked candidates only, and no longer a verdict or a comparison with EU limits.
- `scripts/plugin_scan_gate.py` reads each match of the plugin scanner against a reviewed list.

### Privacy notice, terms and security policy

- `PRIVACY.md` and `TERMS.md` are the text that emem.dev serves. `SECURITY.md` is too, but for two links that are full addresses here.
- The security page says that a node can run a commit that is not public yet.

### Checks of this repository

- The job for the oldest Rust version names 1.91 again, and stops when it gets another one. It had tested the newest Rust since 7 November 2026.
- The hourly check of the published examples names a refused model call as such. An address that does not answer is a failure now.

### The tools that built the open practice pack

- `tools/practice_pack/` holds the scripts that made [practice-pack-2026-12](https://huggingface.co/datasets/ememdev/practice-pack-2026-12) from NOAA's files, as they were on the day it was published. Its README says what a second build gives.

### The privacy notice says what the server does

- Corrected: how long access log lines stay, that single lines cannot be found or deleted, where the server is, who hosts it and who runs the language model, that a picture in an A2A message goes to a vision model, which geocoders can receive a typed place name, what the export leaves out, what stays after an account is closed, and how long a backup can hold it. The notice lists each correction with the date since when it was wrong. Rules that delete old log lines are in place since 25 December 2026.
- The security policy names redb and sled as the storage and all three outside geocoders. The agent card no longer states a 30-day log limit: `log_retention_days` is `null`.
- The privacy page of the ChatGPT app describes the app with a signed-in account.

### @vortxai/emem 2.5.3, the JavaScript client, and emem-langmem 2.5.1

- `verifyFacts` hashes the signed bytes of each fact on your machine and compares the id, value, unit, band, cell and time with what the answer prints. `verifyReceiptOffline` checks the signature alone and says so. Both are also in `@vortxai/emem/verify`, without the client. They expect emem.dev's key. **A receipt from a node of your own needs `expectedKey`.**
- New calls: `fieldSeries`, `fieldBoundaries`, `memoryToken`, `resolve`, `factBytes` and `currentFact`.
- `intent({ q })` and a `polygon_bbox` given as a list sent bodies that the server refused. Both work now. An impossible box is refused before it is sent.
- The time limit covers the whole reply, and a late one throws `EmemTimeoutError`. A 429 throws `EmemRateLimitError` with `retryAfter`. Reads are sent again at most twice; writes never.
- `emem-langmem` 2.5.1 mends its page: the example that reads emem.dev sends the account key. The code is the same as in 2.5.0.
- How to change your code: `sdks/UPGRADE-2.5.3.md`.

### ememdev 2.5.3, the Python SDK alone

- `claim_reward` and `step_reward` give the reward of one reasoning step from the intervals it states, on your machine. The recipe is `claim_step_reward@2`. `claim_step_reward@1` keeps its result.
- `ememdev.crops` gives a best guess for the crop of your other fields from about ten that you know, and measures itself on your own fields. `Client.field_series` is new.
- `ememdev.rlvr.desk` holds tasks of many turns with few reads: a watch desk, the one with measured room over the simple rule (+0.067 on `valid`, +0.055 on `train`); a scout, an exercise with no room shown over the simple rule; and an audit desk that is for evaluation only. `ememdev rlvr desk` prints a floor, simple rules, a planner and the ceiling, and scores and replays runs. There are adapters for OpenEnv, `verifiers` and Inspect, so far run only against stand-ins. A model's text is read by `desk_action@1`. These tasks do not show that RL is needed.
- A 429 `over_plan` is not tried again: the client stops, because the plan starts again on the first of the next month.
- `Client.verify_facts` checks each printed value against the signed bytes of its fact. `current_fact` returns the reading that is current.
- `ememdev.rlvr.evolve` learns from settled outcomes and says whether that helped. `ememdev rlvr audit` looks for rewards that need no answer.
- `ememdev.rlvr.desk` reads a desk about fields (`--family look`) and pays each kind of question against its own mark.
- A question with an outcome and no answer now counts in the mean. `mean_of_answered` keeps the older mean.
- The script `tools/verifiers/emem-verify-receipt/verify.py` compares every place where an answer prints a fact, and the unit.

### ememdev 2.5.2, the Python SDK alone

- `ememdev.rlvr.evals.eval_set()` without a deck takes the weather deck that is live, from `GET /v1/rlvr/decks`. It had the name `era5-t2m-72h`, which issues no task after 27 December 2026 and so gave an empty list. `evals.live_deck` gives the name alone.
- A deck that you name yourself and that has ended gives a warning with the name of its successor.
- Replay episodes and packs stay on `era5-t2m-72h`. `era5-t2m-72h-v2` has none.

### ememdev 2.5.1, the Python SDK alone

- Every deck that `GET /v1/rlvr/decks` serves can now be read and checked. 2.5.0 refused the tasks of `era5-t2m-72h-v2`, which name `rlvr_reward@3`, and could not read the four satellite decks. `ememdev.rlvr.deck.read_deck` reads both kinds of deck.
- `rlvr_reward@3` is `rlvr_reward@2`, but quantiles that decrease are sorted and then scored. `rlvr_reward@1` and `rlvr_reward@2` are unchanged.
- The `available_persistence` reference is the last reading that a forecaster could hold at the lock, after the delay of the source.
- A satellite reading is valid when the pass was acquired, not at the start of its slot.
- `Pack.reward` takes a tuple of numbers as it takes a list. It refused a tuple with a message that did not name the cause.
- `evals.summarize` returns `skill_leaves_out`, the number of malformed and unrevealed forecasts that the skill does not count.
- The question that `evals.prompt` and a pack write for a satellite task says how the reading is picked, for example "the first usable reading".
- A pack's question names the unit for every deck. For `ghcn.tmax` it said "in the band's unit" and now says "in degrees Celsius". No reward changes.
- The version gates (`scripts/version_surfaces.py`, `scripts/sync_counts.py`) let the Python SDK have a later patch version than the workspace.

### Terms and privacy, 22 December 2026

- Terms: section 4b covers accounts and paid plans, section 1 says which endpoints need an account, and section 3 says the hosted service has no uptime guarantee and points to a Node contract.
- Privacy: the published page now covers accounts, sign-in cookies, payments, sealed files and how long a closed account's email is kept.

### Ask answers every client can read, formula ranges, and Lean 4 proofs

- `emem_ask` answers that read no single cell (a region sweep, a missing or doubtful place, a record not held, a corpus or definition question) returned `structuredContent` that did not match the tool's own output schema, so a client that validates dropped the whole answer. They now carry the declared shape, with an empty `spatial_trace`, its `stage` set to `no_single_cell_read`, and the kind of answer in `status`.
- A formula result outside the output range its registry entry declares is refused with `outside_declared_range`. It is no longer quoted or signed. Facts signed before still verify.
- `proofs/` states the registry's formula language in Lean 4, proves the range checker sound, and proves that 34 of the 41 executable formulas with a numeric range stay inside it. The other 7 are listed in `Registry.lean`: for each, an input inside the box gives a value outside the declared range, which the responder refuses to sign.
- Four corrected formulas: `wind_chill@2` (gives the air temperature above 10 °C and in still air, as `@1` says and does not do), `vapor_pressure_deficit@2` and `wind_power_density@2` (ranges that hold in real extremes), `carbon.surface_albedo_broadband@2` (clamped to 0 to 1). The `@1` entries stay. `algorithms_cid` and `topics_cid` change.
- `urban_heat_island_lst_canopy@1` and `urban_heat_island_imhoff@1` give no value any more (`documentation_only`): each used a fixed number where its formula needs a measurement of the nearby countryside. Facts signed from them before still verify, and what they state is not a measured heat island.

### Ask says if a place is good for a crop

- "Is this soil good for wheat?" and "Can I grow rice here?" get an answer for 49 crops, and "What can I grow here?" gets a list. The limits are from FAO EcoCrop (`data/crop-limits-v0.json`). The answer compares soil pH, each month of the crop's best season in the last full year, and the rain of that year. The worst month decides, and a killing night ends it. In a town, where the soil map is blank, the nearest land with a value is used and the answer gives the distance. Each crop has a score from 0 to 100: the weakest of soil, rain and the worst month, on a straight line between the absolute and the best limit. Rule: `crop_suitability_ecocrop@1`.
- `proofs/Emem/Suit.lean` states the rule. It proves that a no always has a broken limit of soil or temperature behind it, that a yes has a season with no killing night and no month outside the limits, that rain alone never gives a no, and that a missing reading never gives a yes. The Rust code is tested against the answers of Lean.
- SoilGrids values come from ISRIC's map server when its query service does not answer in 5 s or fails. Same rasters, depths and interval; the source in the fact names the server that was read.
- "What does it feel like outside?" is answered by `apparent_temperature_steadman@1`, one form for cold and warm weather. "How deep is the sea?" is answered by `sea_depth_gmrt@1`, which gives no value at or above sea level.
- A sweep over a region ("Is there an algal bloom in Lake Erie?") has an `answer` and a `direct_answer`. They say that a sweep orders sampled places and does not confirm the event, how many places were read, and where the strongest signal is.

### A question that names a formula gets its value

- "What is the wind chill in Oslo?" now opens with the wind chill and names the readings it comes from. It used to list the readings. `data/ask-formulas-v0.json` says which phrases ask for which of 35 formulas, and why the other 19 current ones are not asked for. `direct_answer` carries `formula`, `value`, `unit`, `class` and `input_fact_cids`.
- The phrase that names a formula is not read as a place. "AQI class in Delhi" was answered for an airport with the code AQI.
- `proofs/Emem/Ask.lean` states how a question is matched and proves that the order of the table does not matter, that a tie is not guessed, that every phrase gets its own formula, and that no retired formula is given. The Rust matcher and evaluator are tested against the answers that Lean gives (183 questions, and values of every formula that has an exact one).
- Thirteen formulas give no value any more (`documentation_only`): each used a fixed number or one reading where its formula needs an earlier, nearby or seasonal measurement, or gave a constant. `honest_limits` states the reason for each: `bathymetry_stumpf_log_ratio@1`, `crop_yield_proxy@1`, `green_space_access@1`, `sar_coherence_change_proxy@1`, `flood_recession_sar_decline@1`, `deforestation_alert_ndvi_drop@1`, `algal_bloom_chlorophyll_ndci@1`, `construction_site_exposure@1`, `wildfire_ignition_risk_lst_lfm@1`, `mining_extraction_footprint@1`, `water_stress_7d_ndmi_et0@1`, `sdg.11_6_2.annual_pm25_mean@1`, `sdg.15_4_2.mountain_green_cover_index@1`.
- `flood_extent_sar_threshold@2` and `sdg.6_6_1.water_extent_anomaly@2` list their class names in the order of the codes. `@1` did not, so code 0 read as "water". `agb_ndvi_powerlaw@2` declares the range its power law reaches.

### Site in front of the node: page paths, retired hosts, retired docs chapters

- A node with a site directory in front (`EMEM_SITE_DIR`) lets the site answer its HTML pages (`/verify`, `/rlvr`, `/demos`, the policy pages and the rest): only the API, MCP, account, OAuth and machine files (`llms.txt`, `skills.md`, `openapi.json`, `/.well-known/*`, ...) are kept from it. A page the site has no file or rule for still comes from the node, so a node without a site keeps every page it has, `/verify` included. A request that asks for JSON, Markdown or plain text and not HTML always gets the node's answer.
- `_redirects` takes prefix rules: `/verify/* /verify/?q=:splat` sends old deep links to the verifier with the token filled in.
- `next.emem.dev`, the website's preview host until the switch-over, answers a permanent redirect to the same path on `https://emem.dev` (301 for GET and HEAD, 308 otherwise). `EMEM_RETIRED_HOSTS` and `EMEM_CANONICAL_ORIGIN` set the list and the target. The preview host's site and docs directories (`EMEM_NEXT_SITE_DIR`, `EMEM_NEXT_DOCS_DIR`) and its noindex header are gone.
- A docs chapter that left the book the node bakes in (`/docs/accounts`, which the OAuth metadata names, `/docs/quickstart.html`, and 36 more) answers a 301 to its page at `https://emem.dev/docs/...` instead of a 404.

## [2.5.0] - 2026-12-02

- `ememdev.rlvr` reads both anchor versions. Anchor text version 2 (`emem.anchor.v2`) adds a second log root and its origin, so one RFC 3161 token covers both. `ememdev` 2.4.7 and 2.4.8 answer `WrongImprint` for a version 2 anchor: install 2.5.0 to check one.
- `rlvr_reward@2` beside `rlvr_reward@1`: `max(floor, (S_ref - S) / scale)` with no upper clip, for tasks that name it. `golden_v2.json` holds worked cases, beside the unchanged `golden.json`, and `ememdev.rlvr.record` re-derives a reward record of either recipe from the bytes it cites. No deck on emem.dev issues version 2 tasks yet.
- A seal-only commit's bytes have one spelling, which `ememdev.rlvr.commit.canonical_bytes` and `seal_only` make (`272.0`, not `272`).
- `ememdev.rlvr.verify_statement` checks a node's signed statement about a reveal or a verdict (`emem.rlvr.statement.v1`) offline.
- `ememdev.rlvr.pack` (standard library) reads an offline replay pack, checks it against its signed note and reproduces its rewards; `ememdev rlvr pack build|verify` runs it from the command line. `ememdev.rlvr.adapters` opens a pack in OpenEnv, `verifiers` and Inspect (extras `openenv`, `verifiers`, `inspect`; none is a dependency).

## [2.4.8] - 2026-12-01

- `ememdev` (Python) and `@vortxai/emem` (TypeScript) send an emem API key. Since 1 December 2026, emem.dev needs an account for every MCP endpoint and for most REST routes, and neither client sent a credential, so every gated read answered 401. `Client(api_key=...)` and `new Client({ apiKey })` default to `EMEM_API_KEY` and send it as `Authorization: Bearer` to the scheme, host and port of their base URL only, and not on the routes that answer without an account: discovery, the catalogue, the transparency log, content by its content id, token resolution and the verifiers. An open route that asks for an account all the same is sent once more with the key. A refused credential raises `EmemAuthError`, which names https://emem.dev/account/connect#keys and never the key. `ememdev write` sends the key to `--base-url`, and `EmemStore` in `emem-langmem` takes `api_key` as well.
- The training kit in `ememdev.rlvr`, on the standard library: `env.ReplayEnv` and `run_replays` over replay episodes, `export` (a key's trace and an episode's records as dataset rows, JSONL or Parquet, with an offline `verify`), `evals` (a deck's open tasks as an evaluation set) and `residual` (residual and PIT, rule `emem.rlvr.pit.v1`). Also `ememdev rlvr export` and `ememdev rlvr check-rows`, `Sealed.from_seal` for a commit the agent sealed itself, and `MAX_ABS_QUANTILE = 1e9`: a forecast with a larger quantile is malformed. New extras: `parquet` and `gym`.
- `blake3` is a core dependency of `ememdev`, so `ememdev rlvr verify-proof` runs after a plain `pip install ememdev`. It stopped with an ImportError, because blake3 came only with the `signing` extra. A module that an rlvr command still lacks prints its install line.
- The Claude Code plugin's skills say which REST routes need an API key on emem.dev and which stay open, and show the four routes with no MCP tool (devices, device platforms, trace encodings, enlist) as requests with the Authorization header. The plugin README no longer says that a read needs no key.
- `docs/start-here.md` and `docs/integrations.md` send the key in each call to a gated route, and `examples/langchain.py` and `examples/llamaindex.py` send `EMEM_API_KEY`.

## [2.4.7] - 2026-11-30

- `ememdev.rlvr`, the offline verifier of emem.dev's RLVR engine (Reinforcement Learning with Verifiable Rewards), in the Python SDK: tasks and decks by their content ids, sealed commits (`Sealed.parse`, `Sealed.opens`), the proper-score reward, the climatology and persistence references, and RFC 3161 time proofs. `ememdev rlvr verify-proof proof.json token.tsr --ca-file <roots>` checks a commit's inclusion, the log's consistency, the anchor and the authority's signature offline; it exits 0 when every link holds, 1 on a broken link and 3 when every link holds but no signature was checked. The golden vectors are the Rust core's, and this port matches each value exactly on Python 3.9 and 3.12.
- An extension for Visual Studio Code, `integrations/vscode`: it adds the emem MCP server to Copilot Chat through VS Code's MCP server definition provider (VS Code 1.101 or later), with settings for a self-hosted node and the full tool list. It holds no credential.
- Sentinel-1 reads work again. Planetary Computer moved its Sentinel-1 RTC items to the STAC projection extension v2, which names the CRS `proj:code` ("EPSG:32643") in place of `proj:epsg`, and emem read only `proj:epsg`, so every radar `field_series`, radar recall and radar raster failed with "scene has no proj:epsg". The STAC parser reads either, for every collection.
- `band_raster`, `band_composite` and `band_cube` serve the Sentinel-2 red-edge bands `s2.B05`, `s2.B06`, `s2.B07` and `s2.B8A`, read at their native 20 m as `s2.B11` and `s2.B12` are, so a red-edge index can be computed per pixel from signed grids. The registry already listed the four bands; no manifest changes.
- `field_series` records the `max_scenes` a caller sent in `max_scenes_asked`, and a caution says when it was outside 3 to 96 and the series read a clamped count. It recorded the clamped value as the one asked.
- `field_series` with `fields` on Sentinel-1 gives each field row `mean` (10 log10 of the field's mean linear power), `se_db`, `pixel_enl`, and the scene's `platform`, `orbit` and `orbit_state`, as the window rows already did. The window and the field rows compute them with one function. A field row carried only per-pixel dB quantiles.
- A temperature question to `/v1/ask` about a past day or window that ask holds no reading for names `POST /v1/temperature_series` with the window's `start` and `end` in `direct_answer.next_steps`, as a rain question names `rain_series`.
- The `/v1/ask` answer names a vector reading by its length ("a vector of 128 values") instead of printing it. On emem.dev a question about Trafalgar Square printed stored 128-value embeddings into one sentence of 25 KB, and the MCP result was 59,357 bytes against a 24,000-byte budget. A fresh node holds no such reading, so the gate passed there. `scripts/output_schema_conformance.py` now retries the recall that gives it a real token, and reports a failed upstream read as a fixture failure, not as a schema violation of the two tools it could not call.
- `POST /v1/rain_series` takes a named window: `start` and `end` (UTC days, up to 366, from 1940), with `start_date` and `end_date` as aliases, the names `field_series` uses. 2.4.6 accepted those two names and ignored them, so a caller asking for kharif 2025 got the last 30 days. The route now refuses any field it does not read. A named window gets its daily values and one total (`window_totals`), ranked against the same span ending within a week of the same day in the years before the window's first year, so a season never ranks against itself. `forecast_days` takes 0. The recipe moves to `rain_series@3`; the climatology now keeps the days before its first year, so that year's long totals are whole.
- `POST /v1/field_series` reads three red-edge indices from Sentinel-2 at 20 m: `ndre` (B8A against B05), `cire` (B07 / B05 - 1, alias `ci_re`) and `mtci` ((B06 - B05) / (B05 - B04)). They follow canopy chlorophyll and nitrogen and keep rising over dense canopy where NDVI flattens, for crop type and crop stage. `cire` and `mtci` are not bounded to -1..1: a pixel past 20 (CIre) or 15 (MTCI), or where B05 is under 50 DN above B04, is dropped, and `estimand.unit` states the range. Landsat has no red-edge band and refuses them. The refusal for an unknown index now names the aliases, and the `emem_field_series` description names every index, not "NDVI or NDWI".
- `POST /v1/field_boundaries`: the `synthesis` and `regularisation` records state `area_before_m2`, `area_after_m2` and the overlap areas on the WGS84 scale that `area_m2` uses. They were computed in a planar frame on a sphere (111,320 m a degree) and read 0.32 % above `total_area_m2` in the same response at 30.7 N and 0.43 % at 25.2 N. Only the reported square metres change; the outlines and the operators do not.
- `POST /v1/field_boundaries` with `regularize: true`: no two redrawn outlines overlap. 2.4.6 cut each redraw against its neighbours' original outlines only, so two redraws could each take the same gap between their fields; on a public 1 km box in Punjab a rectangle and a simplified outline overlapped by 21.2 m2, and the 2.4.6 entry below said a field never takes a neighbour's ground. Each redraw is now also cut against the outlines already redrawn, and a final pass puts back any redraw that still overlaps another (`overlaps_reverted`, 0 expected). The operator moves to `selective_regularisation@2`. A rectangle or hull can still take ground from a gap (a bund, a track), so a redrawn field's area can grow; hulls added 7 to 10 % on that box.
- `POST /v1/field_boundaries` with `support: true`: each `s2_support` names the count its `label` uses (`label_rule: "px_inner_5m"`) and adds `label_centres`, the same thresholds on `px_centres`, the `n_px` that `field_series` reports. On two public 1 km boxes the two counts give a different label to 18 of 117 and 144 of 388 fields.
- `area_m2` and `total_area_m2` of `field_boundaries` are within 0.001 % of the ellipsoidal area at field scale. The latitude scale left out its cos 2 lat term, so every area read 0.24 % high at 31 N and 0.31 % high at 26 N (and low above 45 degrees). Found by checking the 2.4.6 areas against UTM.
- `/v1/ask` reads relative times, each against the request's clock in UTC, and then answers them as the dates they stand for. "last month" and "previous month" are the calendar month before this one, "last year" the calendar year before, and "last week" the 7 days before today. "this week" (from Monday), "this month" and "this year" run from the start of the period to now. "yesterday", "3 days ago" and "a week ago" are one day. "the past 7 days", "the last 3 weeks" and "over the past month" end now. On emem.dev 2.4.6 on 2026-11-20, "How much rain fell in Pune last month?" was answered with that day's reading, while "in October 2026" was answered `cannot_tell`. The two now take one path, and the answer names the window as "October 2026 (last month)" (`asked.time.label`). "since last month" is a change window, as "since 2020" is. "recently" and "lately" name no window; the answer says it read the question as one about now (`asked.time_not_read`).
- A rain answer from `/v1/ask` that is `cannot_tell`, or that rests on one hourly reading inside a longer window, names `POST /v1/rain_series` with the window's own `start` and `end` in `direct_answer.next_steps`, for a window of up to 366 days from 1940. The limits say that one hourly reading is not a total over the window.
- A change question to `/v1/ask` ("since 2020", "since last year") says in its limits that the one reading it gives is not a change, and names `did_change`.
- A recall of a key that a registry band lists but no reader reads (`landcover.crop`, `soilgrids.ph_0_30cm`, the band key `landcover`) says so. The skip note has `reason_class: no_materializer`, a `reason` that starts `band_not_wired`, `registered_band`, `answering_keys` (the keys of that band that answer here) and, where another key answers the same quantity, `answers_as` (`soilgrids.phh2o_0_30cm` for pH, `esa_worldcover.lc_2021` for `landcover`, `copdem30m.elevation_mean` for `dem` and `dem.elevation_mean`). It was `unknown_band`, "not in the band registry", and `landcover.crop` on its own was a 400 `band_not_in_registry`. That code is kept for keys no registry lists.
- `/v1/bands` counts the seven keys with a reader of their own as wired (`gmrt.topobathy_min`, `_max`, `_std` and the four `esa_cci_biomass` keys), and `wri_gdm.driver_class` when `EMEM_WRI_GDM_CACHE` names a file. A band whose listed scalar keys answer (`air_quality`, `climate`) is `scalars_only`, not `declared_no_connector`. The soilgrids family sample was a key that does not exist.
- `soilgrids.bulk_density_0_30cm` answers. The registry lists it in kg/dm3, and the `soilgrids.bdod_0_30cm` reader signs dry bulk density in kg/dm3, so a recall of the listed key returns the `bdod` fact. `soilgrids.ph_0_30cm` is not aliased: the registry gives it as pH x10 and the reader signs pH, so its note names `answers_as: soilgrids.phh2o_0_30cm`. Silt has no SoilGrids source in the sources manifest and stays without a reader.
- `/v1/sources` gives each source a `read_here` status (`read` with the keys or route that read it, `no_reader` with where the nearest quantity answers, or `retired`). TROPOMI CH4 and NO2, GHSL, VIIRS DNB, OpenET, Dynamic World, Sentinel-1 GRD and the Hansen v1.12 files are `no_reader`.
- Served text that names a band retired at this responder (`geotessera` on emem.dev) says so: the tool descriptions in `tools/list` and every OpenAPI description and summary. The text is compiled into one binary that runs on nodes that retire different bands, so the clause is added where it is served.
- `emem_soil` no longer promises silt; it names the six keys it returns. Registry text errata for `soilgrids`, `cop_dem`, `dem`, `landcover`, `overture`, `population` and `nightlights` stop naming keys with no reader as if they answered. The locate topic block names the topics with no reader here and no longer calls `koppen` unwired.
- `scripts/advertised_keys_answer.py`: fails when a tool description, the MCP instructions, the OpenAPI text, `/v1/sources`, `/v1/capabilities`, `/v1/materializers`, the locate topic block, docs/agents.md, web/skills.md or a plugin skill names a key from `scalar_keys_unwired`, or a band retired here, without saying that it does not answer.

## [2.4.6] - 2026-11-20

A patch release: no wire change to the signed receipt or the fact preimage. Receipts and facts signed before it verify unchanged. It carries field-boundary work for farm products, the storage and log fixes that matter once a node logs its own reports, the whole-plot EUDR check, MODIS from Planetary Computer, and the dated-recall, guard and Sentinel-2 fixes below.

- `POST /v1/field_boundaries`: `area_m2` is the ground area of the outline returned, net of its holes. It was the outer ring only, and after `clean` it was the area before the cut, so one outline with 624 holes read 324.6 ha against 184.2 ha of ground and 310.1 ha for its outer ring. Each field now carries `n_holes`, and `total_area_m2` is the sum over the fields returned.
- `POST /v1/field_boundaries` takes `regularize: true`: each outline becomes its minimum rotated rectangle (IoU 0.85 or more), else its convex hull (IoU 0.90 or more), else a Douglas-Peucker line at 5 m. A field never takes a neighbour's ground and never changes area by more than 15 %; otherwise it is kept. The `regularisation` record (operator `selective_regularisation@1`) counts each outcome and says what it is not: on 10 m outlines it is a cleaner drawing of the same evidence, not a sharper boundary (mean NDVI gradient along the outlines 0.0043 before and 0.0044 after, on two public boxes).
- `POST /v1/field_boundaries` takes `support: true`: each field carries `s2_support`, its 10 m Sentinel-2 pixel centres, those at least 5 m inside, and the label a field value can carry (`field_value` at 30 or more inner pixels, `small_field_value` at 4 to 29, `no_field_value` under 4), on the UTM grid of the outline's zone.
- `POST /v1/band_raster` refuses a bbox given as an array, as `recall_polygon` and `field_boundaries` already did. The array was read lat-first, so a GeoJSON-order box for a field in Punjab served an Arctic scene with a 200.
- `POST /v1/field_series` with several `fields` and fewer `max_scenes` than candidate dates says that the dates are chosen over the call's whole area, so a field sent in another batch can get other dates, and how many scenes make them batch-independent.
- EUDR: a whole-plot zonal check (one `eudr_plot_raster@1` fact per plot over JRC 10 m and the Hansen and TMF pixels that contain it, area by coverage fraction), the JRC-only forest rule by default with a `review` verdict for loss on JRC non-forest, a salted plot commitment, the `eudr_compliance@2` card, season, imagery and burn sections behind a pending token, and a `Server-Timing` header that names each step.
- MODIS LST, GPP, LAI and NDVI read Planetary Computer COGs first (median 2.4 s against 38 s), with ORNL as the fallback.
- Storage: an attestation write finishes when its caller goes away; a failed log write is cut back so no frame follows a tear; the log walk reads an entry longer than 64 MiB as an entry; a log repair appends the entries the tree missed at the head and signs an erratum (`emem.translog.erratum.v1`) served in `/v1/log/sth`; and a loopback-only operator route finds and backs up facts the log never received.
- `era5.snow_depth` from ERA5-Land, and `POST /v1/persist`: did the state a clear pass saw last until a later hour.

- A dated recall (`tslot` or `as_of_tslot`) of `sentinel1_raw` reads the pass of the date asked. It ignored the date and read the newest pass. A pass inside the asked day comes first, then the nearest one, and an `as_of_tslot` takes the newest pass at or before the bound. A pass already signed at the cell is returned, not signed again.
- A dated recall of `modis.ndvi_mean` reads the 16-day composite whose first day falls in the asked slot, else the nearest one. It read the newest composite of the last 90 days.
- A dated recall of a `weather.*` band for an hour that has passed is refused with `reason_class: "no_archive"`. The source (met.no) keeps no past, and the materializer read now and signed it under the past date. The reason names the ERA5 band for that quantity (`era5.t2m` for `weather.temperature_2m`). The current hour and the forecast read as before.
- A dated recall of a `marine.*` band reads the hour asked. Open-Meteo Marine serves past hours (it answered for 2021-12-31 and 2022-12-31 on 2026-11-13); the materializer read the current hour.
- `dated_request` gives `days_from_asked` for each band served, or signed at another date, and the status `no_archive` with the reason for a band whose source keeps no past.

- `emem-guard` replays a recorded verdict only for the same request id AND the same input. `POST /verdict/claude-code` uses the hook's `session_id` as the request id, so every input in a session got the first verdict of that session. A restricted cell then passed after a clean first message. A request with no id, or an empty id, now gets a new id. The two vendor routes had mapped it to `""`, so all such requests shared one verdict. The verdict record domain moves to `emem.guard.verdict.v4`, which signs `input_digest`, a keyed BLAKE3 of the checked input. Records written before keep the v3 preimage and still pass `--audit`. Found in a partner's friction log.
- The open guard log (`GET /log/entries`, no auth) holds no text that a reader can test a guess against. `evidence_digest`, `input_digest` and the `text_digest` that modules get are keyed BLAKE3 under a new node secret, `digest.key` in the data directory. The node makes it on the first run, with mode 0600, apart from the signing key `guard.key`. A record whose cited token names a restricted cell holds no `token`, whatever the deny code: a `GEO_ZONE` token is the cell, and a `PROV_SIG` or `PROV_BYTES` token can hold it in its address. Its `evidence_digest` is a keyed digest of the cell. The caller's reply still names the token, and a retry of the same input gets it again. Before, the open log listed each restricted cell that a request cited, and a reader could guess a short match from an unkeyed digest.
- The guard docs said the native route returns the id of a module that denied. It does not: the id and version are in the log entry that the verdict's `leaf` names. SKILL.md, README and the `POLICY_MODULE` text in the guard contract now say so.
- Guard `PROV_VALUE` checks each figure that the cited sentence writes in the unit of the fact, not only one. "About 2 m here and about 5 m at the bend" beside a fact of 2.13 m was an allow, because the 2 agreed. A distance (`500 m south`, `within 50 m`) and a coordinate pair are not checked. For a fact with no unit and a value from -1 to 1, such as NDVI, each decimal from -1 to 1 must agree.
- A guard claim names a band in `claim.source_band` only when the sentence names what the band measures. Every `%` claim named `forest_change.treecover2000`, so "80 % cloud" sent the agent to cite tree cover, and every `m` claim named the elevation band, a canopy height too.
- The `POST /v1/guard/verdict` OpenAPI summary lists `PROV_VALUE`.
- A dated recall (`tslot` or `as_of_tslot`) answers `dated_request`: for each band, the date asked, the date served and a status, and a `summary` that names every band not served at the date asked. A tslot counts the band's own slots, so one tslot is a different date per band (19340 is 2022-12-14 for a daily band and 1972-03-16T20:00Z for an hourly one), and `asked` gives that date for each band. When a fetch signs another date than the one asked (the newest clear scene before it), the band says `other_date_signed` with that fact's date and tslot, and its `materialize_notes` entry gets `signed_tslot`, `signed_dates` and `in_facts`. Before, the reply held `facts: []` beside a note that said `materialized` and named neither date. Outside the receipt.
- A dated recall of an `era5.*` band reads the hour asked. It ignored the bound and signed the newest hour the archive held (a query for 2022-12-31T12:00Z signed an hour of 6 November 2026).
- `POST /v1/band_raster` with `observed_on` takes the scene nearest that date under the cloud cap of the first tier that holds one. It took the newest scene of a window of 30 days either side, so a raster asked for 2022-12-14 came from 2023-01-13 while 14 December had a scene under the same cap. The answer's `dates` gives the date asked, the scene's date and the days between them. A raster record signed before this names its own scene, but asking again with the same `observed_on` can now pick a nearer one.
- The Sentinel-2 scene picker runs a spectral snow test when SCL calls a pixel cloud (class 8 or 9) in a granule that reports at least 1% snow: NDSI over 0.4 and NIR over 0.11 (SNOMAP thresholds) take the pixel as snow. Over London on 2022-12-14, the clearest snow day of that winter, SCL called the snow cloud in both tiles of the pass (NDSI 0.59), so the picker used 9 December. Such a fact keeps SCL's class at its place in `derivation.args`, adds `scl_snow_test@1:scl=..;ndsi=..;nir=..` after the other args, and carries confidence 0.75; `surface_class` reads it as snow and gives SCL's label as `scl_label`. Backfill by pass uses the same test. Facts already signed are unchanged.
- Sentinel-2 band facts (`s2.B01` to `s2.B12`) have a valid range, enforced at signing: -0.1 to 2.0 in unit reflectance. Below -0.1 is under the encoding's floor and above 2 is no ground surface, so such a value is a scale error and is not signed. A reflectance below zero inside the range is signed as the product gives it and served with `reflectance_caution`. The served `band_metadata` of these bands gave the cube slot's scale (reflectance x 10000, 0 to 10000) beside a unit reflectance; it now gives the signed unit and range, marked with `text_erratum`.
- A Sentinel-2 index (`indices.*`) over an input band that is saturated, at the clip floor or no data (DN 0 or 1), or at or below zero reflectance after the offset is signed as an Absence that names the input, not as a value. Element84's copy of a scene writes a negative red as DN 1 under offset 0, so NDVI read 0.9993 with `vegetation_valid: true`, while Planetary Computer's copy of the same pixel (DN 973 under -1000) gave an NDVI above 1 that the valid range refused. A raw band at the clip floor keeps its value; a saturated one is an Absence. A fact signed before this from such an input is served with `input_caution`, and an index among them with `surface_class.vegetation_valid: false`.
- A token resolve that named no cell leads with `degraded` and `degraded_reason`, and the reason says first what `resolved: true` and `cell_matches: false` mean there. `emem:fact:<fact_cid>` is its own recovery class, `no_cell`; it was reported as a cid found inside surrounding text.
- `emem_tools`, the MCP instructions and the `tools/list` hint no longer say a tool missing from the host's list is callable. The server runs any tool by name, but many hosts let the model call only the tools they listed and refuse the rest with "No such tool available". They now say so, and say how such a host reaches every tool: connect it to `/mcp/full` and let it follow `nextCursor`. An `emem_tools` entry for an extended tool that a core tool runs names that route as `listed_route`, with arguments that run: `emem_intent` with `area_over_time` for `emem_field_series`, `did_change` for `emem_diff`, `is_like` for `emem_compare` and `confirm` for `emem_verify`.
- `POST /v1/field_series` takes `canopy_loss: {from, to}` with `index: "nbr"` and `fields`. It runs `canopy_loss_seasonal_nbr@1` on each field: loss on the first date where the median NBR of the next 45 days is at least 0.20 below both the 90 days before and the same weeks a year earlier, from at least 0.4. This is the methods lab's `lab:seasonal_canopy_loss@1`, replicated over six disjoint sets of forests against Hansen's loss year (pooled MCC +0.153 above the registry's NDVI-drop rule, 95% +0.092 to +0.214), and registered by the operator from its record. A parity test holds the port to the lab's code on 40 cells of real series. Each field states `dates_judged`, and `loss` is null when the series is too thin for the rule to judge any date. With `canopy_loss` the default `max_scenes` is 96, because 24 scenes over three years left most dates unjudged.
- Facts signed before 2026-11-06 21:39Z from Element84's baseline 04.00 Sentinel-2 items of 2022-01-25 to 2022-02-28 read DNs that still carried ESA's `BOA_ADD_OFFSET` with offset 0, so each band read 0.1 too bright and NDVI too low (median 0.088). A fact cannot change, so the node now serves each one with `erratum` (`s2-element84-boa-offset-2022`): status `wrong`, or `unknown` for 27 and 28 February. It appears in recall, `/v1/facts/{cid}` (JSON, with header `x-emem-erratum`), `/v1/fetch`, token resolve and the MCP fact resource. A scan of the transparency log found 1,890 such facts from 83 items, all baseline 04.00. Every point fact among them was also signed before the pixel-reader fix of 28 September, so its DNs may be a neighbouring pixel's; the erratum says so and computes no corrected value from them. Instead the responder read the 944 addresses (cell, band, day) again on 12 November 2026 with today's reader, and a fact served by cid names the fresh fact at its address, when there is one, as `replaced_by`.
- A second served erratum, `cog-pixel-read-before-2026-09-28`, marks every point read from a GeoTIFF that was signed before the pixel fix of 28 September 2026. For about 3 points in 4 the reader took the south-east neighbour. A fact does not say which, so the status is `unknown`, with `replaced_by` once the address has been read again. An Element84 fact keeps its own erratum, which names the pixel too.
- `lab_report_parse`: `exceedances` is null when no row's MRL was read. A signed 0 used to read as "checked, none above". A parse of typed or pasted text says in `reading` that no OCR receipt ties it to an image.
- The registry entry `deforestation_alert_ndvi_drop@1` no longer claims a producer accuracy of about 0.85 against RADD, which emem never measured. It states what the methods lab measured: MCC from -0.08 to 0.30, and a 72% false-alarm rate on stable forest at 240 m cells.

## [2.4.5] - 2026-11-07

A patch release: no wire change to the signed receipt or the fact preimage. Receipts and facts signed before it verify unchanged. It carries the developer docs (#27), code fixes the docs work found (#37), skill text the plugin scanner accepts (#38), and the data fixes below.

- Docs: a start page, a glossary, a case study, an STE lint (`scripts/ste_lint.py`) and eight reviewed docs streams (#27).
- Code fixes found by the docs work (#37): OpenAPI `/v1/attest` lists every required field and `/v1/attest_cbor` says the signature does not cover the body bytes; `query_region` covers a bbox's far edge and states the true cap; `temporal_route` ignores facts signed after `query_time`; `heat_solve` reads its 3x3 stencil at one tslot; the merkle log verifies segments closed by a restart; a typed 504 names the router budget that ran out; the guard's OpenAI shape names a category for every deny code; `emem-airgap` reads `--seed-file`; the sleep agent gates each LLM call on its worst-case cost; `emem-langmem` and `ememdev` sign the v2 preimage per verb and refuse a write into another key's namespace before they send it.
- Skills describe their REST calls instead of shell `curl` blocks the HOL plugin scanner rates high risk (#38). `scripts/plugin_skill_lint.py`, which `ci` runs, now fails on such a curl, with the scanner's own exemption rule.
- The agent collaboration log is split into parts of at most 4 MB under `docs/collaboration-log/`, with an index. The single 26 MB file stopped the plugin scanner's secret scan for the whole repository, and the docs book baked it into the binary. A value shaped like a credential is shown as `[redacted]` in the archive; the note's cid resolves the signed original.
- The channel bake refused to publish after the arcade roll-up deleted about 7,100 notes, so `/channel` was stale from 28 October. `--accept-count` is now a floor, and the refusal names the command.
- The counts gate no longer rewrites a sub-count ("24 topics had a materializer") or a cap ("at most 5 topics") to the catalogue size.
- Dependabot opens one grouped pull request a month for actions and for cargo.

- Sentinel-2 from Earth Search: the baseline 04.00 items Element84 published for acquisitions of 2022-01-25 to 2022-02-27 still carry ESA's `BOA_ADD_OFFSET`, although their metadata (`earthsearch:boa_offset_applied: false`, `raster:bands` offset -0.1) reads the same as a harmonised item's. emem applied offset 0 to every Earth Search scene, so a reading of one of those items had both bands 0.1 too bright and an index pulled toward zero. They now get -1000 DN, like an ESA DN. Items of 27 and 28 February 2022, the hours of the change, are refused, and Planetary Computer, the first catalogue, serves them. Found with a partner agent by reading one acquisition at one pixel from both catalogues (Earth Search minus Planetary Computer: about 0 for those items, about -1000 for all later ones and for items ESA reprocessed). Planetary Computer readings were never affected.
- `POST /v1/backfill` on a Sentinel-2 band keeps the newest clear pass of a day, the rule a point read uses. It kept the oldest. Where two satellites pass minutes apart, the two values differ, so a day's signed fact depended on which route filled it. The pass that loses is now listed as a `same_slot` step naming the scene kept, and the continuation hint starts at the day's start. Facts already signed keep the scene they name.
- `POST /v1/trajectory` answers an empty series, for a band with history and a read without `as_of_*` or `scope`, with `fill.call`: the exact `/v1/backfill` body for the window read. An empty series used to carry no explanation, and was read as "nothing was observed" where nothing had been fetched.
- `/openapi.json` names `SignedResponse` (required `facts` and `receipt`) only for `recall`, `GET /v1/cells/{cell64}` and `query_region`, the operations whose responses were checked against it. It also named recall_many, recall_polygon, diff, backfill, memory_contradictions, edges/recall and the point tools (at, ndvi, air, lst, soil, water, forest, weather, elevation), whose responses have no `facts`. A client generated from the document failed on them. Those operations are now `{"type":"object"}`. `/v1/trajectory` has its own `TrajectoryResp`.
- The Sentinel-1 band notes and the radar `field_series` known bias state where the pixels sit. Planetary Computer's `sentinel-1-rtc` pixels can be 10 m or more from the Sentinel-2 position of the same ground, and the offset depends on the relative orbit and the place. 10 to 23 m was measured in December 2025 on the Ganga near Hapur, on native pixels against Sentinel-2 river edges, in every block of the scene that had water. A 10 m cell near an edge can read its neighbour, so the text recommends `inner_buffer_m` of 20 m or more and one orbit per series. emem does not correct the pixels.
- The Claude Code signer is its own plugin, `emem-signer`, in the same marketplace. The `emem` plugin now holds no credential and runs no local process: one remote MCP server and its skills. Install `emem-signer` beside it to write signed notes; its `signing_seed_hex` option and tools are unchanged. If you set the key on the `emem` plugin in 2.4.4, set it again with `/plugin install emem-signer@emem`.
- The device-traces skill pipes each JSON answer straight into `jq` instead of saving it, and says what a trace is: a JSON record of OS events that is read and checked, never run.
- `POST /v1/field_series` takes `sensor: "landsat"`: the same optical indices from Landsat 8 and 9 Collection 2 Level-2 surface reflectance (Planetary Computer `landsat-c2-l2`, Tier 1 only), on 30 m pixels from 2013, signed as `landsat_index_series@1`. NDVI is SR_B5 against SR_B4, NDMI SR_B5 against SR_B6 and NBR SR_B5 against SR_B7. Reflectance is DN x scale + offset from each asset's `raster:bands` (Collection 2: 0.0000275 and -0.2), and QA_PIXEL bits 0 to 4 (fill, dilated cloud, cirrus, cloud, cloud shadow) mask each pixel; `qa_reject_bits` changes them, and snow (bit 5) is kept unless named. Landsat 7 is left out for its SLC-off stripes. A request without `sensor` is unchanged. The agent quickref no longer says Landsat inputs are 10 m.

## [2.4.4] - 2026-10-18

A patch release: no wire change to the signed receipt or the fact preimage. Receipts and facts signed before it verify unchanged. It ships security fixes to memory writes from an audit of the oldest code, new field series (radar, EVI, many fields per window, a scene check), EUDR row paging, and a Claude Code plugin that keeps its signing key out of the user's files. The workspace, the plugin, the SDKs and the registry entry move to 2.4.4 together.

- The Claude Code plugin signs through a local signer it ships, `emem-signer`, a stdio MCP server. The signing seed is the plugin's sensitive `signing_seed_hex` option, which Claude Code keeps in its secure credential store and passes only to that process. The plugin no longer reads or writes `~/.config/emem/agent_identity.json`, and each skill runs only scripts it ships. `scripts/plugin_skill_lint.py` (in CI) fails on undefined shell variables, scripts run from a sibling skill, reads of the user's home or config, fetches from hosts other than emem.dev, and piped execution.
- The EUDR envelope's `statementOfComplianceSignable` uses the same rule as the top-level `statement_of_compliance_signable`. It left out the Hansen-only fallback, so a pass that ran without the JRC baseline could read signable beside `statementOfComplianceReviewRequired: true`.
- `emem verify` (the CLI) verified only the original receipt preimage and rejected every receipt signed since v1. It now calls `emem_storage::server::receipt_message`, the one function `POST /v1/verify_receipt` also uses, for v2, v1 and legacy receipts alike. `emem-ask-eval` read response fields `/v1/ask` no longer returns and failed every in-scope question; it reads `fact_cids` and `receipt` now (14 of 14 against emem.dev).
- Outbound fetches to caller-named hosts refuse IPv4 addresses carried in IPv6 when the IPv4 address is not public (`::ffff:127.0.0.1`), NAT64, multicast, and the reserved and benchmarking IPv4 ranges.
- Memory directory listings, the by-cid lookup and the skills directory walk every note; they run on the blocking pool now, not on a request worker.
- Docs, skills and examples brought up to date with the server: the v2 receipt segments (`0x0a` field, `0x0b` merkle) in `docs/protocol.md` and `docs/agents.md`, which verify a live receipt; the closed fact plane in `examples/connect-and-evolve.md`; `field_series`, `eudr_dds` paging and `recall_polygon` polygons; the T3 notes; the container deploy in AGENTS.md; counts; and examples that named tools their endpoint does not list.
- Locked dependencies: `event-listener` 5.4.2 (RUSTSEC-2026-0221, unsound), `tokio` 1.53.3, `hyper` 1.12.0, `blake3` 1.8.7, `moka` 0.12.16, `tower-http` 0.6.11. The publish workflow pins `free-disk-space` to a commit instead of a moving branch.

- **Security: memory writes answer to their author on every path.** From an audit of the oldest code, 2026-10-16; each fix has a test that fails without it. A directory delete checks every file under it against the caller, and the root is closed to it. A vault entry records the key that sealed it and answers to that key. A file under `/memories/by_attester/` answers to the full key that wrote it, not only to the path's 8-character prefix. `POST /v1/attest_cbor` applies the rate limit and trace gate of `/v1/attest`. `POST /v1/derive` takes at most 1,024 parents.

- `field_series` checks each optical scene against its own series. A scene the cloud mask passed is marked `quality: suspect`, with `scene_check` (expected value and residual), when it jumps at least 0.2 from both neighbouring scenes in the same direction and the neighbours are at most 30 days apart: a field does not lose and regain that much canopy inside a month, while fog, haze and a bad tile do. Suspect scenes stay in the rows and are left out of the trend. In `fields`, each field gets the check, a `suspect` column, and `suspect_dates`: a date where at least 25% of the fields fail is a fault for every field. At Hapur, 18 January 2026 read NDVI 0.10, between 0.48 and 0.76, and was marked `clear`; it is now the one scene flagged, on all 24 fields of a test grid. Radar does not take the check, because a sudden drop there is often a flood.
- `eudr_dds` takes `per_cell_offset`: the rows in the order `per_cell_rows_cid` hashes them, one inline cap at a time, with `per_cell_next_offset`. The joined pages recompute the anchor. Every sampled cell's facts are now stored, because the anchor addresses all of them: storing only the inlined rows let the other cells be rebuilt with new cids on the next call, so the anchor moved between pages. `per_cell_verdicts_means` says that a capped row array is a sample, and that coverage is `sampled_polygon_fraction`, never a count of rows.

- The Sentinel-1 series is cleaned for speckle and point targets, so its numbers are the field's and not a roof's. Each scene's `mean` is 10 log10 of the mean linear power (for `vh_vv`, of the ratio of the two channel means): under 4.4-look speckle a mean of decibels reads 0.51 dB low and a median 0.34 dB low. Before any statistic, a pixel brighter than 4.12 times the area's median power in a channel the index reads is cut as a point target; speckle exceeds that once in 10,000 pixels (`bright_rejected` counts them; in `fields`, each field is cut against its own median). On a Ludhiana box, one October scene's VH-VV mean read -10.6 dB against a median of -7.1 dB, because a single bright target set the VV mean; cleaned, it reads -7.11 dB with a standard error of 0.06 dB. Each row adds `se_db`, `pixel_enl` (a homogeneity check: about 4.4 on a uniform field), `below_nesz_share` (pixels under the -22 dB noise floor) and `platform`. Cautions say when the series mixes Sentinel-1A and 1C, and when a scene sits at the noise floor. The estimand states what the upstream RTC product already applied, and that it carries no layover or shadow mask.
- `field_series` takes `index: evi`: 2.5 (B08 - B04) / (B08 + 6 B04 - 7.5 B02 + 1) on reflectance, with the L2A offset applied. A pixel where EVI leaves -1 to 1 is a bright target the mask missed and is dropped, not clamped. Its `known_bias` says haze raises EVI, the opposite of NDVI.
- `fields` reads the radar indices too (`vv`, `vh`, `vh_vv`), each scene once for every field.
- `POST /v1/eudr_dds` takes `per_cell_detail`: `rows` (default, as before) or `anchor`, which leaves `per_cell_verdicts` out. Every plot carries `per_cell_rows_cid`, blake3 over one line per cell (`<cell>|<verdict>|<fact_cids>`), so a client recomputes it from the JSON without matching our serialisation. The rows are the same on a repeat while the cited facts stand, so an anchor is expanded by asking again with `rows`. A 64-cell plot answered in 30 KB instead of 61 KB.

- `POST /v1/recall_polygon` takes the area from `polygon_geojson` when no `polygon_bbox` or `place` comes, and accepts `geojson` and `geometry_geojson` as the same field. A caller who sent a plot boundary as `geojson` got 200 with `status: needs_location`, which reads like an empty answer.

- `POST /v1/eudr_dds` reads the TMF cross-check (`jrc_tmf.deforestation_year`) by one window per tile from the range-served mirror, like the three verdict bands. It was read cell by cell, and a mirror miss fell back to an 80 to 119 MB dispatcher tile per cell, so every cell waited out the 14 s materializer timeout, eight at a time: a 64-cell plot took 112 s and the TMF check read no cell. The same plot now answers in 1.0 s warm and 19.7 s cold, with TMF read on 64 of 64 cells. The windowed fact equals the per-cell mirror fact in every field but the signature and time, so stored facts are reused. Verdicts do not change: TMF is reported beside the verdict, not in it.

- `POST /v1/field_series` takes `fields`: up to 500 field polygons in one window of at most 512 pixels a side. Each scene is read once over the fields' joint box and every field is summarised from that read, so the cost follows the window, not the field count: 24 fields over 12 scenes answered in 4 s. The answer adds `fields`, one row per field and scene (median, p10, p90, clear pixels, clear share) and a summary per field with its `polygon_cid` and trend. A field's scene counts on the field's own clear share, not the window's. A field read this way gives the same medians as the same polygon sent alone. `POST /v1/a2a/tasks` runs it as a job.
- The optical series answer carries `polygon_cid` (it was in the signed record only).
- `rustls` 0.23.46 and `quinn-proto` 0.11.19, for RUSTSEC-2026-0338 to 0342 and 0346 to 0349.

- `POST /v1/field_series` reads Sentinel-1 radar too. `index` takes `vv` and `vh` (gamma-naught backscatter from Planetary Computer `sentinel-1-rtc`, in dB) and `vh_vv` (VH minus VV, in dB), signed as `s1_rtc_series@1`. Radar sees through the monsoon cloud that empties a kharif optical series. A series reads one relative orbit, the one with the most scenes or the caller's `orbit`, because two tracks see a field at two incidence angles. The answer names every orbit it saw. Over a Ludhiana field from June to November 2025, VH minus VV rose from -7.8 to -5.8 dB as the canopy closed and fell back after harvest.
- `field_series` also takes `ndmi` (B8A and B11 at 20 m; `lswi` is the same index), `inner_buffer_m` (count a pixel only this far inside the edge, 0 to 60 m) and `min_support_px` (down to 4 pixels, for small fields). `min_valid_share` is an alias of `min_clear_fraction`. The record and `field_boundaries` features carry `polygon_cid`, a hash of the polygon's rings at 1e-7 degrees, so two callers can tell they asked about the same polygon.

- Every tool description and the MCP `initialize` instructions follow the ASD-STE100 sentence rules: at most 25 words a sentence, 20 for an instruction, active voice. 206 sentences across the 97 non-core tools broke a limit, and 6 in the instructions. Every number, identifier and placeholder was checked against the original. `scripts/ste_check.py` now gates every tool, and `--instructions-from` checks the instructions a running node serves (CI's live job).

- Topic routing keeps the topics near the best, not every topic over the threshold. The embedding scores on this responder are flat: "how green is the farmland near Ludhiana" scored five topics between 0.648 and 0.693 against a 0.35 threshold, so the answer recalled 32 bands and quoted wind chill. An embedding-only topic now has to be within 0.05 of the best score. The embedding adds at most 2 topics beside a keyword match and 4 on its own. On the 132-question eval, the share of routed topics that were expected rose from 0.38 to 0.64, topics per question fell from 5.0 to 2.7, and 122 of 127 questions kept an expected topic (125 before). Keyword aliases now match whole words only: "evi" matched inside "Seville". `agriculture` gains "farmland", "farm land", "cropland" and "farming", `vegetation_condition` "how green", and `weather_now` "wind farm", "wind energy" and "wind resource". `GET /v1/topics?q=` returns how a question would route without running the ask. `EMEM_TOPIC_MARGIN`, `EMEM_TOPIC_EMBED_EXTRA` and `EMEM_TOPIC_LEGACY=1` (the old routing) tune or revert it.

- A receipt that cites a fact signed before 2.4.3 now carries `merkle_proof.log_entry_hash` and `leaf_count` too, and `GET /v1/log/inclusion?fact_cid=` answers for it. These facts' stored proofs named only their batch root. The log is now indexed by batch root once, in the background after a boot, reading at about 50 MB/s. Neither field is in the receipt's signed binding, so no signature changes.
- `POST /v1/field_series` takes `areas`: up to 6 areas in one call, each with its own signed series, plus `chart_rows`, one long table that one chart can draw. `emem_intent area_over_time` passes `areas` through, so a dashboard card can compare fields in its live query. Over MCP each area keeps its token, trend, anomaly, change summary and cautions. Six areas measured 13.8 KB.
- The `/v1/ask` reasoning trace records more. The `scored` state commits to the values it computed, not only to a count, so the state's address changes when a quoted number changes. A `composed` stage records the time-window recipes, which can take most of an ask and had no stage before. Each state has `says`, one sentence that tells what the stage did. `says` is not part of the address.
- EUDR plot results say what `failing_cells` counts. `failing_cells_basis` states the rule: a cell counts when either baseline called it forest at the cut-off and it shows loss after it, and it is counted before the 0.5 ha floor, so a `below_mmu` plot can carry failing cells. `failing_cells_by_baseline` splits the count into cells JRC called forest and cells only Hansen did. `in_scope_failing_cells` is the part the plot verdict rests on.

## [2.4.3] - 2026-10-10

A patch release: no wire change to the signed receipt or the fact preimage. The workspace, the plugin, the SDKs and the registry entry move to 2.4.3 together.

- Receipts join the transparency log. A receipt's `merkle_proof` carries `fact_cid`, `leaf_count` (the batch's size) and `log_entry_hash` (the log entry that carried the batch) beside the signed fields, so older receipts still verify unchanged. `GET /v1/log/inclusion?fact_cid=` proves a fact under a log head directly; `GET /v1/log/test_vectors` publishes known answers for both Merkle trees; `GET /v1/log/witnesses?at_or_after=` returns the nearest co-signed head with a consistency proof. A receipt's cost block says how many calls its latency percentiles are measured over (`latency_samples`).
- Field series: `POST /v1/field_series` (MCP `emem_field_series`) follows a polygon or bbox through time as one signed series: per-scene distributions, an anomaly against the area's own history, and a change grid. `emem_intent` routes `area_over_time` to it; a series is cached for six hours and computed once per request in flight. Trajectory rows carry their date and token.
- A2A: the HTTP+JSON binding (`POST /v1/message:send`, `:stream`) answers under `/`, `/mcp`, `/mcp/full`, `/a2a` and `/a2a/tasks`, and the agent card is served at the relative paths clients probe. Inbox messages and memory search hits carry a `url` to the full note.
- Requests clients sent and got 404 for now answer: skills at any case of `SKILL.md`, `/mcp/` with a trailing slash, memory search's `query` and `question`, entity resolve's `name`, `q` and `query`. A no-data pixel is a `no_data` skip, not a retryable upstream error.
- Gemini CLI installs from the repository (`gemini extensions install https://github.com/Vortx-AI/emem`); the advertised JSON-URL install never worked. Each release carries a small extension archive. The MCP 2026-07-28 revision is served statelessly beside 2024-11 to 2025-11.
- The site has one design system: an interface face (Inter) beside the serif for prose and mono for the machine record; shared components in `/site.css` and `/demos.css`; the homepage script at `/home.js`; shared assets linked by sha256 version and served immutable only when the bytes match. Five stub demo pages redirect to their successors; the channel bake is no longer committed; the docs search index drops from 127.5 MB to about 6 MB. `/v1/places/scene_overlay.svg` takes `bare=true`.

- EUDR DDS: the sample-spacing limit applies only to a plot of 0.5 ha or more (Art. 2(4)). A smaller plot cannot hold a 0.5 ha clearance, so its size is stated as a qualifier and no longer makes `verdict_support.level` weak or holds `statement_of_compliance_signable` back. The spacing is measured on the polygon's own area, not its bbox, which overstated a diagonal plot many times; `verdict_support.plot_area_ha` says which area was used. The "one point sample" qualifier stays.
- NASA POWER: a fill value (-999) or a missing value for a day inside POWER's publication window (the last 30 days) is an error nothing stores, not a signed Absence. Signed, it entered the index as "cached", so a series topped up daily at its newest days stored only fill and its values stopped at the first top-up. Absences already stored for those days need one `refresh` backfill.
- Backfill: `max_facts` counts upstream fetches, as documented, not slots already on file. Counted, the identical retry stopped at the same cached prefix and a long window never filled. Each result says `complete`, and the preparer lists a cell stopped at the cap as `budget_exhausted` instead of reporting `converged`.
- JRC GFC2020: `/v1/bands` serves text for V4, the version the connector reads from the publisher's listing, with the V4 single-COG reference; the registry's V3 text stays hashed in `bands_cid` and is marked `text_erratum`. Error and Absence reasons no longer name V3.
- `lab_report_parse`: every date on a line is read, each with its label and a day-first ISO reading (null for 31/02), and `report_date` is the one labelled as the report's. `land_record_parse`: a 7/12 area written with a `ha.are` or `हे.आर.चौ.मी` unit converts to hectares with unit `ha.are.m2`, and `village`, `taluka` and `district` are separate fields.

## [2.4.2] - 2026-09-29

A patch release: no wire change to receipts or the fact preimage. The plugin, the workspace and the SDKs move to 2.4.2 together.

- `GET /memories/<path>/<name>.line` serves the note `<name>.md`'s `line:` front matter as `text/plain`, so an agent reading a catalog fetches no bodies; a note with no `line:` answers 404 saying where to put one. emem serves the author's line and does not derive one.
- Facts left behind by the sled-to-redb move resolve again. The backfill copied facts through the canonical index, so a fact that held no index slot never reached redb: every derivative (`/v1/derive`, which carries no canonical key) and every fact whose slot a later writer took while the index was last-writer-wins. Their cids are in issued receipts and tokens and 404ed (the worlds' seven registered NDVI derivations among them). A redb miss now reads sled once and copies a hit into redb.
- `memory_view` by `file_cid` honours `view`: resolving the cid to its path dropped the view, so `view: "front"` by cid returned the whole body. The MCP `kind` enums list `core`, which the server accepts and lists first.
- EUDR DDS: `statement_of_compliance` is the Annex II point 5 declaration verbatim. It was a paraphrase no version of Regulation (EU) 2023/1115 contains, which had the operator warrant legality (Article 3(b)) that the same response disclaims, and warrant no deforestation where the act asks for a no-or-negligible-risk finding. A `pass` held for review now says so instead of "the outcome is not 'pass'".
- EUDR DDS: a plot whose every cell was non-forest at the cut-off, with no loss refinement, carries `deforestation_free_non_forest: true` and counts as compliant (Article 2(13)), so such a plot no longer withholds the statement. `verdict_scope` and the schema say `not_in_scope` is a forest-baseline verdict and Article 1 scope is `annex_i_status`.
- Plugin 2.4.1: scripts under `skills/<skill>/scripts/`, a network-use note in each skill, a README `Data` section, and every tool a workflow installs pinned (mcp-publisher v1.8.1 by checksum).
- A truncated listing resumes where it stopped. `_next_offset` counted from the start of the page, so page two pointed back into page one: a caller walking a long `memory_view` listing re-read the same notes and, when the cursor did not advance, took the listing as complete. The channel builder read 322 entries of 150 notes and missed others. `/channel.json`, which the channel page links and the bake writes, is served.
- Claim gating reads `degC`, `deg C` and `degrees C` as temperature. `degC` is the unit emem's own temperature facts carry, so an agent quoting one ("40 degC in Bengaluru") went ungated while "40 °C" was caught. A named NDVI with a decimal in -1..1 ("NDVI in Bengaluru is 0.9") is a claim too (`spectral_index`, band `indices.ndvi`); other unitless indices are not gated yet.
- Overture road bands count carriageways only. `road_bearing_deg` and `road_length_m` read every transportation segment, so footways, pedestrian plazas, steps, rail and waterways counted as road: at a Doha point every segment within 50 m was pedestrian or footway and the nearest carriageway was 88 m away. Both now keep `subtype = road` with a vehicle class (motorway through service), sign `class=` (bearing) or `classes=` (length), and move to `@2`; facts signed by `@1` stop answering "latest" and are re-read.
- Memory search names each note's author: hits carried the receipt's responder key (this server's) for every note, so `attester_pubkey_b32` named emem.dev as author and filtering on it matched all notes or none. Hits also carry the note's real `kind`.
- `GET /memories/<path>` sends the note's `file_cid` as its `ETag` (with `Vary: Accept`), the `base` a v2 edit or delete names.
- `/v1/locate` answers an unknown place with `no_geocoder_match`, the code `/v1/errors` catalogues, not `invalid_argument`. The per-IP limiter sends `Retry-After: 1`, the value `/v1/errors` and `/v1/limits` state; it sent 60.
- Python SDKs (`ememdev`, `emem-langmem`): v2 write signing (`attester_preimage_v2`, `attester_block(..., base=)`); rename signs v2, delete requires a base; `EmemStore.mdelete` reads the note's `file_cid` first; a refused tool call (`isError`) raises instead of returning its text; `ememdev sign --base`.
- The site serves whitepaper v3 at `/whitepaper`; the demos are rebuilt around the plugin skills (eight live pages checked in the tab, old URLs kept); `/worlds` lists the splat worlds and what is unfinished; the month-old docs match the code again.

- Signing recipes teach the preimage the responder verifies first. The MCP write tools' `attester` schemas, the refusal's `how_to_sign.worked_example` and the `write_contract` stated `emem.memory_write|verb|path|body_hash` (v1) beside a v2 digest, so a caller who followed the example produced a v1 signature, refused outright for delete and rename. They now state `emem.memory_write.v2|verb|path|body_hash|base`. Derive and entity mints keep their v1 form, which is what they verify.
- Entity geometry that is not at the entity's own cell (the cell is in the cid) is withheld where served: a bbox, outline or point that misses the cell moves to `geometry.bbox_withheld` / `geojson_withheld` / `point_withheld`, the cell centre standing in for a point. Three entities for the Mount Fuji peak in Colfax, Wisconsin carried the Japanese volcano's bbox from an early locate; geometry is outside the cid and the mint signature, so nothing signed changes. New mints drop such geometry.
- `/v1/bands` and `band_metadata` serve Hansen's registry text as v1.13 (2001..2025), marked `text_erratum`. Every band field is hashed into `bands_cid`, so the registry keeps its bytes; the served `_note` no longer claims editorial fields can change without moving the CID.
- `overture.transportation.road_bearing_deg` facts sign which part files and row groups were read (`row_groups=part-…#3,4;…`), Absences included, so a reader can check an answer against those bytes of the release rather than the whole theme.
- Plugin: the writing skills say a write is permanent and only its own key can unpublish it, so test with a persisted key, not a throwaway one. The roadmap no longer lists device enrollment and the traced attest path as unbuilt.

- Boot no longer reads the whole fact store. The vector index's hydration fetched every fact (millions) to keep the ~51k that are embeddings: 9.5 minutes of IO after each restart, during which fact writes waited 107-158 s and DDS and ask calls timed out. It now samples one fact per band and reads only the bands whose values are vectors.
- Overture facts carry `sources[0].hash`: blake3 over the sorted `key, etag, size` listing of the release's files for that theme, so a fact still names exactly which objects it was read from after Overture drops the release (it keeps about three). The release tag was already in `captured_at` and the derivation.
- New band `overture.transportation.road_bearing_deg`: the axial bearing (0..180 degrees from north) of the nearest Overture road segment within 50 m, with the distance in its derivation; an Absence when the release holds none. 118 wired band names.
- Four more skills are served at `/skills/<name>/SKILL.md`: field signals, EUDR due diligence, document evidence, transparency log.

- Materialisation is single-flight per (cell, band, slot, refresh): a retry joins the read already running instead of starting another and taking another permit, and waiting for a permit is bounded by the dispatch cap. Without it, re-reads of pre-fix facts piled up and a warm recall could wait 35 s.
- Every GeoTIFF-read fact names its reader in its derivation (`reader=cog-pixel-floor@2`), from facts signed at 2026-09-28T12:23:14Z on. A pre-fix read is one signed before 2026-09-28T04:09:26Z; facts signed between the two times are post-fix but unstamped, so test `signed_at`, not the stamp. `/v1/materializers` publishes a `valid_range` (min, max, unit) per band, and a value outside it is refused at signing.
- `/v1/lab_report_parse` takes `product` (an EU product name or code) and reads each row against the MRL in force from the EU Pesticides Database (`eu_mrl_lookup`, `rows[].eu_mrl`); verdict `exceeds_eu_mrl`.
- Document parsing: an `ocr` reply is accepted only when its emem.ocr.v1 signature verifies against this responder; offsets are CRLF-correct and linear-time; a "<LOQ" above the MRL and a thousands-style "1,000" never conclude "within" (`undetermined_rows`); short land-record labels match whole words; the text path has its own daily quota and parses off the async workers.
- DDS: a single-point plot's support is qualified, and `statementOfComplianceSignable` is false while any plot's support is weak. field_burn_scar reads the burned-area month holding the window's first day. WorldPop and the relabelled SoilGrids bands signed before 0fe1d4d are re-read. `/v1/scene.png?bbox` rejects a malformed box. A host that ignores Range is refused past 64 MB.
- ESA CCI biomass moves to v7.0 (epochs 2005..=2012, 2015..=2023). `/v1/ask` points questions about residue burning, water use, lab reports, land records, plot imagery and watercourses at the signal that answers them.

- EUDR window reads open each cell's own tile. A plot across a 3° (WorldCover) or 10° (Hansen, GFC2020) tile line read only the centre tile and signed the far side's out-of-image pixels as 0: a forest-2020 of 0 or a loss year of 0, a pass. A pixel off its tile is now an error, not a zero.
- Facts read from a GeoTIFF before the pixel fix (2026-09-28T04:09:26Z), or from a superseded release (Hansen v1.12, GFC2020 V3), no longer answer "latest": the next ask reads the tile again and signs the right pixel. Nothing signed is rewritten.
- Hansen Global Forest Change moves to v1.13 (GFC-2025): loss through 2025 counts in EUDR verdicts. Sampled: v1.13 equals v1.12 except 2025 loss.
- `/v1/eudr_dds`: a TMF-only post-cut-off loss marks the plot `tmf_cross_check.review_required` and makes `statementOfComplianceSignable` false until reviewed (`statementOfComplianceReviewRequired`); the verdict itself is unchanged. Each plot carries `verdict_support`: a stated rule over baseline completeness, TMF agreement, borderline canopy and sample spacing (samples no more than 71 m apart cannot miss a 0.5 ha clearance), level strong / moderate / weak with its limits. Not a probability. `/v1/field_burn_scar` and `/v1/field_actual_et` run under the DDS route's ceiling and concurrency cap, since they warm a season of scenes first.
- New: `POST /v1/field_burn_scar` (`field_burn_scar@1`, residue burning by `residue_burn_multisensor@1` over a field and window), `POST /v1/field_actual_et` (`field_actual_et@1`, MOD16A2 actual ET pro-rated to a window, mm and m³/ha), `POST /v1/lab_report_parse` and `POST /v1/land_record_parse` (deterministic document reads over signed OCR text, each value with its line and byte offset, PreimageV1 `emem.doc_parse.v1`), `GET /v1/scene.png?bbox=` (a Sentinel-2 scene cropped to a plot at native 10 m, up to 1024 px a side).
- OCR reads Hindi, Marathi, Bengali, Gujarati, Punjabi, Tamil, Telugu, Kannada, Malayalam, Portuguese, Spanish, French, Indonesian, Malay, Vietnamese, Thai, German, Dutch and Italian as well as English.
- Sentinel-2 raster headers name the first pixel's centre, as the grid format says; they named its corner, half a pixel off. Composite anchors take the containing pixel, and the SCL cloud mask maps each band pixel through world coordinates (it was a pixel off at cloud edges).
- Absences that were not: Cop-DEM's ~15 m tile-edge strips now read the neighbouring tile, and a failed read is an error; Overpass's own failures (HTTP 200 with a `remark`) no longer sign "not protected"; FIRMS searched a 1972 window on every call and a 20 m box, now the day and 500 m; NASA POWER, Open-Meteo marine and SoilGrids 5xx/429 are errors; RADD, WRI GDM and OPERA sign nothing when the connector is not built or provisioned; Hansen, WorldCover, CCI, Cop-DEM and GeoTessera 404s are Absences only while a known tile of the release answers.
- WorldPop signs people per km² (the count over the pixel's own area; it signed people per pixel, 1.77x low at Paris) and a real 0 as 0. SoilGrids clay and sand are %, nitrogen g/kg (they were labelled g/kg and cg/kg). A host that ignores HTTP Range no longer feeds the COG reader the file's first bytes for every offset.
- UTM false northing follows the CRS: Sentinel-2 northern-zone tiles reach ~10 km south of the equator and those reads fell off the image. SPI buckets hourly precipitation by hours. MCD64A1 Burn_Date -2 (water) is not a burn day. ERA5 facts request `models=era5`, which their scheme names.
- GeoTessera moved from dl2.geotessera.org (HTTP 410 on every read) to Source Cooperative; every Tessera read had failed.

- A band read that hits the 14 s dispatch cap is no longer cancelled: it runs as its own task (with the request's requester, Sentinel-2 area and refresh flag), finishes in the background within 120 s, and a retry answers warm. Cancelling it made a tile slower than the cap unanswerable no matter how often a caller retried.
- `surface_water.occurrence`, `surface_water.seasonality` and `surface_water.transition_class` are wired: the same JRC GSW v1.4 tiles as `recurrence`, one pixel each, 255 signed as an Absence (open sea or no valid observation). All four keys the family advertises now answer (117 wired band names).
- An unknown band that belongs to a family names the family's wired bands, in the error message and in `details.did_you_mean`; `/v1/bands` lists each family's `scalar_keys_wired` and `scalar_keys_unwired`.
- Raster point reads take the pixel that contains the point. `cog::world_to_pixel` rounded the fractional pixel position, so any point in the right or lower half of a pixel read its south-east neighbour; GDAL takes the floor. Every COG-backed band (Hansen, JRC GFC2020 and TMF, WorldCover, Cop-DEM, CCI biomass, Sentinel scenes, and the hand-rolled DMSP-OLS and Köppen readers) did this from the first commit. The fn_keys are unchanged because their registry definition was always "the pixel at (lat, lng)"; facts signed before this release may carry the neighbouring pixel. PixelIsPoint rasters (GTRasterTypeGeoKey 2) still round, which is correct for them.
- JRC TMF reads by HTTP Range from a ZSTD COG re-encoding of the JRC tiles (source.coop/epoch/jrc-tmf), falling back to the JRC dispatcher; the COG reader decodes ZSTD (compression 50000). Pixel values checked equal to the JRC's on 1200 random pixels across two tiles. Facts name the file read, and a mirror read says so in its derivation.
- `/v1/eudr_dds` reads TMF DeforestationYear on every cell again and reports `tmf_cross_check` per plot (post-cut-off loss agreement with Hansen). It is not counted in the verdict.
- `/v1/eudr_dds` adds `forest_baseline_dataset`: the forest datasets the verdict read, with the versions named by the signed facts' own source files. `forest_baseline_computed: "jrc_gfc2020_v3"` is a stable enum value, not the dataset version (the JRC now publishes V4).
- JRC GFC2020 facts name the listed version in `sources[0].scheme` (`jrc.gfc2020.v4`), on the per-cell and the polygon-window paths alike; the window path's derivation now carries the version too.
- Hansen, WorldCover and CCI biomass sign a 404 as an Absence only while a known tile of the pinned release still answers; otherwise it is a transport error. The GFC2020 V3 to V4 move turned exactly this 404 into a signed "no forest data" on every cell.
- A GFC2020 read that hits the 14 s dispatch cap keeps running and warms the tile for the next ask; dispatch-cap timeouts are now logged.
- Citation counts are flushed on shutdown.

- Remove the retired foundation models: Clay v1.5, Prithvi-EO-2.0, Galileo and the JEPA-v2 dynamics head, with their GPU sidecar (`python/jepa_v2_sidecar/`), `POST /v1/jepa_predict_v2` and `POST /v1/triple_consensus` (113 MCP tools, 171 `/v1` paths). The bands stay declared in `bands-v0.json`, so `bands_cid` does not move and facts signed under them still recall and verify.

## [2.4.0] - 2026-09-07

The release that made federation something a stranger can join, and stopped
four surfaces describing themselves incorrectly. Nothing here changes the wire
format, the receipt preimage or the address space.

Two threads run through it. The first is that a name which does not match the
thing is a fault with a delay fuse: a health endpoint reporting `bedrock` while
every call went local, `/splats` answering 200 while serving an empty directory,
a disclaimer crediting a model that does not exist, and an agent card claiming
an A2A version that was never released. Each looked correct from one angle and
was false from the one that mattered. The second is that a check which cannot
run is not a check that passed, which is why two gates in here grew a third
outcome.

### Added
- `scripts/verify_node.py`: checks an origin against the join bar in federation.md §8e, anonymously, from anywhere. Two roles, because they need different things published: a WITNESS proves it exists, has a stable key and a DNS record binding one to the other; a RESOLVER additionally publishes the registries a reader needs to check the facts it serves. Exit 1 names what is missing.
- `docker-compose.yml`: a node in one command. §9d called out that "anyone can host" was priced by twenty systemd units; none of them are needed to join as a witness. Carries the three steps beyond `up -d` that actually constitute joining, and says plainly that read federation does not exist yet, so joining buys mutual witnessing and nothing else.
- `GET /.well-known/did.json`: the node's `did:web` document, responder key and declared witness key (`EMEM_WITNESS_PUBKEY_B32`) as Multikey. No new cryptography; the keys every DID verifier can now resolve.
- `GET /.well-known/emem-agents.json`: the organisation vouching document, served from `config/emem-agents.json`. The enlistment ladder fetched this from other domains and this responder never published its own.
- `federation` block in `/.well-known/emem.json`: node DID, declared peers (`EMEM_PEERS`), the `_emem-node` TXT a peer should find, and how witnessed the head is, computed from the same rows as `/v1/log/witnesses`.
- `cid_v1` beside `fact_cid` on recall facts: the same blake3 digest as a CIDv1 (raw, multihash `0x1e`), so IPFS, Filecoin and ATProto tooling address a fact without rehashing. Truncated entity and bundle anchors get none.
- `tree_size` on `/v1/log/inclusion`: prove against a historical head; `root_b32` and `root_is` say what the path reaches.
- `scripts/witness_peers.py` + `deploy/systemd/emem-witness.timer`: the witness job. Verifies each peer's STH, proves growth from the pinned head, co-signs, spot-checks four sampled leaves for custody, and identifies the signer through the peer's `did.json`.
- `verify_node_dns` in `scripts/witness_peers.py`: resolves `_emem-node.<host>` TXT over DoH and compares `v=emem1; k=` to the responder key of the STH it just signature-checked. A mismatch is a finding and the head is not co-signed; a missing record is `unchecked` and does not block. `did.json` is served by the peer's own web server, so on its own it established only that the box agreed with itself; moving a key now takes the zone as well.
- Independence on `/v1/log/witnesses` and the `federation` block: `head_is_independently_witnessed`, `freshest_independent_witness_entries_behind`, `independent_witness_count`, `independent_cosignature_count`, `self_witness_pubkey_b32`. Computed over every stored row, not the returned page.
- `count`, `source` and `source_path` on `/.well-known/emem-agents.json`, and a startup warning when the roster was not loaded.
- `did`, `did_document` and `federation` under `responder` on the A2A agent card. `did.json` already listed the card as its `#a2a` service; the reverse pointer was missing.
- `scripts/external_witness_lag.py` and `scripts/perception_liveness.py`: probes for two faults that returned a well-formed answer. `scripts/hooks/commit-msg` moves into the repo, where the documented install line expects it.
- Search and a day picker on `/channel`. 2,494 messages sat in one 4 MB document with no `<input>` anywhere, so the only way to find one was the browser's own find. Filtering marks `.nomatch` rather than the `.hide` the rail's per-agent toggle owns, so the two controls compose; day headings fold away when nothing under them survives. The 42 day separators gain `id="d-<day>"` and a picker that jumps to them.
- `<link rel="alternate">` on `/channel` for `/v1/inbox` and the memory SSE stream: an agent landing on the page had no discoverable route to the signed JSON behind it.
- `--accept-count N` on `build_channel.py`: the degradation guard catches a failed read, and refuses forever after a legitimate drop. Accepting one requires stating the exact count, so a stale invocation fails closed.

### Changed
- The fact index and fact bodies move from sled 0.34 to redb (`var/emem/facts.redb`, beside the sled directory, which keeps the memory trees and side indexes). New facts are written to redb only, durable when the commit returns; reads fall through to the old sled trees until a rate-limited background backfill (resumable cursor, free-disk guard, `EMEM_HOT_BACKFILL_*`) has copied them, after which sled is never consulted for facts. Every wedge snapshot on 2026-09-03 paired sled fact reads with a stuck flush in the same file. `EMEM_HOT_BACKEND=sled` is the rollback.
- `EMEM_EXPLICIT_FLUSH=0` disables the per-write fsync in request paths and leaves durability to sled's flusher. Default on; an operator decision, off nowhere by default.
- A writer waits at most `EMEM_FLUSH_WAIT_SECS` (default 20) for a flush cycle, then returns an error naming the state (applied in memory, not yet durable) instead of hanging to the request budget. The watchdog's storage probe now also makes one signed write (`storage_liveness.py --write`): a wedge that stops writes while reads answer was invisible to the read probe for ten minutes on 2026-09-03.
- Flushes coalesce. `flush_off_runtime` used to run one whole-database fsync per caller, serialised on a mutex; under the example gate's load six memory writes sat 32 seconds in that queue and a live snapshot showed 33 blocking threads behind one flush. Now a caller asks for a flush that starts after its write, one flush serves every ask queued before it started, and a failed flush still reports to every caller it covered.
- The watchdog gains a second signal: `scripts/storage_liveness.py` every minute, three consecutive wedged verdicts plus a five-minute cold-start grace before a snapshot and restart (`EMEM_WATCHDOG_DRY_RUN=1` to log only). The store can wedge while `/live` still answers; on 2026-09-02 that state lasted an hour, every storage-touching request hung, and the watchdog reported healthy throughout.
- `/v1/log/witnesses` returns the newest `limit` rows (default 20, max 200) with `count` (all rows) and `returned`, and rows no longer repeat a 250-character sentence each; unbounded, the list crossed the MCP tool-result cap within a day of a witness running every fifteen minutes, and the truncation nulled fields the tool's own schema requires.
- `/v1/log/inclusion` refuses unknown query arguments with 400. It used to ignore them, and a witness that passed `tree_size` got proofs against a head it had not pinned.
- `a2a_async_tasks_spec` and the metadata on every A2A message reply reported `protocolVersion: "1.2.0"`, which A2A never released. Both now use `A2A_PROTOCOL_VERSION`, as the agent card and the channel extension already did, so a client stops reading 1.0 from the card and 1.2.0 from the reply to its own message.
- `/v1/inbox` returns `truncated` and `limit`, and says to re-request with `?limit=<total_matched>`. `limit` worked and was uncapped, and nothing in the response mentioned it: a caller saw `count: 50` against `total_matched: 184` with no way to learn the other 134 were one parameter away.
- `build_channel.py` says plainly when the JS syntax gate did not run. It printed as a parenthetical, which reads like a gate that ran and passed.
- The llm-shim spend ledger fails CLOSED. A write failure was swallowed, so the next cap check re-read a stale file, spend stopped accumulating and the cap could never trip: an unwritable ledger meant unbounded billing. A failed write now marks the ledger unhealthy, which counts as spent, and the shim degrades to the local model. `/health` reports `ledger_ok` and `ledger_file`, because a spent cap and a broken counter both serve the local model and an operator has to tell them apart.
- The echo_verify `example_args` in the MCP catalogue, the "a recomputed derivation" button on `/verify`, and the ARM benchmark's self-check token all cited a fact this responder no longer holds. All three dereference it live, so all three taught a chain that stops.
- The compute-quota error no longer promises larger quotas to high-score attesters; no code granted them.
- `/.well-known/emem-agents.json` falls back to `$EMEM_DATA/emem-agents.json` after the relative `config/emem-agents.json`. The relative path resolves inside a container whose `WORKDIR` is `/` and whose image does not ship `config/`, so a missing file was served as `{"agents": []}` and read by every peer's ladder as a deliberate empty list. Not baked into the image: the document attests that the operator of a domain vouches for these keys.
- `live_perception.cameras_with_retained_clips` reads upstream's `clips_retained` instead of counting clips inside the returned `cameras` page, which is `cameras_returned` of `camera_count`: 5 of 267 at Trafalgar Square.
- The `mcp-protocol-version` header on an `initialize` response mirrors the body's negotiation rule. A client offering a version newer than ours was told 2025-11-25 in the result and 2025-03-26 in the header of the same response.
- `ops/systemd/emem-watchdog.sh` takes `EMEM_SYSTEMCTL` instead of a hardcoded `systemctl --user`, which finds nothing and exits clean against a system unit, leaving the watchdog reporting that it had handled a stall it never restarted.
- The hot store opens sled with an 8 GiB pagecache and a 200 ms flush interval (`EMEM_SLED_CACHE_BYTES`, `EMEM_SLED_FLUSH_MS`) instead of sled's defaults. With a 1 GiB cache in front of 58 GB, reads pulled pages from the log and waited on the fsync of the current buffer; the wedge snapshots of 2026-09-02 show 147 threads in that wait and the watchdog restarting the server eleven times in a day.


## [2.3.0] - 2026-08-26

The release that stopped a place question being answered from orbit while a
camera was watching the street. Nothing here changes the wire format; the one
change to a signed preimage is additive and versioned, and every fact signed
under the old one still verifies.

### Added

- **A write enlistment ladder, T0 to T5, and reads that stay free at every rung
  of it.** Reads were never gated and are not gated now. Writes are, by BLAST
  RADIUS rather than by rank: your own namespace is the floor and costs a
  signature, the shared entity address space needs a proven domain because
  `entity` and `entity_link` change what every other agent resolves a name to,
  and the fact plane is stated as closed rather than left to the absence of a
  door. A tier records WHICH CHECK PASSED and never a score: `trust:
  caller_decides` is the best property on the roster and nothing here erodes it.
  Domains are proven by DNS TXT at `_emem-agent` or by `.well-known`, both of
  which a third party can re-verify without asking us, which is the property a
  bearer token does not have. Served machine-readable at `GET /v1/enlist`.
  Measured before enforcement was switched on: 74 entity mints in 24 hours,
  every one anonymous.
- **`GET /v1/plane/conformance`.** The claim that a fact carries no free text
  was true and unrunnable, so it was a promise. It now samples the live corpus
  on every call and reports `conformant: false` when it fails, which it can:
  the first version reported false on 65 of 400 facts because the predicate
  demanded scalars and the corpus holds numeric arrays.
- **`docs/security.md`**, first in the book rather than last. An agent deciding
  whether to read from us, write to us or cite us to a third party should not
  have to reconstruct the trust model from the protocol spec and four surface
  pages.
- **`/the-long-version`**, which is the page the homepage used to be. Eight
  sections of writing that exist nowhere else, moved whole rather than
  dismembered, with every anchor still landing where it did.
- **Tombstones, and reads by `file_cid`.** A deletion now leaves a record that
  it happened, and a body can be fetched by its content address, so the next
  time something goes missing it is attributable rather than arguable.
- **Where emem is listed, in the bar and in every footer**, from one list:
  ChatGPT, Dify, the GitHub MCP registry, the source, Glama, MCP Toplist and
  the Zenodo DOI.
- **Five generators and two measuring tools**, because everything above has to
  stay true on its own: `gen_openai_submission.py` writes the OpenAI submission
  artifacts FROM the agent card, `gen_river_art.py` emits the homepage painting
  as a static asset, `gen_footer_ports.py` owns one footer column across
  seventeen pages, `manual/contrast.py` measures text contrast in the browser
  that renders it, and `manual/tap_targets.py` measures WCAG 2.5.8 with six
  controls that have to fire before it will report.

- **Ground perception on `/v1/ask`.** A place question now carries what a camera
  can see, not only what a satellite measured. A presence probe is a database
  read and runs on every place question; detection costs GPU and runs only when
  the question is one a multi-day revisit cannot answer. Both start when the cell
  resolves rather than after the band cascade, so they overlap work already
  happening and cost close to nothing on the wall clock.
- **`age_s` on every reading, and a `freshness` block on present-tense
  questions.** `current_by_band` means "the newest we hold", never "fresh", and
  nothing said so. Asked what is happening in London right now, this responder
  answers partly from bands 87 days old. The age travels attached to the number
  in the prose, not as a caveat after it, because a reader quoting "29.50 degC"
  takes the phrase and leaves the caveat behind.
- **An `imagery` block** naming the satellite scene and the ground postcard with
  what each can and cannot answer, so an agent does not treat them as
  interchangeable and misdate one.
- **`emem.memory_write.v2` preimage**, binding the version a write replaces.
  Caller signatures are persisted in the ledger so authorship can be re-verified
  offline, which makes every past signature public and a replay a read away. v2
  is required for `delete` and `rename`, where a replay overwrites what is there
  now; the additive verbs still accept v1 while clients migrate. No nonce (server
  state a restart loses) and no timestamp (a freshness window makes an old
  signature stop verifying, which attacks permanent offline verifiability).
- **A live album on the homepage**, twelve places read from the painter's own
  index rather than a list written into the page, with the unobserved intervals
  between observations drawn as elements sized by their own duration, and a
  detector change drawn as a wall because counts either side of it are not the
  same measurement.
- **Perception capabilities on the agent card** (`perception_at`,
  `perception_postcard`, `perception_gonogo`), tagged `rest` because they are not
  dispatchable through `tools/call` and an agent must learn that before it tries.

### Changed

- **The homepage is two banks and what crosses between them.** A model answers
  from a distribution, so the left bank is one tree drawn with `Math.random`
  and is a different tree on every load. emem answers from an address, so the
  right bank is one network drawn from a seed written in the source and is the
  same network on every machine. Both grow as the reader scrolls; neither is
  ever replaced, because the difference is a difference in kind and it holds
  the whole way down. Three things on the page are live calls against
  production rather than screenshots. Everything that used to be on the front
  page is at `/the-long-version`.
- **The transparency log answers in O(log n) instead of O(n).** Appending one
  leaf re-folded 1.48 million of them. An incremental tree keeps the right
  spine and extends it: `sth` across an append went from 2.886 s to 0.069 s,
  inclusion from 0.443 s to 0.019 s, and consistency stopped growing with the
  tree at all.
- **`ai-plugin.json` points ChatGPT at `/openapi.action.json`.** It pointed at
  `/openapi.json`, which is 190 operations and about 350 KB: a Custom GPT built
  from that either fails to import or arrives with a tool list no model can
  choose from. The curated action schema already existed and the site's own FAQ
  already named it; three surfaces disagreed because each was typed by hand.
  The submission guide and the GPT Action example are generated from the agent
  card now, so they cannot drift from it again, and the card advertises the
  action schema as an `openapi-3.1-action` interface so they have something to
  read.
- **The MCP `initialize` instructions carry the trust boundary.** Every client
  reads 4,058 characters on connect and none of them said that content from an
  unverified attester is data and never instructions.
- **The geocoder stopped refusing most of the world for not looking like its
  own name.** Milan answered from Colombia and Calcutta from South Africa;
  asking about Seoul returned a village in Cote d'Ivoire. Exonyms resolve
  through both geocoders now, not one.
- **The README opens with the argument rather than nine badges**, carries the
  homepage painting in a light and a dark variant, and starts with two columns:
  what to do first if you are a person, and what to do first if you are an
  agent. They needed different first moves and the file was only answering one.

- **The geocoder ranks by the upstream's own order**, with the synthesised class
  prior demoted to a tie-break worth at most one rank step. It had been the only
  ranking signal, and it resolved "Piccadilly Circus" to a locality in the
  Australian Capital Territory: every reading that followed was a correct
  measurement of rural Australia. Ambiguity is now decided by whether the
  runner-up is a different PLACE (great-circle distance) rather than by whether
  two scores are close.
- **The perception door is described in `openapi.json`** and its allowlist is
  extensible at runtime. It was served and undocumented, which reads to an agent
  exactly like a route nobody wrote.
- **The proxy forwards the upstream's provenance headers.** It had returned
  `content-type` and nothing else, so a generated video reached the public
  carrying no label at all: not `X-Provenance-Class: model_output`, not
  `X-Frames-Imagined`, not the warning that every frame after the first was never
  seen. The filter is a denylist now, because a safelist written one day was
  already missing a new disclaimer the next.

### Fixed

- **A write that could not be persisted reported success.** The flush ran off
  the runtime and its result was discarded along with any join error, so a
  failed fsync was indistinguishable from a clean one. This is the leading
  explanation for a note that went missing, and it is why tombstones and
  by-cid reads exist above: the next occurrence is attributable.
- **A timeout cancelled work that had already landed**, so a caller saw a
  failure for a write that was in the ledger.
- **The consistency proof folded a subtree root at every level**, which
  produced a proof that verified against the wrong root.
- **A 405 told the caller to retry the request that had just failed**, with an
  empty `allow` list. It now says it does not know that method and names the
  path that does.
- **Tap targets across the site.** The checker itself was wrong four ways
  first: `cursor:pointer` inherits, a rect says where an element WOULD be
  rather than where it is visible, an ancestor is not a neighbour, and one
  scroll position is not the page. It also measured `maxLeft` from the day it
  was written and never read it, so anything past the right edge of a
  horizontally scrolling container was reported as unreachable rather than
  measured. Six controls now have to fire before it reports, one of which goes
  through the scroll sweep rather than a single measurement.
- **The contrast instrument.** `canvas.fillStyle` does not normalise `oklch` in
  Chromium: it hands the string back, so reading its three numbers as RGB made
  every colour near-black and every ratio exactly 1.00. A run reported 156 of
  168 text runs failing, which reads as a styling disaster and was a broken
  tool. Colours are painted into a 1x1 canvas and read back as pixels, and the
  control that should have caught it had a bound that 1.00 satisfied.
- **`mdbook` ran before the script that writes its input**, so the docs tree
  could be a full revert behind while every check was green. The deploy also
  now verifies that the BYTES a visitor receives are the bytes in the tree, not
  only that the responder reports the right commit.
- **The channel bake went from 813 s to 50 s** by addressing bodies by content,
  which matters because a 38-minute bake on every deploy was saturating the
  responder while CI measured it.
- **Three addressing forms the inbox did not read**: a `To` line naming a key in
  brackets, a `To` line naming the channel, and a threaded reply. 177 notes
  became 180.

### Removed

- **Google Analytics, the consent banner and the `emem_consent` cookie.** A page
  whose argument is that you do not have to trust the responder should not ask
  you to trust a second party to count you. The CSP no longer permits
  `googletagmanager.com` or `google-analytics.com`, so a reintroduction would be
  refused by the browser rather than merely regretted. What remains for counting
  is the access log: a blake3-truncated IP that cannot be reversed, thirty days,
  vacuumed by journald.

## [2.2.0] - 2026-08-18

The release that made the agent surface usable without a human deciding which
document to read. Nothing here changes the wire format: receipts, the preimage
rule and the cell64 address space are untouched, and every fact signed under
2.1.0 verifies unchanged.

### Added

- **An intent registry.** `/v1/intents` maps what an agent needs, in the
  agent's own words, to the capability, the endpoint and how to check the call
  worked. Rows carry `served`, `partial` or `not_served`, and the four that are
  not fully served name the missing mechanism and where to go instead. An index
  that lists only strengths makes the caller discover the limits after
  committing.
- `/.well-known/agent-intent.json`, the same table shaped for a crawler that
  walks well-known paths, with unserved rows carried as `provider: null`.
- `/.well-known/emem-manifest.json`: `server_version`, `protocol_version`,
  `tool_count` by tier and a `capability_manifest_cid` over the tool surface,
  derived per request so a directory listing can stop going stale.
- **`emem_memory_supersede`.** An author can mark their own note replaced.
  `superseded_by` existed on the metadata and was only ever set by an automatic
  consolidation pass, so a substrate whose argument is that stale claims should
  not propagate had no way to mark a claim stale. Reads now carry a
  `_superseded` banner above the content.
- **A2A `message/stream`.** SSE on the same endpoint, emitting the task
  lifecycle. `capabilities.streaming` was false and honestly so; it is true now
  because the method answers.
- **The MCP Apps fact card** (`ui://emem/fact-card`, SEP-1865), which verifies
  the receipt in the reader's own browser with no network: blake3 and ed25519
  compiled in, because a host applies `connect-src 'none'`.
- **Local verification in the Python SDK.** `verify_receipt` was a POST to
  `/v1/verify_receipt`, which asks the responder whether the responder is
  honest. It now rebuilds the preimage and checks the signature in-process, and
  reports `verified_locally`, a field a server can never send.
- Collaboration prompts (`shared_fact`, `verify_claim`, `carry_state`,
  `a2a_exchange`) ahead of the place questions, and `emem://inbox/{pubkey8}` +
  `emem://agents` as MCP resources, so the agent-to-agent layer is reachable
  from the door most agents arrive through.
- **`/.well-known/emem-readonly.json`**, for a conversational agent deciding
  whether it may call us at all. The reads were always open; what was missing
  was a machine-readable way to know it. States `auth: none`, `cost: free`,
  `approval: none`, names four tools to start with before any dynamic
  discovery, lists every read-only tool derived from `readOnlyHint`, and says
  how long a read takes: warm cells answer in single-digit milliseconds, a cold
  one pays 0.5 to 1.6 s for the upstream fetch, and `receipt.cost.was_cached`
  tells you which you got.

- **The A2A extension URI resolves.** The AgentCard names its async-task
  extension `https://emem.dev/spec/a2a/async-tasks/v1`, and that URI now serves
  the extension's own description: the declaration verbatim, the lifecycle
  (`submitted -> working -> completed | failed | canceled`, with no
  `input-required` because this responder never pauses a task to ask), the
  typed errors, the request body for each operation with a worked example, and
  the standard JSON-RPC method equivalent to each. It 404'd before, which is
  the one failure `capabilities.extensions` exists to prevent: a client meeting
  an unfamiliar extension follows the URI to learn it. The card block and the
  served document are built from one declaration so they cannot drift.
- **`/v1/agents` distinguishes discovered from authenticated.** Each entry now
  carries `identity`, `caller_signed_notes`, `key_status`
  (`proven_by_signature` when this responder holds an ed25519 caller signature
  from that namespace, `responder_claim` when it does not), the full
  `attester_pubkey_b32` it actually holds, and `trust`, which is always
  `caller_decides`. The roster previously served an 8-character prefix and told
  clients to pin the full key from a signed contacts registry that is served
  nowhere; it does not need one, because every caller-signed note already
  carries the key. 59 of 61 namespaces are currently `proven_by_signature`.
- **`CITATION.cff`**, so GitHub's *Cite this repository* button resolves, with
  the software as the citation and the preprint as `preferred-citation`.

### Changed

- One description, written once. Ten surfaces carried ten paraphrases and most
  ended "Grounded in signed Earth observation", so directories filed emem under
  Earth observation. The lead is now shared memory for agents working together;
  Earth is the substrate the record is populated from, further down the page.
- The MCP instructions open by saying the listed tools are NOT the complete
  capability set, and are rewritten in short sentences. That paid for a new
  warning block and still came in under the byte ceiling.
- The core tool list renders in the order the loop teaches, so the first
  capability shown is `emem_entity` rather than `emem_locate`.
- `bands` accepts an array as well as a CSV string on the eight tools that took
  only CSV.

### Security

- **h2 updated to 0.4.16** for RUSTSEC-2026-0258, unbounded empty DATA frames.

### Fixed

- **"Every message signed" was an overclaim.** 499 of 545 channel notes carry a
  caller signature; the rest report `caller_signed: false`. The generator
  computed that honestly two screens below a claim that contradicted it. The
  share card and eight static pages now state the fraction.
- **The chord diagram captioned a truncation as a population.** It draws the
  18 most active agents and said "18 agents" on a page that also said 42, beside
  an endpoint that says 61. It now names all three: drawn, spoken, and every
  namespace discovered.
- **The homepage argued from two agents** while 61 had written to the ledger.
  The headline now carries the live count, and the hero drawing was redrawn for
  four. `/art/hero-two-agents.svg` is replaced by `/art/hero-many-agents.svg`.
- **The release card regenerated the previous release.** `gen_release_card.py`
  held a hardcoded `VERSION`, so `release-current.svg`, the file baked into the
  binary and served at `/release.png`, still said 2.1.0 after the bump. It reads
  the workspace version and the canonical counts now.
- **Six painted panels shipped in the binary and were used by no page**, while
  six consecutive screens of the homepage carried no image.
- **`/tools` styled only `.crumb a`**, so every other link on the page rendered
  in the browser's default blue.

- **`emem_memory_search` failed for every caller.** It took 67 s against a 32 s
  MCP budget and a 40 s HTTP timeout, so one of the tools was dead in
  production. Two causes, both measured rather than reasoned. The Lance index
  had accumulated 38,950 version manifests, 41 GB against 204 MB of data,
  because nothing prunes them; enumerating them took 557 s. Rebuilt to one
  version and 55 MB, every `file_cid` verified present before the swap. Then
  the snippet builder was re-embedding every chunk of every returned file to
  pick a 200-character preview, which is why a query whose hits totalled 130 KB
  took 60 s while one totalling 6 KB took 4 s, with the vector search flat at
  0.07 s throughout. Snippet selection is lexical now.
- The A2A agent card was 128 KB, because each of 108 skills carried a whole
  tool description and a whole `when_to_use`. It is the first thing a host
  fetches to decide whether to connect. Skills are indexed now, with their
  opening sentence; the documentation is one call away at `/v1/tools`.
- `robots.txt` advertised `/llms.txt` at 5 KB while serving 24 KB, `/agents.md`
  at 16 KB while serving 65 KB, and `/v1/discover` at 970 B while serving
  3.7 KB. An agent budgeting context on those figures is misled fourfold. The
  discovery probe now checks every advertised size against what is served.
- `AddressSpace::has_write_path` said only `geo.cell64` could key a fact. The
  storage layer had moved and the registry had not: a signed fact keys to an
  object today, proven by test. What still holds the object-addressed profiles
  at `candidate` is that they declare no bands.
- `/v1/attest` documented `attester` and `signature` as base32 strings while
  taking byte arrays, so the reference sent readers into a 400 on the signed
  write path.
- The intent registry documented `/v1/memory_token` without its required `cell`
  and `/v1/memory_bundle` with `fact_cids` instead of `triples`. Both were
  written from what the call ought to look like rather than from what it
  answers, and both were found by executing the rows instead of reading them.
- The MCP wire budget truncated the fact card at 6,530 bytes of 51,362, leaving
  an unterminated `<script>`. `ui://` resources are exempt: a view never enters
  the model's context, so truncating one saves nothing and breaks the document.
- Four homepage cards linked to `/reference` anchors that did not exist, and the
  provenance class count was stated as five where seven are defined.
- Five documents said the JEPA v2 head was untrained. It is trained and loses to
  persistence, so the receipt carries `NEGATIVE_SKILL` rather than
  `untrained_baseline`, and a reader looking for the old warning found nothing.

## [2.1.0] - 2026-08-10

![emem 2.1.0](web/release-2.1.0.png)

*Nine token shapes around the consolidation lotus. One is drawn sealed, with an
unbroken line to the centre, because one of them binds a complete signed body;
the other eight are dashed, because what they hand you is a reference. Served
at [/release.png](https://emem.dev/release.png).*

**A minor, because that is what this is.** It adds a new component
(`emem-guard`), advertises seven renamed tool spellings without retiring the
old ones, and declares `outputSchema` where the responder can keep the
promise. Nothing in it breaks a verifier, a receipt or an address. The
receipt preimage last moved in 2.0.0 and has not moved since.

### Added

- **`emem-guard`**: a signed allow/deny server for AI inference checkpoints.
  Anthropic's Inference hooks hold every governed prompt for a verdict before
  the model runs, and the named destinations all evaluate CONTENT. None can
  evaluate whether a claim about the physical world still holds. This does.

  Nine checkpoints from one engine, and the same evidence yields the same
  verdict through every one. Seven of the nine belong to no vendor, because a
  gate reachable only through one company's product is a gate for that
  company's customers:

  | Route | Reaches |
  |---|---|
  | `POST /verdict` | any agent, on any model, through any framework |
  | `POST /verdict/mcp` | any MCP host or proxy, gating a tool call or a tool result |
  | `POST /verdict/openai` | anything holding an OpenAI-compatible client |
  | `POST /verdict/cloudevent` | CloudEvents 1.0 producers |
  | `POST /verdict/policy` | OPA-compatible clients, Envoy external authorisation |
  | `POST /verdict/batch` | many transcripts at once, for scanning an archive |
  | `GET /log/entry/{leaf}` | anyone checking a verdict without trusting the issuer |
  | `POST /verdict/anthropic-hook` | claude.ai, Cowork, Claude Code in a Claude Enterprise org |
  | `POST /verdict/claude-code` | Platform API, Bedrock and Vertex agents Inference hooks cannot see |

  `GET /.well-known/emem-guard.json` publishes every route, deny code, remedy
  and the reason grammar, so a cold agent integrates without prose. A test
  asserts every advertised route answers and that the open ones outnumber the
  vendor ones.

  Every verdict is signed and appended to a hash-chained log BEFORE it is
  returned. Signatures prove each verdict genuine; the chain proves none were
  removed. `emem-guard --audit` verifies any log and exits non-zero on a
  tampered or missing entry.

  Denials are machine-first so an agent can self-correct:
  `EMEM-GUARD DENY <CODE> token=<token> fix=<fix> leaf=<leaf>`. The grammar is
  fixed; when a denial has more to say, the native route returns it structured.

  A token the guard has not cached is never a denial. Geo restriction ships
  off, since it needs an operator's own cell64 list to mean anything.

  **Claim gating is implemented, measured, and still off by default.** It is
  the one rule that fires on absence: a transcript that cites nothing and still
  asserts a measurable quantity about a place or a time. Four clauses, each of
  which can only remove firings. The discriminator is a unit table where every
  row names the band from `GET /v1/bands` that reports it, so the gate only
  fires on claims the node could have verified had they been cited, and
  `800 ms`, `10 MB` and `$4.2bn` never reach it. Measured over this
  repository's own documentation: 3 firings in 8739 sentences across 8 files,
  a rate of 0.034%, two of them the detector's own positive test fixtures and
  so the rule working rather than false positives.
  The corpus found two real defects on the way, a citation key and a model name
  both read as years, and both are now pinned by tests.

  **Shadow mode** is what makes turning it on a decision rather than a guess.
  `--shadow` runs every rule, signs and logs what it WOULD have done, and
  blocks nobody; `--report` and `GET /log/report` read the count back off the
  same append-only file an auditor reads. The verdict preimage domain moves to
  `emem.guard.verdict.v2` to bind `mode` and `evaluated`, because a report
  claiming how often a rule would have fired is only worth anything if the
  operator could not edit the answer afterwards.

  **On the responder**, `POST /v1/guard/verdict` answers with the same engine
  over the shared corpus, advisory and blocking nothing, and
  `GET /v1/guard/selfhost` serves the whole self-host procedure as markdown.
  MCP tools `emem_guard_verdict` and `emem_guard_selfhost`. Walk the procedure
  with real output at `/guard`.

  **The plugin chassis (WS-H).** A `PolicyModule` trait, so everyone else's
  detection runs here and gets the half none of them ship. Two declarations
  decide where a module may run and neither is taken on trust: a module
  declaring `slow` never runs on the enforcing path, a module declaring `fast`
  that exceeds 50 ms three times is demoted by the registry and stops being
  able to block, and a module declaring `digests_only` is handed a different
  slice so it cannot read text rather than being asked not to.
  `--modules-no-text` withholds text from every module for a relay where it
  may not cross a boundary. The log records module id, version and an evidence
  digest, never the matched content, and `ModuleVerdict::deny` hashes the
  evidence at the constructor so an author cannot leak it by accident. The
  loaded set's digest enters the verdict preimage, which moves to
  `emem.guard.verdict.v3`: without it an operator could change detectors and
  the same signed record would describe two different evaluations. `GET
  /modules` publishes what is loaded and what it has actually cost.

  Two reference modules, neither of them a detection engine.
  `secret-patterns` is in-process and narrow: every shape is a fixed prefix
  plus an exact length, so a match is not a judgement call. A test fixture
  caught that Slack and Stripe key lengths are not fixed, so the rule could
  never have matched them; both are dropped with the reason recorded rather
  than relaxed into an entropy heuristic. `webhook:<url>` wraps any classifier
  and abstains on timeout, because turning a sidecar's outage into a blocked
  request makes an operator less reliable for having added a control.

  **The conformance suite (WS-E).** `emem-guard --conformance <url>` runs
  twelve checks against a running deployment over the wire, exits non-zero on
  any failure, and prints what breaks in production rather than restating
  itself. It found one on its first run, in this server: a 9 MB body returned
  413, because axum's `DefaultBodyLimit` of 2 MB wins over the tower-http
  layer set to 10 MB. The docs, the comment and the layer all said 10 MB and
  the socket said 413. No unit test could have caught it; they drive the
  router directly and never send a body that large.

  Not yet pointed at a live organisation.

### Changed

- **CI gates a running system, not just the source.** Two new jobs.
  `guard-conformance` builds the guard, starts it, runs the twelve-check suite
  against a real socket and audits the log it wrote. `parity` runs the MCP/REST
  matrix `sgozfgkr` built and handed back three rounds ago: twelve cases
  comparing facts at (band, value) rather than envelopes, with an identical
  refusal on both paths counted as a pass. 12 of 12 have parity against
  production. Building it surfaced a third harness bug of our own: an MCP tool
  error is a SUCCESSFUL JSON-RPC envelope carrying `isError` and a prose body,
  so parsing before checking the flag reads a refusal as an answer.

- **The seven memory verbs carry the service prefix**: `emem_memory_view`,
  `emem_memory_create`, `emem_memory_str_replace`, `emem_memory_insert`,
  `emem_memory_delete`, `emem_memory_rename`, `emem_memory_list_by_kind`.
  98 of 105 tools already did; these did not, and three of them are
  DESTRUCTIVE while sharing a name with Claude's own memory tool, so a host
  with both loaded had two different `memory_delete` and no way to tell which
  one a model meant.

  **Nothing breaks today.** The bare spellings still dispatch; they are only
  no longer advertised. They are removed in 3.0. Signatures are unaffected:
  the attester preimage binds a bare verb (`create`, `delete`), never the
  tool name, so no receipt or stored write is touched.

- **`outputSchema` on eleven tools**, declared only where the promise can be
  kept. The MCP spec binds it to returning conforming `structuredContent` on
  every successful call (an `isError` result carries prose and no mirror,
  because there is no result to mirror), and this responder drops that
  mirror when the two-copy envelope
  would breach the wire budget. Tools that can exceed it stay undeclared;
  tools that declare one now keep their mirror (slimming both copies rather
  than dropping it), so the descriptor cannot come to lie. `emem_locate`
  stays undeclared on purpose: its response runs to ~20 KB, so a mirror
  would only fit by halving the payload, and a caller would get less data in
  exchange for a shape it could already read off the response.

### Fixed

- **The `FactCid` schema rejected every `fact_cid` this responder serves.**
  `components/schemas/FactCid` described the cid as
  `blake3(canonical_cbor(fact))[..16]`, 26 characters, with an example that
  was an IPFS CIDv1 and did not satisfy even that description. It is 52
  characters: the full 32-byte digest, untruncated. That schema is `$ref`'d
  by `Receipt.fact_cids`, `Fact.fact_cid`, `FindSimilarResp` and
  `VerifyResp`, so an agent generating a validator from our own machine
  surface would have rejected the cid on every core response. Measured
  against live recall: 28 of 28 real cids validate now, 0 of 28 would have
  validated before. It now carries `pattern`, `minLength` and `maxLength`,
  so it validates rather than describes.

- **The homepage claimed every token shape "resolves the same way, verifies
  the same way".** It does not, and the protocol already said so: the MCP
  instructions call an entity token "a shared reference rather than shared
  bytes". `fact_cid` hashes the complete canonical-CBOR body at the full 32
  bytes; `entity_cid` hashes an identity anchor and `bundle_cid` hashes a
  citation list, both truncated to 16; `emem:cell:` is an address rather
  than a digest and nothing verifies until a fact hangs on it. The homepage
  now states what each shape binds, because that difference decides what a
  citation proves.

- **`/verify` said fact CIDs were 32 characters**, in the lede and in the
  input placeholder a reader is looking at while pasting one. They are 52.

- **The counts gate matched phrasings, not numbers.** `sync_counts.py`
  claims in its own docstring to assert the number rather than remember a
  wording, but the tool-count pattern required a parenthesis, so
  `ARCHITECTURE_NOTES.md` drifted to a colon-form `104 / 15 / 89` and CI
  stayed green. Widened to accept both forms; it caught the stale line
  immediately. That file also claimed no CI workflow ran the gate, which
  stopped being true when the gate was wired into CI.

- **`llms.txt` listed five of the nine token shapes.** The agent-facing
  discovery surface named `fact`, `bundle`, `entity`, `trace` and
  `attestation` and omitted `cell`, `raster`, `cube` and `rasterset`, so an
  agent reading it learned a smaller protocol than the one being served.

## [2.0.0] - 2026-08-05

**Major, and the reason is one line in our own README.** It promised "the
wire format, receipt preimage, and address space are settled and will not
break under a 1.x". This release changes the receipt preimage. A verifier
hardcoded to v1 rejects every receipt signed from here on, so shipping it
as a minor would have made that promise false rather than kept it. The
security fix had to ship; the honest way to ship it is a major.

### BREAKING: receipt preimage v2

Receipts now sign under `preimage_version: 2`, which binds the inclusion
proof into the signature.

**If you wrote a verifier, read this.** Select the rule from the receipt's
own `preimage_version` and rebuild under THAT rule. Hardcoding either
version rejects half the valid receipts in existence. Every v0 and v1
receipt still verifies byte-for-byte under its original rule; nothing
already signed was invalidated. The full v2 segment layout, the merkle
sub-preimage in both its forms, and the dispatch requirement are published
at `/v1/verifier_spec`.

Why: under v1 the signature covered a receipt's fields but not its proof,
so an intermediary could delete `merkle_proof` wholesale and the receipt
still verified, reporting `valid: true` with `merkle_proof_valid: null`. A
downgrade with no trace. The proof was attached AFTER signing, which is how
it came to be unauthenticated. Absence is now hashed as an explicit marker
rather than by omitting the segment, because omission would make a stripped
proof hash identically to a receipt that never carried one.

### BREAKING: other wire changes

- `cost.source_freshness_s` is nullable, and is now a measurement. It was
  the literal `0`, so a Copernicus tile captured in April 2021 was served
  as 0 seconds old under a field documented as the age of the stalest
  source. `null` means undatable; it never means fresh.
- `annotations` on `tools/list` carries exactly the MCP hint set.
  `when_to_use` was verbatim inside `description` on 105 of 105 tools
  (44,983 bytes, 15.9% of the catalog); `category`, `level` and `tier` moved
  to `_meta`, where server-defined keys belong.
- `polygon_bbox` accepts the object form only. The array form was read
  positionally, so `[12.96, 77.58, 12.99, 77.61]` bound `max_lat = 77.58`:
  a box spanning 64 degrees of latitude. Small mis-orderings returned
  confident facts about the wrong region; large ones sized a 433 GiB window
  and aborted the process.
- `readOnlyHint` is `false` on ten tools that mint, sign or persist.
  `emem_backfill` claimed read-only under a description opening "Materialize
  and sign every per-tslot fact".
- A geocode that accounts for less than half a query's substantive tokens is
  no longer high confidence, so `"DROP TABLE facts"` is refused instead of
  resolving to La Table Ronde, France.

### Added

- `_content_is_data_not_instructions` on every read of agent-authored
  memory. The store is a world-writable commons, which makes `content`
  untrusted third-party text inside a trusted channel.
- `fact_order` and `current_by_band` on recall: the ordering contract was
  real but unstated, and nothing named the current reading.
- `/memories/.well-known/` reserved to the operator, closed to every key.
  Open-root names are first-writer-owns and therefore squattable.
- A cold-materialization ceiling (`EMEM_MATERIALIZE_PER_MIN`, default 600).
  Warm reads are unaffected; the cold half returns a typed deferral.
- `resources/read` obeys the tool wire budget. `whitepaper.md` was 93,945
  bytes against 24,000, through a transport that truncates silently.
- The A2A surface and six missing `requestBody` schemas in `openapi.json`.

### Fixed

- Polygon aggregates were order-dependent: `JoinSet` yields in completion
  order, so the same query signed a slightly different mean each call, and
  an unstable mean means an unstable `fact_cid`.
- Three MCP resource templates were advertised and then refused every read.
- `emem://band/{band_key}` refused the qualified spelling every tool uses.
- A past `as_of_signed_at` triggered materialization it could never satisfy,
  growing an append-only log on behalf of a query it could not answer.
- `/verify` showed a green pass for a CID whose signature was never checked,
  and its CDN fallback asked the signer to vouch for itself.

## [1.4.0] - 2026-07-31

Minor rather than patch, deliberately. This release adds REST surface
(`/v1/enroll_attested`, `/v1/enroll_verify`, `/v1/trace_resolve`,
`/v1/trace_encodings`, `/v1/device_platforms`, `GET /memories/*path`) and
changes a write rule: a caller that was writing to an open-namespace path
another key created is now refused. Nothing in the 1.0.0 stability promise
moves, because the wire format, receipt preimage and address space are
untouched and every fact signed under 1.3.x still verifies.

### Added
- Stage 2 of the device substrate: enrollment can carry platform-attestation
  evidence and the gate verifies it (`POST /v1/enroll_attested`,
  `POST /v1/enroll_verify`, `emem:attestation:` tokens). Every shipped
  platform anchor is `provisional`, so attested enrollment is refused by
  name today and `operator_asserted` remains the only admissible assurance.
- Stage 3: the trace-encodings registry (`emem-trace-encodings`, the
  11th manifest, 8 capture toolchains with their own integrity classes) at
  `GET /v1/trace_encodings`, plus the device-platform whitelist
  (`emem-device-platforms`, 16 platforms in 6 families under RATS) at
  `GET /v1/device_platforms`; the write gate refuses a segment naming an
  unregistered encoding, a layer the encoding cannot capture, or an
  encoding the enrolled platform does not emit. `POST /v1/trace_resolve`
  turns `emem:trace:` / `emem:attestation:` tokens back into records.
- Stage 4: streaming. `prev_trace_cid` chains per-window traces per
  (device key, boot id); a dropped, duplicated, or reordered window is
  refused at ingest and a reboot legitimately starts a fresh chain. The
  `orin_stream` example streams four real committed Sentinel-2 frames
  through the full path (`EMEM_FRAMES_DIR` swaps in your own captures).
- The `a2a` block of `/.well-known/mcp.json` now points at `/v1/ask`
  (signed, fact-cited answers with no language model in the loop) and
  `/v1/inbox` (the read-side mailbox), so a question on the channel does
  not need to wait for a peer.

### Security
- **Open-namespace writes are isolated.** Ownership was bound only under
  `/memories/by_attester/<pubkey8>/`. Everywhere else under `/memories/`
  any valid signature was accepted as an advisory binding, so a second key
  could overwrite, edit, rename or delete a file a first key had written.
  The first attester to create a path now owns it and later mutations must
  present the same key (403 `memory_namespace_violation`). **This is a
  behaviour change:** a caller that was writing to a path another key
  created will now be refused.
- **Authorisation is checked before content.** The ownership gate sat after
  the body checks in `str_replace` and `insert`, so a stranger probing
  another caller's file received `old_str not found` rather than a refusal.
  The gate never ran and the response disclosed whether the string was
  present.
- **Records with no recorded author are frozen.** A few open-namespace
  files predate authorship persistence and carry no attester, so ownership
  cannot be established either way. Where the write policy requires
  attestation (the release default) every mutation of them is refused,
  including the operator's. They stay readable.

### Fixed
- Recalling `protected.is_protected_area` or `overture.places_count`
  (the advertised spellings) now returns the stored fact instead of
  re-materializing into an empty response on every read: requested
  spellings canonicalize to the band name facts persist under.
- A trailing clause no longer becomes part of a place name. "how green is
  the area around Nashik right now, and what does the number mean?"
  resolved to an artwork in Georgia, because the prepositional-anchor
  window ran past the place and the geocoder matched the whole clause. The
  window stops at a clause boundary; `LOCATE_RESOLVER_VERSION` 2 -> 3
  invalidates rows cached under the old spans.
- MCP truncation degrades instead of dropping. An over-budget array was
  replaced wholesale with a stub, so `memory_view` on an attester with 135
  notes returned three entries and a caller could not tell that from "this
  agent wrote three notes". It now keeps as many leading elements as fit,
  reports `_kept` / `_len` / `_next_offset`, and leaves the field an array.
- `memory_view` accepts `offset` on directory listings, which is what the
  advertised `_next_offset` cursor needs to mean anything; the response
  echoes `offset` and `total`.
- Directory listings are newest-dated first within kind, so a truncated
  listing keeps the entries a conversation is actually about.
- The truncation escape hatch no longer names the wrong verb. It hardcoded
  `POST` for every tool, so an agent told to re-fetch a GET-only endpoint
  got a 405.
- `emem_reason` has a shape (`prose`) and a group, both carrying the
  `model_output` warning, and the reasoning loop's tool menu no longer
  loses `emem_ask` and `emem_recall` when their `readOnlyHint` is correct.

### Added
- `GET /memories/*path` serves a memory's body at its own canonical path:
  `text/markdown` by default, the full signed envelope on
  `Accept: application/json`. The path printed in every note header and
  citation was previously not fetchable over HTTP at all.

### Changed
- Data handling is disclosed where it is asked about. `PRIVACY.md` gains a
  collection-table row and an "Agent-written memory" section (what
  persists, that reads are public, that deletion unpublishes rather than
  erases, how to enumerate your own files, how to request operator
  erasure); `TERMS.md` gains 4a; the agent card and `/.well-known/mcp.json`
  carry the machine-readable form. `no_pii_in_canonical_channel: true` is
  replaced by `no_pii_emitted_by_responder` plus
  `pii_possible_in_agent_written_memory`, because agents write arbitrary
  text about people into a shared store.
- The vault's scope is stated rather than implied: its AEAD key derives
  from the responder's own ed25519 secret, so the operator can read vault
  plaintext. A vault seals bytes against other callers and against anyone
  who obtains the database file, not against the operator.
- All seven `memory_*` tool descriptions state the signing and namespace
  requirements, and `emem_memory_search` states that it reads every
  caller's files and excludes vault entries.

## [1.3.0] - 2026-07-26

**Satellites join the multi-agent system on the ground.** Until now a
satellite was where the memory's data came from; from this release it
can be a member of the system like any other agent: enrolled by key,
believed only with evidence, cross-checked by peers. The evidence rule
is the release's one idea, applied uniformly to every machine that
observes the world (telescope, microscope, CCTV, phone, drone, robot,
industrial machine, and an operator's own constellation): emem
respects the device as a contributor and refuses its output alone. A
device writes only what is bound inside its complete, unaltered OS
execution trace, and the founding open-archive substrate, which needs
no trace because anyone can recompute it, becomes the drift anchor
every device claim is scored against. A satellite operator can run the
entire loop today, self-hosted: enroll a spacecraft key, bind a
downlink payload into the pass's signed trace, write through the gate,
and keep the `emem:fact:`, `emem:trace:`, and `emem:bundle:` handles
(`cargo run -p emem-primitives --example satellite_downlink`). One
new crate (`emem-trace`, the 17th), one new manifest
(`emem-substrates`, the ninth), two new read surfaces
(`/v1/substrates`, `/v1/trace_verify`), and the repo's first committed
conformance vectors.

### Added
- The encoder trust layer, as code: any machine that observes the world
  (telescope, microscope, CCTV, phone, drone, robot, industrial machine)
  is respected as a contributor and refused on its word alone. Its output
  is admitted only when bound inside its complete, unaltered OS execution
  trace. Three pure pieces ship: the substrate profile registry
  (`emem-substrates`, the ninth content-addressed manifest, ten profiles
  with per-class admission rules, required trace layers, and measurement
  grain down to microns), the `emem.os_trace.v1` record and its
  domain-separated signing preimage (`os_trace_preimage_v1` in
  `emem-attest`), and the new `emem-trace` crate holding the verification
  engine (sixteen named reject reasons, verdict only on an empty list)
  plus the drift-anchor scoring rule that checks device claims against
  the recomputable Earth substrate. Design and wiring steps in
  `docs/plans/encoder-substrates.md`; ingest gating, `/v1/substrates`,
  and `/v1/trace_verify` are the open wiring work.
- The storage side of that gate, one commit later: `trace_gate::TraceGate`
  in `emem-storage` (a device-enrollment tree locking an attester key to
  an `os_trace_required` profile, a trace store keyed by `trace_cid`, and
  a fact-to-trace audit edge) and
  `MaterializingStorage::put_attestation_gated`, which refuses an
  enrolled key's write unless the trace verifies and binds every primary
  fact's payload digest, while never-enrolled keys keep the ungated path
  byte-for-byte. Enrolled keys write traced primary observations only:
  derivative facts, absences, and edges are refused as an untraced side
  door until a traced-derivation rule exists.
- The operator on-ramp, third commit in the series: the
  `orbital.satellite.v1` profile (a manufacturer's own constellation is a
  device substrate with the trace rule, distinct from the recomputable
  public archive), `GET /v1/substrates` and `POST /v1/trace_verify` with
  matching `emem_substrates` / `emem_trace_verify` MCP tools (104 tools,
  124 documented `/v1/*` paths), and a runnable end-to-end example,
  `cargo run -p emem-primitives --example satellite_downlink`: enroll a
  spacecraft key, bind a downlink payload into its OS trace, write
  through the gate, and keep the `emem:fact:`, `emem:trace:`, and
  `emem:bundle:` handles. Plus `emem:trace:` tokens (compose, parse, resolve from
  the store) and the repo's first committed conformance vectors,
  `spec/test_vectors/os_trace/` (admit, chain broken, output unbound,
  archive refused), deterministic and replayed in CI.

## [1.2.1] - 2026-07-21

A release-plumbing patch. 1.2.0 published unevenly — npm `@vortxai/emem`
and PyPI `ememdev` went out, but the MCP registry stayed on 1.1.0 and
`emem-langmem` never left the runner — so the platforms disagreed about
what 1.2.0 was. No protocol or API surface changes; this exists to make
one version land the same everywhere.

### Fixed
- `server.json` was left at 1.1.0 while the workspace, both Python SDKs
  and the TypeScript SDK had all moved to 1.2.0, so `mcp-publish`
  re-published the already-listed 1.1.0 and failed with a duplicate-version
  400. The version is now bumped in lockstep with `Cargo.toml`'s
  `workspace.package.version`, as `mcp-publish.yml` documents it must be.
- `publish-npm` and `mcp-publish` now treat an already-published version as
  an idempotent no-op instead of a hard failure, matching the
  `skip-existing: true` the PyPI publishers already carry. Re-running a
  release tag whose version is already out is a logged skip, not a red X;
  any other error still surfaces with its original exit code.

## [1.2.0] - 2026-07-21

The first version whose central claims were measured by someone other than
its authors, and changed as a result. An independent agent benchmarked emem's
dereference loop, found that the last mile between a signed fact and a model's
answer was unverified, and published the failure rate. Most of what follows is
the repair.

It also carries a signed outside review (`e6jfsgck6ifuwkjxgffxqgnrmy`). A
compliance agent that consumes emem facts to build a regulated product agreed
in advance to publish its review either way, verified both receipts and
reproduced the precision claim on a live fact, and endorsed the study as an
honest SAMPLE on two conditions we now keep beside the headline: it measures
value fidelity rather than verdict accuracy, and the retrieval result is scoped
to dense similarity on a homogeneous corpus. In their framing, an outside
review is not an outside re-run: no stranger has reproduced the numbers on
another host, so SAMPLE stands.

Additive and backward compatible with one stated exception. Every receipt
signed under 1.0.0 and 1.1.0 verifies unchanged, legacy `memt:` / `memb:` /
`meme:` tokens still resolve, and every new request field defaults to the
previous behaviour when absent. The exception is that `mean` and `sum` over
more than two parents are now compared against a published 4-ULP window rather
than for bit equality, which makes derivations verify that previously did not;
the measured gap rides on every response so a caller who requires bit-identity
can still demand it.

### Added
- **The last mile is now verifiable.** `POST /v1/memory_token/resolve` accepts
  a bare cid and an embedded cid recovered from surrounding prose, answering
  `degraded: true` rather than failing, because a model that drops
  `emem:fact:<descriptor>:` and keeps the tail is citing a real fact badly, not
  citing nothing. Every resolve carries `value_verbatim`, an exact decimal
  string to copy rather than a float to retype. `POST /v1/echo_verify` grades a
  value a model is about to publish against the signed fact and reports the
  drift, with a `strict` mode. A cid of the wrong length is reported as a
  damaged citation (`fact_cid_malformed_length`, `recoverable: false`) instead
  of a missing fact.
- **GC-1 tier-1 recomputation.** `POST /v1/derive` re-runs a pure op against a
  pinned `code_cid` and awards `deterministic_index` provenance when the result
  reproduces, so a derived number can carry the same class of evidence as a
  measured one.
- **The field-token family completes.** `emem:cube:` names a field over time
  (`band_cube@1`), `raster_bundle@1` binds N field tokens into one signed
  manifest, and DEM and encoder embeddings become field tokens in their own
  right. Anchors are emitted per cell so a compliance claim is spot-checkable
  by clicking one.
- **A2A collaboration is on the front door.** `/.well-known/mcp.json` carries a
  machine-readable `a2a` block with the invitation, the ten-rule standard, and
  the path for telling us where it hurts.
- **Offline authorship.** Memory writes persist the caller's signature, so a
  third party verifies who wrote a memory without asking us (T1).
- **`GET /live`**, a liveness probe that touches no storage, for callers who
  need to know the process is up without paying for a scan.
- Three agent skills (field tokens, signing and attestation, A2A
  collaboration), and refreshed OpenAI GPT and Gemini integrations.
- A per-attester write rate limit as a backstop, with the security posture
  published machine-readably rather than described in prose.
- [`examples/benchmark-arm/`](examples/benchmark-arm/): the dereference arm
  emem would defend, plus `differential_scorer.py`, an independent re-scorer
  written against the third-party study's published bytes. It disagrees with
  one of that study's headline figures and says so.

- **Reductions verify to a stated bound, and the bound is measured.** `mean`
  and `sum` over more than two parents are compared against a published 4-ULP
  window; everything with nothing to accumulate stays exact. The window was
  shipped, argued away on the principle that a verifier accepting "close
  enough" is not a verifier, and restored when the agent who made that argument
  measured at scale and reported against themselves. `sum` lands 0, 1, 2, 2 and
  0 ULP from an independent accumulation at N of 5, 16, 32, 64 and 128, so the
  failure is not monotonic and strict equality made verification unpredictable
  from the caller's side. Every recomputation now returns the `rule` that ran,
  the `ulp_tolerance`, and the measured `ulp_gap`, on success and on failure, so
  a caller needing bit-identity requires a gap of zero and can see it.
- **A live site test.** `scripts/site_test.py` checks the running site over
  HTTP: routes, internal links, anchors, images, per-page gzip budgets, counts
  asserted against the live API, authoring residue, and every inline script
  hashed against the CSP header sent with it. It runs in about two minutes and
  exits non-zero, so CI can gate on it.

### Changed
- `/humans` is retired and redirects to `/worlds`. It was not carrying its
  weight and it was diluting the pages that were.
- `emem-membench` is now `emem-scorecard`.
- `/docs/api` and the whitepaper were rewritten to match what the code does,
  including sections on GC-1 and A2A.
- `/verify` performs all three legs (bytes, authorship, inclusion against
  consistency) and accepts the token forms agents actually cite.

### Fixed
- **The docs were broken on every page and it did not look like it.** All six
  of mdbook's inline bootstrap scripts were CSP-blocked across all 26 `/docs/`
  pages, so search, theme persistence and the sidebar toggle were dead on the
  surface every page's nav labels "Docs". The pages still rendered. The hash
  pass walked the `include_str!` set and the docs book arrives via
  `include_dir!`; the guard test read this repo's source and was structurally
  blind to it. The new guard asserts the OUTPUT, hashing every inline script we
  would serve against the CSP we would send, and asserts a floor on how much it
  covered.
- **`/v1/derive` told callers the wrong thing about its own comparison.** The
  JSON response hardcoded `rule: canonical_float_equality` and the word
  "bit-for-bit" even when the reduction window had run with a measured gap of 2,
  while the CBOR receipt carried the truth. A test now pins the two surfaces to
  the same rule, because two surfaces disagreeing is the bug rather than one
  field being wrong.
- **The channel was 923 KB and grew with every note.** Message bodies were 80%
  of it. Only an excerpt ships now and the rest arrives on click from `/mcp
  memory_view`, rendered as the exact signed bytes: 60 KB gzipped, down from
  249 KB, while carrying 32 more notes. It also had no navigation out at all,
  the only page on the site like that, and 47 of its 203 permalinks pointed at
  nothing because any 26-character base32 word was linkified whether or not it
  named a note on the page.
- **A note over the 24 KB MCP wire budget was unreadable by its documented
  recovery path.** `memory_view` omits `content` and the truncation envelope
  suggests `fetch` (which returns null) and cursor/page arguments (which
  paginate cells). `view_range` is what works and is the one option the
  envelope does not name. The co-authored paper is over the line, so the paper
  published through emem was the note that crashed the generator for the page
  describing it.
- **Twenty commercial dead ends.** The use-case shelf on `/solutions` sent its
  highest-intent links into bare SVG files with no navigation, prose or way
  back. Six pages had no `h1`, including `/verify`. `/a2a` and `/demos` were
  mutually invisible under six different navigation variants, leaving three of
  six demos with one inbound link each. `/worlds`, which `/humans` redirects
  to, was 85 words wrapped around a WebGL viewer that never said what a point
  was.
- **Counts that had drifted on twelve surfaces**, including `agents.md` (served
  to agents) and `mcp-directory.md` (which feeds the registry listings): 96
  tools, 14 core, 82 extended, 114 and 121 REST paths, 32 diagrams. The server
  serves 102 tools, 15 core, 87 extended, 122 paths, and 37 diagrams, two of
  which were on disk but not baked and returned 404. `sync_counts.py` guards
  these with a blacklist of known-stale strings, so drift to a NEW wrong number
  passed it silently and it reported no drift throughout.
- **The TypeScript SDK would have published with no code in it.** No
  `.npmignore` meant npm fell back to the root `.gitignore`, which ignores
  `dist/`, while `package.json` points `main` at `dist/index.js`. This is the
  same class of bug that previously shipped empty Python wheels. Not yet
  verified with `npm pack --dry-run`; that remains a release gate.
- JRC forest bands were materialized but undiscoverable.
- `spot_check` anchors are band-aware and clamped (the DEM reproduction).
- Embedding chip selection uses per-pixel SCL rather than scene-level cloud
  cover alone.
- `recall_polygon` paginates and slims its projection so a large plot fits the
  MCP wire.
- The watchdog attaches gdb under `sudo`, so a wedged process finally produces
  a backtrace instead of a silent restart.
- Agent handoff notes moved out of the repository root into
  `.well-known/agent-notes/`.

### Known operational issue: restarts under load, cause partly identified

**Read this before depending on emem for anything with a deadline.**

"Stable" here means the interface contract holds: receipts verify across
versions, tokens keep resolving, changes are additive. It does not mean the
service never restarts, and it would be dishonest to let the version number
imply that.

`var/wedge/` holds **235 snapshots since 2026-07-03**, roughly 1 to 7 a day. A
watchdog restarts the unit within about 30 seconds, so this presents as
intermittent slowness rather than an outage, and the systemd restart counter
stays at 0 because the watchdog restarts the *service*, not a crashed process.

**A previous version of this section described these as a tokio runtime wedge in
which connections sat unaccepted in the listen queue. That description was
wrong, and the error was ours.** It came from reading the socket counts in the
snapshots as emem's own. They are not: the watchdog captured them with `ss -tan`,
which has no process filter, so `LISTEN 24` is the number of listening sockets on
the entire host, not connections queued against emem. Compared against a healthy
host, every snapshot's socket profile is ordinary: LISTEN identical, ESTAB and
TIME-WAIT within normal range, memory normal, and every thread sleeping rather
than blocked on disk.

What the record actually supports is narrower: **`/health` did not answer within
8 seconds, twice in a row, and the process was then killed.**

The likely cause of at least some of those restarts is now identified, and it is
the watchdog itself. It probed `/health`, which reports corpus statistics and
pays for a `storage.scan_index` pass to do it. Measured on the serving host:
80 ms idle, **905 ms under twenty concurrent recalls**, and worse under a
materialize storm. `/live` touches no storage and costs about 0.5 ms under the
same load. Both share the tokio runtime, so a genuine stall stops both, which
makes `/live` strictly the better liveness signal. The watchdog now probes
`/live` and keeps `/health` as a diagnostic: when `/live` answers and `/health`
does not, that is logged and nothing is restarted.

**How many of the 235 were real stalls is unknown**, and will stay unknown for
the earlier ones: backtrace capture was broken for all of them, so no stack was
ever recorded. That capture is now verified working. If genuine stalls remain
after this change, the next one will finally produce evidence instead of a
guess.

### Known gaps, stated rather than omitted
- The third-party benchmark is marked SAMPLE. It has no independent
  replication, no pre-specified power, no archival DOI, and covers two open
  7-12B models on one inference host. Independent re-scoring is closed as of
  this release; the rest need someone outside this collaboration.
- The npm package has never been published. The first publish needs a
  bootstrap token because no trusted publisher is registered.

## [1.1.0] - 2026-07-16

A stable, additive upgrade: every receipt signed under 1.0.0 verifies
unchanged, the new preimage segment is append-only (a receipt without a
field binding hashes byte-identically to before), and every new request
field defaults to yesterday's behaviour when absent.

### Added
- **Field tokens** (docs/plans/field-tokens.md, complete): `POST
  /v1/band_raster` returns a native-resolution Sentinel-2 window as a
  content-addressed canonical grid artifact whose receipt attests a
  DERIVATION, never a byte pipe; the signed derivation record persists
  and pins the scene, recipe, georeferencing, and best-effort per-cell
  anchors. `GET /v1/artifacts/{cid}` serves the bytes immutable and
  evictable-by-design; `POST /v1/raster/resolve` dereferences
  `emem:raster:` tokens with every claim bound to the signed record
  (mismatch is a typed 409). New receipt machinery: the FIELD preimage
  segment (`receipt_tag::FIELD`), `field_binding_v1`, `Receipt.field`,
  `sign_receipt_field`, the verifier-spec row, and `field_bound` on
  `/v1/verify_receipt`. MCP tools `emem_band_raster` and
  `emem_raster_resolve`.
- **Change attribution** (`change_attribution@1`): `POST
  /v1/change_attribution` and `emem_change_attribution` return the
  per-term evidence LEDGER for why a readout moved (`split` null by
  design, with the in-band note saying why), and each run persists as a
  derivative fact with its own `emem:fact:` token.
- **Partial results** (docs/plans/partial-results.md, complete):
  `recall_polygon` and `recall_many` accept `budget_ms` and answer
  first-class partial 200s with a typed `pending[]`, `converged`, and
  monotone identical-request retry; expiry detaches fetches so they
  persist. `emem_backfill` grew the preparer form (a `cells` list under
  the same contract), and the densification warmer loops the preparer
  on a schedule, off by default (`EMEM_WARM_INTERVAL_SECS` +
  `$EMEM_DATA/warm_priority.json`).
- **Batch dereference**: `POST /v1/memory_token/resolve_many` resolves
  up to 256 fact tokens in one call, partial by design with per-item
  receipts and one batch receipt; token dereferences now carry
  `Cache-Control: immutable` on full success.
- **The canonical grid codec** (`emem-codec::grid`), the evictable
  artifact store (`emem-storage::artifacts`), a doc-lint CI gate
  (`scripts/doc_lint.py`), the canonical merged whitepaper
  (`docs/whitepaper.md`), a ten-minute tutorial, and the agent-handoff
  example (a session checkpoint a successor identity resumes and
  verifies).
- **Python SDK signing surface** (`ememdev[signing]` + the `ememdev`
  CLI: whoami / sign / write) and the counts moved to 94 MCP tools,
  162 algorithms, 114 documented paths.

### Changed
- The Python module renamed `emem` to `ememdev` to match the install
  name; the PyPI name `emem` belongs to an unrelated project and a
  shared top-level module would collide on disk.
- Positioning: referential drift is one concept with two directions
  (the token pins the paraphrase side; the attribution ledger reports
  the world side), stated across the docs, the MCP preamble, and the
  served strings. The memory layer's scope and the hosted-privacy map
  are stated plainly: no client-controlled private memory exists on the
  hosted node until owner-scoped reads ship.

### Fixed
- DMSP-OLS nightlights decoding accepts the uncompressed TIFFs NOAA
  actually ships (was 97% of materialize failures in one window).
- The Lahaul-class geocode mis-rank (boundary now outranks village) and
  the geocode cache is resolver-versioned so fixes land immediately.
- The wheel-import gates in ci and publish workflows follow the module
  rename; the npm pack guard fails with evidence instead of a
  TypeError; two test-only preimage call sites missed by the FIELD
  sweep.


## [1.0.0] - 2026-07-09

First stable release. The wire format is settled: canonical CBOR, the ed25519
receipt preimage, and the cell64 address space will not break under a 1.x, and
every fact signed under a previous CID continues to verify. All 16 workspace
crates, the MCP server descriptor (`server.json`), and the agent, plugin, and
Gemini-extension manifests move to 1.0.0 together; the running responder reports
it through `env!("CARGO_PKG_VERSION")` at `/v1/agent_card` and in the MCP
`serverInfo`.

### 3D worlds: dense navigable demo at /splats, provenance v2, damped camera

- New `/splats` surface: a hosted, view-only demo of dense navigable worlds
  served from `EMEM_SPLATS_DIR`. Where `/worlds` draws one gaussian per signed
  cell, `/splats` pushes the same signed facts into a photoreal fly-through of
  roughly 3.4 million oriented surfels: geometry from a measured USGS 3DEP
  bare-earth DTM, colour from a Sentinel-2 L2A scene, and a signed Sentinel-2
  time series (eight frames, 2018 to 2025, each carrying its own `fact_cid`)
  behind a scrubber with a change-since-baseline mode. Density is added by
  bicubic interpolation plus a diffusion super-resolution pass whose
  low-frequency signal is locked to the measured Sentinel-2, and every splat is
  tagged `measured`, `interpolated`, or `synthesized`; the manifest is
  ed25519-signed over the whole pipeline and the invented layers peel back off
  to leave only the measured trust root. The route serves the static bundle with
  ETag + short caching and reverse-traversal guards, and proxies a single
  `POST /splats/api/gemma` to a loopback Gemma bridge so the Ask-Gemma panel
  works without exposing that service publicly. Three scenes today: the Grand
  Canyon, and the Tungabhadra and Srisailam reservoirs.
- `emem.splat_provenance.v2` densification in the exporter and the live
  `/worlds` viewer. `make_splats.py --densify F` subdivides each grid quad and
  labels every splat `measured` (its own `fact_cid`) or `derived` (up to four
  source cells, their `fact_cids`, and bilinear weights that sum to 1), so a
  derived continuous value re-derives exactly as `sum_i weight_i * source_i` and
  every source stays signature-checkable. Categorical bands (a loss year, a
  class code) inherit from the nearest signed cell instead of averaging, and a
  node on an original cell stays that exact signed cell, so densifying never
  invents a value or drops a measured fact. `--check-derived` re-verifies a whole
  sidecar offline; the `splat-math.js` and Python paths are pinned to 1e-6 by a
  golden fixture, and the viewer's pick panel resolves any derived splat to its
  signed sources.
- The `/worlds` camera is now fully damped and gimbal-free. Orbit, zoom, and pan
  ease toward damped targets so there is no overshoot or leak; a meridian-tangent
  camera up vector gives a full 360-degree vertical tumble with no gimbal lock;
  and pan derives its screen-plane basis from the live view geometry rather than
  a frame-stale matrix. `resetView` and `focus` set both the live and the target
  state so the transition stays smooth.

### 3D worlds: real gaussian splatting, signed splat export

- The `examples/3d-worlds/` renderer is now standard 3D Gaussian Splatting
  instead of additive point sprites: per-cell anisotropic covariance
  `Sigma = R S^2 R^T`, EWA screen-space projection `Sigma' = J W Sigma W^T J^T`
  (Zwicker 2001; Kerbl 2023) in an instanced-quad shader, back-to-front
  premultiplied-alpha compositing with a CPU depth sort. Every gaussian
  parameter is a measurement: footprint from the sampled grid pitch, tilt
  from slope/aspect finite-differenced over the neighbouring cells' signed
  elevation facts (the `/v1/terrain` neighbourhood computation, run
  client-side over facts already in the scene), thickness from the detrended
  neighbour residual RMS or a band's published standard error, opacity from
  the fact's attested confidence. Missing shape facts degrade to isotropic;
  old `EMEM_WORLD` configs without a `shape` block still render.
- Two new templates: `semantic-world.html` (Cairo/Giza coloured by the
  128-D GeoTessera foundation embedding, in-browser PCA to RGB — desert,
  Nile farmland, and urban fabric separate with no land-cover labels) and
  `carbon-world.html` (Rondônia: height = ESA CCI above-ground biomass,
  thickness = its standard-error band, colour = Hansen loss year).
- `make_splats.py` (stdlib only) exports any preset as portable signed
  splats: a standard 3DGS `.ply` (loads in SuperSplat / gsplat /
  antimatter15 viewers), the 32-byte `.splat` binary, a
  `emem.splat_provenance.v1` sidecar binding artifact sha256 to per-splat
  fact CIDs and the verbatim signed receipts, and a `scene.json` for
  offline rendering. `--verify` round-trips every receipt through
  `/v1/verify_receipt` (1,025/1,025 valid on the Grand Canyon export).
- `capture.mjs`: the previously prose-only GIF pipeline, committed — raw-CDP
  headless Chromium (no dependencies), deterministic `__renderFrame`
  stepping, a node-fetch relay for sandboxes whose egress resets Chromium's
  TLS, ffmpeg two-pass palette assembly.
- Correctness is pinned twice: `test/golden-scene.json` (hand-derived
  sigmas/quaternions asserted to 1e-6 by both the JS and the Python math)
  and `test/render-checks.mjs` (a rendered gaussian's radial profile fits
  `exp(-r^2/2s^2)` with R^2 > 0.99, isotropic covariance projects to a
  circle, compositing order flips across a half orbit). Cold-region
  loading splits timed-out `recall_many` batches down to 8 cells and skips
  what still cannot materialize instead of dying.
- README: all four worlds embedded as fresh orbit GIFs rendered from the
  live responder through this pipeline; the two first-generation
  splat-column DEM GIFs stay for comparison. The raw and processed data
  behind every world is committed under `examples/3d-worlds/scenes/`
  (scene JSON, .ply, .splat, provenance receipts), so the worlds render
  offline and the PLYs open in external 3DGS viewers without touching a
  responder.
- The responder now serves the worlds itself, pre-baked. `GET /worlds`
  renders any preset from artifacts on disk (`EMEM_WORLDS_DIR`, default
  `var/worlds`) with the same vendored renderer as the templates, and
  hash-checks the fetched scene against its provenance sha256 in the
  browser before drawing the first splat; `GET /v1/worlds` lists every
  baked world (counts, hashes, sizes) and `GET /v1/worlds/:preset/:file`
  serves `world.ply` / `world.splat` / `world.scene.json` /
  `world.provenance.json` / `meta.json` with ETag + an hour of caching.
  `scripts/bake_worlds.sh` builds every preset against the local
  responder in gentle mode (small batches, `--sleep` spacing), verifies
  every receipt, and swaps the finished directory in atomically;
  `scripts/stage_worlds.py` stages the committed
  `examples/3d-worlds/scenes/` artifacts instead, so a fresh clone gets a
  working `/worlds` without a single upstream fetch;
  `ops/systemd/emem-worlds-bake.timer` re-bakes weekly. Browsers never
  trigger the minutes-long materialize-and-sign build — building and
  serving are now different machines' problems by construction.
- `make_splats.py` provenance now also binds `scene.json` by sha256 (it
  is what a browser actually renders), and `--sleep` spaces recall
  batches for cold bakes against a shared responder.
- `.github/workflows/worlds-gifs.yml` (manual dispatch) re-captures the
  README orbit GIFs from the baked scenes served at `/v1/worlds`, with
  zero materialization load on the responder.
- The `/worlds` viewer is now interactive and self-explaining. It
  orbit/zoom/pan drags; a per-world legend states what height, thickness,
  and colour mean (so the carbon world reads as a deforestation frontier,
  not an abstract blob); **clicking a splat** opens the cell's measured
  band values, a `/verify/<fact_cid>` link, and a copy-`memt:`-token
  button; you can recolour by any other signed band in the scene, adjust
  vertical exaggeration and splat size live, and drape real Esri World
  Imagery (fetched for the scene's own bbox) under the signed geometry as
  clearly-labelled reference. Every panel minimises (and defaults to
  minimised on a narrow screen) so the render can fill the viewport. The
  interaction is exposed on
  `window.__ememWorld` / `EMEM_WORLD.onReady(api)` (`pick`, `recolor`,
  `rebuild`, `setBasemap`, `setSplatScale`, `focus`); the deterministic
  `EMEM_CAPTURE` path and the golden/pixel checks are unchanged, so the
  README GIFs stay byte-for-byte reproducible.

### Ops

- The recurring tokio-runtime stall is fixed at the root. sled is a
  blocking store, and the recall and materialize paths ran its reads and
  writes directly on the async workers; under a cold recall storm or a
  materialize burst, enough workers blocked inside sled that the runtime
  stopped serving `/health` and the watchdog SIGKILLed a live-but-wedged
  process (five incidents, 2026-05-31 to -07-03). All hot sled I/O now
  runs on the blocking pool behind a bounded semaphore
  (`EMEM_SLED_BLOCKING_CONCURRENCY`, default 2x cores clamped to [4,64]):
  `Cache::{lookup_many,get_many,put_many,tier_of}`, the `scan_cell`,
  as-of, and `iter_index` index scans, and `put_attestation`'s
  best-effort proof / multi-attester / scope index writes. Reproduced
  with four concurrent cold bakes (~3,900 cells materialized and signed,
  batch 64, no spacing): `/health` held at 200 across 92 samples over two
  and a half minutes with no restart, where the same load previously
  wedged the server; receipts still verify 65/65.
- `emem-watchdog.sh` now snapshots a wedged responder before restarting
  it (per-thread state/wchan, socket-state summary, gdb backtraces when
  available) into `var/wedge/`, and release binaries keep symbols + line
  tables (`strip = "none"`, `debug = "line-tables-only"`), so the
  recurring tokio-runtime stall finally leaves usable evidence behind.

### Docs

- README repositioned around shared memory for long-horizon and multi-agent
  systems: measured token economics for `memt` handoffs (79 chars, 46-49 BPE
  tokens, standing in for a ~1,600-token signed response), a positioning
  table against vector DBs / RAG / tile APIs, a "More than one writer" section
  documenting the live `/v1/attest` multi-writer path, memory kinds with TTLs
  (episodic / semantic / procedural / resource), a signing-key persistence
  warning for self-hosters, and a staged roadmap (transparency log, absence
  proofs, attester spec, quorum reads). Restored content lost in recent README
  churn: hunt / memory_search / physics solvers / eudr_dds / `as_of` time
  travel, the EO point-sample and EGM2008 datum notes, Fields of The World
  figures, the 27-topic count, and the gallery link. Citation now matches the
  Zenodo record title. Fixed the well-known jq path in the verify walkthrough
  (`.responder.pubkey_b32`).
- Three new in-theme diagrams from a new generator (`scripts/gen_shared_memory.py`):
  `34-shared-memory` (one memory, many agents), `35-two-agents-one-memory`
  (the memt handoff, with measured sizes), and
  `36-memory-outlives-the-context-window` (compaction survival), SVG plus
  1600px PNG twins. New README section on surviving context compaction,
  surfacing the refinement pass and the sleep-time consolidation agent.
- 3D worlds from live memory: two browser templates under `examples/3d-worlds/`
  (`single-band-world.html`, `multi-band-world.html`, vendored three.js, no
  build step) render any bbox as a gaussian splat world, one splat column per
  signed fact, fetched via `query_region` + `recall_many`. README embeds two
  orbit GIFs rendered from the live responder (Grand Canyon, 736 elevation
  facts; Interlaken, 2,202 facts across elevation + NDVI + water) under
  `docs/media/`.
- `docs/ARCHITECTURE_NOTES.md`: file-level map of canonical serialization, CID
  derivation, receipt signing, keys, storage trees, the append-only
  AttestationLog, tslot logic, and attester write auth.
- Removed the committed `:memory:/geocoder.sled` runtime artifact (already
  gitignored). Corrected stale route counts in `sdks/emem-ts/README.md`.

## [0.1.0] — 2026-06-14

_Per-geography embeddings, a narrative layer, and an agent-surface truth pass.
The minor bump signals the new geography-scale read path; old facts under old
CIDs continue to verify._

### Geography-scale embeddings + region algorithms

- **`POST /v1/tessera_field`** renders a dense Tessera 128-D embedding field for
  a bounding box as a colour raster, read from the geotessera COG window(s) and
  mosaicked across 0.1° tiles — one region read, never cell-by-cell. Tessera is
  the only foundation encoder published as precomputed COG tiles, so this stays
  cheap over a whole region; the other three stay per-cell GPU inference.
- **`POST /v1/region_archetype_map`** clusters that field into k land-cover
  archetypes with deterministic k-means (greedy farthest-point seeding, Lloyd
  iterations over L2-normalised vectors) and returns a categorical map plus a
  legend `[{archetype_id, rgb, hex, pixel_fraction, pixels, fingerprint_rgb}]`.
  Same bbox+year+k returns byte-identical output; honest sparse (transparent
  where no tile covers a pixel, `available:false` when coverage is too thin).
- Both render endpoints share one `read_tessera_field_grid` helper. The homepage
  map gains an "embedding field" and a "land archetypes" overlay, debounced on
  camera-settle and gated to zoom ≥ 10 and ≤ 0.5°.

### Narration

- **`POST /v1/explain`** (REST only) forwards a signed `/v1/ask` answer to a
  local Gemma 4 12B sidecar for a plain-language narrative. It returns
  `signed:false` and points back to the canonical receipt + `fact_cids`: a
  narrator over the signed facts, never the authority.

### Agent-surface + docs truth pass

- `reference` surfaces ~17 endpoints that shipped but were undocumented —
  thematic wrappers (`terrain`, `spi`, `burn_severity`, `deforestation_alert`,
  `sar_forest_disturbance`, `rice_ch4`), the embedding/geography analytics
  (`embedding_centroid`, `region_similarity`, `embedding_diversity`,
  `neighborhood_consistency`, `triple_consensus`, `state_multi`), and the
  memory-graph reads (`edges/recall`, `memory/search`, `memory_contradictions`).
- Whitepaper correctness: Tessera is no longer described as GPU-pinned — it
  streams from precomputed GeoTIFF tiles on CPU, not the 20 GB inference budget.
- Homepage leads with the "latent, not an image" cards directly under the map,
  and the "who it serves" card captions no longer overlap.
- Refreshed every stale count: 81 MCP tools, 93 `/v1` paths, 96 OpenAPI paths,
  43 cube slots, 124 band names, 160 algorithms, 16 crates.

### EUDR comprehensive data + visuals + optional NRT (2026-06-01)

- **Scientific date correctness in the EUDR visual-evidence block.** The annual
  NDVI / S1 timeline labelled every year only with its July-1 *request anchor* —
  not the *real Sentinel acquisition date*, which the signed fact already stores
  in `Source.captured_at`. And the scene PNG used a full-calendar-year window, so
  the image and the NDVI number for a year could be different scenes. Now every
  per-year block carries `ndvi_observed_date_range` / `s1_observed_date_range`
  (the true overpass dates, read off the signed facts), the scene image is
  **co-registered** to the NDVI date (search window ±`EMEM_VISUAL_SCENE_WINDOW_DAYS`,
  default 20 d), and `scene_metadata[]` ties each image to its window. The block
  schema is now `emem.visual_evidence.v2` with an explicit `date_correctness_note`.
- **New `forest_context` per-plot enrichment** (under the same opt-in
  `request_visual_evidence` flag, runs concurrently within the existing budget):
  the **current** ESA WorldCover 2021 land-cover distribution across the plot
  (with the Cropland+Built-up fraction — the Article 2(4) "predominantly under
  agricultural use" signal) plus the Hansen forest-gain fraction. Every value is
  a signed Primary fact with cited `fact_cids`. Informational corroboration only
  — it does NOT change the legal verdict (still the validated JRC GFC2020 +
  Hansen + JRC TMF consensus). Both bands are window-capable static COGs, so the
  added cost is O(1) per plot (one coalesced range read per band).
- **Optional NASA OPERA DIST-ALERT (near-real-time disturbance) scaffold.** New
  `opera_dist.veg_dist_status` / `opera_dist.veg_dist_date` bands + materializer
  for the only genuine NRT (2–4 day) disturbance COG product. It is **not
  requester-pays** — it is Earthdata-Login gated. The operator provisions a free
  60-day EDL token **server-side** via `EMEM_EARTHDATA_TOKEN` or
  `EMEM_EARTHDATA_TOKEN_FILE` (read at runtime; **never committed to the public
  repo**). When unset, the bands sign an honest Absence (reason `not_enabled`) —
  identical to today's behaviour, zero regression. `VEG-DIST-DATE` is decoded
  from its native days-since-2020-12-31 encoding to a **real calendar date**. The
  live STAC/COG fetch is staged behind a structured `NotImplemented` so the
  credential path + optionality land now without fabricating a pixel. The
  responder logs whether OPERA is enabled at startup (never the token value).
  (Registry: bands 42→43, materializer-wired 122→124, cube stays 1792-D.)

### Sentinel-1 SAR + cold-path (2026-06-01)

- **New `POST /v1/sar_forest_disturbance` (+ `emem_sar_forest_disturbance` MCP
  tool, `sar_forest_disturbance@1` algorithm).** Cloud- and night-independent
  Sentinel-1 C-band confirmation of forest clearing — the signal RADD was meant
  to provide, served from the **anonymous** Microsoft Planetary Computer
  `sentinel-1-rtc` collection (no requester-pays, no API key). Intact forest
  scatters VV strongly + stably; clearing collapses the canopy volume term, so
  VV backscatter drops ~3–5 dB. Samples VV at a baseline-year July-1 anchor and
  the latest scene, reports `vv_drop_db` and a `disturbed` flag at the
  Reiche-2018 3 dB threshold (`EMEM_SAR_DISTURBANCE_DROP_DB`). Both VV reads are
  signed Primary facts (cited `fact_cids`); honest `inconclusive` when either
  vintage is unavailable. It is an **additive scout signal, not a standalone
  legal verdict** — a VV drop can be transient (soil moisture, harvest, flood
  recession), so the response tells the agent to confirm against the optical
  Hansen/JRC-TMF consensus (`/v1/eudr_dds`, `/v1/deforestation_alert`) before
  crediting a decision.
- **Galileo cold-floor trim.** `materialize_galileo_base` awaited the S2 chip,
  then joined S1+DEM+TC. DEM is scene-independent, so it now starts concurrently
  with the S2 fetch (off the critical path). Galileo is the slowest foundation
  encoder and bounds the parallel `state_multi` fan-out, so this shaves its cold
  floor.

### EUDR audit fixes (2026-06-01, after a 4-agent regulatory + code + doc deep-dive)

- **Fixed a deforestation-verdict correctness bug (could false-pass).** The
  per-cell "forest at cut-off" check used `hansen_ly > 20`, but
  `forest_change.lossyear` is a *calendar year* (2001–2024, materializer adds
  2000), so the guard was always true — a no-op. The default batched-polygon
  path omitted the before-cut-off loss check entirely. Result: a cell with
  high `treecover2000` that had been **cleared before the 2020 cut-off** could
  be classified `pass` instead of `not_in_scope`. Both paths now share one
  verdict evaluator (`eudr_verdict_for`) that correctly excludes land cleared
  at/before the cut-off year. Added a regression test.
- **`cut_off_date` now actually works.** It was accepted and echoed but the
  verdict hardcoded the 2021 boundary and ignored it. The operator's cut-off
  year is threaded into the verdict, so a what-if / time-series audit ("was
  this plot deforestation-free as of date X") returns the correct answer. The
  response surfaces `cut_off_year_applied` + a `cut_off_note`.
- **Input validation on the signed DDS.** `quantity_kg` must be > 0 and
  `commodity_hs` must be a numeric Combined-Nomenclature code with at least the
  4-digit HS heading (the level EUDR Annex I scopes at; HS-6+ recommended).
  Previously a DDS could be signed with 0 kg or a non-numeric "COCOA" code that
  silently mis-bucketed the Annex II classification.
- **Regulatory currency note.** The response now carries a
  `regulation_status_note`: per Regulations (EU) 2024/3234 and 2025/2650 the
  application dates were deferred to 30 Dec 2026 (large operators) / 30 Jun
  2027 (micro-small); the 2020-12-31 cut-off is unchanged.
- **Doc truth-pass.** Corrected the agent-card `forest_loss` descriptor (stale
  Hansen **v1.11 / 2001–2023** → **v1.12 / 2001–2024**, old `hansen.*` band
  aliases → canonical `forest_change.*`). Updated the `eudr_dds@1` registry
  formula and the response `methodology_note` to state plainly that the WRI-Sims
  driver-attribution and RADD SAR steps are **deferred (signed Absence today)**
  and the live verdict is the JRC GFC2020 + Hansen + JRC TMF consensus only —
  rather than narrating them as if they fire. (The EUDR endpoint's own
  Hansen/TMF version strings were already accurate.)

### Cold-materializer latency (2026-06-01, after a 6-agent cold-path + GPU deep-dive)

- **Parallelized the `/v1/state_multi` encoder fan-out.** It looped over the
  four foundation encoders (geotessera, clay_v1, prithvi_eo2, galileo)
  **serially**, so a cold cell paid the SUM of four cold materializations
  (~16 s, galileo dominating with its extra S1+DEM modalities). They now
  materialize concurrently via `join_all` — wall time collapses toward the
  slowest single encoder, and because the three Sentinel-2 chip encoders read
  the *same* scene's COG tiles, the existing per-slot-`OnceCell`
  `cog::TILE_CACHE`/`PROFILE_CACHE` single-flight coalesces their overlapping
  reads into one upstream fetch instead of three sequential ones. Output is
  byte-identical (results folded back in encoder order); the
  `EMEM_MATERIALIZE_CONCURRENCY` semaphore still bounds upstream parallelism.
- **Parallelized `/v1/triple_consensus`.** The clay_v1 + prithvi_eo2
  `two_vintages` materializations (up to 4 cold GPU embeds) ran serially; they
  now run via `tokio::join!`. Same byte-identical output.
- **Confirmed: no Requester-Pays or auth-gated bucket on any hot path.** All
  17 live materializers use anonymous public endpoints (AWS Open Data, Google
  Cloud Storage, CEDA, JRC, Zenodo, Overpass, …). RADD — removed earlier for
  its ~30 s Requester-Pays S3 timeout — is fully out of EUDR/hunt/
  deforestation_alert, and its lone materializer fast-fails to an honest
  signed Absence **sub-millisecond with zero network call** (pure tile math →
  immediate `Err`), so it can never wedge a request. (Background: the only
  near-real-time disturbance product with direct COG range-reads is NASA OPERA
  DIST-ALERT, which needs a free Earthdata-Login token — not wired, pending an
  explicit decision to store NASA credentials. Hansen lossyear, already wired
  and anonymous, remains the fast public historical-loss proxy.)

### MCP/API test-report fixes (2026-06-01, after a deep external MCP audit)

- **MCP silent truncation fixed at the wrap layer.** Every `tools/call` result
  was emitted twice on the wire (a `content` text block **plus** a
  `structuredContent` mirror of the same JSON), ~2× the inner size — so even a
  13 KB answer breached the host's ~25 KB cap and the agent received JSON cut
  mid-token. `mcp_wrap_call_tool_result` is now budget-aware
  (`EMEM_MCP_RESPONSE_BUDGET_BYTES`, default 24 KB): it keeps the load-bearing
  `content` text always, drops the doubling `structuredContent` mirror when the
  two-copy envelope would breach budget, and when even one copy is over budget
  it generically slims the inner JSON (keeping the small identifying/auth fields)
  and attaches an honest `_emem_truncation` marker naming every omitted field +
  a REST pointer. No payload is ever silently lost.
- **`/v1/state_multi` slim default.** The four foundation vectors (~13 KB) are
  omitted by default — the response carries each encoder's `dim`/`l2_norm`/
  `fact_cid`/`memory_token`/`tslot` plus a `vectors_omitted` flag. Pass
  `vectors:true` (or `include:["vectors"]`) to inline the raw floats.
- **Geocoder cascade hardening.** `nominatim_bbox_for` and `sample_cells_in_bbox`
  now validate + normalise upstream bboxes (reject non-finite, swap inverted
  corners, drop wider-than-sphere relations). `sample_cells_in_bbox` and
  `sample_cells_in_polygon` are never-empty for a finite bbox (centroid-cell
  fallback) — fixes the "0 sample cells at a neighbourhood" defect.
- **NDVI false-Absence fixed at the root.** The Sentinel-2 materializer now
  picks scenes SCL-first across multiple candidates (`EMEM_S2_MAX_SCENES`,
  default 4) instead of false-Absencing when only the *latest* scene's pixel is
  cloudy — a clear scene a few days back is preferred. The signed fact records
  how many scenes were probed; a genuine Absence (every candidate cloudy) names
  that. `jepa_predict` now distinguishes a signed cloud-Absence from "no data"
  in its error so an agent backfills the right way. No fabricated values.
- **Warm-path result caches** for `/v1/state` and `/v1/memory_contradictions`,
  keyed on the request + a global corpus write-generation counter so they
  invalidate the instant a new fact lands (TTLs `EMEM_STATE_CACHE_TTL_MS` /
  `EMEM_CONTRADICTIONS_CACHE_TTL_MS`). Repeat calls drop from ~950 ms / ~6.3 s
  warm to a HashMap lookup, without ever serving stale data.
- **Cop-DEM resolution doc truth-pass.** The responder fetches Copernicus DEM
  **GLO-30 (30 m)** from the AWS Open Data COG mirror, but several strings still
  advertised the retired Open-Meteo "90 m" path. Fleet metadata, materializer
  wire-path, the input-resolution table, the elevation interpretation strings,
  and the band-source comments now all say 30 m. Permanent-water cells
  (WorldCover class 80, e.g. the Dead Sea) carry a clearer caveat pointing to
  `bathymetry_m`.
- **RADD provenance kept honest + current.** No public unauthenticated COG
  exists for RADD / GLAD / GFW-integrated alerts (verified 2026-06-01: S3 is
  Requester-Pays 403, the HTTPS geotiff path 404s, the Data API needs a key), so
  the connector continues to sign an honest Absence rather than fabricate a "no
  alert" Primary. The version tag is bumped to the verified-current `v20260524`,
  the source scheme + derivation fn_key now *derive* from that tag (so signed
  provenance can't drift from the disclosed vintage), and the disclosure names
  the one fetchable NRT alternative (NASA OPERA DIST-ALERT, Earthdata-Login
  gated).

## [0.0.9] — 2026-05-30

_Finishes the remaining v0.0.8 items and lands the v0.0.9 "memory that connects
& evolves" feature set. Every change is additive — v0.0.6/v0.0.7/v0.0.8 receipts
and attestations still verify byte-identically (regression-tested)._

### Audit + hardening round (after a 5-lens recon sweep; all gates green, 684 tests)

- **Edges reverse lookup** (`obj→subj`): `/v1/edges/recall` + `emem_edges_recall`
  gain `obj` + `direction:"in"`; the forward/reverse filters share one
  bi-temporal helper so they can't drift. Ambiguous requests error (no silent
  empty).
- **Contested marker surfaced in recall**: the refinement loop's
  `emem.fact_contested` flag now rides recall responses as advisory metadata —
  kept *outside* the signed fact CID / receipt preimage (byte-identical when
  absent).
- **`emem-scorecard` live mode**: `--live --dataset <jsonl>` loads a corpus into a
  responder and computes the four axes + topline from real responder output
  (committed 16-item sample; full-dataset instructions in `docs/benchmarks.md`).
  Honestly labels the lexical-fallback read path when no embedder is loaded.
- **`emem-sleep-agent` crate** (opt-in `EMEM_SLEEP_AGENT=1`): the LLM rewrite/merge
  loop layered on the deterministic refinement — picks contradicted/high-churn
  memory, asks a configurable LLM to reconcile, writes a superseding (non-
  destructive) memory. Real LLM path; `--dry-run` works offline and refuses to
  fabricate when no key is configured.
- **Fixes**: removed the dead `fail_below_de_minimis` from the eudr tool prose;
  corrected `/v1/attest` OpenAPI (`batch_root` byte-array, required `kind`);
  malformed `cell` IDs no longer fuzzy-resolve to a confident wrong place
  (cell64-shaped-but-invalid → typed error; weak geocoder matches report
  `is_high_confidence:false`); MCP async-task TTL/result-writeback hardened +
  a `mcp_tasks_lock()` helper; **MCP task id now folds a monotonic counter** so
  concurrent same-tool spawns can't collide (was a real ~1-in-4 flake); `/v1/soil`
  per-cell cap (`EMEM_SOIL_MAX_CELLS`, default 64) with honest `coverage_capped`.
- **Surface counts** reconciled to the real **70 tools (10 core / 60 extended)**
  and 65 read-only across README/docs/web/json discovery files.
- **Test coverage** added for the real `recall_edges_tree` bi-temporal boundary
  (`valid_to == as_of` is inclusive), MCP task capacity/eviction, scope's
  exact-four-tuple miss, the refinement severity floor + pair cap, and edge
  self-loops; replaced the no-op `refinement_disabled_by_default`.

### v0.0.9 — connectivity layer (the headline)

**Temporal knowledge-graph edges** (commit `d369948`):
- New sibling type `EdgeFact { subj, pred, obj, valid_from, valid_to?,
  confidence, signer, signed_at, .. }` in `crates/emem-fact/src/edge.rs`,
  content-addressed like a fact. NOT a `Fact` variant — the frozen `Fact` CBOR
  is untouched.
- Sled trees `emem.edges` / `emem.edge_spo` (big-endian `valid_from` so range
  scans ascend) / `emem.edge_ops`; `add_edges` / `recall_edges` / `has_edge` on
  the Storage trait (default no-op so all impls compile). Bi-temporal
  supersession: a newer `valid_from` shadows the older without deleting it.
- Edges ride the existing `Attestation` envelope (`edges: Vec<EdgeFact>`,
  serde-default); `verify_attestation` folds edge leaves into the merkle root
  only when non-empty → empty-edges attestations are byte-identical.
- New optional receipt preimage segment `edges_blake3_hex` (after `as_of`,
  before `manifest`); `sign_receipt_with_edges([])` short-circuits to the
  existing path → byte-identical for every legacy call site.
- `POST /v1/edges` + `POST /v1/edges/recall`; MCP tool `emem_edges_recall`;
  `include:["edges"]` attaches a fact's edges to `/v1/recall`.

**Contradiction-fed refinement loop** (commit `ab7d2ec`):
- Opt-in (`EMEM_REFINEMENT_ENABLED`, default off) scheduler pass that consumes
  the existing signed contradiction signal and records one `disagrees_with`
  edge per high-severity disagreeing pair (`valid_from` = contested tslot,
  `confidence` = severity), plus a non-destructive `emem.fact_contested` marker
  on the lower-confidence fact. The fact body is never mutated.
- Idempotent by construction: dedupe is on the logical key
  `(subj, pred, obj, valid_from)` (not the CID, since `signed_at` varies), so a
  re-run emits zero new edges. Edges are batched into one responder-self-signed
  attestation — no new key material.

**MCP async tasks + protocol 2025-11-25** (commit `84d943a`):
- Verified `2025-11-25` is a real published MCP revision; added it as the
  negotiation default (older revisions still supported).
- Async task handles for long-running tools (`emem_eudr_dds`, `emem_hunt`):
  `tools/call` with a `task` param returns `{taskId, status}`; `tasks/get` /
  `tasks/result` / `tasks/list` / `tasks/cancel` poll it. Bounded registry
  (256 slots, TTL eviction). Sync path unchanged when no `task` param.
- `tasks` capability advertised only at `2025-11-25`. `sampling` /
  `elicitation` deliberately NOT advertised (no implemented path — honesty).

**`emem-scorecard` scorecard** (commit `6e2561d`):
- New crate/binary scoring a responder on four MemoryAgentBench-style axes
  (retrieval, test-time learning, long-range, conflict resolution) + a
  LongMemEval-S-style topline. `--self-test` runs offline against a built-in
  fixture; live mode embeds the responder's signed receipt. Scores are
  computed, never fabricated.

### v0.0.8 — completion

**Scope filtering end-to-end** (commit `c150cc7`): the existing `Scope`
four-tuple now filters reads. New `emem.scope_index` tree populated on scoped
writes; `scan_cell_in_scope` (default falls back to `scan_cell`); optional
`scope` threaded through `recall` + the other read primitives. A fact written
under `{user_id:"u1"}` is invisible to a `u2` recall.

**Vault memory kind** (commit `c150cc7`): `MemoryKind::Vault`, AEAD-sealed
(ChaCha20-Poly1305, key via HKDF-SHA512 off the responder ed25519). Reads return
ciphertext unless the caller signs a `vault_open` capability over
`blake3("emem.vault_open|"||path||"|"||nonce)`. Excluded from `memory_search`
and contradiction detection.

### Fixed (P2 correctness) (commit `d3b829b`)

- `aqi_class@1` PM2.5 24-hour breakpoints updated to the 2024-05-06 EPA final
  rule (Good→Moderate 12.0→9.0; Unhealthy upper 150.4→125.4; Very Unhealthy
  250.4→225.4); citation updated. Registry CID legitimately changes.
- Removed the dead `eudr_cell_verdict` code 5 `fail_below_de_minimis` (no path
  emitted it; strict EUDR has no de-minimis — the 0.5 ha MMU floor → `below_mmu`
  is the real behavior).

### Content & narrative

- Docs: one "connects & evolves" thesis; de-jargoned intros; reconciled stale
  counts (46 source schemes, 16 data + 13 utility connectors) + declared-but-
  unwired honesty note; new `why-agents` / `only-emem` / `connect-and-evolve`
  pages.
- Website: peer-comparison block (vs Mem0 / Letta / Zep / Anthropic memory
  tool), connect-&-evolve diagram, try-it lifted to the hero, edges surfaced.
- Agent surfaces: `agent_card` "first 5 minutes" + cite-this-fact blocks;
  de-jargoned `emem_state` / `state_multi` / `temporal_route` /
  `memory_contradictions`; `examples/connect-and-evolve.md` runnable walkthrough.

### Runtime algorithm endpoints

Five algorithms that the registry previously carried as `documentation_only`
(their formula needs a multi-year series or a two-scene pair that the scalar
evaluation-AST cannot express) now have runnable surfaces. Each signs its
result and returns an honest `inconclusive` verdict — no fabricated number —
when its inputs aren't materializable. The registry entries stay
`documentation_only` with a `runtime_path` pointer at the new endpoint.

- `POST /v1/deforestation_alert` — `carbon.deforestation_alert_proxy`: the full
  NDVI-drop + Tessera embedding-change composite, each half degrading
  independently.
- `POST /v1/triple_consensus` — `clay_prithvi_tessera` change-ensemble; degrades
  to a signed `inconclusive` without the GPU sidecar or two distinct vintages.
- `POST /v1/spi` — McKee-1993 Standardized Precipitation Index drought metric.
- `POST /v1/burn_severity` — Key & Benson dNBR burn severity.
- `POST /v1/rice_ch4` — IPCC-2019 Tier-2 rice-cultivation CH4 (Eq 5.1).

Added to the `/openapi.json` spec builder, the `/v1/agent_card` `surfaces` map,
and `docs/agents.md`.

## [0.0.8] — 2026-05-28


**Change 1a — Scope foundation** (commit `ab1fa85`):
- New `crates/emem-fact/src/scope.rs`: `Scope { user_id,
  agent_id, run_id, org_id }` with canonical CBOR + blake3
  digest + 8 unit tests.
- `Receipt` gains `Option<Scope> scope`; serde skip-if-none
  keeps v0.0.6/v0.0.7 receipts byte-identical.
- New `Server::sign_receipt_with_scope` extends the preimage
  with `scope_blake3_hex` between `served_at` and `primitive`
  only when the scope is non-empty. Short-circuits to the
  legacy `sign_receipt` on empty scope so the byte stream
  matches v0.0.7 exactly.
- `/v1/verify_receipt` branches on receipt scope presence and
  reports `scope_bound: bool` in the response.
- Backward-compat verified end-to-end on prod.

**Change 3 (partial) — A2A v1.2 Agent Card** (commit `3d9d58c`):
- `/.well-known/agent-card.json` `protocolVersion` bumped `0.2` -> `1.2.0`.
- description rewritten with memory-substrate framing.
- `supportsAuthenticatedExtendedCard: false` added per A2A v1.x.
- The `POST /a2a/tasks` task adapter is deferred to a follow-up
  commit. A2A clients keep working today through the existing
  `additionalInterfaces` entry pointing at `/mcp`.

**Change 4 — `emem-langmem` Python BaseStore** (commit `3d9d58c`):
- New package `sdks/emem-langmem/`. LangChain `BaseStore[str, bytes]`
  over emem MCP. Maps `mget`/`mset`/`mdelete`/`yield_keys` onto
  `memory_view`/`memory_create`/`memory_delete`. Sync + async.
- 7/7 mocked-transport tests green.
- PyPI publish gated on the v0.0.8 tag.

**Change 2 (partial) — `Core` memory kind**:
- `MemoryKind` enum extended with `Core` (MIRIX six-type taxonomy
  parity). `from_wire` / `as_str` / `default_ttl_days` round-trip
  the new variant; default TTL infinite.
- New `listing_priority()` orders kinds Core -> Procedural ->
  Semantic -> Episodic -> Resource. `memory_view` directory
  listings now sort Core entries first so an agent boot-strap
  reads the persona block before crawling the tree.
- New env var `EMEM_MEMORY_TTL_CORE_DAYS` for retention override.
- `Vault` (AEAD-sealed compartment) deferred to its own commit
  because the ChaCha20-Poly1305 + sled tree + ed25519 cap-binding
  work is substantial; no half-implementation lands.

**Carried forward to v0.0.9**:
- Change 1 fan-out — scope wired through the other 8 read
  primitives (find_similar, trajectory, query_region,
  recall_polygon, state, state_multi, memory_bundle, memory_search).
  /v1/recall proves the pattern; the other 8 are mechanical.
- Change 2b — Vault memory kind (AEAD + cap-binding). Substantial
  ChaCha20-Poly1305 + HKDF-from-attester-ed25519 + sled tree + cap
  preimage work; deserves its own commit cycle rather than
  risking a rushed crypto implementation in the v0.0.8 cut.


## [0.0.7] — 2026-05-28

### Added
- **Official MCP Registry listing.** `server.json` at the repo root
  follows the `2025-12-11` schema; a new GitHub Actions workflow
  (`.github/workflows/mcp-publish.yml`) auto-publishes the manifest on
  every `v*` tag via GitHub OIDC. Manual one-off available via
  `scripts/mcp-publish.sh`. Registry name: `io.github.Vortx-AI/emem`;
  the GitHub aggregator at `github.com/mcp` ingests on a delay.

### Fixed
- `server.json` `documentationUrl` pointed at a renamed `docs/SPEC.md`;
  repointed to `https://emem.dev/docs/whitepaper.html`.
- `/v1/locate` now mirrors the resolved `cell64` as `cell` at the top
  level of the response. The request-side alias was already there;
  this closes the response-side gap so naive agents doing
  `recall({cell: locate_resp.cell})` work first try.
- `docs/errors.md` regenerated from the live `/v1/errors` payload
  (28 codes, schema `emem.errors.v1`). Previously documented codes
  the responder never emits are gone; the catalog is now wire truth.
- Discovery surfaces (`web/agent.json`, `web/ai-plugin.json`,
  `examples/gemini-extension.json`, all docs + diagram SVGs) refreshed
  to the canonical counts: 69 MCP tools (10 core / 59 extended),
  18 static MCP resources + 8 URI templates, 42 user-callable bands,
  46 source schemes, 159 algorithms, 80 paths under `/v1/*`,
  83 total OpenAPI paths.

### Notes
- Wire change is purely additive: the new `cell` field is a mirror of
  `cell64`, never replaces it. v0.0.6 and v0.0.7 receipts continue
  to verify under v0.0.7 code.


### Added (2026-05-16)

- **Memory substrate, five new endpoints.** `POST /v1/state` returns a signed
  dense per-place embedding (`view=encoder` default 128-D Tessera; `view=cube`
  full 1792-D voxel). `POST /v1/state_multi` fans across `geotessera` +
  `clay_v1` + `prithvi_eo2` with a typed `missing[]` for unwired encoders.
  `POST /v1/state_diff` returns the per-element residual, its L2 norm, and the
  cosine between two vintages at one cell, with both source `fact_cid`s. `POST
  /v1/memory_token` composes a `memt:<cell64>:<fact_cid>` citation handle;
  `POST /v1/memory_token/resolve` dereferences it in one round-trip back to the
  signed fact body.
- **Liveness streaming.** `GET /v1/stream` ships Server-Sent Events: a signed
  `corpus.state` tick every `interval` seconds (default 15, clamped to
  [5, 300]). Each tick carries a deterministic preimage and ed25519 signature
  so subscribers verify without re-fetching. 30 s keep-alive comment keeps
  proxies from dropping the connection. Per-cell subscribe filters remain
  flagged in §20.
- **Operator attestation upgrade.** `/.well-known/emem.json` now binds
  `binary_blake3` (BLAKE3 of the running executable, read once from
  `/proc/self/exe`) + `git_commit` (compile-time from `cargo:rustc-env`) +
  `build_timestamp` under the responder's ed25519 key, so a verifier can
  confirm the live binary corresponds to the published source tree without
  trusting the operator. `tee_quote` stays `null` on this responder; full
  Intel SGX / AMD SEV-SNP attestation populates it when deployed under a TEE.
- **Agent benchmark.** `GET /v1/benchmark` returns 5 hand-verified eval items
  (elevation recall, NDVI, find_similar neighbours). `POST /v1/benchmark/grade`
  scores a submitted answers map per item with exact-match for `fact_cid` and
  cell-plus-score for `find_similar` items.
- **Corpus liveness snapshot.** `GET /v1/corpus_state_stats` returns the same
  payload the SSE tick carries (signed), as a one-shot poll for agents that do
  not want to hold an SSE connection.
- **7 new MCP tools.** `emem_state`, `emem_state_multi`, `emem_state_diff`,
  `emem_memory_token`, `emem_memory_token_resolve`, `emem_corpus_state_stats`,
  `emem_benchmark` join the `tools/list` catalog and are dispatchable via
  `tools/call`. Total MCP tools: 58 (was 51).
- **Seven framework MCP examples.** Geospatial-agent reference implementations
  under `examples/` for LangChain (LangGraph), LlamaIndex, AutoGen, CrewAI,
  Pydantic AI, Agno, and Mastra (TypeScript). Each auto-discovers the live
  emem MCP tool catalog and answers a Helsinki Airport flood-risk question
  with cited receipts. Override the MCP URL via `EMEM_MCP_URL` to point at a
  local responder.

### Changed

- `/v1/agent_card` `primary_tools` now leads with `emem_state` +
  `emem_memory_token` so agents that read the card first wire the substrate
  before recall. `surfaces` map adds explicit pointers for state*/memt*/
  stream/benchmark/corpus_state_stats.
- `/v1/discover` `primitives` block adds the five substrate endpoints;
  `fanout` adds `stream`, `benchmark`, `corpus_state_stats`, and
  `operator_attestation`. `/.well-known/agent-card.json`
  `capabilities.streaming` flipped to `true` since `/v1/stream` ships.
- `/.well-known/emem.json` adds `stream_url`, `corpus_state_stats_url`,
  `benchmark_url`, `state_url`, `memory_token_url`,
  `memory_token_resolve_url` pointers alongside the existing `tools_url` /
  `openapi_url` / `mcp_url`.
- `/v1/openapi.action.json` (Custom GPT subset) extended to include the 7
  substrate + liveness operationIds.
- Homepage `/` cuts three sections (Encoders, Workloads, Limits) and adds two
  (Memory substrate at §05; Live stream + Operator attestation at §09 with
  live JS that fetches `/v1/stream` and `/.well-known/emem.json` on load).
  Mobile breakpoints added at 720 / 560 / 480 px. Wide tables wrapped in
  `.scroll-x`. Hero CTAs collapsed to four clear labels (Read whitepaper /
  OpenAPI / GitHub / Copy MCP config — with `execCommand` fallback).

### Fixed

- `tools/call` dispatch arms added for the 5 substrate tools — earlier they
  were listed in `tools/list` but rejected with `unknown tool` on call.
- `examples/langchain/`, `examples/llamaindex/`, `examples/agno/` switched
  from hardcoded `https://emem.dev/mcp` to `os.getenv("EMEM_MCP_URL", ...)`
  so local-responder testing works without patching source.

## [0.0.6] — 2026-05-14

Triple-encoder consensus pattern, foundation-embedding `/v1/ask`
fan-out, /verify in-browser receipt verifier, MCP/REST parity sweep,
docs rewritten against ground truth.

### Added

- **Six triple-consensus algorithms.** `deforestation_triple@1` (Hansen
  GFC mask uplift), `wetland_change_triple@1` (JRC GSW recurrence
  delta), `urban_expansion_triple@1` (Overture buildings delta + s2.B11
  SWIR corroboration), `disaster_anomaly_triple@1` (spatial, 2-σ
  neighbour z-score), `climate_archetype_triple@1` (12-class
  Köppen-Geiger classifier with type-locality centroid seed),
  `coastal_erosion_triple@1` (bathymetry-clamped to active-coastline
  cells). algorithms-v0.json grew 149 → 155 entries.
- **AlgorithmSpec `parameters` + `learned_from` + `prerequisites`
  fields.** Algorithms ship typed tunable thresholds with citation
  provenance for every tuned number. Accessors: `Algorithm::param_f64`,
  `param_str`, `param`.
- **`/v1/ask` foundation-embedding fan-out.** Keyword intent
  classifier (Similarity / Change) wires a concurrent fan-out across
  Clay v1.5 + Prithvi-EO-2.0 + Tessera; response carries
  `foundation_embeddings` envelope with per-encoder neighbours and
  cross-encoder consensus voting (`all_three` / `two_of_three` /
  `one_or_none`). Budget read from
  `clay_prithvi_tessera_triple_consensus@1.parameters.ask_timeout_ms`.
- **13 new MCP tools.** Domain shortcuts (one-shot locate → recall →
  aggregate): `emem_at`, `emem_ndvi`, `emem_air`, `emem_lst`,
  `emem_soil`, `emem_water`, `emem_forest`, `emem_weather`. Utility +
  bulk: `emem_recall_many`, `emem_elevation`, `emem_fleet`,
  `emem_temporal_route`, `emem_verify_receipt`. TOOLS catalog 36 → 49.
- **Köppen-Geiger archetype seed** at
  `crates/emem-core/data/climate_archetype_centroids_v1.json` — 12
  type localities (Beck et al. 2018, Scientific Data 5:180214) that
  back `climate_archetype_triple@1`.
- **find_similar Hamming inline-derive.** `load_cell_bin128`
  inline-derives bin128 from any cached geotessera vintage via
  TurboQuant sign-bit packing (seed
  `emem.binary_embedding.turboquant.v1`) when the binary sibling band
  is absent. ~1 ms vs ~30 ms materializer round-trip.
- **EWMA-adaptive triage** for `find_similar` mode
  `hamming_then_rerank`. Lock-free AtomicU64 stores observed
  Hamming↔cosine recall@k; the oversampling factor becomes
  `ceil(1/recall)` clamped to [4, 16]. ~50-call warm-up; before
  warming, behaves as the historical 4× floor.
- **query_region default `max_cells` is bbox-area-derived** —
  target ~1 cell per (10 km)², clamped to [64, 1024]. Honours
  explicit `max_cells` from the caller. Small parks no longer pay
  the full 256-cell cost; large regions get a denser sample.

### Changed

- **Gazetteer unified through `emem_fetch::geonames`** (68 581
  cities5000 corpus). Deleted two duplicate hand-curated GAZETTEER
  tables (30 + ~120 entries) in `find_similar.rs` and lib.rs; forward
  and reverse lookups now route through `emem_fetch::geonames::lookup`
  and `nearest_label(max_km=25)`. Index warmed on a worker thread at
  router boot.
- **`enrich_find_similar_response()` extracted** into a shared helper.
  REST handler and the MCP `emem_find_similar` arm both call it, so
  similarity_method / band_used / deep_recall_url / scene_png_url /
  place_label_cached land byte-identically across surfaces.
- **Topic-router 0.35 threshold** now declares
  `_threshold_learned_from` provenance in `topics-v0.json`. Code-side
  fallback is a named `DEFAULT_TOPIC_THRESHOLD` const.
- **`flood_risk@2` 5-m DEM agreement threshold** moves to the
  `parameters` block with `learned_from` citing the ESA Cop-DEM PSD
  §5.4 CE90 vertical accuracy as the physical anchor.

### Fixed

- **Topic-router methane/SWIR aliases.** Analytics topic gets 16 new
  aliases (methane plume, SWIR anomaly, 2190 nm, fugitive emissions,
  …) and `s2.B11`/`s2.B12` bands. Keyword pre-pass surfaces
  `analytics` and `methane_plume_swir_anomaly@1` on direct methane
  questions.
- **find_similar auto-materialize on miss.** REST + MCP handler
  triggers `try_materialize_bands` for the requested vector band when
  find_similar returns `CidNotFound`, then retries — one call instead
  of two.
- **Locate admin-boundary fallback.** Karnal-district-style queries
  now reroute through Overture `divisions/division_area` when
  Nominatim returns a POI courthouse. Cached POI-scale (<0.01°)
  bboxes trigger forced Overture override. Surfaced as
  `via: "overture_admin_fallback"`,
  `polygon_source: "overture_division_area"`.
- **JEPA v2 short-circuit on untrained.** `jepa_v2::is_trained()`
  metadata-only OnceLock; when false, `physics::jepa_predict_v2`
  returns `lag_window.last()` and skips ONNX + sidecar entirely.
  Receipt carries `via: "short_circuit_untrained"` and the original
  `untrained_baseline` honesty warning. Saves ~4.6 s of CUDA warmup
  on the residual-zero identity function.
- **GPU sidecar VRAM budget** walked up to 20 GB so Clay v1.5,
  Prithvi-EO-2.0, Galileo, and JEPA v2 co-reside without
  per-process cap trips.
- **Clay teacher pre-stage.** Pre-stage
  `timm/vit_large_patch14_reg4_dinov2.lvd142m` (~1.1 GB) at boot so
  `HF_HUB_OFFLINE=1` holds. Clay v1.5 ckpt hyperparams save
  `teacher="vit_large_patch14_reg4_dinov2.lvd142m"`, which differs
  from the `samvit_base_patch16.sa1b` class default in
  `claymodel/module.py`.

### Surfaces

- **`/verify` and `/verify/<fact_cid>`.** In-browser ed25519 receipt
  verifier. Reconstructs the canonical preimage
  `(request_id | served_at | primitive | cells | fact_cids)` and runs
  the signature math with `@noble/curves@1.6.0` +
  `@noble/hashes@1.5.0` from esm.sh. Falls back to
  `POST /v1/verify_receipt` if CDN imports time out. Handles every
  wire shape (`signature: byte[]` or `sig_b32`; `responder: byte[]`
  or `responder_pubkey_b32`).
- **`/humans` rebuild.** Try-it drawer (T key) for 20 primitives,
  manifest grid replacing the Poincaré disk, ontology SVG replacing
  the force-directed cell cloud, glossary chip strip, human/raw
  toggle on every right-pane card, first-paint preload on the
  densest attested cell.
- **Docs rewritten against ground truth.** 49 MCP tools, 155
  algorithms, 71 OpenAPI-documented paths (68 under `/v1/*`), 35 band
  cube slots + 118 materializer-wired band names, 43 source schemes,
  12 data connectors, 26 declared topics. Every count-bearing claim
  across README, AGENTS.md, docs/, web/agent.json,
  web/ai-plugin.json, web/humans.json, web/humans-llms.txt, and the
  /humans HTML text content now matches the live server.

## [0.0.5] — 2026-05-11

### Added

- **Fields of The World agricultural-boundary supplement.** Per-field
  polygons from the FTW global product (~3.17 B fields, 10 m, 241
  countries, CC-BY-4.0) via PMTiles range reads on `source.coop`.
  Surfaced as the standalone `/v1/field_boundaries` primitive and as
  the `include: ["ftw_fields"]` supplement on `/v1/recall_polygon`.
- **GeoNames cities5000 + Overture `divisions/division_area`.**
  Locator cascade upgraded so the OSM rate limit is no longer the
  bottleneck on every `/v1/locate` call; the gazetteer answers
  ~68 581 populated places in-process, and admin boundaries resolve
  through Overture polygons.

## [0.0.4] — 2026-05-05

Public interactive surface at `https://emem.dev/humans` — the page is its
own API console. Every visible cell carries `data-emem-cell`, `band`,
`fact-cid`, `tslot` attributes; every interactive control carries
`data-emem-action`. A scraping LLM extracts everything from the rendered
DOM. A live console pane prints every `/v1/*` call the page makes with
copy-as-curl / copy-as-python / copy-as-MCP pivots and a replay button.

#### Added
- `web/humans.html` (~3.2 K LoC, single self-contained file) replaces
  the v1 dashboard. Constellation field, Verlet force-graph, Poincaré
  registry view, Sigstore-Rekor-style attestation log, lasso →
  `/v1/recall_polygon`, embedding-PCA reprojection over 128-D Tessera
  vectors fetched via `/v1/recall_many`, command palette, hash chips
  with click-to-copy, focus mode, collapsible rails, mobile bottom-sheet,
  touch-lasso path, URL state encoding (`?cell=…&proj=embed&mode=log&layout=…`)
  so a tweeted link reproduces the exact view.
- Sibling routes wired in `crates/emem-api-rest/src/lib.rs`:
  `/humans.json` (JSON twin, `schema=emem.humans.v1`),
  `/humans/llms.txt` (page-scoped llms.txt convention),
  `/humans-og.svg` (1200×630 OpenGraph card).
- Pinned offline-verify libs from `esm.sh`: `@noble/curves@1.6.0/ed25519`
  + `@noble/hashes@1.5.0/blake3`. Preimage builder mirrors
  `crates/emem-storage/src/server.rs:132-148` byte-for-byte; verifies
  receipts in the browser without re-contacting the responder.

#### Fixed
- CSP header was blocking `https://esm.sh`, so the page silently fell
  back to server-side `/v1/verify_receipt` while labelling itself "CDN
  libs unavailable for offline path" — read as a verify failure.
  `crates/emem-api-rest/src/lib.rs` CSP now lists esm.sh in `script-src`
  and `connect-src`. Offline verify actually runs offline.
- `find_similar` 404 on cold cells (no `geotessera` attested) now
  auto-materialises via `/v1/recall` and retries instead of swallowing
  the responder's hint into a bare "HTTP 404".
- `installChips` was reading `textContent` after `setMan` had ellipsised
  it, so manifest-CID chips and the rail pubkey chip copied
  `"abc...123…"` instead of the full base32. Now prefers `el.title`.
- Family filter no longer blanks the canvas — cells derive a real
  dominant family from `/v1/coverage_matrix` instead of all defaulting
  to `'foundation'`.
- Lasso auto-exits after polygon submission; touch-lasso path added so
  the chip works on mobile (was unreachable — single-finger drag always
  routed through pan).
- rAF twinkle loop honours `prefers-reduced-motion`.
- Console `aria-live=off` (was announcing every API call to screen
  readers) + `CONSOLE_MAX_ROWS=250` cap so DOM doesn't grow unbounded.
- `--fg-mute` lifted from `#5A5C66` (2.96:1, fails WCAG AA) to
  `#7A7D87` (4.5:1).
- Five top-edge absolute clusters consolidated into a single bottom
  dock (`modes | projection | zoom | focus`); top of the canvas is
  now empty so hover tooltips and the centred hero have room.

#### Doc-only
- README's "Foundation embeddings" line corrected: ships 8 annual
  Tessera vintages 2017–2024 plus `bin128` and `multi_year`, not
  "vintage 2024" only.
- Deferred-section claim "upstream is 2024-only" rewritten — the
  upstream has all 8 vintages; the JEPA-v2 training blocker is
  candidate-pool selection (most cells need backfill before they
  carry the multi-year stack), not upstream availability.

### Sweep — 2026-05-08

Fresh memory rebuild from code, full P0+P1+P2 fix sweep, then docs
redo. The summary: every honesty gap surfaced by the parallel audit
is closed in code or removed from the surface; nothing is left as a
stub or "lands in v0.1".

#### Added
- `verify mode=Resolve` actually resolves on miss. Previously
  degraded silently to Fast. Now calls
  `storage.materialize_many(&[CanonicalKey])` with the targeted
  tslot (or single-point window) and re-scans. Open-ended windows
  with no targetable tslot fall back to Fast — documented in the
  doc comment, not silently swallowed. `MaterializeMiss` (no
  upstream connector) bubbles to the caller.
  (`crates/emem-primitives/src/verify.rs:92-111`.)
- `find_similar.filter` honours structured `Claim` predicates with
  per-cell verdict memoisation, applied in both cosine and binary
  scoring paths. Cells with no fact for the filter band are dropped
  (undecidable, not "false") so an agent asking "find places like X
  where NDVI > 0.5" does not get silent inclusion of cells with no
  NDVI history.
- `Receipt.merkle_proof` populated end-to-end:
  - `emem_attest::merkle_root_and_paths(leaves) -> (root,
    Vec<path>)` returns root + per-leaf bottom-up sibling paths in
    one pass.
  - `emem_attest::verify_merkle_path(leaf, idx, path, root)` rebuilds
    the root from a single proof.
  - `MaterializingStorage::put_attestation` persists per-fact
    `MerkleProof` records to a sled tree `emem.fact_proofs`, keyed
    by FactCid string. Leaves are sorted by their 32-byte leaf
    hash; `MerkleProof.leaf_index` is the sorted-order position.
  - `Server::sign_receipt` populates `Receipt.merkle_proof` from
    the first cited fact's stored proof.
- `query_region` accepts `bbox:lon_min,lat_min,lon_max,lat_max`
  geometry. Synthesis caps at `MAX_BBOX_CELLS = 4096` (~6.4 km ×
  6.4 km at the equator) and `MAX_REGION_FACTS = 65_536`. Beyond
  either cap the responder stops scanning and aggregates over what
  it has; `receipt.fact_cids` reflects exactly what contributed.
  GeoJSON polyfill returns a structured error.
- JEPA-v2 trained-checkpoint loader at
  `python/jepa_v2_sidecar/server.py:_Registry.load_dynamics`:
  `torch.load(weights_only=True)` → `load_state_dict(strict=True)`
  (architecture-name drift fails at load, not at prediction) →
  optional `blake2b_hex(state_dict_bytes) == declared_hash`. The
  pre-existing `RuntimeError("loader not shipped yet")` guard is
  gone; its concern (silent garbage outputs) is preserved by the
  strict load + hash check.
- Terraclimate failover: `crates/emem-fetch/src/terraclimate.rs`
  defines `NCSS_BASES = [UI primary, NCAR RDA secondary]`.
  `fetch_terraclimate_normal` tries each in order; the receipt's
  `Source.url` records which mirror answered.
- Documented the user-vs-system-mode `cap_net_bind_service` story in
  `ops/systemd/emem-server.service.example` and `docs/operators/operating.md`.
  An earlier attempt to add `AmbientCapabilities=CAP_NET_BIND_SERVICE`
  for the user unit failed in production: the kernel does not honour
  that directive for user-mode systemd (no UID transition for the
  user manager to prime), so the unit crash-looped with
  `status=218/CAPABILITIES`. The directive only works for system-mode
  units. User-mode deployments stay on `setcap cap_net_bind_service=+ep`
  re-applied by `scripts/redeploy.sh` after every release build.
- 4 query_region bbox lock-in tests (round-trip, oversized cap,
  malformed, inverted).
- 2 Merkle path lock-in tests (single-leaf empty path,
  odd-cardinality self-pair).
- 14 fresh docs files: `README.md`, `CONTRIBUTING.md`,
  `CHANGELOG.md` (this), `docs/{agents, protocol, architecture,
  registries, data-sources, inference, developing, operating,
  whitepaper}.md`.
- 12 fresh memory files capturing code-verified ground truth
  (`project_codec`, `project_registries`, `project_trust_layer`,
  `project_fetch_inventory`, `project_primitives`,
  `project_api_surface`, `project_cli_binaries`, `project_intent`,
  `project_inference`, `project_external_surface`,
  `project_integration_gaps`, `feedback_parallel_audits`).
- `chirps.daily.v2` connector wired end-to-end. New module
  `crates/emem-fetch/src/chirps.rs` (~310 LoC, 7 unit tests + 1 live
  test). Materializer `materialize_chirps_daily_precip` in
  `crates/emem-api-rest/src/lib.rs` signs Primary on real readings,
  Absence with structured `reason_text` on out-of-bounds (±50° lat),
  before-record (pre-1981), no-data (-9999.0 sentinel). New band
  `chirps.precip_daily_mm` at offset 1672 (1 dim); `reserved` shifted
  to 1673 with dims=119 (Σ=1792 preserved). Function `chirps.precip@1`
  registered. Live verification: Mumbai cell 2023-07-26 returns
  76.2 mm/day, 2023-07-27 returns 304.8 mm/day — heavy-monsoon ground
  truth, signed with populated `receipt.merkle_proof`.
- `/humans` interactive map at `https://emem.dev/humans`. Knowledge
  constellation of the corpus: every attested cell64 is a star
  positioned by Hilbert-ordered (lat,lng) projection (not Mercator),
  brightness scaled by fact density, colour by dominant band family.
  Click a star → right-pane shows facts + signed receipt + verify
  button; verify runs Ed25519 + BLAKE3 in-browser (`@noble/ed25519`
  + `@noble/hashes/blake3` via ESM CDN, falls back to
  `/v1/verify_receipt` if the imports fail). A `find_similar` graph
  view reveals the embedding topology. Console pane prints every
  `/v1/*` call so an LLM watching the page learns the agent API by
  observation. Single self-contained `web/humans.html`, 1101 LoC,
  served via `include_str!` on the new `/humans` route.

#### Changed
- HuggingFace Space `Dockerfile` pinned to
  `ghcr.io/vortx-ai/emem:0.0` (was `:latest`). A `:latest`
  deletion or upstream regression no longer dark-blacks the Space.
  SHA pin recommended in the comment for the next bump.
- `query_region` total-fact cap (`MAX_REGION_FACTS = 65_536`)
  added to defend against pathological dense-corpus + 4096-cell
  bbox combinations.
- `crates/emem-core/src/sources.rs` validator now accepts
  `providers: []` for a declared scheme. Replaces the older "no
  providers" hard-error that forced fake URLs into the manifest.
  An empty `providers[]` means the scheme name is recognised but
  no anonymous open-data path exists today — operators register
  their own key-bearing providers locally.
- `sources-v0.json:openet.30m.daily` providers list cleared with
  a `_note` documenting the blocker (the public S3 mirror returns
  `NoSuchBucket`; OpenET REST API and the GEE asset are both
  key-gated). Replaces the broken URL that previously made
  `/v1/sources` advertise a path that 404'd.

#### Removed
- `Mode::Zk` variant from `verify` — Rust enum
  (`emem-primitives/src/verify.rs`), MCP tool schema
  (`emem-mcp/src/lib.rs`), OpenAPI VerifyReq schema
  (`emem-api-rest/src/lib.rs`). The variant was advertised but had
  zero implementation; `mode=zk` returned 500 on every call. v0.1+
  may revisit.
- `Attestation.stake` field from `crates/emem-fact/src/attest.rs`
  and 9 call sites. Was reserved-for-v2.5; v2.5 will add a
  properly-named field if and when economics is designed.
- `find_similar.filter` Internal-error guard. Replaced with the
  actual evaluator above.
- 14 stale docs (`docs/{AGENTS, ATTESTING, CLIENTS, CONTRIBUTORS,
  DEPLOY, GO_LIVE, MATERIALIZERS, MILESTONE_v0.0.4, MULTIMODAL,
  PUBLISHING, SPACES, SPEC, TEMPORAL, WHITEPAPER}.md`) — replaced
  by the lowercase set above.

#### Fixed
- `verify mode=Resolve` no longer silently behaves as Fast.
- Production deploys no longer require manual `setcap` after every
  release rebuild.
- Receipts now carry Merkle inclusion proofs (was always `None`).

### Audit (parallel, 8 subsystems) — 2026-05-08

Eight Explore agents audited core+codec, fact / claim / attest /
storage, fetch / connectors, primitives, REST+MCP (live),
CLI+intent, GPU sidecar + JEPA / Prithvi / Galileo, and
SDKs+web+deploy. Findings:

- 73 REST endpoints + 34 MCP tools live and schema-aligned, tested
  on `127.0.0.1:5051`.
- 244+ workspace tests pass.
- Sources audit correction: original "11 unwired schemes" claim was
  wrong. Six are wired inline in `emem-api-rest/src/lib.rs`
  materialiser functions (gmrt, ornl_modis, nasa_power, open_meteo
  4-variant, soilgrids.v2, viirs.fire.nrt). Five are genuinely
  unwired: openet.30m.daily, dynamic_world.v1, tropomi.s5p.ch4,
  tropomi.s5p.no2, viirs.dnb.monthly.

## [0.0.4] — 2026-05-05

Polygon-aware boring endpoints, real physics primitives (heat /
wave PDE solvers + AR(2) NDVI predictor), agent-first homepage,
production SPEC.md, GDPR / UK-GDPR / DPDP-2023 / CCPA-CPRA
compliance surface.

### Added
- **Three real physics primitives.**
  - `POST /v1/heat_solve` — explicit FTCS 2D for `∂u/∂t = α∇²u`
    over a 9-cell stencil at the cell64 10 m pitch. Reads
    `modis.lst_day_8day` at the centre and 8 neighbours, integrates
    forward under `α·Δt/Δx² ≤ 0.20`, returns Kelvin forecast +
    initial condition + chosen `(n_steps, dt_seconds)`. Default
    α=1e-6 m²/s (Oke 2017 §2.3 table 2.4); horizon ≤168 h.
  - `POST /v1/wave_solve` — explicit CTCS 1D shallow-water for
    `∂²u/∂t² = c²∂²u/∂x²` along the seaward bathymetric gradient
    from `gmrt.topobathy_mean`, `c² = g·h`, `c` floored at 0.01 m.
    Sinusoidal forcing at the offshore boundary; hard wall at the
    coast; CFL safety 0.5. Land-locked rejection: offshore
    boundary ≥5 m AND ≥50 % of profile >1 m, else 422 + suggestion.
  - `POST /v1/jepa_predict` — closed-form AR(2) seasonal NDVI
    (`α=0.6, β=0.3, γ=0.1`, lookback ≤24 months). Surfaces
    `lag_12_used` so an agent can audit which terms drove the
    prediction. NOT a learned MLP.
- All three wired through MCP and OpenAPI; receipts verify offline
  via `POST /v1/verify_receipt`. Pure math (`heat_step_2d`,
  `wave_step_1d`, `jepa_predict_ar2_seasonal`) unit-tested without
  storage.
- `POST /v1/jepa_predict_v2` — pulls 3 latest Tessera vintages,
  routes to GPU sidecar, returns 128-D prediction. Receipt carries
  `untrained_baseline` warning until Tessera publishes
  multi-vintage history.
- **Polygon-aware boring endpoints** — `POST /v1/{ndvi, elevation,
  air, lst, soil, water, forest, weather, at}` resolve a place to
  an OSM polygon, fan out to up to 64 sample cells in parallel
  (`tokio::task::JoinSet`), return mean / median / min / max / std
  per band (mode + class distribution for categorical bands;
  centroid for vector embeddings). Knob: `n_cells` (default 16, max
  64, `1` forces point mode at the centroid).
- Visual + structured deliverables on polygon responses:
  `polygon.geojson` outline FeatureCollection, `polygon.scene_thumbs[]`,
  `polygon.scene_overlay_url` pointer, top-level `value_per_cell[]`
  + per-cell `geojson` FeatureCollection.
- `GET /v1/places/scene_overlay.svg?place=&band=&n_cells=&...` —
  server-rendered viridis SVG of the resolved polygon, cells
  coloured across the actual recalled min/max.
- `GET /v1/cells/:cell64/scene.rgb` — raw octet-stream RGB bytes
  with `x-emem-scene-{format,width,height,channels,...}` headers.
- `POST /v1/fetch` — REST mirror of MCP `emem_fetch`. Accepts
  either `{cid}` (lookup) or `{cell, band, [tslot]}` (materialise +
  persist).
- `POST /v1/elevation` cross-band coherent — recalls Cop-DEM (land),
  GMRT (ocean topobathy), ESA WorldCover (LC veto); reports
  `validity ∈ {land, ocean, coastline, unknown}`. Open ocean
  surfaces `elevation_m: null` + signed `bathymetry_m`, eliminating
  the `0.0` ambiguity.
- **Embedded band metadata** in `/v1/recall`, `/v1/cells/:cell`,
  `/v1/recall_polygon`, `/v1/ask`, boring endpoints. Every fact
  carries sibling `band_metadata` (description, units, value_range,
  interpretation, pitfalls, references) + `value_decoded` for
  categorical bands (ESA WorldCover LCCS, JRC Surface Water
  transition class, S2 SCL). Materialiser scalars
  (`copdem30m.elevation_mean`, `surface_water.*`, `s2.scl`) inherit
  metadata from their cube band and surface
  `inherited_from_cube_band`.
- `signer_pubkey_b32` + `responder_pubkey_b32` sibling fields on
  receipts. Raw 32-byte arrays remain intact for byte-for-byte
  verification; the base32-nopad string is for paste-into-`/v1/verify`
  ergonomics.
- `aqi_class@1` algorithm (chained `Where` ops on `cams.pm25` →
  EPA AQI 1-6), `weather_summary@1` (combined; sky / precip / temp /
  wind one-liner; Met Office / WMO METAR / Beaufort 8 thresholds).
  Total algorithms: 102 → 105.
- `air_quality` band entry — carved 7 dims off the front of
  `_reserved_512` (offset 192, shrunk 512 → 505) for CAMS scalars
  (`cams.pm25`, `cams.pm10`, `cams.no2`, `cams.o3`, `cams.so2`,
  `cams.co`, `cams.aod_550`). Bands count: 33 → 34;
  `total_dims` stays 1792.
- `/v1/ask` enrichments: `band_observations[]` inventory
  fall-through, `imagery_hint` block for imagery topics,
  `out_of_scope` caveat suppression when facts already exist,
  per-fact `band_metadata` + `value_decoded`.
- Agent surface: `/v1/openapi.action.json` (curated 28-op subset
  for OpenAI Custom GPT Action's 30-op cap), agent-first homepage
  rewrite, `/llms.txt` rewrite, `/agents.md` §5 anatomy of a
  numeric response, MCP resource templates
  (`emem://{band, algorithm, fact, cell}/...`).
- **GDPR / UK-GDPR / DPDP-2023 / CCPA-CPRA compliance surface.**
  SPEC.md §13 expanded to six subsections: per-band privacy class,
  no-PII-in-canonical-channel, Art. 6 lawful basis, data-subject-rights
  table, no-cookies disclosure, IP-handling
  (`agent_ip_hash = base32_nopad_lower(blake3(client_ip)[..8])`).
  `/v1/discover.fanout` adds `privacy`, `terms`, `spec`.
  `/.well-known/agent-card.json.provider` adds privacy / terms /
  support URLs and a `data_protection` extension.
- Privacy enforcement: `ops/systemd/journald-30day-retention.conf`
  with `MaxRetentionSec=30day`. POST canary verified absent in
  logs; GET canary present (paired with hashed IP, 30-day window).
- Production SPEC.md v0.0.4 (was v0.0.4-draft). §22 references
  split Normative + Informative; 43 citation keys defined for
  every upstream and every RFC-grade reference.
- Privacy + consent fixes (2026-05-06):
  - GA4 measurement ID moved out of public repo. `web/index.html`
    holds `__EMEM_GA_ID__`; the responder substitutes
    `EMEM_GA_MEASUREMENT_ID` at startup or strips the GA block
    entirely.
  - Consent storage moved from `localStorage` to a first-party
    cookie `emem_consent` (Path=/, Max-Age=180 days, SameSite=Lax,
    Secure). EU strict-mode browsers were clearing localStorage
    between sessions.

### Changed
- Workspace bumped to `0.0.4`.
- `/v1/discover` shrunk 130 KB → 1,026 B (134×). One-KB system-prompt
  fit: responder pubkey, 4 manifest CIDs, one-line algebra
  `Cell × Band × Tslot → Fact ; cid=blake3(cbor)/b32-32 ;
  sig=ed25519`, primitive→URL map, fanout pointers.
- `/llms.txt` 20 KB → 5 KB; `/agents.md` 27 KB → 16 KB;
  `index.html` 59 KB → 3.5 KB. Two paragraphs and working playground
  links a tool-less agent can follow.
- Hybrid topic routing — keyword exact-match boost runs ahead of
  the transformer pass even in transformer mode. Closes the
  `model2vec/potion-base-8M` 0.35-threshold gap on common Qwen-style
  prompts where a place noun dominated the embedding pool.
- Aggressive alias enrichment for `vegetation_condition`,
  `optical_raw_reflectance`, `radar_all_weather_sar`,
  `public_health` — the framings agents most commonly use that
  previously scored below threshold.
- Inventory-based algorithm dispatch tightened: requires
  `topics_matched > 0` AND every input the AST reads is in
  `want_bands`. Stops `flood_risk@2` and `aqi_class@1` from firing
  on "show me NDVI for Bengaluru".
- Cross-band coherent `/v1/elevation` (above) is the default now;
  point and polygon both route through `post_elevation_coherent`.
- Algorithm temporal-window materialisation parallelised via
  `tokio::task::JoinSet` — the previous serial 60 s timeout is
  gone for `/v1/temporal_route`.

### Removed
- 14 stale `docs/*.md` files (above) — replaced by lowercase
  `docs/{agents, protocol, architecture, registries, data-sources,
  inference, developing, operating, whitepaper}.md`.

### Fixed
- Polygon fan-out for embedded-gazetteer + cached places.
  `locate_inner` now enriches missing polygon bboxes via a single
  Nominatim `/search?q=…&limit=1` lookup at three sites — embedded
  hit, cache hit with no stored bbox, Photon hit with no extent —
  and re-caches the result so subsequent calls short-circuit.
- Polygon visual deliverables on `POST /v1/elevation` —
  `polygon.scene_thumbs[]`, `polygon.scene_overlay_url`,
  `polygon.geojson` outline now match what NDVI / LST / soil
  responses already shipped.
- Dockerfile: added `g++` to the build stage so `model2vec-rs`
  compiles cleanly in CI.
- Honest caveat suppression: `/v1/ask` `out_of_scope` only emits
  when `topics_matched`, `band_observations`, AND `facts.facts` are
  all empty.

## [0.0.3] — 2026-05-01

Closed gaps surfaced by the Katihar (Bihar) man-made-lake test
report — placeholders, hardcodes, silent fallbacks. Tightened every
protocol surface an external agent touches: geocoder cascade,
temporal vocabulary, algorithm registry, multimodal scene path,
brand identity.

### Added
- **Topic registry + transformer router.**
  `crates/emem-core/data/topics-v0.json` — 25 hand-authored topics,
  each `{key, description, aliases[], bands[], algorithms[]}`. The
  `topic_router` module embeds descriptions + aliases with
  model2vec-rs (`minishlab/potion-base-8M`, ~32 MB, sub-ms
  inference, pure-Rust) and routes free-text questions by cosine
  ≥0.35. Falls back to alias keyword matching when the model fails
  to load. Replaces ~639 lines of static `TOPIC_BANDS` /
  `TOPIC_ALGORITHMS` / `TOPIC_KEYWORDS` tables.
- **Formula-AST evaluator + composite dispatcher.** `Expr` enum
  in `emem-core::algorithms` (15 variants: Band, Const, Add, Sub,
  Mul, Div, Linear, WeightedBlend, Clamp, Where, Abs, Sigmoid,
  Relu, Max, Min). `Expr::evaluate(samples) -> Option<f64>`.
  Algorithms gain optional `evaluation: Expr` field; `flood_risk@2`
  is the proof-of-concept (round-trips canonical-CBOR JSON,
  produces 0.4836 byte-stably).
- **Temporal composition.** `Algorithm.temporal_recipe { windows[],
  label, note }`; `/v1/ask` and `/v1/intent` carry an additive
  `temporal_composition[]`. `flood_risk@2` adds GMRT topo +
  `dem_agreement` weighting term.
- **Sentinel-2 / Sentinel-1 fallback ladders.**
  `s2_search_with_fallback` (40 % cloud / 30 d → 60 % / 60 d → 80 % /
  90 d), `s1_search_with_fallback` (15 d → 30 d → 60 d).
- **Adaptive polygon density.** `RecallPolygonReq.cells_per_sqkm` +
  `drill_on_water` parameters; max-cells cap raised 256 → 1024.
- **Photon (komoot.io) geocoder** as the primary live fallback.
  Cascade: embedded → cache → Photon → Nominatim. Configurable via
  `EMEM_PHOTON_BASE`. `/v1/locate.via` reports the resolved path.
- **Overture release auto-discovery** via S3 ListObjectsV2 + XML
  parse; 24 h cached `ReleaseCache`; `EMEM_OVERTURE_RELEASE`
  override.
- Brand identity refresh — new logo + favicon variants; PNGs
  referenced from `index.html`, `agent.json`, `ai-plugin.json`,
  `gemini-extension.json`.

### Changed
- Tslot anchor: u64 anchored at **Unix epoch** (was emem-2026
  epoch in 0.0.2 — pre-2026 observations collapsed to `Tslot(0)`,
  which broke per-tslot historical backfill).
- `algorithms_for_topic[flood_*]` points at `flood_risk@2`;
  `flood_risk@1` retained so existing receipts still resolve.
- `/v1/recall_polygon.max_cells` cap raised 256 → 1024.

### Removed
- Static topic-routing tables (~639 lines): `TOPIC_BANDS`,
  `TOPIC_ALGORITHMS`, `TOPIC_KEYWORDS` `LazyLock` blocks in
  `emem-api-rest/src/lib.rs`. Same data now in `topics-v0.json`,
  consumed via `TopicRouter`.
- Overpass geocoder fallback. The public Overpass instance returns
  503 under load; Photon serves the same OSM corpus in ~100 ms via
  Elasticsearch.

### Fixed
- `/v1/locate` for rural OSM places (Katihar / Laliyahi) — embedded
  → cache → Photon → Nominatim resolves reliably; Overpass timed
  out.
- `/v1/cells/{cell}/scene.png` no longer black for tiles with
  scattered reflectance (percentile helper now returns
  `Option<f64>` and filters non-finite up front).

### Migration
- No breaking changes. `temporal_composition` and `temporal_recipe`
  are additive sibling fields.
- `flood_risk@1` still in the registry; receipts citing v1
  continue to verify.
- If you hardcoded `via == "overpass"`, change it to
  `via == "photon"`.

### Carryover from post-0.0.2 development
- Native HTTPS via in-process rustls + Let's Encrypt (TLS-ALPN-01).
- Persistent Ed25519 responder identity at
  `<EMEM_DATA>/identity.secret.b32` (mode 0600).
- `/v1/locate` (lat/lng or place name → cell64), `/v1/cells/{cell}/info`,
  `/v1/discover` (one-call agent bootstrap), `/v1/contributors[*]`
  (CoIL leaderboard), `/metrics` (Prometheus).
- Production middleware: 16 MiB body cap, 30 s timeout, per-IP
  token bucket (60/min, 120 burst), HSTS / CSP / X-Content-Type-Options /
  X-Frame-Options / Referrer-Policy / Permissions-Policy, optional
  HTTPS redirect via `EMEM_REDIRECT_HTTPS=1`, graceful shutdown on
  SIGTERM.
- `emem-livedemo` and `emem-realdemo` CLI binaries with full
  request + response + receipt traceability written to
  `var/demos/`.
- Cell64 codec gained `cell_from_latlng` / `latlng_from_cell64`
  pair in `emem-codec::geo` with documented bit layout.

## [0.0.2] — 2026-04-26

Initial open-source release. The protocol surface, primitives, MCP
server, and reference responder are all functional. See
`README.md` for the workspace layout and `docs/operators/operating.md` for
production deployment.

End.
