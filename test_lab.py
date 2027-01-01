import io
import unittest

import engine
from lab import Sample, quant, same


class Contracts(unittest.TestCase):
    def test_catalog(self):
        self.assertEqual(len(engine.catalog()), 9)
        for step in engine.catalog():
            with self.subTest(step=step["label"]):
                self.assertIn(step["scenario"], engine.SCENARIOS)
                for key in ["before", "after"]:
                    engine.validate(step[key])
                self.assertFalse(same(step["before"], step["after"]))

    def test_dependencies(self):
        for invalid in (
            "cache",
            "shared",
            "worker",
            "queue",
            "breaker",
            "edge",
            "api2",
            "fresh",
            "hash",
            "limit",
        ):
            with self.subTest(plan=invalid), self.assertRaises(ValueError):
                engine.validate(engine.plan(invalid))

    def test_topology(self):
        for edge in ("load-db", "api-api", "api-unknown", "api-db"):
            p = engine.plan("")
            p["edges"].append(edge)
            with self.assertRaises(ValueError):
                engine.validate(p)
        p = engine.plan("lb api2")
        p["edges"].remove("lb-api2")
        with self.assertRaises(ValueError):
            engine.validate(p)
        p = engine.plan("")
        p["nodes"].append("not-a-service")
        with self.assertRaises(ValueError):
            engine.validate(p)

    def test_k6_stream(self):
        s = Sample()
        s.read(
            io.StringIO("S 1\nS 2\nE 200 2.3 0 api MISS 120\nS 1\nE 429 4 1 api2 - 0\n")
        )
        self.assertEqual(
            (s.users, s.inflight, s.rejected, s.errors, s.size), ({1, 2}, 1, 1, 1, 120)
        )
        self.assertEqual(quant(s.normal, 0.95), 2.3)
        self.assertEqual(quant(s.latencies, 0.95), 4)
        self.assertIsNone(quant([], 0.99))

    def test_positions_not_runtime(self):
        p = engine.plan("redis cache")
        p["positions"]["api"] = {"x": 10, "y": 20}
        self.assertTrue(same(p, engine.plan("cache redis")))


if __name__ == "__main__":
    unittest.main()
