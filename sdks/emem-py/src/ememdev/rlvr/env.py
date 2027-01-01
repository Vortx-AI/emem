"""A Gymnasium-style environment over emem's replay episodes.

An episode (protocol 9.6.7) is a frozen world: the server opens it at a
past instant `as_of`, assigns the deck's tasks of the first day still open
at that instant, and serves readings only up to that bound through the
episode's own MCP address. `answer` scores a forecast at once against the
outcome, which already exists; the reward is shown when the episode closes,
and the server signs the list of what it served.

    from ememdev.rlvr.env import ReplayEnv

    env = ReplayEnv("era5-t2m-72h")                  # key from $EMEM_API_KEY
    obs, info = env.reset(as_of="2025-06-01")
    series = env.tool("weather_series", cell=obs["tasks"][0]["cell"],
                      band="era5.t2m", from_="2025-05-01", to="2025-05-29", hour=12)
    action = {t["cid"]: [20.0, 22.0, 24.0] for t in obs["tasks"]}
    obs, reward, terminated, truncated, info = env.step(action)
    info["rewards"], info["transcript"]["token"]

One episode is one step: `step` answers every task of the episode, one that
the action does not name with "abstain", closes the episode and returns the
mean reward over the tasks with an outcome (`rlvr_mean@2`), with each task's
reward, status and signed record in `info`. Gymnasium is not needed;
`ReplayEnv.gymnasium()` wraps the environment in a `gymnasium.Env` when it
is installed.

What a replay does not prove: the outcome existed before the answer, so a
model whose training data reaches past `as_of` may hold it. Replay is
leak-limited, a live task is contamination-resistant, and replay rewards can
be probed across episodes, so no board shows them. They are for training.
"""

from __future__ import annotations

import datetime as _dt
import json
import random
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from ._common import FIRST_MEAN_RULE, MEAN_RULE
from ._http import Http, McpToolError, RlvrHTTPError
from .notice import say_notice
from .score import Forecast

__all__ = [
    "ReplayEnv",
    "EpisodeResult",
    "RunSummary",
    "run_replays",
    "replay_days",
    "forecast_value",
    "STOP_CODES",
]

# The deck a replay opens when none is named: the one with years of past days.
# Its reward is clipped, so a forecast that is not honest can earn more: use it
# to learn the calls and to evaluate, not to train a model you will use. It
# issues no new live task after 27 December 2026. Its successor
# `era5-t2m-72h-v2` has replays from its first day, 28 December 2026, once a
# day's outcome is published, about 6 days after it. For live tasks,
# `evals.live_deck` names the deck that issues them.
DEFAULT_DECK = "era5-t2m-72h"

# A refusal with one of these codes ends a batch run: no later episode in the
# same run can pass it (the account's plan or its daily cap, a missing key).
STOP_CODES = frozenset(
    {
        "episode_cap_day",
        "episode_over_plan",
        "sign_in_required",
        "unauthorized",
        "insufficient_scope",
        "rlvr_unknown_deck",
    }
)


def _iso_day(v: Any) -> str:
    if isinstance(v, _dt.datetime):
        if v.tzinfo is not None:
            v = v.astimezone(_dt.timezone.utc).replace(tzinfo=None)
        return v.strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(v, _dt.date):
        return v.isoformat()
    return str(v)


def replay_days(start: Any, end: Any, step_days: int = 1) -> List[str]:
    """`as_of` values from `start` to `end` inclusive, one every `step_days`
    days, as YYYY-MM-DD (each opens the tasks of the first day still open at
    00:00 UTC that day)."""
    a = _dt.date.fromisoformat(_iso_day(start)[:10])
    b = _dt.date.fromisoformat(_iso_day(end)[:10])
    out = []
    while a <= b:
        out.append(a.isoformat())
        a += _dt.timedelta(days=step_days)
    return out


