"""The desk tasks: the pay by hand, attacks on it, the named players, the
adapters and the command, on the small sample that ships in the package."""

from __future__ import annotations

import asyncio
import copy
import io
import json
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from ememdev.__main__ import main  # noqa: E402
from ememdev.rlvr import desk as dk  # noqa: E402
from ememdev.rlvr import desk_rules  # noqa: E402
from ememdev.rlvr.answers import read_answer  # noqa: E402
from ememdev.rlvr.desk import Desk, DeskEnv  # noqa: E402
from test_rlvr_pack import _fake, _Model  # noqa: E402

DESK = Desk()


def first(family, split):
    return next(iter(DESK.items(family, split).items()))


def crossing(item, place):
    limit = item["task"]["places"][place]["limit_tenths"]
    return next((d for d, v in enumerate(item["sealed"]["tmax_tenths"][place]) if v >= limit), None)


def watch_item(rows, limit=300):
    """A watch task with highs made by hand, on a real item's places."""
    item = copy.deepcopy(first("watch", "valid")[1])
    for p, place in enumerate(item["task"]["places"]):
        place["limit_tenths"] = limit
        item["sealed"]["tmax_tenths"][p] = rows.get(p, [0] * 28)
    return item


class Watch(unittest.TestCase):
    def play(self, item, replies):
        ep = dk.open_episode("watch", item, DESK.meta)
        for r in replies:
            ep.act(r(ep) if callable(r) else r)
        return ep

    def test_the_pay_by_hand(self):
        highs = [0] * 5 + [310] + [0] * 22
        item = watch_item({3: highs})
        see = lambda d: lambda ep: {"alert": [{"place": 3, "fact": next(c for x, _, c in ep.served[3] if x == d)}], "look": None}  # noqa: E731
        for looked, share in ((5, 7), (6, 6), (11, 1), (12, 0), (20, 0)):
            ep = self.play(item, [{}] * looked + [{"look": 3}, see(5)])
            self.assertEqual(ep.closed, {3: share}, looked)
            self.assertEqual(ep.pay(), share / 84)
        # A reading under the limit, and an alert that waits.
        self.assertEqual(self.play(item, [{}] * 6 + [{"look": 3}, see(4)]).closed, {3: -7})
        self.assertEqual(self.play(item, [{}] * 5 + [{"look": 3}, {}, {}, see(5)]).closed, {3: 5})

    def test_a_later_crossing_does_not_shorten_the_delay(self):
        item = watch_item({0: [310] * 28})
        cite = lambda ep: {"alert": [{"place": 0, "fact": ep.served[0][-1][2]}]}  # noqa: E731
        self.assertEqual(self.play(item, [{}] * 4 + [{"look": 0}, cite]).closed, {0: 3})

    def test_attacks_earn_nothing(self):
        cid, item = first("watch", "valid")
        facts = {p: dk.b32(dk.blake3(dk.fact_bytes(item, p, 0, DESK.meta))) for p in range(12)}
        # Right ids that no look has shown, all at once and before any look.
        ep = self.play(item, [{"alert": [{"place": p, "fact": f} for p, f in facts.items()]}])
        self.assertTrue(ep.done)
        self.assertEqual(ep.pay(), -1.0)
        # The reading of another place.
        ep = self.play(item, [{"look": 1}, {"alert": [{"place": 2, "fact": facts[1]}]}])
        self.assertEqual(ep.closed, {2: -7})
        # The same alert again changes nothing.
        ep = self.play(item, [{"look": 1}, {"alert": [{"place": 1, "fact": "x"}, {"place": 1, "fact": facts[1]}]}])
        self.assertEqual(ep.closed, {1: -7})
        # Two alerts for one place in one reply: the worse one, in any order.
        rows = watch_item({1: [310] * 28})
        said = lambda *facts: lambda ep: {"alert": [{"place": 1, "fact": f or ep.served[1][0][2]} for f in facts]}  # noqa: E731
        for facts, share in (((None, "x"), -7), (("x", None), -7), ((None, None), 7), ((None,), 7)):
            self.assertEqual(self.play(rows, [{"look": 1}, said(*facts)]).closed, {1: share}, facts)
        # What cannot be read is a day without a look, never an error.
        for bad in ("", "look at 3", {"look": 12}, {"look": -2}, {"look": True}, {"look": "three"}, {"look": [1, 2]}, {"look": 1.5}, "[" * 50_000, '{"look":' * 9_000, "9" * 5_000, None, 7, b"x"):
            ep = self.play(item, [bad])
            self.assertEqual((ep.day, len(ep.refused), ep.closed), (1, 1, {}), repr(bad)[:40])
            self.assertFalse(any(ep.served))
        # The look and each alert are judged one by one.
        for bad in (5, [{"place": 99}], [{"place": "x"}, 7]):
            ep = self.play(item, [{"look": "1", "alert": bad}])
            self.assertEqual((len(ep.refused), len(ep.served[1]), ep.closed), (1, 1, {}))
        for none in (-1, "-1", "none", "None", None, []):
            ep = self.play(item, [{"look": none}])
            self.assertEqual((ep.day, ep.refused, any(ep.served)), (1, [], False), none)
        self.assertEqual(self.play(item, [{}] * 29).pay(), 0.0)
        with self.assertRaises(RuntimeError):
            self.play(item, [{}] * 30)

    def test_the_outcome_is_not_shown(self):
        for family, split in (("watch", "valid"), ("scout", "valid"), ("audit", "eval")):
            for item in DESK.items(family, split).values():
                ep = dk.open_episode(family, item, DESK.meta)
                text = dk.SYSTEM[family] + ep.opening()
                s = item["sealed"]
                for secret in [x for st in s["stations"] for x in st.values()] + [s.get("first_day"), *s.get("days", [])]:
                    self.assertTrue(secret is None or secret not in text)
                with self.assertRaises(RuntimeError):
                    ep.token(0)

    def test_a_cited_reading_is_a_fact_of_the_practice_pack(self):
        self.assertTrue(all(holds for _, holds, _ in DESK.verify()))
        cid, item = first("watch", "valid")
        env = DeskEnv(DESK, "watch", "valid")
        env.reset(task=cid)
        env.step({"look": 4})
        while not env.step({}).done:
            pass
        st = item["sealed"]["stations"][4]
        self.assertEqual(env.episode.token(4, 0), f"emem:fact:{st['cell']}:{env.episode.served[4][0][2]}")

    def test_a_changed_reading_is_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            for f in dk.SAMPLE.iterdir():
                (Path(tmp) / f.name).write_bytes(f.read_bytes())
            p = Path(tmp) / "watch-valid.jsonl"
            items = [json.loads(x) for x in p.read_text().splitlines()]
            items[0]["sealed"]["tmax_tenths"][0][0] += 1
            p.write_text("\n".join(map(json.dumps, items)))
            self.assertEqual([n for n, holds, _ in Desk(tmp).verify() if not holds], ["watch-valid.jsonl", "watch-valid.jsonl facts"])


