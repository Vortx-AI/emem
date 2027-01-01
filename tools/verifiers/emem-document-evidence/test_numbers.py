"""The result hash must not depend on how Python prints a number.

    python3 -m unittest discover -s tools/verifiers/emem-document-evidence -p "test_*.py"
"""

import json
import unittest

from verify_doc import as_signed

# Left: what serde_json 1.0.154 writes, the bytes the responder hashes.
SERDE = [
    "0.00005", "0.00001", "0.0001", "0.01", "1.5", "3.0", "-0.0", "0.0",
    "1e-7", "1.5e-6", "-2.5e-7", "1234567890123456.0", "1e+16", "1.25e+20",
    "7", "-7", "null", "true", '"\\u0001 é \\"x\\""',
]


class Numbers(unittest.TestCase):
    def test_each_form(self):
        for text in SERDE:
            with self.subTest(text):
                self.assertEqual(as_signed(json.loads(text)), text)

    def test_keys_are_sorted_at_each_level(self):
        v = {"b": [{"z": 1, "a": 0.00005}], "a": {}}
        self.assertEqual(as_signed(v), '{"a":{},"b":[{"a":0.00005,"z":1}]}')


if __name__ == "__main__":
    unittest.main()
