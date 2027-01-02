#!/usr/bin/env python3
"""example_check.py names a refused model call, and a dead address is no pass.

    python3 scripts/test_example_check.py
"""
import contextlib
import io
import json
import pathlib
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import example_check as ec  # noqa: E402

REFUSED = json.dumps({"error": {"message": "model example.writer-1 refused the request (502 Bad Gateway)"}})
BROKEN = json.dumps({"error": {"message": "unknown tool: emem_nothing"}})
GOOD = json.dumps({"facts": []})


class Verdicts(unittest.TestCase):
    def test_a_dead_address_is_no_pass(self):
        self.assertIn("connection failed", ec.verdict("000", ""))
        self.assertEqual(ec.verdict("200", GOOD), "ok")

    def test_only_a_refused_model_call_is_named_so(self):
        self.assertTrue(ec.model_refused(ec.verdict("200", REFUSED)))
        self.assertFalse(ec.model_refused(ec.verdict("200", BROKEN)))
        self.assertFalse(ec.model_refused(ec.verdict("502", "")))

    def test_curl_gets_the_address_and_nothing_after_it(self):
        for cmd, want in (
            ('curl -s "https://emem.dev/v1/tree/x?row=3" > row.json', ["curl", "-s", "http://o/v1/tree/x?row=3"]),
            ("curl -s https://emem.dev/v1/rlvr/decks   # open, no account", ["curl", "-s", "http://o/v1/rlvr/decks"]),
            ("curl https://emem.dev/v1/ask -d '{\"q\":\"a > b | c # d\"}'", ["curl", "http://o/v1/ask", "-d", '{"q":"a > b | c # d"}']),
            ("curl https://emem.dev.example/x", ["curl", "https://emem.dev.example/x"]),
        ):
            self.assertEqual(ec.curl_argv(cmd, "http://o"), want)

    def test_a_command_for_your_own_machine_goes_nowhere_else(self):
        for cmd in ("curl -s http://127.0.0.1:5051/v1/demos | jq -c 'keys'", "curl http://localhost:5051/health",
                    'curl -H "authorization: Bearer $(cat token)" https://emem.dev/v1/bands'):
            self.assertFalse(ec.runnable(cmd)[0], cmd)
        self.assertTrue(ec.runnable("curl -s https://emem.dev/v1/bands")[0])

    def run_with(self, body):
        cmd = "curl -s https://emem.dev/v1/bands"
        page = ec.REPO / "README.md"
        out = io.StringIO()
        with mock.patch.object(ec, "sources", lambda: [page]), \
             mock.patch.object(ec, "extract", lambda p: [(1, cmd, None)]), \
             mock.patch.object(ec, "served_sources", lambda o: []), \
             mock.patch.object(ec, "run_one", lambda *a, **k: ("200", body)), \
             mock.patch.object(sys, "argv", ["example_check.py"]), \
             contextlib.redirect_stdout(out):
            return ec.main(), out.getvalue()

    def test_the_run_stays_red_and_says_why(self):
        code, said = self.run_with(REFUSED)
        self.assertEqual(code, 1)
        self.assertIn("THE TEXT MODEL REFUSED 1 CALL(S)", said)
        self.assertNotIn("DOES NOT DO WHAT IT SAYS", said)

    def test_a_broken_example_is_not_called_a_refusal(self):
        code, said = self.run_with(BROKEN)
        self.assertEqual(code, 1)
        self.assertIn("DOES NOT DO WHAT IT SAYS", said)
        self.assertNotIn("TEXT MODEL", said)

    def test_a_good_example_passes(self):
        self.assertEqual(self.run_with(GOOD)[0], 0)


if __name__ == "__main__":
    unittest.main()
