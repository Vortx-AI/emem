"""The training notice: the server's words, once, and never a refusal."""

import unittest
import warnings

from ememdev.rlvr import notice
from ememdev.rlvr._http import Http
from ememdev.rlvr.env import ReplayEnv

CLIPPED = "era5-t2m-72h"


class Fake(Http):
    """A client whose decks route answers `decks`, or fails when it is None."""

    def get_json(self, path, params=None, **_):
        assert path == "/v1/rlvr/decks", path
        if Fake.decks is None:
            raise OSError("no server")
        return {"decks": Fake.decks}

    def post_json(self, path, body, **_):
        return {"episode": "e", "deck": body["deck"], "tasks": []}


class TrainingNotice(unittest.TestCase):
    def setUp(self):
        notice._said.clear()
        self.addCleanup(notice._said.clear)
        self.http = Fake(base_url="http://127.0.0.1:9", api_key=None)

    def said(self, deck, decks, http=True, times=1):
        Fake.decks = decks
        with warnings.catch_warnings(record=True) as got:
            warnings.simplefilter("always")
            for _ in range(times):
                notice.say_notice(deck, self.http if http else None)
        return [str(w.message) for w in got]

    def test_the_servers_words_are_printed_once(self):
        decks = [{"name": "new", "cid": "c", "notice": "read this first"}]
        self.assertEqual(self.said("new", decks, times=3), ["read this first"])
        self.assertEqual(self.said("c", decks), ["read this first"])

    def test_a_deck_the_server_calls_fit_has_none(self):
        self.assertEqual(self.said(CLIPPED, [{"name": CLIPPED, "notice": None}]), [])

    def test_the_known_decks_have_a_text_without_the_servers(self):
        for decks in (None, [], [{"name": CLIPPED}]):
            notice._said.clear()
            self.assertEqual(self.said(CLIPPED, decks), [notice.KNOWN[CLIPPED]])
        self.assertEqual(
            self.said("s2-ndsi-snow-7d", None, http=False), [notice.KNOWN["s2-ndsi-snow-7d"]]
        )
        self.assertEqual(self.said("era5-t2m-72h-v2", None), [])

    def test_a_replay_prints_it_and_opens_all_the_same(self):
        Fake.decks = [{"name": CLIPPED, "notice": "read this first"}]
        env = ReplayEnv(CLIPPED, http=self.http)
        with self.assertWarnsRegex(UserWarning, "read this first") as w:
            _, info = env.reset(as_of="2025-06-01")
        self.assertEqual(info["episode"], "e")
        self.assertEqual(w.filename, __file__)


if __name__ == "__main__":
    unittest.main()
