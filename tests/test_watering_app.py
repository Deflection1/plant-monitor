"""Exercise the actual endpoint functions without loading Pi camera drivers."""
import ast
import copy
from functools import wraps
import threading
import unittest
from unittest.mock import Mock
from pathlib import Path

from irrigation import validate_irrigation_config
from test_configuration import HTTPException
import test_watering_control as watering


class WateringAppTests(unittest.TestCase):
    setUp = watering.WateringTests.setUp
    make_auto = watering.WateringTests.make_auto
    tick = watering.WateringTests.tick
    advance = watering.WateringTests.advance
    def namespace(self):
        wanted = {"configuration_locked", "irrigation_status_read", "irrigation_automation",
                  "irrigation_stop", "irrigation_test", "irrigation_config_update",
                  "automation_tick"}
        source = (Path(__file__).parents[1] / "app.py").read_text()
        nodes = [n for n in ast.parse(source).body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                 and n.name in wanted]
        for node in nodes:
            node.decorator_list = [d for d in node.decorator_list
                                   if isinstance(d, ast.Name) and d.id == "configuration_locked"]
        ns = {"wraps": wraps, "CONFIG_LOCK": threading.RLock(), "Body": lambda *a: None,
              "HTTPException": HTTPException, "PUMP_CONTROLLER": self.pumps,
              "WATERING_CONTROLLER": self.auto, "IRRIGATION_CONFIG": self.config,
              "TANK_SWITCH": Mock(status=Mock(return_value={"tank_state": "empty", "tank_ok": False})),
              "validate_irrigation_config": validate_irrigation_config,
              "persist_config": Mock(), "IRRIGATION_CONFIG_FILE": self.path.parent / "config.json",
              "read_soil": Mock(return_value={"soil_adc_connected": True}),
              "add_soil_values": lambda d: {**d, "soil_moisture_1": 20, "soil_moisture_2": 60}}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "app.py", "exec"), ns)
        return ns

    def test_start_pause_status_and_no_tank_dependency(self):
        ns = self.namespace()
        response = ns["irrigation_automation"]({"action": "resume"})
        self.assertFalse(response["automation"]["paused"])
        self.assertFalse(response["tank_ok"])
        self.assertFalse(response["automation"]["tank_check_enabled"])
        ns["automation_tick"]()
        self.advance(5, tick=False)
        ns["automation_tick"]()
        self.advance(5, tick=False)
        ns["automation_tick"]()
        self.assertEqual(self.pumps.active, 1)
        ns["irrigation_stop"]()
        self.assertIsNone(self.pumps.active)
        self.assertTrue(self.auto.status()["paused"])

    def test_settings_save_pauses_and_preserves_other_settings(self):
        ns = self.namespace()
        ns["irrigation_automation"]({"action": "resume"})
        payload = copy.deepcopy(self.config)
        payload["pumps"][0]["name"] = "Mein Topf"
        response = ns["irrigation_config_update"](payload)
        ns["persist_config"].assert_called_once()
        self.assertTrue(self.auto.status()["paused"])
        self.assertEqual(response["pumps"][0]["name"], "Mein Topf")

    def test_bad_settings_do_not_pause_or_write(self):
        ns = self.namespace()
        self.auto.resume(self.config)
        with self.assertRaises(HTTPException):
            ns["irrigation_config_update"]({})
        self.assertFalse(self.auto.status()["paused"])
        ns["persist_config"].assert_not_called()

    def test_adc_disconnection_cannot_use_old_percentages(self):
        ns = self.namespace()
        ns["read_soil"].return_value = {"soil_adc_connected": False}
        self.auto.resume(self.config)
        for _ in range(3):
            self.advance(5, tick=False)
            ns["automation_tick"]()
        self.assertIsNone(self.pumps.active)

    def test_manual_test_pauses_automatic_control(self):
        ns = self.namespace()
        self.pumps.require_tank = False
        self.auto.resume(self.config)
        ns["irrigation_test"]({"pump_id": 2, "seconds": 30})
        self.assertEqual(self.pumps.active, 2)
        self.assertTrue(self.auto.status()["paused"])
        ns["irrigation_stop"]()

    def test_invalid_action_rejected(self):
        ns = self.namespace()
        with self.assertRaises(HTTPException) as error:
            ns["irrigation_automation"]({"action": "bogus"})
        self.assertEqual(error.exception.status_code, 422)

    def test_second_manual_test_preserves_first(self):
        ns = self.namespace()
        self.pumps.require_tank = False
        ns["irrigation_test"]({"pump_id": 1, "seconds": 30})
        ns["irrigation_test"]({"pump_id": 2, "seconds": 30})
        self.assertEqual(ns["irrigation_status_read"]()["active_pumps"], [1, 2])
        ns["irrigation_stop"]()
        self.assertEqual(self.pumps.status()["active_pumps"], [])
