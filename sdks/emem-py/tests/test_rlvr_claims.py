"""`claim_step_reward@2` against the exact answers Lean wrote for it."""

from __future__ import annotations

import json
import math
import unittest
from fractions import Fraction
from pathlib import Path

from ememdev.rlvr import claim_reward, step_reward

HERE = Path(__file__).resolve().parent
LEAN = HERE.parents[2] / "crates/emem-core/testdata/lean_vectors.json"
CASES = json.loads((HERE / "vectors/rlvr/step_reward_2.json").read_text())


class ClaimReward(unittest.TestCase):
    def test_equals_lean_on_every_case(self) -> None:
        self.assertGreaterEqual(len(CASES), 60)
        for c in CASES:
            (rl, ru), (lo, hi) = c["reference"], c["claim"]
            got = claim_reward((float(rl), float(ru)), (float(lo), float(hi)), float(c["reading"]))
            self.assertAlmostEqual(got, float(Fraction(c["reward"])), delta=1e-12, msg=str(c))

    @unittest.skipUnless(LEAN.exists() and "step_reward_2" in json.loads(LEAN.read_text()), "no Lean vectors for this rule beside this package")
    def test_the_copy_is_the_file_lean_wrote(self) -> None:
        self.assertEqual(json.loads(LEAN.read_text())["step_reward_2"], CASES)

    def test_vague_and_padded_steps_earn_less(self) -> None:
        def of(lo: float, hi: float) -> float:
            return claim_reward((10.0, 30.0), (lo, hi), 23.4)

        careful, vague, wrong = of(22.0, 25.0), of(15.0, 25.0), of(5.0, 6.0)
        self.assertGreater(careful, vague)
        self.assertEqual(of(10.0, 30.0), 0.0)
        self.assertLess(wrong, 0.0)
        self.assertEqual(step_reward([[wrong, careful, careful]]), wrong)
        self.assertEqual(step_reward([[], [careful]]), careful / 2)

    def test_nothing_to_score_is_none(self) -> None:
        self.assertIsNone(step_reward([]))
        self.assertIsNone(claim_reward((1.0, 1.0), (0.0, 1.0), 0.5))
        self.assertIsNone(claim_reward((0.0, 1.0), (1.0, 0.0), 0.5))
        self.assertIsNone(claim_reward((0.0, 1.0), (0.0, math.inf), 0.5))


if __name__ == "__main__":
    unittest.main()
