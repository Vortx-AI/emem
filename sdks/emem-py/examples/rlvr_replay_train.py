"""Train a two-number forecaster on emem's replay rewards alone, then write
and check the dataset its episodes produced.

The policy reads each task's place through the episode's own tools (the 12:00
UTC values of the last days the bound admits), takes the newest as its
median, and sets the 0.1 and 0.9 quantiles at plus or minus `spread`, moved
by `shift`. A deck that asks for more levels gets them from the normal curve
with the same 0.1 and 0.9 quantiles. A coordinate search keeps the (shift, spread) with the higher
mean reward. No outcome is read: the reward is the only signal.

    EMEM_API_KEY=emk_... python examples/rlvr_replay_train.py --episodes 3

Each episode counts against the account's caps (Personal: 4 open, 20 a
day) and may read the shared ERA5 archive upstream (at most 12 reads an
episode), so keep `--episodes` small and the pace at its default. Replay
rewards are leak-limited, and no board shows them.

The default deck, era5-t2m-72h, shows the mechanics only, and the script
prints a notice that says so. Its reward is clipped, so a forecast that is not
honest can earn more. It is still the default because the temperature deck that
is fit for training, era5-t2m-72h-v2, starts on 28 December 2026 and has no
past days before that. Its first replays open in early January 2027, when the
first outcomes are published:

    python examples/rlvr_replay_train.py --deck era5-t2m-72h-v2 --start 2026-12-28 --episodes 1

Which deck to train on:
https://emem.dev/docs/train-and-evaluate.html#which-task-set-to-train-on
"""

from __future__ import annotations

import argparse
import datetime as dt
import statistics
import sys

from ememdev.rlvr import Http, export
from ememdev.rlvr.env import ReplayEnv, replay_days, run_replays


DEFAULT_DECK = "era5-t2m-72h"
NOT_FOR_TRAINING = {
    "era5-t2m-72h": (
        "notice: era5-t2m-72h clips its reward, so a forecast that is not honest can earn more. "
        "This run shows the mechanics; do not train a model you will use on it. See "
        "https://emem.dev/docs/train-and-evaluate.html#which-task-set-to-train-on"
    ),
}


def quantiles(median: float, spread: float, levels):
    """`median` plus or minus `spread` at 0.1 and 0.9, and the normal curve
    through those at any other level."""
    z = statistics.NormalDist().inv_cdf
    return [median + spread * z(q) / z(0.9) for q in levels]


def make_policy(shift: float, spread: float):
    def policy(obs, env):
        action = {}
        day = dt.date.fromisoformat(obs["as_of"][:10])
        for t in obs["tasks"]:
            got = env.tool(
                "weather_series",
                cell=t["cell"],
                # A node serves era5.t2m_grid only for hours it has kept;
                # era5.t2m, the ERA5 value moved to the height of the place, is
                # close to it and is read when missing.
                band="era5.t2m" if t["band"] == "era5.t2m_grid" else t["band"],
                from_=(day - dt.timedelta(days=10)).isoformat(),
                to=day.isoformat(),
                hour=12,
            )
            points = got.get("points") or []
            if not points:
                action[t["cid"]] = "abstain"
                continue
            m = points[-1]["value"] + shift
            action[t["cid"]] = quantiles(m, spread, t["form"]["quantiles"]["levels"])
        return action

    return policy


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--deck", default=DEFAULT_DECK)
    ap.add_argument("--start", default="2025-03-01", help="the first as_of, YYYY-MM-DD")
    ap.add_argument("--episodes", type=int, default=3, help="episodes per candidate (5 candidates)")
    ap.add_argument("--base-url", help="the server, in place of $EMEM_BASE_URL")
    ap.add_argument("--api-key", help="in place of $EMEM_API_KEY")
    ap.add_argument("--out", default="replay-rows.jsonl")
    args = ap.parse_args()
    if args.deck in NOT_FOR_TRAINING:
        print(NOT_FOR_TRAINING[args.deck], file=sys.stderr)

    kw = {}
    if args.base_url:
        kw["base_url"] = args.base_url
    if args.api_key:
        kw["api_key"] = args.api_key
    http = Http(**kw)
    start = dt.date.fromisoformat(args.start)
    days = replay_days(start, start + dt.timedelta(days=args.episodes - 1))
    open(args.out, "w").close()

    best, best_reward = (0.0, 2.0), None
    for shift, spread in [(0.0, 2.0), (0.0, 1.0), (0.0, 3.0), (0.5, 2.0), (-0.5, 2.0)]:
        run = run_replays(make_policy(shift, spread), days, deck=args.deck, http=http, dataset=args.out)
        mean = run.mean_reward()
        print(f"shift {shift:+.1f} spread {spread:.1f}: mean reward {mean} over {len(run.rows)} rows")
        if run.stopped_by:
            print(f"stopped by the server: {run.stopped_by}")
            break
        if mean is not None and (best_reward is None or mean > best_reward):
            best, best_reward = (shift, spread), mean
    print(f"kept shift {best[0]:+.1f} spread {best[1]:.1f} (mean reward {best_reward})")

    rows = export.read_jsonl(args.out)
    verdicts = export.verify(rows)
    held = sum(1 for v in verdicts if v.ok)
    print(f"{args.out}: {len(rows)} rows, {held} hold every check that ran")
    # A replay row's signature is checked against the key the record names
    # unless you pin one: pass pubkey_b32=<the responder key you trust>.
    return 0 if held == len(rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
