"""Private decks in `ememdev.rlvr.evals`, against a scripted local server.

No test reaches the network, and none needs blake3 or cryptography.
"""

from __future__ import annotations

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from ememdev.rlvr import evals
from ememdev.rlvr._http import Http

TASK = {
    "cid": "t" * 52, "cell": "defi.a", "at": [45.5, -122.7], "band": "flow", "reader": "own:src_1",
    "target": "2027-01-02T12:00:00Z", "window": ["2027-01-02T11:30:00Z", "2027-01-02T12:30:00Z"],
    "lock": "2027-01-01T11:30:00Z", "open": True, "commits": [],
    "task": {"form": {"quantiles": {"levels": [0.1, 0.5, 0.9]}}},
}
SAYS = "emem did not observe this outcome."
OUTCOMES = {"source": "owner", "outcome_observed_by_emem": False, "says": SAYS}
TASKS = {
    "visibility": "private", "deck": "my-river", "deck_cid": "d" * 52, "day": "2027-01-02",
    "held_by": {"id": "org_1", "is": "organisation", "name": "Lab"}, "tasks": [TASK], "outcomes": OUTCOMES,
}
RESULT = {
    "status": "scored", "why": None, "held_by": TASKS["held_by"], "outcomes": OUTCOMES,
    "result": {"status": "scored", "reward": 0.4}, "proof": {"fixed_in_time": True},
    "reward": {
        "token": "emem:derived:defi.a:x", "check": {"ok": True},
        "body": {"value": {
            "reward": 0.4, "scored": {"score": 6.0, "reference_score": 10.0},
            "outcome": {"value": 101.0, "token": "emem:own:defi.a:y"},
        }},
    },
}
REFUSED = {"code": "cid_not_found", "message": "rlvr_private_not_found: nothing private is here"}

#: A made-up word for the local server, in parts so that a scanner does not read a key.
KEY = "_".join(["emk", "test"])


class _Server(BaseHTTPRequestHandler):
    seen: list = []

    def log_message(self, *a):
        pass

    def _send(self, status, body):
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _note(self, body=None):
        u = urlsplit(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        self.seen.append((self.command, u.path, q, self.headers.get("authorization"), body))
        return u.path, q

    def do_GET(self):
        path, q = self._note()
        if q.get("visibility") != "private":
            return self._send(200, {"deck": "public", "tasks": [], "decks": []})
        if self.headers.get("authorization") != "Bearer emk_test":
            return self._send(404, REFUSED)
        self._send(200, RESULT if "/result/" in path else TASKS)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        self._note(body)
        self._send(200, {"ok": True, "key": "abcdefgh" + "a" * 44, "lock": TASK["lock"]})


class PrivateDecks(unittest.TestCase):
    def setUp(self):
        _Server.seen = []
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), _Server)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.http = Http(base_url=f"http://127.0.0.1:{self.srv.server_port}", api_key=KEY)

    def test_a_private_round_from_tasks_to_reward(self):
        items = evals.eval_set("my-river", visibility="private", org="org_1", http=self.http)
        method, path, q, key, _ = _Server.seen[0]
        self.assertEqual((method, path), ("GET", "/v1/rlvr/tasks"))
        self.assertEqual(q, {"deck": "my-river", "visibility": "private", "org": "org_1"})
        self.assertEqual(key, "Bearer emk_test")
        self.assertEqual(len(_Server.seen), 1, "the public deck list is not asked about it")
        self.assertIn("lat 45.5", items[0]["input"])
        self.assertIs(items[0]["metadata"]["outcomes"]["outcome_observed_by_emem"], False)

        evals.commit(items[0], {"quantiles": [1, 2, 3]}, http=self.http)
        body = _Server.seen[-1][4]
        self.assertEqual((body["visibility"], body["org"]), ("private", "org_1"))
        self.assertNotIn("episode", body)

        row = evals.score(items, "abcdefgh", http=self.http)[0]
        self.assertEqual(_Server.seen[-1][2], {"visibility": "private", "org": "org_1"})
        self.assertEqual((row["status"], row["reward"], row["outcome"]), ("scored", 0.4, 101.0))
        self.assertIs(row["outcome_observed_by_emem"], False)
        self.assertEqual(row["outcome_says"], SAYS)
        self.assertAlmostEqual(evals.summarize([row])["skill"], 0.4)

    def test_a_private_item_is_never_sent_as_public(self):
        item = evals.eval_set("my-river", visibility="private", http=self.http)[0]
        before = len(_Server.seen)
        for bad in ({"visibility": "public"}, {"visibility": "Private"}, {"episode": "ep"}):
            with self.assertRaises(ValueError):
                evals.commit(item, "abstain", http=self.http, **bad)
        with self.assertRaises(ValueError):
            evals.eval_set("my-river", org="org_1", http=self.http)
        self.assertEqual(len(_Server.seen), before)

    def test_a_key_without_the_right_reads_not_committed(self):
        item = evals.eval_set("my-river", visibility="private", http=self.http)[0]
        other = Http(base_url=self.http.base_url, api_key="emk" + "_other")
        row = evals.score([item], "abcdefgh", http=other)[0]
        self.assertEqual(row["status"], "not_committed")
        self.assertIn("rlvr_private_not_found", row["detail"])

    def test_a_public_call_is_as_before(self):
        evals.eval_set("d", http=self.http)
        evals.commit({"id": "t", "metadata": {"deck": "d", "day": "x"}}, None, http=self.http)
        self.assertEqual(_Server.seen[0][2], {"deck": "d"})
        self.assertIsNone(_Server.seen[0][3], "no key goes to an open route")
        self.assertEqual(
            _Server.seen[-1][4],
            {"deck": "d", "task": "t", "day": "x", "forecast": "abstain", "track": "closed_book"},
        )


if __name__ == "__main__":
    unittest.main()
