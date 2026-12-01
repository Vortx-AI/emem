"""The residual and PIT port against the cases of `emem_rlvr::residual`'s
own tests (release 7.1 engine), value for value. Standard library only."""

from __future__ import annotations

import dataclasses
import unittest

from ememdev.rlvr.residual import PIT_RULE, pit_range, quantile_at, residual
from ememdev.rlvr.score import Forecast
from ememdev.rlvr.task import VERSION, Form, Op, Reference, Resolution, Task

TARGET = 1_796_472_000  # 2026-12-05T12:00:00Z


def era5_task() -> Task:
    return Task(
        v=VERSION,
        deck="",
        cell="defi.zb64a.cAzU.zfa27",
        band="era5.t2m",
        reader="era5@1",
        window=(TARGET - 3_600, TARGET + 3_600),
        resolution=Resolution.nearest(TARGET),
        lock=TARGET - 72 * 3_600,
        form=Form.quantiles([0.1, 0.5, 0.9]),
        reference=Reference.climatology(10, 7),
        scale=1.8,
    )


def at(q, y):
    r = residual(era5_task(), Forecast.quantiles(q), y)
    assert r is not None
    return r


class ResidualPort(unittest.TestCase):
    def test_inside_the_quantiles_the_pit_is_read_off_the_lines(self):
        q = [10.0, 12.0, 16.0]
        r = at(q, 13.0)
        self.assertEqual(r.median, 12.0)
        self.assertEqual(r.residual, 1.0)
        self.assertLess(abs(r.pit - 0.6), 1e-12)
        self.assertEqual(r.pit_range[0], r.pit_range[1])
        r = at(q, 11.0)
        self.assertEqual(r.residual, -1.0)
        self.assertLess(abs(r.pit - 0.3), 1e-12)
        r = at(q, 12.0)
        self.assertEqual((r.residual, r.pit), (0.0, 0.5))
        self.assertEqual(at(q, 10.0).pit, 0.1)
        self.assertEqual(at(q, 16.0).pit, 0.9)

    def test_the_protocol_worked_example(self):
        r = at([11.5, 12.3, 13.1], 12.4)
        self.assertLess(abs(r.residual - 0.1), 1e-9)
        self.assertLess(abs(r.pit - 0.55), 1e-9)
        r = at([11.5, 12.3, 13.1], 10.9)
        self.assertLess(abs(r.residual + 1.4), 1e-9)
        self.assertEqual((r.pit_range, r.pit), ((0.0, 0.1), 0.05))

    def test_outside_the_quantiles_the_pit_is_the_middle_of_the_tail(self):
        q = [10.0, 12.0, 16.0]
        low = at(q, 4.0)
        self.assertEqual((low.pit_range, low.pit, low.residual), ((0.0, 0.1), 0.05, -8.0))
        high = at(q, 20.0)
        self.assertEqual(high.pit_range, (0.9, 1.0))
        self.assertLess(abs(high.pit - 0.95), 1e-12)
        self.assertEqual(high.residual, 8.0)

    def test_equal_quantiles_give_the_middle_of_their_levels(self):
        r = at([5.0, 5.0, 5.0], 5.0)
        self.assertEqual((r.pit_range, r.pit, r.residual), ((0.1, 0.9), 0.5, 0.0))
        self.assertEqual(at([5.0, 5.0, 5.0], 6.0).pit_range, (0.9, 1.0))
        self.assertEqual(at([5.0, 5.0, 5.0], 4.0).pit_range, (0.0, 0.1))
        r = at([4.0, 5.0, 5.0], 5.0)
        self.assertEqual(r.pit_range, (0.5, 0.9))
        self.assertLess(abs(r.pit - 0.7), 1e-12)
        r = at([5.0, 5.0, 7.0], 5.0)
        self.assertEqual(r.pit_range, (0.1, 0.5))
        self.assertLess(abs(r.pit - 0.3), 1e-12)

    def test_the_median_is_interpolated_when_no_level_is_one_half(self):
        self.assertEqual(quantile_at([0.25, 0.75], [10.0, 20.0], 0.5), 15.0)
        self.assertIsNone(quantile_at([0.6, 0.9], [10.0, 20.0], 0.5))
        self.assertEqual(quantile_at([0.1, 0.5, 0.9], [1.0, 2.0, 3.0], 0.5), 2.0)
        t = dataclasses.replace(era5_task(), form=Form.quantiles([0.6, 0.9]))
        self.assertIsNone(residual(t, Forecast.quantiles([1.0, 2.0]), 1.5))

    def test_a_probability_forecast_has_a_residual_and_no_pit(self):
        t = dataclasses.replace(era5_task(), form=Form.probability(Op.GT, 0.0))
        r = residual(t, Forecast.probability(0.8), 1.0)
        self.assertLess(abs(r.residual - 0.2), 1e-12)
        self.assertEqual((r.median, r.pit, r.pit_range), (None, None, None))
        r = residual(t, Forecast.probability(0.8), -1.0)
        self.assertLess(abs(r.residual + 0.8), 1e-12)

    def test_nothing_for_an_abstention_or_a_malformed_forecast(self):
        t = era5_task()
        self.assertIsNone(residual(t, Forecast.abstain(), 1.0))
        self.assertIsNone(residual(t, Forecast.quantiles([3.0, 2.0, 1.0]), 1.0))
        self.assertIsNone(residual(t, Forecast.quantiles([1.0, 2.0, 3.0]), float("nan")))

    def test_pit_range_refuses_what_it_cannot_read(self):
        self.assertIsNone(pit_range([], [], 1.0))
        self.assertIsNone(pit_range([0.5], [1.0, 2.0], 1.0))
        self.assertIsNone(pit_range([0.5], [1.0], float("inf")))

    def test_the_value_names_its_rule(self):
        self.assertEqual(at([10.0, 12.0, 16.0], 13.0).to_value()["pit_rule"], PIT_RULE)


if __name__ == "__main__":
    unittest.main()
