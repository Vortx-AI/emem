"""The replay training example: its policy fits decks of any level count, and
it says when the deck it runs on is not one to train on."""

import contextlib
import importlib.util
import io
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "..", "examples", "rlvr_replay_train.py")


def load():
    spec = importlib.util.spec_from_file_location("rlvr_replay_train", PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def answer(mod, band, levels):
    asked = []
    env = SimpleNamespace(tool=lambda name, **kw: asked.append(kw) or {"points": [{"value": 10.0}]})
    task = {"cid": "c", "cell": "x", "band": band, "form": {"quantiles": {"levels": levels}}}
    action = mod.make_policy(0.5, 2.0)({"as_of": "2026-12-28", "tasks": [task]}, env)
    return action["c"], asked[0]["band"]


class ReplayTrainExample(unittest.TestCase):
    def test_three_levels_are_median_and_spread(self):
        got, band = answer(load(), "era5.t2m", [0.1, 0.5, 0.9])
        for g, want in zip(got, [8.5, 10.5, 12.5]):
            self.assertAlmostEqual(g, want)
        self.assertEqual(band, "era5.t2m")

    def test_seven_levels_are_in_order_and_read_the_served_band(self):
        levels = [0.05, 0.1, 0.25, 0.5, 0.75, 0.9, 0.95]
        got, band = answer(load(), "era5.t2m_grid", levels)
        self.assertEqual(len(got), 7)
        self.assertEqual(got, sorted(got))
        self.assertAlmostEqual(got[1], 8.5)
        self.assertEqual(band, "era5.t2m")

    def notice(self, *argv):
        mod = load()
        run = SimpleNamespace(mean_reward=lambda: None, rows=[], stopped_by="test")
        err = io.StringIO()
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "rows.jsonl")
            with mock.patch.object(sys, "argv", ["x", "--out", out, *argv]), mock.patch.object(
                mod, "run_replays", return_value=run
            ), contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                mod.main()
        return err.getvalue()

    def test_the_default_deck_prints_the_notice(self):
        self.assertIn("do not train a model you will use on it", self.notice())

    def test_a_deck_fit_for_training_prints_none(self):
        self.assertEqual(self.notice("--deck", "era5-t2m-72h-v2"), "")


if __name__ == "__main__":
    unittest.main()