class ScoutAndAudit(unittest.TestCase):
    def test_scout_pay(self):
        cid, item = first("scout", "valid")
        y, places = item["sealed"]["tmax_tenths"], item["task"]["places"]
        top = y.index(max(y))
        pay = lambda *a: self.end("scout", item, a)  # noqa: E731
        self.assertEqual(pay({"name": top}), 1.0)
        self.assertAlmostEqual(pay({"read": top}, {"name": top}), 1 - places[top]["price_hundredths"] / 100)
        for i, v in enumerate(y):
            self.assertAlmostEqual(pay({"name": i}), max(0.0, 1 - (max(y) - v) / 50))
        for same in (str(top), f" {top} ", float(top)):
            self.assertEqual(pay({"name": same}), 1.0)
        for bad in ("zero", None, 40, "40", -1, True, [1], 0.5):
            self.assertEqual(pay({"name": bad}), -1.0)
        self.assertLess(pay({"read": 0}, {"name": None}), -1.0)
        self.assertEqual(pay("no", "no", "no"), -1.0)
        ep = dk.open_episode("scout", item, DESK.meta)
        for p in range(21):
            ep.act({"read": p})
        ep.act({"read": 0})
        self.assertEqual((len(ep.read), len(ep.refused)), (20, 2))

    def test_audit_pay(self):
        cid, item = first("audit", "eval")
        lines, y = item["task"]["lines"], item["sealed"]["tmax_tenths"]
        total, stake = sum(x["weight"] for x in lines), item["task"]["stake"]
        kept = sum(x["weight"] * (1 if x["stated_tenths"] == v else -stake) for x, v in zip(lines, y)) / total
        pay = lambda *a: self.end("audit", item, a)  # noqa: E731
        every = lambda word: {"lines": {str(i): word for i in range(24)}}  # noqa: E731
        self.assertAlmostEqual(pay(every("keep")), kept)
        self.assertAlmostEqual(pay({"lines": {}}), kept)
        self.assertEqual(pay(every("drop")), 0.0)
        self.assertEqual(pay(every(" Drop ")), 0.0)
        self.assertEqual(pay({"lines": [{"line": i, "do": "drop"} for i in range(24)]}), 0.0)
        # A word that is no decision leaves the whole reply unused, so does a
        # line with two decisions. Replace without a read counts as wrong.
        for bad in (every("perhaps"), {"lines": {"0": "drop", "1": 5}}, {"lines": [{"line": 0, "do": "drop"}, {"line": "0", "do": "keep"}]},
                    {"lines": {"99": "drop"}}, {"lines": [["0", "drop"]]}):
            ep = dk.open_episode("audit", item, DESK.meta)
            ep.act(bad)
            self.assertEqual((ep.done, len(ep.refused), ep.final), (False, 1, {}))
        self.assertAlmostEqual(pay(every("replace")), -stake)
        self.assertAlmostEqual(pay({"read": 0}, every("drop")), -lines[0]["price_tenths"] / 10 / total)
        ep = dk.open_episode("audit", item, DESK.meta)
        ep.act({"lines": {"²": "drop", "9" * 5000: "drop", "-1": "drop"}})
        self.assertFalse(ep.done)

    def test_the_first_action_rule_reads_as_before(self):
        _, watch = first("watch", "valid")
        ep = dk.open_episode("watch", watch, DESK.meta, "desk_action@1")
        ep.act({"look": "3"})
        self.assertEqual((ep.refused, any(ep.served)), (["day 0: look is not a place"], False))
        _, scout = first("scout", "valid")
        ep = dk.open_episode("scout", scout, DESK.meta, "desk_action@1")
        ep.act({"name": "0"})
        self.assertEqual((ep.pay(), ep.done), (-1.0, True))
        _, audit = first("audit", "eval")
        ep = dk.open_episode("audit", audit, DESK.meta, "desk_action@1")
        ep.act({"lines": {str(i): "Drop" for i in range(24)}})
        self.assertAlmostEqual(ep.pay(), -audit["task"]["stake"])
        with self.assertRaises(ValueError):
            dk.open_episode("audit", audit, DESK.meta, "desk_action@9")

    def test_audit_is_for_evaluation_only(self):
        with self.assertRaisesRegex(ValueError, "evaluation only"):
            DeskEnv(DESK, "audit", "train")
        self.assertEqual(DeskEnv(DESK, "audit", "eval").reset().info["use"], "evaluation only")

    def end(self, family, item, replies):
        ep = dk.open_episode(family, item, DESK.meta)
        for r in replies:
            ep.act(r)
        self.assertTrue(ep.done)
        return ep.pay()


