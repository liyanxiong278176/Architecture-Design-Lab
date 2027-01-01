from copy import deepcopy
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import capacity
import engine
import lab
import topology as graph


class Evolution(unittest.TestCase):
    def test_continuity_and_stable_slots(self):
        previous = None
        topics = engine.catalog()
        self.assertEqual(len(topics), 9)
        steps = [s for t in topics for s in t["steps"]]
        self.assertEqual(len(steps), 17)
        for s in steps:
            with self.subTest(step=s["id"]):
                old, new = s["before"], s["after"]
                if previous is not None:
                    self.assertEqual(old, previous)
                self.assertTrue(set(old["options"]) <= set(new["options"]))
                self.assertTrue(set(old["nodes"]) <= set(new["nodes"]))
                self.assertTrue(set(old["edges"]) - set(new["edges"]) <= {"load-api"})
                for n in old["nodes"]:
                    self.assertEqual(old["positions"][n], new["positions"][n])
                self.assertIn(s["scenario"], engine.SCENARIOS)
                self.assertFalse(lab.same(old, new))
                graph.validate(old)
                graph.validate(new)
                previous = new
        self.assertEqual(set(previous["options"]), set(graph.OPTIONS))
        self.assertIn("menu", steps[-1]["before"]["nodes"])

    def test_sharded_lessons_keep_local_readers(self):
        for topic in engine.catalog()[3:]:
            for lesson in topic["steps"]:
                plan = lesson["after"]
                if "shard" in plan["nodes"]:
                    self.assertIn("fresh", plan["options"])
                    for api in graph.instances(plan, "api"):
                        self.assertEqual(graph.routes(plan, api)["replicas"],
                                         {"replica": "db", "replica2": "shard"})

    def test_layout_preserves_manual_connections_and_separates_nodes(self):
        plan = deepcopy(engine.catalog()[-1]["steps"][-1]["after"])
        plan["advanced"] = True
        plan["edges"].remove("api-menu")
        plan["positions"]["api"] = plan["positions"]["db"].copy()
        arranged = graph.edit(plan, "layout")["plan"]
        self.assertTrue(lab.same(plan, arranged))
        self.assertEqual(plan["edges"], arranged["edges"])
        self.assertEqual(graph.edit(arranged, "layout")["plan"], arranged)
        positions = list(arranged["positions"].values())
        for i, pos in enumerate(positions):
            for other in positions[:i]:
                self.assertTrue(
                    abs(pos["x"] - other["x"]) >= 180
                    or abs(pos["y"] - other["y"]) >= 152
                )

    def test_multi_instance_and_legacy_ids(self):
        p = engine.plan("")
        for t in (
            "api",
            "lb",
            "api",
            "db",
            "db",
            "redis",
            "redis",
            "replica",
            "replica",
            "menu",
            "menu",
            "load",
            "lb",
            "queue",
            "worker",
            "worker",
            "queue",
            "store",
            "store",
        ):
            p = graph.edit(p, "add", t)["plan"]
        graph.validate(p)
        self.assertNotIn("load-api", p["edges"])
        self.assertIn("lb2-api3", p["edges"])
        self.assertIn("load2-lb2", p["edges"])
        self.assertEqual(graph.instances(p, "db"), ["db", "shard", "db3"])
        self.assertEqual(
            len({(pos["x"], pos["y"]) for pos in p["positions"].values()}),
            len(p["nodes"]),
        )
        p.update(
            options=["cache", "shared", "fresh"],
            uses={"redis": ["cache", "fresh"], "redis2": ["shared"]},
            parents={"replica2": "db3"},
            groups={"db3": [6]},
        )
        graph.validate(p)
        routes = graph.routes(p, "api3")
        self.assertEqual(routes["redis"]["cache"], ["redis"])
        self.assertEqual(routes["redis"]["shared"], ["redis2"])
        self.assertEqual(routes["replicas"]["replica2"], "db3")
        self.assertEqual(routes["groups"], {"db3": [6]})
        self.assertEqual(graph.routes(p, "worker2")["queues"], ["queue", "queue2"])
        self.assertEqual(routes["stores"], ["store", "store2"])
        for key in ("parents", "groups", "uses"):
            copy = deepcopy(p)
            del copy[key]
            self.assertFalse(lab.same(p, copy))

    def test_legacy_plan_delete_and_dependencies(self):
        p = engine.plan("redis shared cache index")
        for n in ["redis", "api-redis"]:
            result = graph.edit(p, "remove", n)
            self.assertEqual(result["plan"]["options"], ["index"])
            self.assertEqual(set(result["removed"]), {"shared", "cache"})
            self.assertIn("cache", result["disabled"])
            with self.assertRaises(ValueError):
                graph.edit(result["plan"], "option", "cache")
        draft = graph.edit(p, "add", "redis")["plan"]
        self.assertFalse(graph.edit(draft, "remove", "redis")["removed"])
        self.assertEqual(
            graph.edit(p, "uses", "redis", ["shared"])["removed"], ["cache"]
        )

    def test_advanced_connections_and_constraints(self):
        p = engine.plan("lb api2 redis shared")
        p = graph.edit(p, "advanced", value=True)["plan"]
        q = graph.edit(p, "add", "redis")["plan"]
        self.assertEqual(p["edges"], q["edges"])
        with self.assertRaises(ValueError):
            graph.validate(q)
        r = graph.edit(q, "connect", "api", "redis2")["plan"]
        graph.validate(r)
        self.assertEqual(graph.routes(r, "api2")["redis"]["shared"], ["redis"])
        self.assertEqual(graph.routes(r, "api")["redis"]["shared"], ["redis", "redis2"])
        with self.assertRaises(ValueError):
            graph.edit(r, "weights", "api", 0)
        with self.assertRaises(ValueError):
            graph.edit(r, "connect", "api", "load")
        with self.assertRaises(ValueError):
            graph.edit(r, "groups", "db", [1001])
        with self.assertRaises(ValueError):
            graph.kind("api-3")
        p = engine.plan("shard")
        p["groups"] = {"shard": [2], "db": [2]}
        with self.assertRaises(ValueError):
            graph.validate(p)

    def test_saved_draft_keeps_advanced_settings(self):
        draft = engine.plan("lb api2 redis cache")
        draft.update(advanced=True, weights={"api2": 3}, uses={"redis": ["cache"]})
        with TemporaryDirectory() as tmp, patch.object(engine, "DATA", Path(tmp)):
            key = lab.action("save", dict(title="测试", plan=draft))
            self.assertEqual(lab.action("open", dict(id=key))["plan"], draft)
            lab.action("delete", dict(id=key))
            self.assertFalse(lab.action("list", {}))

    def test_capacity_boundaries(self):
        nodes = ["load", "api", "db"]
        cost = capacity.evaluate(nodes, {})["estimate"]
        for ratio, status in [
            (0.79, "ok"),
            (0.8, "warn"),
            (0.949, "warn"),
            (0.95, "block"),
        ]:
            info = dict(host=5000, docker=cost / ratio, cpu=100)
            self.assertEqual(capacity.evaluate(nodes, info)["status"], status)
        self.assertEqual(
            capacity.guard(nodes, dict(host=400, docker=2000, reclaim=400))["budget"],
            800,
        )
        with self.assertRaises(ValueError):
            capacity.guard(nodes, dict(host=200, docker=2000))
        self.assertIsNone(capacity.guard(nodes, {})["budget"])
