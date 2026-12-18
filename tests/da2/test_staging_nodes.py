import hashlib
import json
import unittest

from da2.ops.staging_nodes import expand


class StagingTest(unittest.TestCase):
    def test_exact_types_escapes_and_source_order(self):
        doc = '{"a/b~":[true,null,1.50,{},[]]}'
        raw = json.dumps([4, "batch", "action", "type", "source", doc]).encode()
        rows = list(expand("events", 4, hashlib.sha256(raw).hexdigest(), raw))
        self.assertEqual(len(rows), 7)
        self.assertTrue(all(r[0] == "events/4/body_document" for r in rows))
        self.assertEqual(rows[2][1:], ("/a~1b~0/0", "bool", None, None, True))
        self.assertEqual(rows[4][4], "1.50")
        self.assertEqual([r[2] for r in rows[-2:]], ["object", "array"])

    def test_guard_changed_bytes_or_ordinal(self):
        raw = b'[7,"a","b","c","d","{}"]'
        for ordinal, digest in [(4, hashlib.sha256(raw).hexdigest()), (7, "0"*64)]:
            with self.assertRaises(ValueError):
                list(expand("events", ordinal, digest, raw))


if __name__ == "__main__":
    unittest.main()