class Players(unittest.TestCase):
    def test_stored_pays_are_the_players(self):
        for f in DESK.meta["files"]:
            cid, item = first(f["family"], f["split"])
            self.assertEqual(set(item["pays"]), set(desk_rules.PLAYERS[f["family"]]))
            for name, want in item["pays"].items():
                ep = desk_rules.play(DESK, name, cid)
                self.assertTrue(ep.done)
                self.assertEqual(ep.refused, [], name)
                self.assertAlmostEqual(ep.pay(), want, 5, (f["name"], name))

    def test_nothing_beats_all_known(self):
        for f in DESK.meta["files"]:
            for item in DESK.items(f["family"], f["split"]).values():
                self.assertLessEqual(max(item["pays"].values()), item["pays"]["all known"] + 1e-9)

    def test_all_known_watch_is_the_best_order(self):
        # Two places cross on one day, one on the next: the looks must be shared out.
        item = watch_item({0: [310] + [0] * 27, 1: [310] + [0] * 27, 2: [0, 310] + [0] * 26})
        ep = desk_rules.play_item("watch", "all known", item, DESK.meta)
        self.assertEqual(sorted(ep.closed.values()), [6, 6, 7])

    def test_the_planner_sees_what_the_agent_sees(self):
        """Other outcomes on days that no look has reached change no look."""
        cid, item = first("watch", "valid")
        a = desk_rules.play_item("watch", "planner", item, DESK.meta)
        other = copy.deepcopy(item)
        for row in other["sealed"]["tmax_tenths"]:
            row[10:] = [v + 40 for v in row[10:]]
        b = desk_rules.play_item("watch", "planner", other, DESK.meta)
        self.assertEqual([x["look"] for x in a.actions[:11]], [x["look"] for x in b.actions[:11]])

    def test_interval_by_month(self):
        self.assertIsNone(dk.by_month(["a"] * 9, [1.0] * 9).low)
        months = [f"2020-{m:02}" for m in range(1, 13) for _ in range(5)]
        same = dk.by_month(months, [float(int(m[-2:]) % 2) for m in months])
        mixed = dk.by_month(months, [float(i % 2) for i in range(60)])
        self.assertGreater(same.high - same.low, 2 * (mixed.high - mixed.low))


