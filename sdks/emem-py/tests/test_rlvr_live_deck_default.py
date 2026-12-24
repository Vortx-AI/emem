"""The live weather deck comes from the server, not from a name in the SDK."""

import unittest
import warnings

from ememdev.rlvr import evals
from ememdev.rlvr.env import DEFAULT_DECK

OLD, NEW = "era5-t2m-72h", "era5-t2m-72h-v2"


def deck(name, first, until=None, supersedes=None, status="live"):
    return {
        "name": name,
        "cid": f"cid-{name}",
        "first_open_day": first,
        "issues": {"until": until, "supersedes": supersedes, "status": status},
    }


class Fake:
    def __init__(self, decks):
        self.decks, self.asked = decks, []

    def get_json(self, path, params=None, **_):
        if path == "/v1/rlvr/decks":
            return {"decks": self.decks}
        self.asked.append(params["deck"])
        return {"deck": params["deck"], "deck_cid": "c", "day": "2026-12-28", "tasks": []}


ENDED = [deck(OLD, "2026-12-28", until="2026-12-28"), deck(NEW, "2026-12-28", supersedes=OLD)]
RUNS = [deck(OLD, "2026-12-27", until="2026-12-28"), deck(NEW, "2026-12-28", supersedes=OLD)]


class LiveDeck(unittest.TestCase):
    def test_the_successor_is_used_once_the_first_deck_has_no_open_day(self):
        self.assertEqual(evals.live_deck(http=Fake(ENDED)), NEW)
        self.assertEqual(evals.live_deck(http=Fake(RUNS)), OLD)

    def test_a_day_picks_the_deck_that_issued_it(self):
        self.assertEqual(evals.live_deck(day="2026-12-20", http=Fake(ENDED)), OLD)
        self.assertEqual(evals.live_deck(day="2027-01-02", http=Fake(RUNS)), NEW)

    def test_a_proposed_successor_does_not_take_over(self):
        held = [ENDED[0], deck(NEW, "2026-12-28", supersedes=OLD, status="proposed")]
        self.assertEqual(evals.live_deck(http=Fake(held)), OLD)

    def test_it_follows_a_line_of_decks_and_never_loops(self):
        third = deck("v3", "2027-06-01", supersedes=NEW)
        line = [ENDED[0], deck(NEW, "2027-06-01", until="2027-06-01", supersedes=OLD), third]
        self.assertEqual(evals.live_deck(http=Fake(line)), "v3")
        ring = [
            deck("a", "2027-01-01", until="2027-01-01", supersedes="b"),
            deck("b", "2027-01-01", until="2027-01-01", supersedes="a"),
        ]
        self.assertIn(evals.live_deck("a", http=Fake(ring)), ("a", "b"))

    def test_a_server_that_does_not_say_keeps_the_name(self):
        self.assertEqual(evals.live_deck(http=Fake([{"name": OLD}])), OLD)
        self.assertEqual(evals.live_deck(http=Fake([])), OLD)

    def test_eval_set_asks_for_the_live_deck_and_says_when_a_named_one_ended(self):
        h = Fake(ENDED)
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            evals.eval_set(http=h)
        self.assertEqual(h.asked, [NEW])
        with self.assertWarnsRegex(UserWarning, NEW):
            evals.eval_set(OLD, http=h)
        self.assertEqual(h.asked, [NEW, OLD])

    def test_replay_stays_on_the_deck_that_has_episodes(self):
        self.assertEqual(DEFAULT_DECK, OLD)


if __name__ == "__main__":
    unittest.main()
