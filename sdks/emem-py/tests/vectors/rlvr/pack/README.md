# A replay pack vector

A real pack, as `POST /v1/rlvr/packs` wrote it, and the replay reward records
the same node signed for forecasts on its tasks. `tests/test_rlvr_pack.py`
reads it with the standard library, runs every check of `Pack.verify`, and
rebuilds each signed reward from the pack alone.

- Node: a local test node running the labs72 branch, 1 December 2026, with a
  test deck file. Its key signed `index.md` (see `manifest.json`,
  `index.signature`) and the records in `node_rewards.json`.
- Deck `labs72-vector`: the live deck's recipe (`era5.t2m` at 12:00 UTC, 72 h
  lead, quantiles 0.1, 0.5 and 0.9, scale 1.18) at one public place,
  Albufera, Valencia, with a climatology of ten earlier years at the target
  day only (`half_width_days: 0`, ten readings), so the vector stays small.
- Task days 2025-06-10 and 2025-06-11, `context_days` 3.
- The readings are ERA5 reanalysis values read through the Open-Meteo
  archive. Contains modified Copernicus Climate Change Service information.
  Weather data by Open-Meteo.com, CC BY 4.0.
- `node_rewards.json`: two forecasts per task, each answered in its own
  replay episode opened one second before the task's lock, with the signed
  `emem.rlvr.replay_reward.v1` record the node returned at close.

The adapter tests run against stand-ins of each framework's documented
interface, from these pages, read 1 December 2026:

- OpenEnv: `src/openenv/core/env_server/interfaces.py` and `types.py` on
  github.com/meta-pytorch/OpenEnv (openenv-core 0.3.0 on PyPI, 11 May 2026).
- Inspect: `docs/tasks.qmd`, `docs/datasets.qmd`, `docs/custom-scorers.qmd`
  on github.com/UKGovernmentBEIS/inspect_ai (inspect-ai 0.3.293 on PyPI,
  1 December 2026).
- verifiers: `verifiers/__init__.py` and `verifiers/v1/` on
  github.com/PrimeIntellect-ai/verifiers (verifiers 0.4.1 on PyPI,
  3 November 2026).