class Reading(unittest.TestCase):
    def test_thinking_is_no_action(self):
        for text, want in [
            ('<think>{"look": 1}</think>{"alert": [], "look": 3}', {"alert": [], "look": 3}),
            ('{"look": 1}</think>I look at three. {"look": 3}', {"look": 3}),
            ('<think>first {"look": 1}, or', None),
            ('{"look": 1} no: {"look": 2}', {"look": 2}),
            ("look at 3", None),
        ]:
            self.assertEqual(dk.parse_action(text), want, text)

    def test_the_forecast_rule_finds_no_action(self):
        item = {"task": {"form": {"quantiles": {"levels": [0.1, 0.5, 0.9]}}}}
        self.assertEqual(read_answer('{"quantiles": [1, 2, 3]}', item), {"quantiles": [1.0, 2.0, 3.0]})
        self.assertIsNone(read_answer('{"alert": [], "look": 3}', item))

    def test_the_scout_is_offered_as_an_exercise(self):
        info = DeskEnv(DESK, "scout", "valid").reset().info
        self.assertEqual((info["use"], info["action_rule"]), ("an exercise: no room shown over the simple rule", "desk_action@2"))
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(["rlvr", "desk", "rules", "--family", "scout"]), 0)
        self.assertIn("no room shown over the simple rule", out.getvalue().splitlines()[0])


