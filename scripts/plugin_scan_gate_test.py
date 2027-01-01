#!/usr/bin/env python3
"""Tests of plugin_scan_gate.py: python3 scripts/plugin_scan_gate_test.py

Every key below is put together at run time, so that no scanner finds one here.
"""
import pathlib
import tempfile
import unittest

import plugin_scan_gate as gate

FACT = "emem:fact:defi.zb592.nUkO.zEzE:" + "a" * 52
GITHUB = "ghp" + "_" + "A1b2" * 9


def field(name, value):
    return f'{name} = "{value}"\n'


class Gate(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = pathlib.Path(d.name)

    def run_on(self, text, rule="HARDCODED_SECRET", line=1, severity="high", reviewed=None, name="a.ts"):
        (self.root / "a.ts").write_text(text, encoding="utf-8")
        report = {"findings": [{"ruleId": rule, "severity": severity, "filePath": name, "lineNumber": line}]}
        return [(n, why) for _, n, why in gate.problems(report, self.root, reviewed or {})]

    def test_a_public_token_passes(self):
        self.assertEqual(self.run_on(field("token", FACT)), [])

    def test_a_secret_below_a_public_token_fails(self):
        # The scanner names line 1 only.
        got = self.run_on(field("token", FACT) + field("password", "correct-horse-battery"))
        self.assertEqual([n for n, _ in got], [2])

    def test_a_shaped_key_below_a_public_token_fails(self):
        got = self.run_on(field("token", FACT) + "x(" + GITHUB + ")\n")
        self.assertEqual([n for n, _ in got], [2])

    def test_a_key_dressed_as_a_token_fails(self):
        self.assertTrue(self.run_on(field("token", "emem:fact:" + GITHUB)))
        self.assertTrue(self.run_on(field("token", "emem:key:abcdefgh")))

    def test_a_reviewed_value_counts_for_its_file_and_itself_only(self):
        r = {"values": [{"file": "a.ts", "value": "made-up-value"}]}
        self.assertEqual(self.run_on(field("secret", "made-up-value"), reviewed=r), [])
        self.assertTrue(self.run_on(field("secret", "made-up-value2"), reviewed=r))
        r["values"][0]["file"] = "b.ts"
        self.assertTrue(self.run_on(field("secret", "made-up-value"), reviewed=r))

    def test_a_match_we_cannot_explain_fails(self):
        self.assertTrue(self.run_on("nothing here\n" + field("token", FACT), line=1))
        self.assertTrue(self.run_on(field("token", FACT), line=None))

    def test_evaluated_code_is_held_word_for_word(self):
        call = "new Function" + "(core)()"
        r = {"evaluates": [{"file": "a.ts", "line": call}]}
        rule = "DANGEROUS_DYNAMIC_EXECUTION"
        self.assertEqual(self.run_on("  " + call + "\n", rule, None, reviewed=r), [])
        got = self.run_on(call + "\n" + "new Function" + "(answer)()\n", rule, None, reviewed=r)
        self.assertEqual([n for n, _ in got], [2])
        self.assertTrue(self.run_on("nothing\n", rule, None, reviewed=r))

    def test_every_other_high_finding_fails(self):
        self.assertTrue(self.run_on("x", "SHELL_INJECTION"))
        self.assertTrue(self.run_on("x", "SHELL_INJECTION", severity="critical"))
        self.assertEqual(self.run_on("x", "LICENSE_MISSING", severity="low"), [])

    def test_no_clean_word_without_a_whole_scan(self):
        self.assertTrue(self.run_on("x", "SCAN_RESOURCE_BUDGET_EXCEEDED", severity="medium"))
        self.assertTrue(gate.problems({}, self.root, {}))
        self.assertTrue(self.run_on(field("token", FACT), name="gone.ts"))


if __name__ == "__main__":
    unittest.main()