def forecast_value(f: Any, form: Optional[Mapping[str, Any]] = None) -> Any:
    """A forecast as the wire takes it: `{"quantiles": [...]}`,
    `{"probability": p}` or `"abstain"`. Takes a Forecast, that JSON, a list
    of quantiles, a number (a probability, for a probability task) or None
    (abstain). Nothing is sorted or clipped: a forecast that does not fit the
    task is sent as it is and scores -1."""
    if f is None or f == "abstain":
        return "abstain"
    if isinstance(f, Forecast):
        return f.to_value()
    if isinstance(f, Mapping):
        if set(f) == {"quantiles"}:
            return {"quantiles": [float(x) for x in f["quantiles"]]}
        if set(f) == {"probability"}:
            return {"probability": float(f["probability"])}
        raise ValueError(f"a forecast object has one key, quantiles or probability: {dict(f)!r}")
    if isinstance(f, bool):
        raise TypeError("a forecast is not a bool")
    if isinstance(f, (int, float)):
        if form is not None and "quantiles" in form:
            raise ValueError("the task asks for quantiles, one value per level; a single number was given")
        return {"probability": float(f)}
    if isinstance(f, (list, tuple)):
        return {"quantiles": [float(x) for x in f]}
    raise TypeError(f"no forecast in a {type(f).__name__}")


def _task_view(t: Mapping[str, Any]) -> Dict[str, Any]:
    task = t.get("task") or {}
    return {
        "cid": t.get("cid"),
        "cell": t.get("cell"),
        "place": t.get("place"),
        "band": t.get("band"),
        "reader": t.get("reader"),
        "target": t.get("target"),
        "window": t.get("window"),
        "lock": t.get("lock"),
        "form": task.get("form"),
        "reference": task.get("reference"),
        "scale": task.get("scale"),
        "task": task,
    }


NOT_THE_FORECAST = frozenset({"episode_upstream_spent", "episode_over_plan", "internal"})
"""Refusals of an answer that say nothing about the forecast: this episode's
upstream reads are spent, the account's plan is, or the server failed. Such a
task counts 0. It gains a policy nothing to cause one: an abstention counts 0
too."""


def _mean(xs: Iterable[float]) -> Optional[float]:
    xs = list(xs)
    return sum(xs) / len(xs) if xs else None