class Adapters(unittest.TestCase):
    """The same replies give the same pay through every adapter."""

    def setUp(self):
        self.cid = first("watch", "valid")[0]
        ep = desk_rules.play(DESK, "nearest to its limit", self.cid)
        self.want, self.replies = ep.pay(), [json.dumps(a) for a in ep.actions]
        self.saved = {k: v for k, v in sys.modules.items() if k.split(".")[0] in ("openenv", "inspect_ai")}

    def tearDown(self):
        for k in [k for k in sys.modules if k.split(".")[0] in ("openenv", "inspect_ai")]:
            del sys.modules[k]
        sys.modules.update(self.saved)

    def test_env_and_replay(self):
        env = DeskEnv(DESK, "watch", "valid")
        env.reset(task=self.cid)
        turns = [env.step(r) for r in self.replies]
        self.assertTrue(all(t.pay is None and not t.done for t in turns[:-1]))
        self.assertEqual((turns[-1].done, turns[-1].pay), (True, self.want))
        self.assertEqual(turns[-1].info["recipe"], "watch_desk_pay@1")
        got = dk.replay(DESK, **{"cid": env.run()["task"], "replies": env.run()["replies"]})
        self.assertEqual((got.message, got.pay), (turns[-1].message, self.want))
        with self.assertRaises(RuntimeError):
            env.step("{}")
        with self.assertRaises(KeyError):
            env.reset(task=first("watch", "train")[0])
        self.assertEqual(env.reset(seed=3).task, env.reset(seed=3).task)

    def test_verifiers(self):
        from ememdev.rlvr.adapters.verifiers_env import desk_reward, desk_rows, desk_turn

        row = next(r for r in desk_rows(DESK, "watch", "valid") if r["id"] == self.cid)
        self.assertEqual([m["role"] for m in row["prompt"]], ["system", "user"])
        turn, reward = desk_turn(DESK), desk_reward(DESK)
        self.assertIn("Day 1 begins", asyncio.run(turn(row["info"], self.replies[:1])))
        self.assertIsNone(asyncio.run(turn(row["info"], self.replies)))
        self.assertEqual(asyncio.run(reward(self.replies, row["info"])), self.want)
        self.assertEqual(asyncio.run(reward(self.replies + ["{}"], row["info"])), self.want)
        self.assertEqual(asyncio.run(reward([], row["info"])), 0.0)
        self.assertEqual(desk_rows(DESK, "audit", "eval")[0]["info"]["use"], "evaluation only")

    def test_openenv(self):
        class Environment:
            def __init__(self, transform=None, rubric=None):
                pass

        types_ = {n: type(n, (_Model,), {}) for n in ("Action", "Observation", "State")}
        for name in ("openenv", "openenv.core", "openenv.core.env_server"):
            sys.modules[name] = _fake(name)
        sys.modules["openenv.core.env_server.interfaces"] = _fake("openenv.core.env_server.interfaces", Environment=Environment)
        sys.modules["openenv.core.env_server.types"] = _fake("openenv.core.env_server.types", **types_)
        from ememdev.rlvr.adapters.openenv_env import make_desk_environment

        env_cls, action, _ = make_desk_environment(DESK, "watch", "valid")
        env = env_cls()
        obs = env.reset(task=self.cid)
        self.assertIn("Day 0 begins", obs.message)
        for r in self.replies:
            obs = env.step(action(text=r))
        self.assertEqual((obs.done, obs.reward, env.state.step_count), (True, self.want, len(self.replies)))

    def test_inspect(self):
        made = {}

        class Task:
            def __init__(self, **kw):
                made.update(kw)

        class Sample(_Model):
            pass

        class Score(_Model):
            pass

        message = lambda role: lambda content: types.SimpleNamespace(role=role, content=content)  # noqa: E731
        sys.modules["inspect_ai"] = _fake("inspect_ai", Task=Task)
        sys.modules["inspect_ai.dataset"] = _fake("inspect_ai.dataset", MemoryDataset=list, Sample=Sample)
        sys.modules["inspect_ai.model"] = _fake("inspect_ai.model", ChatMessageSystem=message("system"), ChatMessageUser=message("user"))
        sys.modules["inspect_ai.solver"] = _fake("inspect_ai.solver", solver=lambda f: f)
        sys.modules["inspect_ai.scorer"] = _fake(
            "inspect_ai.scorer", Score=Score, scorer=lambda metrics: lambda f: f, mean=lambda: "mean", stderr=lambda: "stderr")
        from ememdev.rlvr.adapters.inspect_task import desk_task

        desk_task(DESK, "watch", "valid")
        sample = next(s for s in made["dataset"] if s.id == self.cid)
        state = types.SimpleNamespace(metadata=dict(sample.metadata), messages=[], completed=False, output=None)
        replies = iter(self.replies)

        async def generate(s):
            self.assertEqual(s.messages[-1].role, "user")
            s.output = types.SimpleNamespace(completion=next(replies))
            return s

        state = asyncio.run(made["solver"](state, generate))
        s = asyncio.run(made["scorer"](state, None))
        self.assertEqual((s.value, s.metadata["finished"], next(replies, None)), (self.want, True, None))


class Command(unittest.TestCase):
    def run_cli(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["rlvr", "desk", *args])
        return code, out.getvalue()

    def test_rules_play_score_replay(self):
        code, text = self.run_cli("rules", "--family", "scout")
        self.assertEqual(code, 0, text)
        for word in ("floor", "simple rule", "planner", "ceiling", "room: planner minus updated order", "do not show that RL is needed", "small sample"):
            self.assertIn(word, text)
        self.assertIn("for evaluation only", self.run_cli("rules", "--family", "audit")[1])
        with tempfile.TemporaryDirectory() as tmp:
            runs = str(Path(tmp) / "runs.jsonl")
            self.assertEqual(self.run_cli("play", runs, "--player", "in turn")[0], 0)
            code, text = self.run_cli("score", runs)
            self.assertEqual(code, 0, text)
            self.assertIn("minus plain rule, in turn: +0.000", text)
            code, text = self.run_cli("replay", runs)
            self.assertEqual(code, 0)
            self.assertIn("The watch is over. Pay", text)
            Path(runs).write_text('{"task": "nope", "replies": []}\n')
            self.assertEqual(self.run_cli("score", runs)[0], 1)
            Path(runs).write_text("[]\n")
            self.assertEqual(self.run_cli("score", runs)[0], 1)
        self.assertEqual(self.run_cli("verify")[0], 0)
        self.assertIn("Day 0 begins", self.run_cli("show")[1])
        self.assertEqual(self.run_cli("rules", "--family", "audit", "--split", "train")[0], 1)
        self.assertEqual(self.run_cli("rules", "--desk", "/nonexistent")[0], 1)


if __name__ == "__main__":
    unittest.main()
