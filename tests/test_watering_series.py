import ast
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import database


class WateringSeriesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.patch = patch.object(database, "DB_PATH", Path(self.tmp.name) / "plant.db")
        self.patch.start()
        self.addCleanup(self.patch.stop)
        database.init_db()
        self.now = int(time.time())
        self.base = ((self.now - 600) // 60) * 60

    def event(self, id, pot, stamp, seconds=30, flow=50 / 30, trigger="automatic"):
        database.record_watering_event(id, pot, stamp, seconds, flow, trigger)

    def test_sum_doses_separately_and_exclude_tests(self):
        self.event("a", 1, self.base + 1)
        self.event("b", 1, self.base + 2, seconds=15)
        self.event("c", 2, self.base + 3, seconds=20, flow=2)
        self.event("test", 1, self.base + 4, trigger="calibration")
        data = database.get_watering_series("24h", self.now)
        self.assertEqual(data["points"], [{"timestamp": self.base, "ml_1": 75, "ml_2": 40}])
        self.assertEqual(data["total_ml"], [75, 40])
        self.assertTrue(data["estimated"])

    def test_history_exists_without_climate_samples(self):
        self.event("soil-only", 2, self.base)
        self.assertEqual(database.get_history("24h"), [])
        self.assertEqual(database.get_watering_series("24h", self.now)["total_ml"], [0, 50])

    def test_ranges_aggregate_and_cut_off_old_data(self):
        self.event("old", 1, self.now - 2 * 86400)
        self.event("recent", 1, self.base)
        self.event("recent2", 2, self.base + 60)
        self.assertEqual(database.get_watering_series("24h", self.now)["total_ml"], [50, 50])
        for range_name, bucket in [("7d", 600), ("30d", 3600), ("1y", 86400)]:
            data = database.get_watering_series(range_name, self.now)
            self.assertEqual(data["total_ml"], [100, 50])
            self.assertEqual(data["bucket_seconds"], bucket)
            self.assertTrue(all(p["timestamp"] % bucket == 0 for p in data["points"]))

    def test_empty_unknown_range_and_future_rows(self):
        with database.get_connection() as db:
            db.execute("INSERT INTO watering_events VALUES (?, ?, ?, ?, ?, ?)",
                       ("future", self.now + 300, 1, 30, 2, "automatic"))
        data = database.get_watering_series("invalid", self.now)
        self.assertEqual(data["range"], "24h")
        self.assertEqual(data["points"], [])
        self.assertEqual(data["total_ml"], [0, 0])

    def test_history_api_exposes_both_series(self):
        tree = ast.parse((Path(__file__).parents[1] / "app.py").read_text())
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "history")
        node.decorator_list = []
        ns = {"Query": lambda **kw: kw["default"], "get_history": Mock(return_value=[{"timestamp": 1}]),
              "get_watering_series": Mock(return_value={"points": [], "estimated": True}),
              "get_history_bucket_seconds": database.get_history_bucket_seconds}
        exec(compile(ast.Module(body=[node], type_ignores=[]), "app.py", "exec"), ns)
        result = ns["history"]("7d")
        ns["get_history"].assert_called_once_with("7d", resolution="detail")
        ns["get_watering_series"].assert_called_once_with("7d")
        self.assertEqual(result["range"], "7d")
        self.assertIn("watering", result)


if __name__ == "__main__": unittest.main()