class ReplayEnv:
    """Replay episodes on one deck, with the Gymnasium `reset` / `step` /
    `close` calls.

    `as_of_range` (two dates) lets `reset(seed=n)` pick `as_of` by a seeded
    draw, so a training loop names episodes by seed. An explicit `as_of`
    wins. Opening and closing an episode need an account key with the
    publish scope (`api_key` or `$EMEM_API_KEY`); the episode's tools and
    the transcript need none."""

    metadata: Dict[str, Any] = {"render_modes": []}
    render_mode = None
    observation_space = None
    action_space = None

    def __init__(
        self,
        deck: str = DEFAULT_DECK,
        *,
        http: Optional[Http] = None,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        track: str = "closed_book",
        as_of_range: Optional[Tuple[Any, Any]] = None,
    ) -> None:
        if http is None:
            kw: Dict[str, Any] = {}
            if base_url is not None:
                kw["base_url"] = base_url
            if api_key is not None:
                kw["api_key"] = api_key
            http = Http(**kw)
        self.http = http
        self.deck = deck
        self.track = track
        self.as_of_range = as_of_range
        self.opened: Optional[Dict[str, Any]] = None
        self.episode: Optional[str] = None

    # -- Gymnasium API -------------------------------------------------------

    def reset(
        self,
        *,
        seed: Optional[int] = None,
        options: Optional[Mapping[str, Any]] = None,
        as_of: Any = None,
        deck: Optional[str] = None,
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """Open a replay episode; the observation and `info`.

        The observation holds the episode's tasks (cid, cell, place, band,
        target, window, lock, form, reference, scale), its bound, the stated
        latencies and its tool address (`tools.mcp`), which opens this
        episode's read tools and nothing else. `info` holds the episode id
        (needed to close it), its public handle and the server's answer."""
        self.close()
        options = dict(options or {})
        as_of = as_of if as_of is not None else options.get("as_of")
        deck = deck or options.get("deck") or self.deck
        if as_of is None:
            if self.as_of_range is None:
                raise ValueError("reset needs as_of, or an as_of_range for a seeded draw")
            days = replay_days(*self.as_of_range)
            as_of = random.Random(seed).choice(days)
        body = {"deck": deck, "mode": "replay", "as_of": _iso_day(as_of), "track": self.track}
        # A repeat after a lost answer could open a second episode, which
        # counts against the account's caps: a POST is not retried on a
        # network error.
        opened = self.http.post_json("/v1/rlvr/episodes", body, auth=True)
        self.opened = opened
        self.episode = opened.get("episode")
        say_notice(opened.get("deck") or deck, self.http)
        return self._observation(opened), {
            "episode": self.episode,
            "handle": opened.get("handle"),
            "as_of": body["as_of"],
            "opened": opened,
        }

    def step(self, action: Mapping[str, Any]) -> Tuple[Dict[str, Any], float, bool, bool, Dict[str, Any]]:
        """Answer each task of the episode by `action` (task cid ->
        forecast), close the episode, and return `(observation, reward,
        terminated, truncated, info)`.

        `reward` is `rlvr_mean@2`: the mean over the tasks with an outcome.
        A task that `action` does not name is sent as "abstain"
        (`info["unanswered"]` lists it), and an answer the server refused
        counts the task's floor. It counts 0, as an abstention does, when the
        reason was not the forecast: the network or a busy server lost it, or
        the episode's upstream reads or the plan's readings were spent
        (`NOT_THE_FORECAST`). So the tasks in the mean never depend on the
        action. `info["counted"]` gives what each task counts and
        `info["scored"]` how many there are; with none, the reward is 0.0.
        `info["mean_of_answered"]` is the mean before `ememdev` 2.5.3
        (`rlvr_mean@1`), over the answered tasks alone, to read old runs by.

        An answer the server could not score yet (`episode_not_scored`) is
        sent again with backoff; if it still cannot, the task has no outcome
        here and does not count. `info["rewards"]` and `info["status"]` give
        each task's reward and status: scored, abstained, malformed, void (no
        outcome, no record), or refused:<code> (the server did not take the
        answer).
        `info["records"]` holds the signed replay reward records,
        `info["transcript"]` the signed transcript's token, cid and
        signature, `info["proof"]` both with the log note and its inclusion
        proof, and `info["handle"]` the name every record uses."""
        if self.opened is None or self.episode is None:
            raise RuntimeError("step before reset: no episode is open")
        tasks = [t["cid"] for t in self.opened.get("tasks", [])]
        forms = {t["cid"]: (t.get("task") or {}).get("form") for t in self.opened.get("tasks", [])}
        unknown = [k for k in action if k not in forms]
        if unknown:
            raise KeyError(f"not tasks of this episode: {unknown}")
        status: Dict[str, str] = {}
        answered: Dict[str, Any] = {}
        outage: Set[str] = set()
        for cid in tasks:
            fv = forecast_value(action.get(cid, "abstain"), forms[cid])
            for attempt in range(self.http.retries + 1):
                try:
                    got = self.tool("answer", task=cid, forecast=fv)
                    answered[cid] = got
                    status[cid] = "void" if got.get("status") == "void" else "answered"
                except McpToolError as e:
                    # The server takes an answer it could not score yet again.
                    if e.code == "episode_not_scored" and attempt < self.http.retries:
                        self.http.sleep(self.http.backoff(attempt, None))
                        continue
                    status[cid] = "answered" if e.code == "episode_already_answered" else f"refused:{e.code}"
                    if e.code in NOT_THE_FORECAST:
                        outage.add(cid)
                except RlvrHTTPError as e:
                    # Whether it was taken shows in the records at close.
                    status[cid] = f"refused:{e.code}"
                    if e.status in (0, 429) or e.status >= 500:
                        outage.add(cid)
                break
        view = self.http.post_json("/v1/rlvr/episodes/close", {"episode": self.episode}, auth=True)
        records = list(view.get("answers") or [])
        rewards: Dict[str, Optional[float]] = {cid: None for cid in tasks}
        bodies: Dict[str, Dict[str, Any]] = {}
        for rec in records:
            try:
                b = json.loads(rec.get("body") or "{}")
            except ValueError:
                continue
            cid = b.get("task")
            if cid in rewards:
                bodies[cid] = b
                rewards[cid] = b.get("reward")
                status[cid] = (b.get("scored") or {}).get("status", status.get(cid, "answered"))
        counted = _counted(self.opened.get("tasks", []), rewards, status, outage)
        unanswered = [c for c in tasks if c not in action]
        env = view.get("transcript") or {}
        transcript = {k: env.get(k) for k in ("token", "cid", "pubkey_b32", "sig_b32", "digest_hex", "body")}
        info = {
            "episode": self.episode,
            "handle": view.get("handle"),
            "as_of": (self.opened.get("bound") or {}).get("as_of"),
            "rewards": rewards,
            "status": status,
            "counted": counted,
            "scored": len(counted),
            "unanswered": unanswered,
            "mean_rule": MEAN_RULE,
            "mean_of_answered": _mean(r for c, r in rewards.items() if isinstance(r, (int, float)) and c in action and status.get(c) != "void"),
            "mean_of_answered_rule": FIRST_MEAN_RULE,
            "records": records,
            "bodies": bodies,
            "transcript": transcript,
            "log": view.get("log"),
            "checked_here": view.get("checked_here"),
            # Everything a third party needs to re-check the step offline: the
            # signed records, the signed transcript that lists them, the log
            # note with its inclusion proof, and the node's own re-check.
            "proof": {
                "records": records,
                "transcript": transcript,
                "log": view.get("log"),
                "checked_here": view.get("checked_here"),
            },
            "answered": answered,
            "view": view,
        }
        obs = self._observation(self.opened)
        obs["status"] = "closed"
        self.opened, self.episode = None, None
        return obs, float(_mean(counted.values()) or 0.0), True, False, info

    def close(self) -> None:
        """Close the open episode, if any, so it stops counting against the
        account's open cap. Its transcript is signed and logged."""
        if self.episode is not None:
            try:
                self.http.post_json("/v1/rlvr/episodes/close", {"episode": self.episode}, auth=True)
            finally:
                self.opened, self.episode = None, None

    def render(self) -> None:
        return None

    # -- the episode's bounded tools -----------------------------------------

    @property
    def mcp_path(self) -> str:
        if self.opened is None:
            raise RuntimeError("no episode is open")
        return self.opened.get("mcp_url") or self.opened["mcp"]

    def tool(self, name: str, **arguments: Any) -> Dict[str, Any]:
        """Call one of the episode's tools (episode, locate, recall,
        recall_polygon, weather_series, answer); its structured answer.
        `from_` is sent as `from`. Raises McpToolError on a refusal."""
        if "from_" in arguments:
            arguments["from"] = arguments.pop("from_")
        # `answer` keeps only the first answer per task, so a repeat after a
        # lost reply is harmless; the read tools are idempotent.
        return self.http.call_tool(self.mcp_path, name, arguments, retry_network=True)

    def tools(self) -> List[Dict[str, Any]]:
        """The tools this episode lists."""
        return list((self.http.mcp(self.mcp_path, "tools/list", {}) or {}).get("tools", []))

    def gymnasium(self) -> Any:
        """This environment as a `gymnasium.Env` (needs gymnasium). The
        observation and action are dicts whose tasks vary by episode, so the
        spaces are left unset, as Gymnasium allows for such environments."""
        import gymnasium

        inner = self

        class _Env(gymnasium.Env):  # type: ignore[misc]
            metadata = inner.metadata

            def reset(self, *, seed=None, options=None):  # type: ignore[override]
                super().reset(seed=seed)
                return inner.reset(seed=seed, options=options)

            def step(self, action):  # type: ignore[override]
                return inner.step(action)

            def close(self):  # type: ignore[override]
                inner.close()

        return _Env()

    # ------------------------------------------------------------------------

    def _observation(self, opened: Mapping[str, Any]) -> Dict[str, Any]:
        bound = opened.get("bound") or {}
        mcp = opened.get("mcp_url") or (self.http.base_url + str(opened.get("mcp", "")))
        return {
            "deck": opened.get("deck"),
            "deck_cid": opened.get("deck_cid"),
            "day": opened.get("day"),
            "mode": opened.get("mode"),
            "as_of": bound.get("as_of"),
            "tasks": [_task_view(t) for t in opened.get("tasks", [])],
            "bound": bound,
            "latencies": opened.get("latencies"),
            "tools": {"mcp": mcp, "names": list(opened.get("tools") or [])},
            "upstream_reads": opened.get("upstream_reads"),
            "status": opened.get("status"),
        }


@dataclass
class EpisodeResult:
    """One replay episode of a batch run."""

    as_of: str
    handle: Optional[str] = None
    mean_reward: Optional[float] = None
    """`rlvr_mean@2`, or None when no task had an outcome."""
    rewards: Dict[str, Optional[float]] = field(default_factory=dict)
    counted: Dict[str, float] = field(default_factory=dict)
    """What each task with an outcome counts in a mean."""
    status: Dict[str, str] = field(default_factory=dict)
    transcript_token: Optional[str] = None
    rows: List[Dict[str, Any]] = field(default_factory=list)
    error: Optional[str] = None
    """The server's code when the episode did not run (`episode_cap_day`)."""


@dataclass
class RunSummary:
    results: List[EpisodeResult] = field(default_factory=list)
    stopped_by: Optional[str] = None
    """The code that ended the run early, or None when every as_of ran."""
    waited_s: float = 0.0

    @property
    def rows(self) -> List[Dict[str, Any]]:
        return [r for e in self.results for r in e.rows]

    def mean_reward(self) -> Optional[float]:
        """`rlvr_mean@2` over every task of the episodes that ran."""
        return _mean(x for e in self.results for x in e.counted.values())


def _counted(tasks: Iterable[Mapping[str, Any]], rewards: Mapping[str, Optional[float]], status: Mapping[str, str], outage: Set[str]) -> Dict[str, float]:
    """What each task with an outcome counts in `rlvr_mean@2`. An answer lost
    to the network, to a busy server or to spent reads counts as an
    abstention, not the floor."""
    out: Dict[str, float] = {}
    for t in tasks:
        cid, r, said = t["cid"], rewards.get(t["cid"]), status.get(t["cid"], "")
        if said == "void" or said == "refused:episode_not_scored":
            continue
        if isinstance(r, (int, float)):
            out[cid] = float(r)
        elif said.startswith("refused:"):
            out[cid] = 0.0 if cid in outage else float(((t.get("task") or {}).get("reward") or {}).get("floor", -1.0))
    return out


Policy = Callable[[Dict[str, Any], ReplayEnv], Mapping[str, Any]]


def _close_quietly(env: ReplayEnv) -> None:
    try:
        env.close()
    except RlvrHTTPError:
        pass


def run_replays(
    policy: Policy,
    as_ofs: Sequence[Any],
    *,
    deck: str = DEFAULT_DECK,
    env: Optional[ReplayEnv] = None,
    http: Optional[Http] = None,
    max_episodes: Optional[int] = None,
    pace_s: float = 1.0,
    dataset: Optional[str] = None,
    on_result: Optional[Callable[[EpisodeResult], None]] = None,
) -> RunSummary:
    """Run one replay episode per `as_of`, one at a time, and keep each
    episode's rows.

    `policy(obs, env)` returns the action (task cid -> forecast); it may call
    `env.tool(...)` for readings inside the bound first. One episode is open
    at a time, below every plan's open cap (4 on Personal). The server's day
    cap (20 on Personal, 500 on Pro) ends the run with `stopped_by` set, as
    does a missing key; 429 for the open cap and 503 are retried with
    backoff by the transport. `pace_s` spaces the episodes, since each may
    read the shared upstream archive (at most 12 reads an episode).
    `dataset`, a path, gets each episode's rows appended as JSON lines as
    soon as it closes, so a stop loses nothing."""
    from . import export

    env = env or ReplayEnv(deck, http=http)
    summary = RunSummary()
    for i, as_of in enumerate(as_ofs):
        if max_episodes is not None and i >= max_episodes:
            break
        if i and pace_s > 0:
            env.http.sleep(pace_s)
        res = EpisodeResult(as_of=_iso_day(as_of))
        try:
            obs, info = env.reset(as_of=as_of, deck=deck)
            res.handle = info.get("handle")
            try:
                action = policy(obs, env)
            except McpToolError as e:
                # A tool the policy called refused (bad arguments, say). Its
                # tasks stay in the mean, as abstentions, and the run goes on.
                res.error, action = e.code, {}
            _, reward, _, _, step_info = env.step(action)
            res.mean_reward = reward if step_info["scored"] else None
            res.rewards, res.status, res.counted = step_info["rewards"], step_info["status"], step_info["counted"]
            res.transcript_token = step_info["transcript"].get("token")
            res.rows = export.rows_from_episode(step_info["view"], info["opened"])
        except RlvrHTTPError as e:
            res.error = e.code
            _close_quietly(env)
            if e.code in STOP_CODES or e.status in (401, 403):
                summary.results.append(res)
                summary.stopped_by = e.code
                break
        except BaseException:
            # The policy's own error: close the episode so it does not hold
            # one of the account's open slots, then let the error out.
            _close_quietly(env)
            raise
        summary.results.append(res)
        if dataset and res.rows:
            export.write_jsonl(res.rows, dataset, append=True)
        if on_result is not None:
            on_result(res)
    summary.waited_s = env.http.waited_s
    return summary
