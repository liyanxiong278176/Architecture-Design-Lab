"""Migration invariants. Uses local records if available, never changes containers."""

import json
import unittest
from collections import Counter
from unittest.mock import Mock

import migration as m


class Migration(unittest.TestCase):
    def test_config_limits(self):
        c = dict(groups=100, votes=100, size=2, copies=128, batch=500, mode="both")
        self.assertEqual(m.validate(c), c)
        for key, bad in (
            ("size", 5),
            ("groups", 1001),
            ("batch", 0),
            ("votes", True),
            ("mode", "other"),
            ("copies", -1),
        ):
            with self.assertRaises(ValueError):
                m.validate({**c, key: bad})

    def test_rejects_incorrect_data(self):
        db = Mock()
        for corrupt in ([(2, 100, True)], [(1, 99, True)], [(1, 100, False)]):
            db.execute.return_value.fetchall.side_effect = [corrupt, [(1, False)]]
            with self.assertRaises(ValueError):
                m.verify(db, [1], 100)

    def test_latest_pair(self):
        for path in sorted(m.DIR.glob("run-*.json"), reverse=True):
            result = json.loads(path.read_text("utf8"))
            if result["config"]["mode"] == "both":
                break
        else:
            self.skipTest("No completed PostgreSQL comparison yet")
        cfg = result["config"]
        self.assertEqual([r["mode"] for r in result["runs"]], ["mod", "hash"])
        for run in result["runs"]:
            self.assertTrue(run["complete"])
            self.assertEqual(run["total"], cfg["groups"] * cfg["votes"])
            moved = Counter()
            for batch in run["batches"]:
                self.assertLessEqual(batch["count"], cfg["batch"])
                self.assertEqual(batch["count"], sum(n for g, n in batch["parts"]))
                self.assertNotEqual(batch["src"], batch["dst"])
                if run["mode"] == "hash":
                    self.assertEqual(batch["dst"], cfg["size"] + 1)
                for g, n in batch["parts"]:
                    moved[g, batch["src"], batch["dst"]] += n
            self.assertEqual(
                dict(moved), {(g, a, b): n for g, a, b, n in run["groups"] if a != b}
            )
            self.assertEqual(sum(moved.values()), run["moved"])
            for i, check in enumerate(run["checks"], 1):
                self.assertEqual(check["primary"], check["replica"])
                self.assertEqual(
                    check["primary"], sum(n for _, _, b, n in run["groups"] if b == i)
                )
