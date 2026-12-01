"""Independent soil-driven watering with durable, conservative water budgets."""
import copy
import json
import math
import threading
import time
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

from configuration import atomic_write_json
from irrigation import plan_watering, validate_irrigation_config

ZONE = ZoneInfo("Europe/Zurich")
CONFIRMATIONS = 3
SAMPLE_INTERVAL = 5
MAX_SENSOR_AGE = 15
MIN_RISE = 2.0
MAX_NO_RESPONSE = 3


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def empty_pot():
    return {"last_end": None, "fault": None, "pending": None, "no_response": 0}


class WateringController:
    def __init__(self, pumps, path, record_event, clock=time.time,
                 monotonic=time.monotonic, writer=atomic_write_json):
        self.pumps, self.path, self.record_event = pumps, path, record_event
        self.clock, self.monotonic, self.writer = clock, monotonic, writer
        self.lock = threading.RLock()
        self.error = None
        self.state = {"version": 2, "paused": True, "usage": {},
                      "pots": [empty_pot(), empty_pot()], "active": [None, None]}
        self.counts = [0, 0]
        self.last_sample = None
        self.heartbeat = None
        self.valid = [False, False]
        self.readings = [None, None]
        self.reason = ["Automatik pausiert", "Automatik pausiert"]
        try:
            loaded = json.loads(path.read_text())
            migrated = loaded.get("version") == 1
            if migrated:
                # Old journal stores one active pump. Preserve its reservation
                # and require explicit resume after switching to parallel mode.
                job = loaded.get("active")
                loaded["active"] = [None, None]
                if job is not None:
                    id = job.get("pump_id")
                    if type(id) is not int or id not in (1, 2):
                        raise ValueError("Ungültiger alter Pumpenvorgang")
                    loaded["active"][id - 1] = job
                loaded["version"] = 2
                loaded["paused"] = True
            self._validate_state(loaded)
            self.state = loaded
            interrupted = False
            for index, job in enumerate(self.state["active"]):
                if job is not None:
                    self.state["pots"][index]["fault"] = "Lauf durch Neustart unterbrochen; Aufbau prüfen"
                    self.state["active"][index] = None
                    interrupted = True
            if interrupted or migrated:
                self.state["paused"] = True
                self._save()
        except FileNotFoundError:
            pass
        except Exception as error:
            self.error = "Automatikzustand nicht lesbar: " + str(error)
            self.state["paused"] = True

    @staticmethod
    def _validate_state(state):
        if (state.get("version") != 2 or type(state.get("paused")) is not bool
                or not isinstance(state.get("usage"), dict)
                or not isinstance(state.get("pots"), list) or len(state["pots"]) != 2):
            raise ValueError("Ungültiges Zustandsformat")
        for day, values in state["usage"].items():
            datetime.strptime(day, "%Y-%m-%d")
            if not isinstance(values, list) or len(values) != 2 or any(
                    not finite(v) or v < 0 for v in values):
                raise ValueError("Ungültiges Tagesbudget")
        for pot in state["pots"]:
            if (not isinstance(pot, dict) or set(pot) != set(empty_pot())
                    or (pot["last_end"] is not None and
                        (not finite(pot["last_end"]) or pot["last_end"] < 0))
                    or (pot["fault"] is not None and not isinstance(pot["fault"], str))
                    or type(pot["no_response"]) is not int or not 0 <= pot["no_response"] <= MAX_NO_RESPONSE):
                raise ValueError("Ungültiger Topfzustand")
            pending = pot["pending"]
            if pending is not None and (not isinstance(pending, dict)
                    or set(pending) != {"baseline", "check_after"}
                    or not finite(pending["baseline"]) or not 0 <= pending["baseline"] <= 100
                    or not finite(pending["check_after"])):
                raise ValueError("Ungültige Reaktionsprüfung")
        active = state.get("active")
        if not isinstance(active, list) or len(active) != 2:
            raise ValueError("Ungültige laufende Vorgänge")
        for index, job in enumerate(active):
            if job is not None and (not isinstance(job, dict)
                    or type(job.get("pump_id")) is not int or job["pump_id"] != index + 1):
                raise ValueError("Ungültiger laufender Vorgang")

    def _save(self):
        try:
            self.writer(self.path, self.state)
        except Exception as error:
            self.error = "Automatikzustand konnte nicht gespeichert werden: " + str(error)
            self.state["paused"] = True
            self.pumps.stop("Speicherfehler")
            raise RuntimeError(self.error) from error

    def _day(self, timestamp):
        return datetime.fromtimestamp(timestamp, ZONE).date().isoformat()

    def _used(self, id, timestamp):
        return self.state["usage"].get(self._day(timestamp), [0, 0])[id - 1]

    def _guard(self, id):
        # Called by the pump watchdog. Do not acquire controller/config locks here.
        return (not self.state["paused"] and self.error is None and self.valid[id - 1]
                and self.heartbeat is not None
                and 0 <= self.monotonic() - self.heartbeat <= MAX_SENSOR_AGE)

    def _finish(self):
        outputs = {p["id"]: p for p in self.pumps.status()["pumps"]}
        changed = False
        for index, job in enumerate(self.state["active"]):
            if job is None or outputs[job["pump_id"]]["state"] == "running":
                continue
            last = outputs[job["pump_id"]].get("last_run")
            duration = min(job["seconds"], last["duration_seconds"]) if last else 0
            try:
                if duration > 0:
                    self.record_event(job["event_id"], job["pump_id"], job["started"],
                                      duration, job["flow"], "automatic")
            except Exception as error:
                self.error = "Bewässerungsverlauf konnte nicht gespeichert werden: " + str(error)
                self.state["paused"] = True
                self.pumps.stop("Fehler beim Speichern des Verlaufs")
                return
            pot = self.state["pots"][index]
            pot["last_end"] = max(pot["last_end"] or 0, self.clock())
            if not last or last["reason"] != "Laufzeit erreicht":
                pot["fault"] = (last or {}).get("reason", "Pumpenlauf unterbrochen")
                pot["pending"] = None
            self.state["active"][index] = None
            self.counts[index] = 0
            changed = True
        if changed:
            self._save()

    def prepare_test(self):
        """Pause automatic runs, but preserve another already running manual test."""
        with self.lock:
            if self.error:
                raise RuntimeError(self.error)
            if not self.state["paused"] or any(self.state["active"]):
                self.pause("Manueller Test; Automatik pausiert")

    def pause(self, message="Automatik manuell pausiert"):
        with self.lock:
            self.state["paused"] = True
            self.counts = [0, 0]
            self.pumps.stop(message)
            if self.error:
                raise RuntimeError(self.error)
            self._finish()
            self._save()

    def resume(self, config):
        with self.lock:
            if self.error:
                raise RuntimeError(self.error)
            config = validate_irrigation_config(config)
            if not any(p["enabled"] for p in config["pumps"]):
                raise ValueError("Zuerst mindestens einen Topf vollständig einrichten und aktivieren")
            if not self.pumps.status()["output_available"]:
                raise RuntimeError("Pumpenausgänge nicht verfügbar")
            self.counts = [0, 0]
            self.last_sample = None
            self.state["paused"] = False
            self._save()

    def reset_fault(self, id):
        with self.lock:
            if self.error:
                raise RuntimeError(self.error)
            if type(id) is not int or id not in (1, 2):
                raise ValueError("Topf 1 oder 2 erwartet")
            if not self.state["paused"]:
                raise RuntimeError("Vor dem Zurücksetzen Automatik pausieren")
            pot = self.state["pots"][id - 1]
            pot.update(fault=None, pending=None, no_response=0)
            self.counts[id - 1] = 0
            self._save()

    def tick(self, config, moisture):
        with self.lock:
            now, mono = self.clock(), self.monotonic()
            self.readings = list(moisture)
            self.valid = [finite(v) and 0 <= v <= 100 for v in moisture]
            self.heartbeat = mono
            self._finish()
            if self.error:
                self.pumps.stop(self.error)
                return
            for index, job in enumerate(self.state["active"]):
                if job is not None and (not self.valid[index]
                        or not config["pumps"][index]["enabled"]):
                    self.pumps.stop("Bodenwert fehlt oder Topf deaktiviert", pump_id=index + 1)
            self._finish()
            if self.state["paused"]:
                self.reason = ["Automatik pausiert", "Automatik pausiert"]
                return
            if self.last_sample is not None and mono - self.last_sample < SAMPLE_INTERVAL:
                return
            self.last_sample = mono
            for id in (1, 2):
                index = id - 1
                pump, pot = config["pumps"][index], self.state["pots"][index]
                if self.state["active"][index] is not None:
                    self.reason[index] = "Automatische Gabe läuft"
                    continue
                if not self.valid[index]:
                    self.counts[index] = 0
                    self.reason[index] = "Bodenwert fehlt oder ist ungültig"
                    continue
                pending = pot["pending"]
                if pending is not None and now >= pending["check_after"]:
                    rise = moisture[index] - pending["baseline"]
                    pot["no_response"] = 0 if rise >= MIN_RISE else pot["no_response"] + 1
                    pot["pending"] = None
                    if pot["no_response"] >= MAX_NO_RESPONSE:
                        pot["fault"] = "Keine ausreichende Feuchtereaktion nach 3 Gaben; Wasserweg und Sensor prüfen"
                    self._save()
                if pot["fault"]:
                    self.reason[index] = pot["fault"]
                    self.counts[index] = 0
                    continue
                if pending is not None and pot["pending"] is not None:
                    self.reason[index] = "Einziehpause und Reaktionsprüfung"
                    continue
                last = pot["last_end"]
                decision = plan_watering(pump, moisture=moisture[index], sensor_age_seconds=0,
                                         tank_ok=True, seconds_since_last=max(0, now - last)
                                         if last is not None else pump["pause_minutes"] * 60,
                                         used_today_ml=self._used(id, now))
                if not decision["eligible"]:
                    self.counts[index] = 0
                    self.reason[index] = decision["reason"]
                    continue
                self.counts[index] += 1
                self.reason[index] = f"Schwelle unterschritten: {self.counts[index]}/{CONFIRMATIONS}"
                if self.counts[index] < CONFIRMATIONS:
                    continue
                output = next(p for p in self.pumps.status()["pumps"] if p["id"] == id)
                if output["state"] == "running":
                    continue
                if not output["output_available"]:
                    self.reason[index] = output["error"] or "Pumpenausgang nicht verfügbar"
                    continue
                seconds = decision["duration_seconds"]
                # Reserve the full dose durably before energizing hardware.
                # A run crossing midnight is charged in full on both local dates.
                days = {self._day(now), self._day(now + seconds)}
                if any(self._used(id, now if day == self._day(now) else now + seconds)
                       + decision["dose_ml"] > pump["daily_limit_ml"] for day in days):
                    self.reason[index] = "Tageslimit würde überschritten"
                    continue
                for day in days:
                    self.state["usage"].setdefault(day, [0, 0])[index] += decision["dose_ml"]
                self.state["usage"] = dict(sorted(self.state["usage"].items())[-8:])
                pot["last_end"] = now + seconds
                pot["pending"] = {"baseline": moisture[index],
                                  "check_after": now + seconds + pump["pause_minutes"] * 60}
                self.state["active"][index] = {"pump_id": id, "event_id": str(uuid.uuid4()),
                                        "started": now, "seconds": seconds,
                                        "flow": pump["calibration_ml"] / pump["calibration_seconds"]}
                self._save()
                try:
                    self.pumps.start_automatic(id, seconds, lambda id=id: self._guard(id))
                except Exception as error:
                    pot["fault"] = "Pumpenstart fehlgeschlagen: " + str(error)
                    self.state["active"][index] = None
                    self._save()
                self.counts[index] = 0

    def status(self):
        with self.lock:
            now = self.clock()
            return {"paused": self.state["paused"], "error": self.error,
                    "tank_check_enabled": False,
                    "message": self.error or ("Automatik pausiert" if self.state["paused"] else
                                             "Automatik aktiv · nur Bodenfeuchte, keine Tankprüfung"),
                    "pots": [{"id": i + 1, **copy.deepcopy(p),
                              "used_today_ml": round(self._used(i + 1, now), 1),
                              "moisture_percent": self.readings[i],
                              "reason": p["fault"] or self.reason[i]}
                             for i, p in enumerate(self.state["pots"])]}

