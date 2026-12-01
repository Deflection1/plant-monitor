import copy
import json
from pathlib import Path
import tempfile
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from irrigation import default_irrigation_config
from pump_control import PumpController
from watering_control import WateringController


class Output:
    def __init__(self, pin):
        self.pin, self.value = pin, False
    def on(self): self.value = True
    def off(self): self.value = False
    def close(self): self.value = False


class NoTank:
    def sample(self): raise AssertionError("Automatic watering must not use the tank")
    def status(self): raise AssertionError("Automatic watering must not use the tank")


class WateringTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "runtime.json"
        self.wall, self.mono = 1780000000.0, 0.0
        self.events = []
        self.pumps = PumpController(NoTank(), Output, lambda: self.mono, require_tank=True)
        self.pumps.initialize()
        self.addCleanup(self.pumps.close)
        self.auto = self.make_auto()
        self.config = default_irrigation_config()
        self.config["pumps"][0].update(enabled=True, threshold_percent=40,
                                      dose_ml=50, daily_limit_ml=200,
                                      pause_minutes=1)
        self.soil = [20, 60]

    def make_auto(self, **kwargs):
        return WateringController(self.pumps, self.path, lambda *args: self.events.append(args),
                                  clock=lambda: self.wall, monotonic=lambda: self.mono, **kwargs)

    def tick(self):
        self.auto.tick(self.config, self.soil)

    def advance(self, seconds, tick=True):
        self.wall += seconds
        self.mono += seconds
        # The independent watchdog runs before the application worker.
        self.pumps.check()
        if tick: self.tick()

    def start(self):
        self.auto.resume(self.config)
        self.tick()
        self.advance(5)
        self.advance(5)
        self.assertEqual(self.pumps.active, 1)

    def complete(self):
        # Refresh heartbeat while the pump runs.
        for _ in range(6): self.advance(5)

    def test_initial_install_requires_explicit_start(self):
        for _ in range(5): self.advance(5)
        self.assertIsNone(self.pumps.active)
        self.assertTrue(self.auto.status()["paused"])

    def test_three_distinct_samples_and_threshold_reset(self):
        self.auto.resume(self.config)
        self.tick()
        self.tick()
        self.assertEqual(self.auto.counts[0], 1)
        self.advance(5)
        self.soil[0] = 50
        self.advance(5)
        self.soil[0] = 20
        self.advance(5)
        self.advance(5)
        self.assertIsNone(self.pumps.active)
        self.advance(5)
        self.assertEqual(self.pumps.active, 1)

    def test_dose_time_history_and_durable_budget(self):
        self.start()
        self.assertEqual(self.auto.status()["pots"][0]["used_today_ml"], 50)
        self.assertIsNotNone(json.loads(self.path.read_text())["active"][0])
        self.complete()
        self.assertIsNone(self.pumps.active)
        self.assertEqual(len(self.events), 1)
        event = self.events[0]
        self.assertEqual(event[1], 1)
        self.assertEqual(event[3], 30)
        self.assertAlmostEqual(event[4], 50 / 30)
        self.assertEqual(event[5], "automatic")
        self.tick()
        self.assertEqual(len(self.events), 1)

    def test_pause_survives_restart_and_keeps_budget(self):
        self.start()
        self.advance(5)
        self.auto.pause()
        self.assertIsNone(self.pumps.active)
        reloaded = self.make_auto()
        self.assertTrue(reloaded.status()["paused"])
        self.assertEqual(reloaded.status()["pots"][0]["used_today_ml"], 50)
        self.assertEqual(self.events[0][3], 5)

    def test_invalid_sensor_stops_active_output(self):
        self.start()
        self.soil[0] = None
        self.advance(5)
        self.assertIsNone(self.pumps.active)
        self.assertIsNotNone(self.auto.status()["pots"][0]["fault"])

    def test_stalled_worker_watchdog_stops_output(self):
        self.start()
        self.advance(16, tick=False)
        self.assertIsNone(self.pumps.active)

    def test_invalid_values_cannot_trigger(self):
        self.auto.resume(self.config)
        for value in [None, float("nan"), float("inf"), True, -1, 101]:
            self.soil[0] = value
            for _ in range(3): self.advance(5)
            self.assertIsNone(self.pumps.active)

    def test_two_pumps_run_together(self):
        self.config["pumps"][1].update(enabled=True, threshold_percent=40,
                                      dose_ml=50, daily_limit_ml=200, pause_minutes=1)
        self.soil[1] = 20
        self.start()
        self.assertEqual(self.pumps.status()["active_pumps"], [1, 2])
        self.assertTrue(all(o.value for o in self.pumps.outputs.values()))
        self.complete()
        self.assertEqual(self.pumps.status()["active_pumps"], [])
        self.assertEqual({e[1] for e in self.events}, {1, 2})
        self.assertEqual([p["used_today_ml"] for p in self.auto.status()["pots"]], [50, 50])

    def test_pause_and_restart_respect_cooldown(self):
        self.start()
        self.complete()
        self.auto = self.make_auto()
        for _ in range(6): self.advance(5)
        self.assertIsNone(self.pumps.active)
        self.assertIn("pause", self.auto.status()["pots"][0]["reason"].lower())

    def test_daily_limit_and_reset_does_not_erase_usage(self):
        self.config["pumps"][0]["daily_limit_ml"] = 50
        self.start()
        self.complete()
        self.soil[0] = 30
        for _ in range(15): self.advance(5)
        self.assertIsNone(self.pumps.active)
        self.assertIn("Tageslimit", self.auto.status()["pots"][0]["reason"])
        self.auto.pause()
        self.auto.reset_fault(1)
        self.assertEqual(self.auto.status()["pots"][0]["used_today_ml"], 50)

    def test_midnight_reserves_on_both_local_dates(self):
        self.wall = datetime(2026, 12, 1, 23, 59, 40,
                             tzinfo=ZoneInfo("Europe/Zurich")).timestamp()
        self.start()
        self.complete()
        usage = self.auto.state["usage"]
        self.assertEqual(usage["2026-12-01"][0], 50)
        self.assertEqual(usage["2026-12-02"][0], 50)

    def test_no_response_fault_after_three_gives(self):
        self.start()
        for run in range(3):
            self.complete()
            for _ in range(12): self.advance(5)
            if run < 2:
                self.advance(5)
                self.advance(5)
                self.assertEqual(self.pumps.active, 1)
        self.assertIsNone(self.pumps.active)
        self.assertIn("Feuchtereaktion", self.auto.status()["pots"][0]["fault"])
        self.assertEqual(len(self.events), 3)
        with self.assertRaises(RuntimeError): self.auto.reset_fault(1)
        self.auto.pause()
        self.auto.reset_fault(1)
        self.assertIsNone(self.auto.status()["pots"][0]["fault"])
        self.assertEqual(self.auto.status()["pots"][0]["used_today_ml"], 150)

    def test_response_clears_failure_counter(self):
        self.start()
        self.complete()
        self.soil[0] = 30
        for _ in range(12): self.advance(5)
        self.assertEqual(self.auto.state["pots"][0]["no_response"], 0)

    def test_disk_failure_blocks_before_gpio_on(self):
        self.auto.resume(self.config)
        def fail(*args): raise OSError("disk full")
        self.auto.writer = fail
        self.tick()
        self.advance(5)
        with self.assertRaises(RuntimeError): self.advance(5)
        self.assertIsNone(self.pumps.active)
        self.assertTrue(self.auto.status()["paused"])
        with self.assertRaises(RuntimeError): self.auto.resume(self.config)

    def test_corrupt_state_blocks_and_is_not_overwritten(self):
        self.path.write_text('{"broken": true}')
        auto = self.make_auto()
        self.assertIsNotNone(auto.status()["error"])
        with self.assertRaises(RuntimeError): auto.resume(self.config)
        with self.assertRaises(RuntimeError): auto.pause()
        self.assertEqual(self.path.read_text(), '{"broken": true}')

    def test_interrupted_run_requires_review(self):
        self.start()
        self.pumps.stop("power loss")
        auto = self.make_auto()
        self.assertTrue(auto.status()["paused"])
        self.assertIsNotNone(auto.status()["pots"][0]["fault"])
        self.assertEqual(auto.status()["pots"][0]["used_today_ml"], 50)

    def test_disabling_topf_stops_run(self):
        self.start()
        self.config["pumps"][0]["enabled"] = False
        self.advance(5)
        self.assertIsNone(self.pumps.active)

    def test_event_write_failure_blocks_automation(self):
        self.start()
        def fail(*args): raise OSError("database locked")
        self.auto.record_event = fail
        self.complete()
        self.assertIsNotNone(self.auto.status()["error"])
        self.assertTrue(self.auto.status()["paused"])

    def enable_second(self, dose=50):
        self.config["pumps"][1].update(enabled=True, threshold_percent=40,
                                      dose_ml=dose, daily_limit_ml=200, pause_minutes=1)
        self.soil[1] = 20

    def test_sensor_failure_stops_only_affected_pump(self):
        self.enable_second(100)
        self.start()
        self.soil[0] = None
        self.advance(5)
        self.assertEqual(self.pumps.status()["active_pumps"], [2])
        self.assertIsNotNone(self.auto.status()["pots"][0]["fault"])
        self.assertIsNone(self.auto.status()["pots"][1]["fault"])

    def test_distinct_durations_keep_distinct_history(self):
        self.enable_second(100)
        self.start()
        self.complete()
        self.assertEqual(self.pumps.status()["active_pumps"], [2])
        self.assertEqual([(e[1], e[3]) for e in self.events], [(1, 30)])
        self.complete()
        self.assertEqual(self.pumps.status()["active_pumps"], [])
        self.assertEqual([(e[1], e[3]) for e in self.events], [(1, 30), (2, 60)])
        self.assertEqual([p["used_today_ml"] for p in self.auto.status()["pots"]], [50, 100])

    def test_global_pause_stops_both_and_logs_each(self):
        self.enable_second()
        self.start()
        self.advance(5)
        self.auto.pause()
        self.assertEqual(self.pumps.status()["active_pumps"], [])
        self.assertEqual([(e[1], e[3]) for e in self.events], [(1, 5), (2, 5)])
        self.assertTrue(self.auto.status()["paused"])

    def test_restart_recovers_both_reserved_jobs(self):
        self.enable_second()
        self.start()
        self.pumps.stop("power loss")
        auto = self.make_auto()
        self.assertTrue(auto.status()["paused"])
        self.assertTrue(all(p["fault"] for p in auto.status()["pots"]))
        self.assertEqual([p["used_today_ml"] for p in auto.status()["pots"]], [50, 50])

    def test_version_one_migrates_budget_and_pause(self):
        legacy = copy.deepcopy(self.auto.state)
        legacy.update(version=1, paused=False, active=None)
        legacy["usage"][self.auto._day(self.wall)] = [50, 100]
        legacy["pots"][0]["last_end"] = self.wall - 5
        self.path.write_text(json.dumps(legacy))
        auto = self.make_auto()
        self.assertIsNone(auto.error)
        self.assertTrue(auto.status()["paused"])
        self.assertEqual(auto.state["version"], 2)
        self.assertEqual([p["used_today_ml"] for p in auto.status()["pots"]], [50, 100])
        self.assertEqual(auto.state["pots"][0]["last_end"], self.wall - 5)
        self.assertEqual(json.loads(self.path.read_text())["version"], 2)

    def test_version_one_interrupted_job_is_not_lost(self):
        legacy = copy.deepcopy(self.auto.state)
        legacy.update(version=1, paused=False, active={"pump_id": 2})
        legacy["usage"][self.auto._day(self.wall)] = [0, 50]
        self.path.write_text(json.dumps(legacy))
        auto = self.make_auto()
        self.assertTrue(auto.status()["paused"])
        self.assertIsNone(auto.status()["pots"][0]["fault"])
        self.assertIsNotNone(auto.status()["pots"][1]["fault"])
        self.assertEqual(auto.status()["pots"][1]["used_today_ml"], 50)


if __name__ == "__main__": unittest.main()
